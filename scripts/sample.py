#!/usr/bin/env python3
"""Write fake activities to data/sample.jsonl for trying the dashboard before Strava is connected.

  python scripts/sample.py && ACTIVITIES_FILE=data/sample.jsonl python scripts/build.py
"""
import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

from polycodec import encode

ROOT = Path(__file__).resolve().parent.parent
random.seed(7)
BASE = (33.7756, -84.3963)  # Atlanta


def loop(km: float, center, wobble=0.25):
    r = km / (2 * math.pi) / 111
    pts, n = [], max(40, int(km * 25))
    phase = random.random() * 6.28
    for i in range(n + 1):
        t = 2 * math.pi * i / n
        rr = r * (1 + wobble * math.sin(3 * t + phase))
        pts.append((center[0] + rr * math.sin(t), center[1] + rr * math.cos(t) * 1.2))
    return encode(pts)


rows, aid = [], 10_000_000
start = datetime(2025, 6, 2, 7, 0)
for day in range(0, 570):
    d = start + timedelta(days=day)
    fit = day / 570  # gets fitter over time
    plan = d.weekday()
    for sport in {0: ["Run"], 1: ["Ride"], 2: ["Swim"], 3: ["Run"], 5: ["Ride", "Run"], 6: ["Swim"]}.get(plan, []):
        if random.random() < 0.2:
            continue
        aid += 1
        c = (BASE[0] + random.uniform(-0.08, 0.08), BASE[1] + random.uniform(-0.08, 0.08))
        a = {"id": aid, "start_date": d.isoformat() + "Z", "start_date_local": d.isoformat() + "Z", "manual": False}
        if sport == "Run":
            km = random.choice([5, 6, 8, 10, 12, 16]) * random.uniform(0.95, 1.05)
            pace = (345 - 40 * fit) * random.uniform(0.95, 1.06)  # s/km
            hr = 158 - 8 * fit + random.uniform(-5, 5)
            a.update(sport_type="Run", name="Morning Run", distance=km * 1000, moving_time=int(km * pace),
                     average_heartrate=hr, total_elevation_gain=km * random.uniform(4, 15),
                     average_cadence=82 + 4 * fit, polyline=loop(km, c))
            a["best_efforts"] = [{"name": n, "distance": dist, "elapsed_time": int(dist / 1000 * pace * f),
                                  "moving_time": int(dist / 1000 * pace * f), "pr_rank": None}
                                 for n, dist, f in (("1k", 1000, .9), ("1 mile", 1609, .92), ("5k", 5000, .97), ("10k", 10000, 1.0))
                                 if dist <= km * 1000]
            a["detailed"] = True
        elif sport == "Ride":
            km = random.choice([25, 35, 50, 70]) * random.uniform(0.9, 1.1)
            kph = (26 + 4 * fit) * random.uniform(0.92, 1.06)
            indoor = random.random() < 0.25
            a.update(sport_type="VirtualRide" if indoor else "Ride", name="Zwift" if indoor else "Afternoon Ride",
                     distance=km * 1000, moving_time=int(km / kph * 3600), average_heartrate=142 + random.uniform(-6, 6),
                     average_watts=(175 + 35 * fit) * random.uniform(0.92, 1.05), total_elevation_gain=km * random.uniform(5, 12),
                     trainer=indoor)
            if not indoor:
                a["polyline"] = loop(km, c, 0.4)
        else:
            open_water = random.random() < 0.3
            m = random.choice([1500, 2000, 2500, 3000])
            per100 = (118 - 12 * fit) * random.uniform(0.96, 1.05)
            a.update(sport_type="Swim", name="Open Water Swim" if open_water else "Pool Swim", distance=m,
                     moving_time=int(m / 100 * per100), average_heartrate=135 + random.uniform(-6, 6))
            if open_water:
                a["polyline"] = loop(m / 1000, (34.05 + random.uniform(-.01, .01), -84.08), 0.1)
        a["average_speed"] = a["distance"] / a["moving_time"]
        rows.append(a)

out = ROOT / "data" / "sample.jsonl"
out.parent.mkdir(exist_ok=True)
out.write_text("".join(json.dumps(r) + "\n" for r in rows))
print(f"Wrote {len(rows)} fake activities to {out.relative_to(ROOT)}")
