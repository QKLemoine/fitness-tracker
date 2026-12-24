#!/usr/bin/env python3
"""One-time Google sign-in for the Google Health API (Fitbit / Pixel Watch data).

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env (a "Desktop app" OAuth
client from Google Cloud; see README). Opens Google in your browser, catches the
redirect on 127.0.0.1, and saves GOOGLE_REFRESH_TOKEN to .env.

  python scripts/auth_google.py            # local only
  python scripts/auth_google.py --github   # also store the three values as repo secrets
"""
from __future__ import annotations

import argparse
import http.server
import json
import os
import subprocess
import urllib.parse
import urllib.request
import webbrowser

from env import ROOT, load_env, set_env_value

PORT = 8722
SCOPES = [
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.location.readonly",  # needed for workout GPS (TCX export)
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--github", action="store_true")
    args = ap.parse_args()
    load_env()
    cid, secret = os.environ.get("GOOGLE_CLIENT_ID"), os.environ.get("GOOGLE_CLIENT_SECRET")
    if not cid or not secret:
        raise SystemExit("Put GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first (see README).")
    redirect = f"http://127.0.0.1:{PORT}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
    })
    got: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            msg = "Connected. You can close this tab." if "code" in got else f"Google said: {got}"
            self.wfile.write(f"<h2 style='font-family:system-ui'>{msg}</h2>".encode())

        def log_message(self, *a):
            pass

    print("Opening Google to approve access...\n" + url)
    webbrowser.open(url)
    with http.server.HTTPServer(("127.0.0.1", PORT), Handler) as srv:
        while "code" not in got and "error" not in got:
            srv.handle_request()
    if "error" in got:
        raise SystemExit(f"Google refused: {got['error']}")
    granted = got.get("scope", "")
    if "location" not in granted:
        print("Warning: location access wasn't granted, so routes won't sync (stats still will).")

    body = urllib.parse.urlencode({"code": got["code"], "client_id": cid, "client_secret": secret,
                                   "redirect_uri": redirect, "grant_type": "authorization_code"}).encode()
    with urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=body)) as r:
        tok = json.loads(r.read())
    if "refresh_token" not in tok:
        raise SystemExit("Google didn't return a refresh token; remove the app's access at "
                         "https://myaccount.google.com/permissions and run this again.")
    set_env_value("GOOGLE_REFRESH_TOKEN", tok["refresh_token"])
    print("Saved GOOGLE_REFRESH_TOKEN to .env.")

    if args.github:
        for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"):
            subprocess.run(["gh", "secret", "set", k, "--body", os.environ[k]], cwd=ROOT, check=True)
        print("Stored the three secrets on the GitHub repo.")


if __name__ == "__main__":
    main()
