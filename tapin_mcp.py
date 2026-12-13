#!/usr/bin/env python3
"""tapin as an MCP server (stdio, stdlib only) — gives Claude Code / Codex / any MCP agent four tools:
tapin_open(url), tapin_wait(until?, timeout?), tapin_link(), tapin_stop().
Add to Claude Code:  claude mcp add tapin -- python3 /path/to/tapin_mcp.py"""
import contextlib, io, json, sys
from types import SimpleNamespace as NS

import tapin

TOOLS = [
    {"name": "tapin_open", "description": "Open a URL in a browser a human can control from their phone. Returns a link + password to send them "
     "(e.g. for a login, 2FA or 'are you human' check you must not do yourself) and the CDP endpoint you keep using afterwards.",
     "inputSchema": {"type": "object", "properties": {"url": {"type": "string"}, "local_only": {"type": "boolean"},
     "profile": {"type": "string", "description": "named login profile reused across runs"}}, "required": ["url"]}},
    {"name": "tapin_wait", "description": "Block until the human finished logging in (left the login pages) or until a tab URL matches `until`. "
     "On success the phone link is closed; keep driving the same browser over CDP.",
     "inputSchema": {"type": "object", "properties": {"until": {"type": "string"}, "timeout": {"type": "number"}}}},
    {"name": "tapin_link", "description": "Fresh phone link + password for the browser already open (e.g. a second 2FA or captcha later), "
     "tabs and cookies untouched.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "tapin_stop", "description": "Close the shared browser and the phone link.", "inputSchema": {"type": "object", "properties": {}}},
]
OPEN = dict(size="520x1040", display=77, vnc=5977, web=6077, cdp=9277)


def call(name, a):
    if name == "tapin_open":
        return tapin.open_(NS(url=a["url"], no_tunnel=a.get("local_only", False), profile=a.get("profile", "default"), **OPEN))
    if name == "tapin_wait":
        return tapin.wait(NS(until=a.get("until"), timeout=a.get("timeout", 1800), settle=3, every=2, keep_link=False))
    if name == "tapin_link":
        return tapin.relink()
    return tapin.stop()


def handle(req):
    m, rid = req.get("method"), req.get("id")
    if m == "initialize":
        res = {"protocolVersion": req["params"].get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
               "serverInfo": {"name": "tapin", "version": "0.1.0"}}
    elif m == "tools/list":
        res = {"tools": TOOLS}
    elif m == "tools/call":
        p = req["params"]
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # stdout is the protocol channel
                out = call(p["name"], p.get("arguments") or {})
            res = {"content": [{"type": "text", "text": json.dumps(out)}]}
        except (SystemExit, Exception) as e:  # tapin exits with a message on missing deps
            res = {"content": [{"type": "text", "text": f"tapin error: {e}"}], "isError": True}
    elif rid is None:
        return None  # notification
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"unknown method {m}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": res}


if __name__ == "__main__":
    for line in sys.stdin:
        if line.strip():
            r = handle(json.loads(line))
            if r:
                print(json.dumps(r), flush=True)
