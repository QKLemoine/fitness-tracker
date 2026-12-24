#!/usr/bin/env python3
"""Pull workouts from the Google Health API (Fitbit, Pixel Watch, and apps that write
to Google Health) into the store. Skips quietly when not configured.

Needs GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN (env or .env);
run scripts/auth_google.py once to get the refresh token.

  python scripts/sync_google.py                 # since the latest Google workout (minus 3 days)
  python scripts/sync_google.py --since 2024-01-01
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from env import load_env
from store import Store
from tracks import read_bytes, summarize

BASE = "https://health.googleapis.com"
VERSIONS = [os.environ.get("GOOGLE_HEALTH_API_VERSION", "v4"), "v4beta"]
TCX_BUDGET = int(os.environ.get("GOOGLE_TCX_BUDGET", "40"))  # route downloads per run


class NotFound(Exception):
    pass


def request(url: str, token: str | None = None, data: dict | None = None, raw: bool = False):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None)
    req.add_header("User-Agent", "fitness-tracker/1.0")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return body if raw else json.loads(body)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotFound(url) from e
        detail = e.read().decode()[:400]
        if e.code == 400 and "invalid_grant" in detail:
            raise SystemExit("Google sign-in expired or was revoked. Run scripts/auth_google.py again "
                             "(apps left in 'Testing' get signed out every 7 days; see README).")
        raise RuntimeError(f"Google Health {e.code} on {url}: {detail}") from e


def access_token() -> str:
    tok = request("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"], "grant_type": "refresh_token"})
    return tok["access_token"]


def api(path: str, token: str, raw: bool = False, **params):
    """GET with the first API version that exists (v4, falling back to v4beta)."""
    qs = ("?" + urllib.parse.urlencode(params)) if params else ""
    last = None
    for v in dict.fromkeys(VERSIONS):
        try:
            return request(f"{BASE}/{v}/{path}{qs}", token, raw=raw)
        except NotFound as e:
            last = e
    raise last


def sport_type(ex_type: str) -> tuple[str, bool]:
    t = (ex_type or "").upper()
    indoor = any(w in t for w in ("TREADMILL", "STATIONARY", "SPINNING", "INDOOR", "VIRTUAL", "POOL"))
    if "SWIM" in t:
        return "Swim", "POOL" in t
    if "TRAIL" in t and "RUN" in t:
        return "TrailRun", False
    if "RUN" in t or "TREADMILL" in t:
        return ("VirtualRun" if indoor else "Run"), indoor
    if any(w in t for w in ("BIK", "CYCL", "SPINNING")):
        return ("VirtualRide" if indoor else "Ride"), indoor
    if "HIK" in t:
        return "Hike", False
    if "WALK" in t:
        return "Walk", False
    return t.title().replace("_", "") or "Workout", indoor


def seconds(d: str | None) -> float | None:
    m = re.fullmatch(r"(-?[\d.]+)s", d or "")
    return float(m.group(1)) if m else None


def record(dp: dict) -> dict | None:
    ex = dp.get("exercise")
    if not ex:
        return None
    iv, m = ex["interval"], ex.get("metricsSummary") or {}
    start = datetime.fromisoformat(iv["startTime"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(iv["endTime"].replace("Z", "+00:00"))
    offset = timedelta(seconds=seconds(iv.get("startUtcOffset")) or 0)
    sport, indoor = sport_type(ex.get("exerciseType"))
    mm = lambda k: (float(m[k]) / 1000) if m.get(k) is not None else None  # noqa: E731
    rec = {
        "id": "google:" + dp["name"].rsplit("/", 1)[-1], "source": "google_health",
        "name": ex.get("displayName") or sport, "sport_type": sport,
        "start_date": start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "start_date_local": (start.astimezone(timezone.utc) + offset).strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_time": (end - start).total_seconds(),
        "moving_time": seconds(ex.get("activeDuration")) or (end - start).total_seconds(),
        "distance": mm("distanceMillimeters"),
        "total_elevation_gain": mm("elevationGainMillimeters"),
        "average_heartrate": float(m["averageHeartRateBeatsPerMinute"]) if m.get("averageHeartRateBeatsPerMinute") else None,
        "calories": m.get("caloriesKcal"),
        "trainer": indoor or None,
        "google_device": ((dp.get("dataSource") or {}).get("device") or {}).get("displayName"),
    }
    if rec["distance"] and rec["moving_time"]:
        rec["average_speed"] = rec["distance"] / rec["moving_time"]
    return {k: v for k, v in rec.items() if v is not None}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="YYYY-MM-DD; default: 3 days before the latest Google workout (or 2 years back)")
    args = ap.parse_args()
    load_env()
    if not all(os.environ.get(k) for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN")):
        print("Google Health: not configured, skipping.")
        return

    token = access_token()
    store = Store()
    since = args.since
    if not since:
        g = [r["start_date_local"] for r in store.recs if any(a.startswith("google:") for a in r["aliases"])]
        since = ((datetime.fromisoformat(max(g)) - timedelta(days=3)) if g
                 else datetime.now() - timedelta(days=730)).strftime("%Y-%m-%d")

    seen, page_token = 0, None
    while True:
        params = {"filter": f'exercise.interval.civil_start_time >= "{since}"', "pageSize": 25}
        if page_token:
            params["pageToken"] = page_token
        resp = api("users/me/dataTypes/exercise/dataPoints", token, **params)
        for dp in resp.get("dataPoints", []):
            rec = record(dp)
            if rec:
                store.upsert(rec)
                seen += 1
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    # Routes: download TCX for outdoor workouts that don't have a route yet.
    want = sorted((r for r in store.recs
                   if not r.get("polyline") and not r.get("trainer") and not r.get("google_tcx")
                   and any(a.startswith("google:") for a in r["aliases"])
                   and r.get("sport_type") in ("Run", "TrailRun", "Ride", "Swim", "Walk", "Hike")),
                  key=lambda r: r["start_date"], reverse=True)
    routes = 0
    for rec in want[:TCX_BUDGET]:
        gid = next(a for a in rec["aliases"] if a.startswith("google:")).split(":", 1)[1]
        try:
            data = api(f"users/me/dataTypes/exercise/dataPoints/{gid}:exportExerciseTcx", token, raw=True, alt="media")
            trk = summarize(read_bytes("x.tcx", data))
            for k in ("polyline", "best_efforts", "max_heartrate", "average_cadence", "average_watts"):
                if trk.get(k) is not None and rec.get(k) is None:
                    rec[k] = trk[k]
            rec["google_tcx"] = "ok" if trk.get("polyline") else "no-gps"
            routes += bool(trk.get("polyline"))
        except (NotFound, RuntimeError) as e:
            if isinstance(e, NotFound) or " 400 " in str(e):
                rec["google_tcx"] = "unavailable"  # don't ask again; other errors retry next run
            print(f"  no TCX for {rec['name']} {rec['start_date_local'][:10]}: {str(e)[:120]}", file=sys.stderr)

    store.save()
    print(f"Google Health: {seen} workouts since {since}, {routes} routes downloaded; {store.summary()}")


if __name__ == "__main__":
    main()
