# tapin

**Your AI agent runs on a headless server and hits a login, 2FA or "are you human?" wall. tapin hands that browser to you on your phone for 30 seconds, then takes it back.**

<img src="docs/phone.png" width="260" align="right" alt="what you see on the phone">

```bash
tapin open https://github.com/login   # -> {"url": "https://xxx.trycloudflare.com/vnc.html?…#password=h3M7jEq6", "cdp": "http://127.0.0.1:9277"}
tapin wait                            # returns the moment you finished logging in, and shuts your phone link
# agent keeps going in the SAME browser, already logged in:
#   playwright: chromium.connect_over_cdp("http://127.0.0.1:9277")
tapin stop
```

- **One file, stdlib only.** No Docker, no cloud account, no SDK.
- **One tap on the phone.** Public HTTPS link via a Cloudflare quick tunnel. The per-session password rides in the `#fragment`, so you just tap, and browsers never send it to the tunnel.
- **Knows when you're done.** `tapin wait` watches the tabs and returns as soon as you leave the login pages (or `--until <regex>`), so the agent never asks "tell me when you're done".
- **Gives the browser back.** On success the phone link (VNC, web page, tunnel) is killed at once; the logged-in browser stays for the agent.
- **Logins stick.** `--profile NAME` keeps a Chrome profile under `~/.tapin/profiles/`, so next time the agent is already signed in.
- **MCP server included.** `claude mcp add tapin -- python3 tapin_mcp.py` gives Claude Code, Codex or any MCP client `tapin_open / tapin_wait / tapin_link / tapin_stop`.
- **Link dies mid-login? Back by itself.** If the tunnel or VNC drops while `tapin wait` runs, it opens a fresh link and prints `{"relinked": url}` on stderr. A busy Cloudflare (HTTP 429) is retried with backoff.
- **Second wall later? Same browser.** `tapin link` gives a fresh link + new password for the browser already open (tabs and cookies untouched, 0.4 s), e.g. a 2FA prompt halfway through a task or a dropped link.

It is glue around great open source: Xvfb, Chromium DevTools Protocol, x11vnc, noVNC + websockify, cloudflared.

## Install (Debian/Ubuntu)

```bash
sudo apt install -y xvfb x11vnc novnc websockify curl python3-venv libatomic1
curl -sLo /tmp/cf.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$(dpkg --print-architecture).deb && sudo apt install -y /tmp/cf.deb
python3 -m venv ~/.pw && ~/.pw/bin/pip install playwright && sudo ~/.pw/bin/playwright install-deps chromium && ~/.pw/bin/playwright install chromium   # skip if you have Chrome
curl -O https://raw.githubusercontent.com/wallahi7/tapin/main/tapin.py && chmod +x tapin.py
```

Measured on a fresh `ubuntu:24.04` container (arm64): these lines take about 2 minutes (111–166 s over 5 runs), then `tapin open` gives a working public link (HTTP 200).

Ubuntu 23.10+ blocks Chrome's sandbox for unprivileged users, and root (Docker) can't use it at all. tapin sees that and retries with `--no-sandbox` by itself (opens in 0.7 s instead of failing after 10 s). `TAPIN_NO_SANDBOX=1` skips the first try.

## Options

| | |
|---|---|
| `open URL --no-tunnel` | local link only (use over LAN / SSH port-forward) |
| `open --profile work` | named login profile, kept between runs |
| `open --size 520x1040` | screen size (default phone-shaped) |
| `open --cdp 9277 --web 6077 --vnc 5977 --display 77` | ports, if the defaults are taken |
| `wait --until 'dashboard'` | done when any tab URL matches |
| `wait --timeout 1800` | give up after N seconds (exit 1) |
| `wait --keep-link` | leave the phone link open after login |
| `link` | fresh phone link + new password for the open browser |
| `status` | link, password, open tabs, whether browser and link are alive |

## Security

- VNC only listens on localhost; the only public thing is the noVNC page, behind a random tunnel URL **and** a random 8-char password.
- The link lives only while it is needed: it is closed the moment `tapin wait` sees you are done.
- CDP binds to 127.0.0.1. Anyone with shell access to the box can drive the browser, same as any local Chrome.
- tapin never sees or types your password. It is for *you* to log in, not for bypassing bot checks.

## How is this different from…

| | tapin | auto-browser (929 stars) | Cloudflare Browser Run handoff |
|---|---|---|---|
| Install | 1 file, stdlib Python + apt packages, ~2 min on fresh Ubuntu | Docker Compose, 19 pip requirements + a Node service | Cloudflare account + API token |
| Python dependencies to run | 0 | 19 (`controller/requirements.txt`) | SDK |
| Code | 12.6 KB (2 files) | 11.4 MB of Python (712 files) | hosted |
| Open, local / with public link | 0.7 s / 4.5 s | container build | API call |
| Human on the phone | tap the link | open dashboard, connect | open live view |
| Knows when the human is done | automatic from tab URLs, or `--until` | not documented | human clicks Done, or you poll the DOM |
| Link after login | closed at once | stays open | expires after 5 min (max 1 h) |
| Phone-shaped screen | yes | no | not stated |

tapin does not do approval queues, audit logs or multi-tenant isolation. If you need those, use auto-browser.

## Test

```bash
python test_tapin.py   # 40 checks, ~60 s: local login site, a fake "human" logs in over CDP; `wait` notices, closes the link,
                       # keeps the browser; VNC refuses no-password, ports localhost-only, timeout, relink, profile keeps login,
                       # link revived mid-login, and an iPhone 13 in WebKit (Safari's engine) opens the link and types into the page
```

Last run (Ubuntu 24.04 arm64, Playwright Chromium + WebKit): `all 40 checks passed`, 3 runs in a row.

## Used for real

tapin is the phone-login screen of the assistant it was built for: every time that agent hits a login it runs `tapin open … --profile ~/browser_profile --cdp 9222` and sends the link. Each open is counted locally in `~/.tapin/usage.jsonl` (site name only, never sent anywhere).

```bash
python3 -c "import json;r=[json.loads(l) for l in open('$HOME/.tapin/usage.jsonl')];print(len(r),'opens')"
```
