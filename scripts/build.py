#!/usr/bin/env python3
"""Convert data/activities.jsonl into everything else:

  site/data.json         what the dashboard reads (routes trimmed by privacy zones)
  public/summary.json    small public stats for the portfolio and other tools, plus a
                         privacy-cut ride heatmap ("rides": routes with ends trimmed,
                         privacy zones and frequent start/end points removed)
  data/activities.db     SQLite copy for ad-hoc queries (not committed)
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from polycodec import decode, encode
from store import USE_SUPABASE, get_document, load, put_document, sport_family

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text())

PUBLIC_EFFORTS = ["400m", "1k", "1 mile", "5k", "10k", "Half-Marathon", "Marathon"]


def sport_of(a: dict) -> str:
    return sport_family(a.get("sport_type") or a.get("type"))


def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


def private_trim(poly: str) -> list[str]:
    """Drop points inside privacy zones; returns the remaining route segments."""
    zones = CONFIG.get("privacy_zones", [])
    pts = decode(poly)
    if not zones:
        return [poly] if len(pts) > 1 else []
    segs, cur = [], []
    for p in pts:
        if any(meters(p, (z["lat"], z["lng"])) < z["radius_m"] for z in zones):
            if len(cur) > 1:
                segs.append(cur)
            cur = []
        else:
            cur.append(p)
    if len(cur) > 1:
        segs.append(cur)
    return [encode(s) for s in segs]


# --- public ride heatmap (for the portfolio) -------------------------------------
PUBLIC_TRIM_M = 500        # cut this much off both ends of every ride
PUBLIC_SPACING_M = 40      # thin points closer than this; invisible at heatmap size
AUTO_ZONE_NEAR_M = 400     # ride ends this close to another ride's end mark a frequent spot...
AUTO_ZONE_RADIUS_M = 800   # ...hidden within this radius


def public_zones(tracks: list[list[tuple[float, float]]]) -> list[tuple[float, float, float]]:
    """(lat, lng, radius_m) zones: config.json's, the PUBLIC_PRIVACY_ZONES secret's, and
    automatic ones around any spot where two or more rides start or end."""
    zones = [(z["lat"], z.get("lng", z.get("lon")), z.get("radius_m", z.get("radiusMeters", 800)))
             for z in CONFIG.get("privacy_zones", [])]
    extra = os.environ.get("PUBLIC_PRIVACY_ZONES", "").strip()
    if extra:
        zones += [(z["lat"], z.get("lng", z.get("lon")), z.get("radius_m", z.get("radiusMeters", 800)))
                  for z in json.loads(extra)]
    ends = [t[i] for t in tracks for i in (0, -1)]
    for i, e in enumerate(ends):
        if any(j // 2 != i // 2 and meters(e, o) < AUTO_ZONE_NEAR_M for j, o in enumerate(ends)):
            zones.append((e[0], e[1], AUTO_ZONE_RADIUS_M))
    return zones


def trim_ends(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    start, run = 0, 0.0
    while start < len(pts) - 1 and run < PUBLIC_TRIM_M:
        run += meters(pts[start], pts[start + 1]); start += 1
    end, run = len(pts) - 1, 0.0
    while end > start and run < PUBLIC_TRIM_M:
        run += meters(pts[end], pts[end - 1]); end -= 1
    return pts[start:end + 1]


def public_rides(acts: list[dict]) -> dict:
    """Same shape as the portfolio's src/content/cycling/rides.json."""
    year = date.today().year
    rides = [a for a in acts if sport_of(a) == "Ride"]
    outdoor = [a for a in rides if a.get("polyline") and not a.get("trainer")]
    tracks = [decode(a["polyline"]) for a in outdoor]
    tracks = [t for t in tracks if len(t) > 1]
    zones = public_zones(tracks)
    routes = []
    for t in tracks:
        seg = []
        for p in trim_ends(t) + [None]:
            if p is None or any(meters(p, (la, lo)) < r for la, lo, r in zones):
                if len(seg) > 1:
                    kept = [seg[0]]
                    for q in seg[1:-1]:
                        if meters(kept[-1], q) >= PUBLIC_SPACING_M:
                            kept.append(q)
                    kept.append(seg[-1])
                    routes.append([[round(lo, 5), round(la, 5)] for la, lo in kept])
                seg = []
            else:
                seg.append(p)
    km = lambda m: round(m / 1000)
    return {
        "sample": False, "source": "fitness-tracker", "year": year, "rideCount": len(rides),
        "stats": {
            "distanceThisYearKm": km(sum(a.get("distance", 0) for a in rides if a["start_date_local"].startswith(str(year)))),
            "totalDistanceKm": km(sum(a.get("distance", 0) for a in rides)),
            "longestRideKm": km(max((a.get("distance", 0) for a in rides), default=0)),
            "totalElevationM": round(sum(a.get("total_elevation_gain") or 0 for a in rides)),
        },
        "routes": routes,
    }


# --- outputs -------------------------------------------------------------------
def site_rows(acts: list[dict]) -> list[dict]:
    rows = []
    for a in acts:
        r = {
            "id": str(a["id"]), "name": a.get("name", ""), "sport": sport_of(a),
            "type": a.get("sport_type") or a.get("type"),
            "date": a["start_date_local"][:19],
            "dist": round(a.get("distance", 0)), "time": a.get("moving_time", 0),
            "elev": round(a.get("total_elevation_gain") or 0),
        }
        for src, dst in (("average_heartrate", "hr"), ("average_watts", "watts"),
                         ("weighted_average_watts", "np"), ("average_cadence", "cad")):
            if a.get(src) is not None:
                r[dst] = round(a[src], 1)
        t = (a.get("sport_type") or "").lower()
        if a.get("trainer") or t.startswith("virtual") or t == "treadmill":
            r["indoor"] = True
        if a.get("polyline") and not a.get("trainer"):
            segs = private_trim(a["polyline"])
            if segs:
                r["route"] = segs
        if "route" not in r:
            r["nogps"] = True
            if a.get("start_latlng") and not r.get("indoor"):
                r["spot"] = [round(a["start_latlng"][0], 3), round(a["start_latlng"][1], 3), "Recorded start"]
        if a.get("best_efforts"):
            r["efforts"] = {e["name"]: e["moving_time"] for e in a["best_efforts"]}
        rows.append(r)
    place_no_gps(rows)
    return rows


def place_no_gps(rows: list[dict]) -> None:
    """Give activities without a route a spot on the map: a location set per sport in
    config.json (no_gps_locations, e.g. your pool or where the trainer lives), else the
    middle of your routes' start points (the dashboard draws each sport's badge side by side)."""
    cfg = CONFIG.get("no_gps_locations", {})
    starts = sorted((decode(r["route"][0])[0] for r in rows if r.get("route")), key=lambda p: p[0])
    if starts:
        lats, lngs = sorted(p[0] for p in starts), sorted(p[1] for p in starts)
        home = (lats[len(lats) // 2], lngs[len(lngs) // 2])
    else:
        home = None
    for r in rows:
        if not r.get("nogps") or r.get("spot"):
            continue
        loc = cfg.get(r["sport"]) or cfg.get("default")
        if loc:
            r["spot"] = [loc["lat"], loc["lng"], loc.get("label", "No GPS")]
        elif home:
            label = "Indoor" if r.get("indoor") else "No GPS"
            r["spot"] = [round(home[0], 4), round(home[1], 4), label]


def summary(rows: list[dict]) -> dict:
    today = date.today()
    year = today.year
    totals = defaultdict(lambda: defaultdict(lambda: {"count": 0, "distance_km": 0.0, "hours": 0.0, "elevation_m": 0}))
    for r in rows:
        for scope in ("all_time", str(year)) if r["date"].startswith(str(year)) else ("all_time",):
            t = totals[scope][r["sport"]]
            t["count"] += 1
            t["distance_km"] += r["dist"] / 1000
            t["hours"] += r["time"] / 3600
            t["elevation_m"] += r["elev"]
    for scope in totals.values():
        for t in scope.values():
            t["distance_km"] = round(t["distance_km"], 1)
            t["hours"] = round(t["hours"], 1)

    bests = {}
    for r in rows:
        for name, secs in (r.get("efforts") or {}).items():
            if name in PUBLIC_EFFORTS and (name not in bests or secs < bests[name]["seconds"]):
                bests[name] = {"seconds": secs, "date": r["date"][:10]}

    start = today - timedelta(days=today.weekday() + 7 * 11)
    weeks = []
    for w in range(12):
        ws = start + timedelta(weeks=w)
        we = ws + timedelta(days=7)
        wk = {"week": ws.isoformat(), "Run": 0.0, "Ride": 0.0, "Swim": 0.0}
        for r in rows:
            d = date.fromisoformat(r["date"][:10])
            if ws <= d < we and r["sport"] in wk:
                wk[r["sport"]] = round(wk[r["sport"]] + r["dist"] / 1000, 1)
        weeks.append(wk)

    recent = [{"name": r["name"], "sport": r["sport"], "date": r["date"][:10],
               "distance_km": round(r["dist"] / 1000, 2), "moving_time_s": r["time"]}
              for r in sorted(rows, key=lambda r: r["date"], reverse=True)[:5]]

    return {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "totals": totals, "best_efforts": dict(sorted(bests.items(), key=lambda kv: PUBLIC_EFFORTS.index(kv[0]))),
        "weekly_km": weeks, "recent": recent,
    }


def write_sqlite(acts: list[dict]) -> None:
    db = ROOT / "data" / "activities.db"
    db.parent.mkdir(exist_ok=True)
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE activities (
        id TEXT PRIMARY KEY, name TEXT, sport TEXT, sport_type TEXT, start_local TEXT,
        distance_m REAL, moving_s INTEGER, elapsed_s INTEGER, elevation_m REAL,
        avg_speed REAL, avg_hr REAL, max_hr REAL, avg_watts REAL, np_watts REAL,
        cadence REAL, trainer INTEGER, polyline TEXT, source TEXT)""")
    con.execute("CREATE TABLE best_efforts (activity_id TEXT, name TEXT, distance_m REAL, moving_s INTEGER, pr_rank INTEGER)")
    for a in acts:
        con.execute("INSERT INTO activities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            str(a["id"]), a.get("name"), sport_of(a), a.get("sport_type"), a.get("start_date_local"),
            a.get("distance"), a.get("moving_time"), a.get("elapsed_time"), a.get("total_elevation_gain"),
            a.get("average_speed"), a.get("average_heartrate"), a.get("max_heartrate"),
            a.get("average_watts"), a.get("weighted_average_watts"), a.get("average_cadence"),
            int(bool(a.get("trainer"))), a.get("polyline"), a.get("source")))
        for e in a.get("best_efforts") or []:
            con.execute("INSERT INTO best_efforts VALUES (?,?,?,?,?)",
                        (str(a["id"]), e["name"], e["distance"], e["moving_time"], e.get("pr_rank")))
    con.commit()
    con.close()


def required_watts(distance_m: float, seconds: float, elevation_m: float) -> float:
    """Rough steady power to ride distance_m in `seconds` over a course with elevation_m of
    climbing (half of the climbing work counted as not recovered on descents)."""
    ath = CONFIG.get("athlete", {})
    m = (ath.get("weight_kg") or 75) + (ath.get("bike_kg") or 9)
    cda, crr, rho, eta, g = ath.get("cda") or 0.30, ath.get("crr") or 0.005, 1.18, 0.976, 9.81
    v = distance_m / seconds
    flat = (0.5 * rho * cda * v ** 3 + crr * m * g * v) / eta
    return round(flat + 0.5 * m * g * elevation_m / seconds)


def load_goals() -> list[dict]:
    out = []
    for gid in CONFIG.get("goals", []):
        path = ROOT / "goals" / f"{gid}.json"
        if not path.exists():
            print(f"goal {gid}: goals/{gid}.json not found, skipped")
            continue
        g = json.loads(path.read_text())
        for seg in g["segments"]:
            if seg["sport"] == "Ride":
                seg["watts_needed"] = {lvl: required_watts(seg["distance_m"], t, seg.get("elevation_m", 0))
                                       for lvl, t in seg["benchmarks_s"].items()}
        ath = CONFIG.get("athlete", {})
        g["assumptions"] = {"weight_kg": ath.get("weight_kg") or 75, "weight_set": bool(ath.get("weight_kg")),
                            "cda": ath.get("cda") or 0.30}
        out.append(g)
    return out


def main() -> None:
    acts = load()
    rows = site_rows(acts)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    dash = {"updated": now, "activities": rows, "goals": load_goals()}
    summ = summary(rows)
    summ["rides"] = public_rides(acts)

    # Local copies (gitignored): for local viewing, SQL, and the Pages build of summary.json.
    (ROOT / "site").mkdir(exist_ok=True)
    (ROOT / "public").mkdir(exist_ok=True)
    (ROOT / "site" / "data.json").write_text(json.dumps(dash, separators=(",", ":")))
    (ROOT / "public" / "summary.json").write_text(json.dumps(summ, indent=2) + "\n")
    write_sqlite(acts)

    changed = True
    if USE_SUPABASE:
        prev = get_document("dashboard")
        changed = prev is None or {k: prev.get(k) for k in ("activities", "goals")} != json.loads(json.dumps({"activities": rows, "goals": dash["goals"]}))
        prev_summ = get_document("public_summary") or {}
        changed = changed or prev_summ.get("rides") != json.loads(json.dumps(summ["rides"]))
        if changed:
            put_document("dashboard", dash)
            put_document("public_summary", summ)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"changed={'true' if changed else 'false'}\n")
    where = "Supabase" if USE_SUPABASE else "local files"
    print(f"Built dashboard and summary from {len(acts)} activities ({where}; {'changed' if changed else 'no change'}).")


if __name__ == "__main__":
    main()
