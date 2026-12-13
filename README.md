# tapin

**Your AI agent runs on a headless server and hits a login, 2FA or "are you human?" wall. tapin hands that browser to you on your phone for 30 seconds, then gives it back.**

<img src="docs/phone.png" width="260" align="right" alt="what you see on the phone">

```bash
tapin open https://github.com/login   # -> {"url": "https://xxx.trycloudflare.com/vnc.html…", "password": "h3M7jEq6", "cdp": "http://127.0.0.1:9277"}
tapin wait                            # returns the moment you finished logging in (exit 0)
# agent keeps going in the SAME browser, already logged in:
#   playwright: chromium.connect_over_cdp("http://127.0.0.1:9277")
tapin stop
```

- **One file, stdlib only.** No Docker, no cloud account, no SDK.
- **Phone-first.** Phone-shaped screen, public HTTPS link via a Cloudflare quick tunnel, VNC password per session.
- **Knows when you're done.** `tapin wait` watches the tabs and returns as soon as you leave the login pages (or `--until <regex>`), so the agent never asks "tell me when you're done".
- **Logins stick.** The browser profile lives in `~/.tapin/profile`, so next time the agent is already signed in.
- **MCP server included.** `claude mcp add tapin -- python3 tapin_mcp.py` gives Claude Code, Codex or any MCP client `tapin_open / tapin_wait / tapin_stop`.

It is glue around great open source: Xvfb, Chromium DevTools Protocol, x11vnc, noVNC + websockify, cloudflared.

## Install (Debian/Ubuntu)

```bash
sudo apt install -y xvfb x11vnc novnc websockify
# cloudflared: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
# a Chrome/Chromium: system package, or `pip install playwright && playwright install chromium`
curl -O https://raw.githubusercontent.com/<you>/tapin/main/tapin.py && chmod +x tapin.py
```

Ubuntu 23.10+ blocks Chrome's sandbox for unprivileged users; tapin tells you when that happens. Set `TAPIN_NO_SANDBOX=1` only on a machine you trust.

## Options

| | |
|---|---|
| `open URL --no-tunnel` | local link only (use over LAN / SSH port-forward) |
| `open --size 520x1040` | screen size (default phone-shaped) |
| `open --cdp 9277 --web 6077 --vnc 5977 --display 77` | ports, if the defaults are taken |
| `wait --until 'dashboard'` | done when any tab URL matches |
| `wait --timeout 1800` | give up after N seconds (exit 1) |
| `status` | link, password and open tabs |

## Security

- VNC only listens on localhost; the only public thing is the noVNC page, behind a random tunnel URL **and** a random 8-char password.
- CDP binds to 127.0.0.1. Anyone with shell access to the box can drive the browser, same as any local Chrome.
- tapin never sees or types your password. It is for *you* to log in, not for bypassing bot checks.

## How is this different from…

- **Browserbase / Cloudflare Browser Run live view**: hosted and paid; tapin is self-hosted and free.
- **auto-browser** (MCP browser agent with noVNC takeover): a full agent stack; tapin is a 250-line add-on for the browser *your* agent already drives.

## Test

```bash
python test_tapin.py   # spins up a local login site, a fake "human" logs in over CDP, asserts `tapin wait` notices
```

MIT
