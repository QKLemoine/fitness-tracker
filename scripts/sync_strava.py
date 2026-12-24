#!/usr/bin/env python3
"""OPTIONAL source: the Strava API. Since June 2026 creating a Strava API app needs a
Strava subscription; without one, use import_files.py with Strava's free export instead.

Needs STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET, STRAVA_REFRESH_TOKEN (env or .env).
Skips quietly when they're not set.

  python scripts/sync_strava.py          # anything newer than the latest Strava activity
  python scripts/sync_strava.py --full   # whole history
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from env import load_env
from store import Store

API = "https://www.strava.com/api/v3"
DETAIL_BUDGET = int(os.environ.get("DETAIL_BUDGET", "60"))  # read limit is 100 calls / 15 min

KEEP = [
    "name", "sport_type", "start_date", "start_date_local", "timezone",
    "distance", "moving_time", "elapsed_time", "total_elevation_gain",
    "average_speed", "max_speed", "average_heartrate", "max_heartrate",
    "average_watts", "weighted_average_watts", "kilojoules", "device_watts",
    "average_cadence", "suffer_score", "trainer", "manual", "commute",
    "start_latlng", "end_latlng", "pr_count", "achievement_count", "gear_id",
]


class RateLimited(Exception):
    pass


def http(method: str, url: str, token: str | None = None, data: dict | None = None):
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("User-Agent", "fitness-tracker/1.0")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RateLimited() from e
            if e.code >= 500 and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit(f"Strava {e.code} on {url}: {e.read().decode()[:300]}")
    raise SystemExit(f"Strava kept failing on {url}")


def access_token() -> str:
    tok = http("POST", "https://www.strava.com/oauth/token", data={
        "client_id": os.environ["STRAVA_CLIENT_ID"],
        "client_secret": os.environ["STRAVA_CLIENT_SECRET"],
        "grant_type": "refresh_token",
        "refresh_token": os.environ["STRAVA_REFRESH_TOKEN"],
    })
    new = tok.get("refresh_token")
    if new and new != os.environ["STRAVA_REFRESH_TOKEN"]:
        from env import save_secret
        save_secret("STRAVA_REFRESH_TOKEN", new)
    return tok["access_token"]


def record(a: dict) -> dict:
    r = {k: a.get(k) for k in KEEP if a.get(k) is not None}
    r["start_date_local"] = r.get("start_date_local", "").rstrip("Z")
    r.update(id=f"strava:{a['id']}", source="strava_api")
    poly = (a.get("map") or {}).get("summary_polyline")
    if poly:
        r["polyline"] = poly
    return r


def details(d: dict) -> dict:
    out = {"strava_detailed": True}
    if d.get("best_efforts"):
        out["best_efforts"] = [{"name": e["name"], "distance": e["distance"], "elapsed_time": e["elapsed_time"],
                                "moving_time": e["moving_time"], "pr_rank": e.get("pr_rank")} for e in d["best_efforts"]]
    if (d.get("map") or {}).get("polyline"):
        out["polyline"] = d["map"]["polyline"]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    args = ap.parse_args()
    load_env()
    if not all(os.environ.get(k) for k in ("STRAVA_CLIENT_ID", "STRAVA_CLIENT_SECRET", "STRAVA_REFRESH_TOKEN")):
        print("Strava API: not configured, skipping.")
        return

    token = access_token()
    store = Store()
    after = 0
    strava = [r for r in store.recs if any(a.startswith("strava:") for a in r["aliases"])]
    if strava and not args.full:
        latest = max(r["start_date"] for r in strava)
        after = int(datetime.fromisoformat(latest.replace("Z", "+00:00")).timestamp()) - 2 * 86400

    try:
        page = 1
        while batch := http("GET", f"{API}/athlete/activities?after={after}&per_page=200&page={page}", token):
            for a in batch:
                prev = store.get(f"strava:{a['id']}")
                new = record(a)
                if prev and prev.get("strava_detailed"):
                    new.pop("polyline", None)  # keep the full-resolution route fetched earlier
                store.upsert(new)
            page += 1
        pending = sorted((r for r in store.recs
                          if not r.get("strava_detailed") and not r.get("manual")
                          and any(x.startswith("strava:") for x in r["aliases"])),
                         key=lambda r: r["start_date"], reverse=True)
        for rec in pending[:DETAIL_BUDGET]:
            sid = next(x for x in rec["aliases"] if x.startswith("strava:"))
            rec.update(details(http("GET", f"{API}/activities/{sid.split(':', 1)[1]}", token)))
    except RateLimited:
        print("Strava API: hit the rate limit; saving progress, the next run continues.")

    store.save()
    print(f"Strava API: {store.summary()}")


if __name__ == "__main__":
    main()
