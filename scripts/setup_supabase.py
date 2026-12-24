#!/usr/bin/env python3
"""One-time Supabase setup: tables and access rules, the owner's account, and
sign-in settings (magic-link email only, no new sign-ups).

Needs SUPABASE_URL and SUPABASE_SECRET_KEY in .env, plus a Supabase personal
access token (https://supabase.com/dashboard/account/tokens) in SUPABASE_ACCESS_TOKEN,
which is only used here.

  python scripts/setup_supabase.py --owner you@example.com --site https://you.github.io/fitness-tracker/
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request

from env import ROOT, load_env


def call(method: str, url: str, token: str, body=None, apikey: str | None = None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "fitness-tracker/1.0")
    if apikey:
        req.add_header("apikey", apikey)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        return {"_error": e.code, "_body": e.read().decode()[:300]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True, help="email you'll sign in to the dashboard with")
    ap.add_argument("--site", required=True, help="dashboard URL (GitHub Pages)")
    args = ap.parse_args()
    load_env()
    url, secret, pat = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_SECRET_KEY"], os.environ["SUPABASE_ACCESS_TOKEN"]
    ref = url.split("//", 1)[1].split(".", 1)[0]
    mgmt = f"https://api.supabase.com/v1/projects/{ref}"

    sql = (ROOT / "supabase" / "schema.sql").read_text().replace("__OWNER_EMAIL__", args.owner.lower())
    r = call("POST", f"{mgmt}/database/query", pat, {"query": sql})
    print("schema:", "ok" if not (isinstance(r, dict) and r.get("_error")) else r)

    r = call("POST", f"{url}/auth/v1/admin/users", secret, {"email": args.owner.lower(), "email_confirm": True}, apikey=secret)
    print("owner account:", "created" if isinstance(r, dict) and r.get("id") else r)

    site = args.site.rstrip("/") + "/"
    r = call("PATCH", f"{mgmt}/config/auth", pat, {
        "site_url": site,
        "uri_allow_list": f"{site}**,http://localhost:8734/**,http://127.0.0.1:8734/**",
        "disable_signup": True,           # only the owner account above can sign in
        "external_email_enabled": True,
        "mailer_otp_exp": 3600,
    })
    print("auth settings:", "ok" if not (isinstance(r, dict) and r.get("_error")) else r)


if __name__ == "__main__":
    main()
