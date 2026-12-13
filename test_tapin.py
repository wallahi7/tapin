"""Self-check: unit asserts + end-to-end (local login site, a fake 'human' logs in over CDP, `tapin wait` must notice).
Run: python test_tapin.py   (needs playwright for the fake human only)"""
import json, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tapin

assert tapin.logged_in(["https://github.com/login"], "https://github.com/login") is None
assert tapin.logged_in(["https://github.com/session/new"], "https://github.com/login") is None
assert tapin.logged_in(["https://accounts.google.com/x", "https://github.com/"], "https://github.com/login") == "https://github.com/"
assert tapin.logged_in(["https://a.com/home"], "https://a.com/login", until=r"/dashboard") is None
assert tapin.logged_in(["https://a.com/dashboard"], "https://a.com/login", until=r"/dashboard") == "https://a.com/dashboard"


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (b"<form method=post action=/login><input name=u><button>go</button></form>" if self.path.startswith("/login")
                else b"<h1>welcome home</h1>")
        self.send_response(200); self.send_header("content-type", "text/html"); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        self.send_response(303); self.send_header("location", "/home"); self.end_headers()

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=srv.serve_forever, daemon=True).start()
start = f"http://localhost:{srv.server_port}/login"
here = Path(__file__).parent
run = lambda *a: subprocess.run([sys.executable, str(here / "tapin.py"), *a], capture_output=True, text=True, timeout=120)

opened = json.loads(run("open", start, "--no-tunnel").stdout)
assert opened["url"].startswith("http://127.0.0.1:") and opened["url"].endswith("#password=" + opened["password"]), opened
code = lambda: subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", opened["url"].split("#")[0]],
                              capture_output=True, text=True).stdout
assert code() == "200", code()
try:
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
    assert w.returncode == 0 and res["done"] and res["url"].endswith("/home"), (w.returncode, w.stdout, w.stderr)
    print(f"e2e ok: login noticed {time.time() - t:.1f}s after wait started ->", res["url"])
    time.sleep(0.5)
    assert res["link_closed"] and code() == "000", code()  # phone link is gone the moment login is done
    assert tapin.tabs(9277)[0].endswith("/home")  # ...but the agent still owns the logged-in browser
    print("phone link closed after login, browser kept")
finally:
    print(run("stop").stdout.strip())
