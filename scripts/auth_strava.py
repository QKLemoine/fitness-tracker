#!/usr/bin/env python3
"""OPTIONAL (needs a Strava subscription since June 2026). One-time Strava API sign-in. Opens Strava in your browser, catches the redirect on
localhost, and writes STRAVA_* to .env (and to the GitHub repo's secrets with --github).

  python scripts/auth_strava.py            # needs STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET in .env
  python scripts/auth_strava.py --github   # also stores the three secrets on the repo via gh
"""
from __future__ import annotations

import argparse
import http.server
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8721
SCOPE = "read,activity:read_all"

from env import load_env


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--github", action="store_true")
    args = ap.parse_args()
    load_env()
    cid, secret = os.environ.get("STRAVA_CLIENT_ID"), os.environ.get("STRAVA_CLIENT_SECRET")
    if not cid or not secret:
        raise SystemExit("Put STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET in .env first "
                         "(from https://www.strava.com/settings/api).")

    url = "https://www.strava.com/oauth/authorize?" + urllib.parse.urlencode({
        "client_id": cid, "response_type": "code", "approval_prompt": "force",
        "redirect_uri": f"http://localhost:{PORT}/callback", "scope": SCOPE,
    })
    got: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            msg = "Connected. You can close this tab." if "code" in got else f"Strava said: {got}"
            self.wfile.write(f"<h2 style='font-family:system-ui'>{msg}</h2>".encode())

        def log_message(self, *a):
            pass

    print("Opening Strava to approve access...\n" + url)
    webbrowser.open(url)
    with http.server.HTTPServer(("localhost", PORT), Handler) as srv:
        while "code" not in got and "error" not in got:
            srv.handle_request()
    if "error" in got:
        raise SystemExit(f"Strava refused: {got['error']}")
    if "activity:read_all" not in got.get("scope", ""):
        print("Warning: private activities weren't granted, so they won't sync.")

    body = urllib.parse.urlencode({"client_id": cid, "client_secret": secret,
                                   "code": got["code"], "grant_type": "authorization_code"}).encode()
    with urllib.request.urlopen(urllib.request.Request(
            "https://www.strava.com/oauth/token", data=body, method="POST")) as r:
        tok = json.loads(r.read())

    env = ROOT / ".env"
    lines = [l for l in (env.read_text().splitlines() if env.exists() else [])
             if not l.startswith("STRAVA_REFRESH_TOKEN=")]
    lines.append(f"STRAVA_REFRESH_TOKEN={tok['refresh_token']}")
    env.write_text("\n".join(lines) + "\n")
    athlete = tok.get("athlete", {})
    print(f"Signed in as {athlete.get('firstname', '')} {athlete.get('lastname', '')}. Saved to .env.")

    if args.github:
        for k, v in (("STRAVA_CLIENT_ID", cid), ("STRAVA_CLIENT_SECRET", secret),
                     ("STRAVA_REFRESH_TOKEN", tok["refresh_token"])):
            subprocess.run(["gh", "secret", "set", k, "--body", v], cwd=ROOT, check=True)
        print("Stored the three secrets on the GitHub repo.")


if __name__ == "__main__":
    main()
