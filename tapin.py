#!/usr/bin/env python3
"""tapin — let a human tap into your AI agent's headless browser from a phone, log in, and hand control back.

  tapin open https://github.com/login     # prints a phone link + password, browser keeps the profile
  tapin wait                              # blocks until the human finished logging in (exit 0) or timeout (exit 1);
                                          # on success the phone link is shut at once, the browser stays for the agent
  tapin link                              # later 2FA/captcha on the same browser: a fresh phone link, tabs untouched
  tapin stop

The agent keeps driving the very same browser over CDP (default http://127.0.0.1:9277), e.g.
Playwright `chromium.connect_over_cdp("http://127.0.0.1:9277")`. Stdlib only.
Glue of: Xvfb + Chromium (CDP) + x11vnc + noVNC/websockify + cloudflared quick tunnel.
"""
import argparse, glob, json, os, re, secrets, shutil, signal, socket, subprocess, sys, time, urllib.request
from pathlib import Path
from urllib.parse import urlparse

HOME = Path(os.environ.get("TAPIN_HOME", Path.home() / ".tapin"))
STATE = HOME / "state.json"
LOGINY = re.compile(r"log_?in|sign_?in|signon|sso|auth|oauth|saml|mfa|2fa|otp|verify|challenge|captcha|password|session/new", re.I)


def site(u):
    h = urlparse(u).hostname or ""
    return ".".join(h.split(".")[-2:])


def is_login(u):
    p = urlparse(u)
    return bool(LOGINY.search(p.path + "?" + p.query))


def logged_in(urls, start, until=None):
    """First tab url that looks like 'done': matches --until, or same site as start and not a login-ish url."""
    if until:
        return next((u for u in urls if re.search(until, u)), None)
    return next((u for u in urls if site(u) == site(start) and not is_login(u)), None)


def find_chrome():
    for c in [os.environ.get("TAPIN_CHROME"), *map(shutil.which, ("google-chrome", "chromium", "chromium-browser"))]:
        if c and os.path.exists(c):
            return c
    found = sorted(glob.glob(str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux*/chrome")))
    if found:
        return found[-1]
    sys.exit("tapin: no Chrome/Chromium found (set TAPIN_CHROME or `playwright install chromium`)")


def need(*bins):
    miss = [b for b in bins if not shutil.which(b)]
    if miss:
        sys.exit(f"tapin: missing {' '.join(miss)} — see README 'Install'")


def novnc_dir():
    for d in (os.environ.get("TAPIN_NOVNC"), "/usr/share/novnc", "/usr/share/webapps/novnc", "/opt/novnc"):
        if d and Path(d, "vnc.html").exists():
            return d
    sys.exit("tapin: noVNC not found (apt install novnc, or set TAPIN_NOVNC)")


def spawn(cmd, log, env=None):
    return subprocess.Popen(cmd, stdout=open(HOME / log, "w"), stderr=subprocess.STDOUT,
                            start_new_session=True, env={**os.environ, **(env or {})}).pid


def tabs(cdp):
    with urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json", timeout=5) as r:
        return [t["url"] for t in json.load(r) if t["type"] == "page"]


def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def stop(_=None):
    st = load()
    if len(st.get("pids", [])) > 1:  # Chrome alone first: killing its whole group at once loses unsaved cookies
        try:
            os.kill(st["pids"][1], signal.SIGTERM)
            for _ in range(50):
                if not alive(st["pids"][1]):
                    break
                time.sleep(0.1)
        except ProcessLookupError:
            pass
    for pid in st.get("pids", []) + st.get("link_pids", []):
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    STATE.unlink(missing_ok=True)
    return {"stopped": len(st.get("pids", []) + st.get("link_pids", []))}


def close_link(st):
    """Cut the human's access (VNC, web, tunnel) but keep Xvfb + Chrome for the agent."""
    pids = st.pop("link_pids", [])
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    for _ in range(30):  # free the ports before a relink reuses them
        if not any(map(alive, pids)):
            break
        time.sleep(0.1)
    st["url"] = None
    STATE.write_text(json.dumps(st))


def open_(a):
    need("Xvfb", "x11vnc", "websockify")
    if load():
        stop()
    HOME.mkdir(parents=True, exist_ok=True)
    os.chmod(HOME, 0o700)  # state.json holds the phone password and vncpass is reversible: other local users must not read them
    novnc_dir()
    chrome = find_chrome()
    disp = f":{a.display}"
    for _ in range(50):  # a display that was just killed may still hold its lock for a moment
        if not Path(f"/tmp/.X{a.display}-lock").exists():
            break
        time.sleep(0.1)
    pids = [spawn(["Xvfb", disp, "-screen", "0", f"{a.size}x24", "-nolisten", "tcp"], "xvfb.log")]
    for _ in range(50):
        if Path(f"/tmp/.X11-unix/X{a.display}").exists():
            break
        time.sleep(0.1)
    w, h = a.size.split("x")
    flags = ["--no-sandbox"] if os.environ.get("TAPIN_NO_SANDBOX") else []
    browser = lambda flags: spawn([chrome, f"--user-data-dir={HOME / 'profiles' / a.profile}", f"--remote-debugging-port={a.cdp}",
                       "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check", "--test-type",
                       "--window-position=0,0", f"--window-size={w},{h}", *flags, a.url], "chrome.log", {"DISPLAY": disp})
    pids.append(browser(flags))
    st = {"start": a.url, "cdp": f"http://127.0.0.1:{a.cdp}", "cdp_port": a.cdp, "pids": pids, "opened": time.time(),
          "display": a.display, "vnc": a.vnc, "web": a.web, "tunnel": not a.no_tunnel}
    start_link(st)
    for _ in range(50):  # wait until CDP answers so the agent can connect right away
        try:
            tabs(a.cdp)
            break
        except OSError:
            if not flags and re.search(r"No usable sandbox|Running as root without --no-sandbox", (HOME / "chrome.log").read_text()):
                # Ubuntu 23.10+ AppArmor blocks Chrome's user-namespace sandbox, and root (Docker) can't use it at all
                print("tapin: Chrome sandbox blocked by the OS, retrying with --no-sandbox", file=sys.stderr)
                flags = ["--no-sandbox"]
                pids[1] = browser(flags)
                st["pids"] = pids
            time.sleep(0.2)
    else:
        STATE.write_text(json.dumps(st)); stop()
        sys.exit(f"tapin: browser did not start (see {HOME / 'chrome.log'})")
    STATE.write_text(json.dumps(st))
    with open(HOME / "usage.jsonl", "a") as f:  # local only, never sent anywhere
        f.write(json.dumps({"t": time.time(), "site": site(a.url), "tunnel": not a.no_tunnel}) + "\n")
    return {k: st[k] for k in ("url", "password", "cdp")}


def start_link(st):
    """Phone access to the running browser: VNC (new password each time) + noVNC web page + optional tunnel."""
    pw = secrets.token_urlsafe(8)[:8]  # VNC passwords are max 8 chars
    subprocess.run(["x11vnc", "-storepasswd", pw, str(HOME / "vncpass")], capture_output=True, check=True)
    link = [spawn(["x11vnc", "-display", f":{st['display']}", "-rfbauth", str(HOME / "vncpass"), "-localhost", "-forever",
                   "-shared", "-rfbport", str(st["vnc"])], "vnc.log")]
    link.append(spawn(["websockify", f"--web={novnc_dir()}", f"127.0.0.1:{st['web']}", f"127.0.0.1:{st['vnc']}"], "web.log"))
    base = f"http://127.0.0.1:{st['web']}"
    for _ in range(50):  # hand out the link only once the page answers
        try:
            socket.create_connection(("127.0.0.1", st["web"]), timeout=1).close()
            break
        except OSError:
            time.sleep(0.1)
    if st["tunnel"]:
        need("cloudflared")
        for attempt in range(4):  # quick tunnels answer 429 when Cloudflare is busy; a few seconds later usually works
            (HOME / "tunnel.log").write_text("")
            cf = spawn(["cloudflared", "tunnel", "--url", base, "--no-autoupdate"], "tunnel.log")
            for _ in range(60):
                log = (HOME / "tunnel.log").read_text()
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", log)
                if m or "status 429" in log or not alive(cf):
                    break
                time.sleep(1)
            if m:
                base = m.group(0); link.append(cf)
                break
            try:
                os.killpg(cf, signal.SIGTERM)
            except ProcessLookupError:
                pass
            time.sleep(5 * (attempt + 1))
        else:
            print("tapin: tunnel did not come up, falling back to local url", file=sys.stderr)
    # password rides in the #fragment: one tap on the phone, and browsers never send fragments to the tunnel/server
    st.update(url=f"{base}/vnc.html?autoconnect=1&resize=scale#password={pw}", password=pw, link_pids=link)


def alive(pid):
    try:
        if os.waitpid(pid, os.WNOHANG)[0]:  # our own exited child (MCP server process): reap it
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def relink(_=None):
    """New phone link for the browser already open (after `wait` closed it, or a tunnel died); tabs are kept."""
    st = load()
    if not st or not all(map(alive, st["pids"])):
        sys.exit("tapin: no running browser — run `tapin open URL` first")
    close_link(st)
    start_link(st)
    STATE.write_text(json.dumps(st))
    return {k: st[k] for k in ("url", "password", "cdp")}


def done(st, a, url):
    if not a.keep_link:
        close_link(st)
    return {"done": True, "url": url, "link_closed": not a.keep_link}


def wait(a):
    st = load()
    if not st:
        sys.exit("tapin: nothing open — run `tapin open URL` first")
    end, start = time.time() + a.timeout, st["start"]
    time.sleep(a.settle)  # let the first page redirect to its login screen
    was = logged_in(tabs(st["cdp_port"]), start, a.until)
    if was and a.until:
        return done(st, a, was)
    while time.time() < end:
        try:
            now = logged_in(tabs(st["cdp_port"]), start, a.until)
        except OSError:
            return {"done": False, "reason": "browser closed"}
        if now and (not was or a.until):
            return done(st, a, now)
        if not now:
            was = None  # saw a login screen; next non-login url means the human finished
        if st.get("link_pids") and not all(map(alive, st["link_pids"])):  # tunnel/web/VNC died mid-login: bring it back
            close_link(st); start_link(st); STATE.write_text(json.dumps(st))
            print(json.dumps({"relinked": st["url"], "password": st["password"]}), file=sys.stderr, flush=True)
        time.sleep(a.every)
    return {"done": False, "reason": "timeout", "already_logged_in": bool(was)}


def main(argv=None):
    p = argparse.ArgumentParser(prog="tapin", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open", help="open URL in a shareable browser")
    o.add_argument("url", nargs="?", default="about:blank")
    o.add_argument("--no-tunnel", action="store_true", help="local link only (LAN/SSH tunnel)")
    o.add_argument("--profile", default="default", help="named login profile (kept between runs)")
    o.add_argument("--size", default="520x1040", help="screen size, phone-shaped by default")
    o.add_argument("--display", type=int, default=77)
    o.add_argument("--vnc", type=int, default=5977)
    o.add_argument("--web", type=int, default=6077)
    o.add_argument("--cdp", type=int, default=9277)
    w = sub.add_parser("wait", help="block until the human has logged in")
    w.add_argument("--until", help="regex: done when any tab url matches")
    w.add_argument("--timeout", type=float, default=1800)
    w.add_argument("--settle", type=float, default=3)
    w.add_argument("--every", type=float, default=2)
    w.add_argument("--keep-link", action="store_true", help="leave the phone link open after login")
    sub.add_parser("link", help="fresh phone link for the browser already open (keeps its tabs)")
    sub.add_parser("status")
    sub.add_parser("stop")
    a = p.parse_args(argv)
    if a.cmd == "status":
        st = load()
        out = {k: st[k] for k in ("url", "password", "cdp")} if st else {"open": False}
        if st:
            try:
                out["tabs"] = tabs(st["cdp_port"])
            except OSError:
                out["tabs"] = None
            out["browser_alive"] = all(map(alive, st["pids"]))
            out["link_alive"] = bool(st.get("link_pids")) and all(map(alive, st["link_pids"]))
    else:
        out = {"open": open_, "wait": wait, "link": relink, "stop": stop}[a.cmd](a)
    print(json.dumps(out, indent=1))
    return 0 if out.get("done", True) else 1


if __name__ == "__main__":
    sys.exit(main())
