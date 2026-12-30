#!/usr/bin/env python3
"""Side-port verify boot — the booth on 127.0.0.1:7901 for bench ratification.

The investor's foreground booth owns :7900 and is never killed mid-session;
this window exists so server changes can be probed live without touching it.
Run with the ComfyUI machine venv python (same substrate as start-prompter.sh).
"""
from http.server import ThreadingHTTPServer
import sys

import server
from floor import supervise, supervision_required

if __name__ == "__main__":
    if supervision_required():
        raise SystemExit(supervise([sys.executable, *sys.argv]))
    print("side-port verify booth on http://127.0.0.1:7901", flush=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 7901), server.BoothWindow)
    httpd.window_connections = server.window_lifetime(httpd)
    try:
        httpd.serve_forever()
    finally:
        httpd.window_connections.stop()
        httpd.server_close()
