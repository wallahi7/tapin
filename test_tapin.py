"""Self-check: unit checks + end-to-end (local login site, a fake 'human' logs in over CDP, `tapin wait` must notice).
Run: python test_tapin.py   (needs playwright for the fake human only). Uses a throwaway TAPIN_HOME."""
import json, os, signal, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["TAPIN_HOME"] = tempfile.mkdtemp(prefix="tapin-test-")
import tapin, tapin_mcp

N = 0


def check(cond, what):
    global N
    assert cond, what
    N += 1
    print(f"ok {N:2} {what}")


# --- pure logic
check(tapin.logged_in(["https://github.com/login"], "https://github.com/login") is None, "login page is not done")
check(tapin.logged_in(["https://github.com/session/new"], "https://github.com/login") is None, "session/new is a login page")
check(tapin.logged_in(["https://accounts.google.com/x", "https://github.com/"], "https://github.com/login") == "https://github.com/",
      "SSO detour, back on the start site = done")
check(tapin.logged_in(["https://a.com/home"], "https://a.com/login", until=r"/dashboard") is None, "--until not matched")
check(tapin.logged_in(["https://a.com/dashboard"], "https://a.com/login", until=r"/dashboard") == "https://a.com/dashboard", "--until matched")
check(tapin.logged_in([], "https://a.com/login") is None, "no tabs = not done")
check(tapin.is_login("https://x.com/oauth/authorize") and tapin.is_login("https://x.com/account/2fa"), "oauth / 2fa are login-ish")
check(not tapin.is_login("https://x.com/home"), "home is not login-ish")
check(tapin.site("https://accounts.google.com/a") == "google.com", "site() keeps the registrable part")

# --- MCP server
mcp = lambda m, **p: tapin_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": m, "params": p})
check(mcp("initialize", protocolVersion="2025-06-18")["result"]["protocolVersion"] == "2025-06-18", "MCP initialize echoes version")
check({t["name"] for t in mcp("tools/list")["result"]["tools"]} == {"tapin_open", "tapin_wait", "tapin_link", "tapin_stop"},
      "MCP lists 4 tools")
check(mcp("nope")["error"]["code"] == -32601, "MCP unknown method -> -32601")
r = mcp("tools/call", name="tapin_wait", arguments={})["result"]
check(r.get("isError") and "nothing open" in r["content"][0]["text"], "MCP wait with nothing open -> clean error, server lives")

# --- CLI without a session
here = Path(__file__).parent
run = lambda *a: subprocess.run([sys.executable, str(here / "tapin.py"), *a], capture_output=True, text=True, timeout=120)
w = run("wait")
check(w.returncode and "nothing open" in w.stderr, "CLI wait with nothing open fails clearly")
check(run("link").returncode, "CLI link with nothing open fails")


# --- end to end against a local login site (cookie lasts a day, so a profile keeps the login)
class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/login") and "s=1" in self.headers.get("cookie", ""):
            return self.go("/home")
        body = (b"<form method=post action=/login><input name=u><button>go</button></form>" if self.path.startswith("/login")
                else b"<h1>welcome home</h1>")
        self.send_response(200); self.send_header("content-type", "text/html"); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        self.go("/home", "s=1; Max-Age=86400; Path=/")

    def go(self, to, cookie=None):
        self.send_response(303); self.send_header("location", to)
        if cookie:
            self.send_header("set-cookie", cookie)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=srv.serve_forever, daemon=True).start()
start = f"http://localhost:{srv.server_port}/login"
state = lambda: json.loads(Path(os.environ["TAPIN_HOME"], "state.json").read_text())
status = lambda: json.loads(run("status").stdout)
http = lambda url: subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", url.split("#")[0]],
                                  capture_output=True, text=True).stdout
dead = lambda pids: not any(map(tapin.alive, pids))


def rfb_auth_types(port):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        ver = s.recv(12)
        s.sendall(ver)
        n = s.recv(1)[0]
        return set(s.recv(n))


def listen_addrs(port):
    out = subprocess.run(["ss", "-ltnH", f"sport = :{port}"], capture_output=True, text=True).stdout.split()
    return {a.rsplit(":", 1)[0] for a in out if a.endswith(f":{port}")}


opened = json.loads(run("open", start, "--no-tunnel").stdout)
check(opened["url"].startswith("http://127.0.0.1:") and opened["url"].endswith("#password=" + opened["password"]),
      "open: local link with the password in the #fragment")
try:
    check(http(opened["url"]) == "200", "phone link answers 200")
    check(rfb_auth_types(5977) == {2}, "VNC offers password auth only (no 'None' auth)")
    for port, name in ((5977, "VNC"), (6077, "web"), (9277, "CDP")):
        check(listen_addrs(port) <= {"127.0.0.1", "[::1]"} and listen_addrs(port), f"{name} port listens on localhost only")
    s = status()
    check(s["browser_alive"] and s["link_alive"] and s["tabs"][0].endswith("/login"), "status: browser + link alive, on login page")

    t = time.time()
    w = run("wait", "--timeout", "3", "--settle", "0.5", "--keep-link")
    check(w.returncode == 1 and json.loads(w.stdout)["reason"] == "timeout" and time.time() - t < 10, "wait times out with exit 1")

    def human():  # pretend a person on a phone fills the form a few seconds later
        time.sleep(6)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            pg = p.chromium.connect_over_cdp(opened["cdp"]).contexts[0].pages[0]
            pg.fill("input[name=u]", "me"); pg.click("button")
    threading.Thread(target=human, daemon=True).start()
    t = time.time()
    w = run("wait", "--timeout", "60")
    res = json.loads(w.stdout)
    check(w.returncode == 0 and res["done"] and res["url"].endswith("/home"), f"login noticed {time.time() - t:.1f}s after wait started")
    time.sleep(0.5)
    check(res["link_closed"] and http(opened["url"]) == "000", "phone link is gone the moment login is done")
    check(tapin.tabs(9277)[0].endswith("/home"), "agent still owns the logged-in browser")
    check(not status()["link_alive"], "status: link no longer alive")

    t = time.time()
    again = json.loads(run("link").stdout)
    check(http(again["url"]) == "200" and again["password"] != opened["password"],
          f"link: fresh link with a new password in {time.time() - t:.1f}s")
    check(tapin.tabs(9277)[0].endswith("/home") and status()["browser_alive"], "link: same browser, tabs untouched")
    w = run("wait", "--until", "/home$", "--settle", "0")
    check(w.returncode == 0 and json.loads(w.stdout)["link_closed"], "wait --until already true -> done at once")

    run("link")
    os.killpg(state()["link_pids"][1], signal.SIGTERM)  # websockify dies (like a dropped tunnel)
    time.sleep(0.5)
    check(not status()["link_alive"], "status notices a dead link process")
    check(http(json.loads(run("link").stdout)["url"]) == "200", "link revives a dead link")

    # link dies while the human is still logging in: wait brings it back by itself and says so on stderr
    run("link")
    old = state()["url"]
    threading.Timer(2, lambda: os.killpg(state()["link_pids"][1], signal.SIGTERM)).start()
    w = run("wait", "--until", "/never", "--timeout", "8", "--settle", "0.5", "--every", "0.5")
    new = json.loads(w.stderr.strip().splitlines()[-1]).get("relinked", "")
    check(new and new != old and http(new) == "200" and status()["link_alive"], "wait revives a link that died mid-login")

    # iPhone Safari engine (WebKit, iPhone viewport + touch): tap the link, see the screen, type into the page
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        run("link"); u = state()["url"]
        with p.chromium.connect_over_cdp(state()["cdp"]) as cb:
            ag = cb.contexts[0].pages[0]; ag.set_content("<input name=u>"); ag.focus("input[name=u]")
        wk = p.webkit.launch(); ph = wk.new_context(**p.devices["iPhone 13"]).new_page()
        ph.goto(u); ph.wait_for_function("document.querySelector('canvas') && document.querySelector('canvas').width > 100", timeout=20000)
        ph.wait_for_timeout(1500)
        ph.keyboard.type("iphone"); ph.wait_for_timeout(1500)
        with p.chromium.connect_over_cdp(state()["cdp"]) as cb:
            typed = cb.contexts[0].pages[0].input_value("input[name=u]")
        wk.close()
    check(typed == "iphone", f"iPhone WebKit: link opens, screen shows, typing reaches the page ({typed!r})")
    check(Path(os.environ["TAPIN_HOME"], "usage.jsonl").read_text().count("localhost") >= 1, "every open is counted in usage.jsonl")

    pids = state()["pids"] + state()["link_pids"]
    run("stop")
    time.sleep(1)
    check(dead(pids) and not status().get("url"), "stop leaves no processes behind")

    run("open", start, "--no-tunnel")
    time.sleep(2)
    check(tapin.tabs(9277)[0].endswith("/home"), "same --profile keeps the login across runs")
    first = state()["pids"] + state()["link_pids"]
    run("open", start, "--no-tunnel", "--profile", "other")
    time.sleep(2)
    check(dead(first), "a second open replaces the first session, no orphans")
    check(tapin.tabs(9277)[0].endswith("/login"), "another --profile starts logged out")

    threading.Timer(3, lambda: os.killpg(state()["pids"][1], signal.SIGTERM)).start()
    w = run("wait", "--timeout", "30", "--settle", "0.5")
    check(w.returncode == 1 and json.loads(w.stdout)["reason"] == "browser closed", "wait reports a browser that died")
finally:
    run("stop")
print(f"all {N} checks passed")
