"""Read GPX / TCX / FIT activity files (optionally .gz) and turn their trackpoints
into the store's summary fields: distance, times, elevation, HR, power, route
polyline and running best efforts."""
from __future__ import annotations

import gzip
import io
import math
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from polycodec import encode

EFFORTS = [("400m", 400), ("1/2 mile", 805), ("1k", 1000), ("1 mile", 1609.34), ("2 mile", 3218.69),
           ("5k", 5000), ("10k", 10000), ("15k", 15000), ("10 mile", 16093.4), ("20k", 20000),
           ("Half-Marathon", 21097.5), ("30k", 30000), ("Marathon", 42195)]

FIT_SPORTS = {"running": "Run", "cycling": "Ride", "swimming": "Swim", "walking": "Walk", "hiking": "Hike",
              "training": "Workout", "e_biking": "EBikeRide", "rowing": "Rowing"}
TCX_SPORTS = {"running": "Run", "biking": "Ride", "swimming": "Swim"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _time(s: str) -> float:
    return datetime.fromisoformat(s.strip().replace("Z", "+00:00")).timestamp()


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def read_bytes(name: str, data: bytes) -> dict:
    """Returns {"points": [...], "sport_type": str|None, "session": {...}}."""
    if name.endswith(".gz"):
        data, name = gzip.decompress(data), name[:-3]
    ext = name.rsplit(".", 1)[-1].lower()
    if ext == "gpx":
        return _gpx(data)
    if ext == "tcx":
        return _tcx(data)
    if ext == "fit":
        return _fit(data)
    raise ValueError(f"unsupported file type: {name}")


def _gpx(data: bytes) -> dict:
    root = ET.fromstring(data.strip())
    pts, sport = [], None
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "type" and sport is None and el.text:
            sport = el.text.strip()
        if tag != "trkpt":
            continue
        p = {"lat": float(el.get("lat")), "lng": float(el.get("lon"))}
        for c in el.iter():
            t, v = _local(c.tag), (c.text or "").strip()
            if t == "time":
                p["t"] = _time(v)
            elif t == "ele":
                p["ele"] = _num(v)
            elif t == "hr":
                p["hr"] = _num(v)
            elif t in ("cad", "cadence"):
                p["cad"] = _num(v)
            elif t in ("power", "PowerInWatts", "watts"):
                p["power"] = _num(v)
        if "t" in p:
            pts.append(p)
    gpx_types = {"running": "Run", "cycling": "Ride", "biking": "Ride", "swimming": "Swim", "9": "Run", "1": "Ride"}
    return {"points": pts, "sport_type": gpx_types.get((sport or "").lower()), "session": {}}


def _tcx(data: bytes) -> dict:
    root = ET.fromstring(data.strip())
    pts, sport, laps_dist, laps_time = [], None, 0.0, 0.0
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "Activity" and sport is None:
            sport = TCX_SPORTS.get((el.get("Sport") or "").lower())
        elif tag == "Lap":
            for c in el:
                if _local(c.tag) == "DistanceMeters":
                    laps_dist += _num(c.text) or 0
                elif _local(c.tag) == "TotalTimeSeconds":
                    laps_time += _num(c.text) or 0
        elif tag == "Trackpoint":
            p = {}
            for c in el.iter():
                t, v = _local(c.tag), (c.text or "").strip()
                if t == "Time":
                    p["t"] = _time(v)
                elif t == "LatitudeDegrees":
                    p["lat"] = _num(v)
                elif t == "LongitudeDegrees":
                    p["lng"] = _num(v)
                elif t == "AltitudeMeters":
                    p["ele"] = _num(v)
                elif t == "DistanceMeters":
                    p["dist"] = _num(v)
                elif t == "Cadence" or t == "RunCadence":
                    p["cad"] = _num(v)
                elif t == "Watts":
                    p["power"] = _num(v)
            hr = next((v for v in el.iter() if _local(v.tag) == "HeartRateBpm"), None)
            if hr is not None:
                val = next((v for v in hr if _local(v.tag) == "Value"), None)
                if val is not None:
                    p["hr"] = _num(val.text)
            if "t" in p:
                pts.append(p)
    session = {}
    if laps_dist:
        session["distance"] = laps_dist
    if laps_time:
        session["moving_time"] = laps_time
    return {"points": pts, "sport_type": sport, "session": session}


def _fit(data: bytes) -> dict:
    try:
        import fitdecode
    except ImportError as e:
        raise RuntimeError("FIT files need the fitdecode package: pip install -r requirements.txt") from e
    pts, session, sport = [], {}, None
    semi = 180 / 2 ** 31
    with fitdecode.FitReader(io.BytesIO(data)) as fit:
        for frame in fit:
            if not isinstance(frame, fitdecode.FitDataMessage):
                continue
            get = lambda f: frame.get_value(f, fallback=None)  # noqa: E731
            if frame.name == "record":
                ts = get("timestamp")
                if ts is None:
                    continue
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                p = {"t": ts.timestamp()}
                lat, lng = get("position_lat"), get("position_long")
                if lat is not None and lng is not None:
                    p["lat"], p["lng"] = lat * semi, lng * semi
                for src, dst in (("enhanced_altitude", "ele"), ("altitude", "ele"), ("heart_rate", "hr"),
                                 ("cadence", "cad"), ("power", "power"), ("distance", "dist")):
                    v = get(src)
                    if v is not None and dst not in p:
                        p[dst] = float(v)
                pts.append(p)
            elif frame.name == "session":
                sport = FIT_SPORTS.get(str(get("sport") or "").lower(), sport)
                sub = str(get("sub_sport") or "").lower()
                if sport == "Ride" and sub in ("indoor_cycling", "virtual_activity", "spin"):
                    sport, session["trainer"] = "VirtualRide", True
                if sport == "Run" and sub in ("treadmill", "indoor_running"):
                    session["trainer"] = True
                if sport == "Swim" and sub == "open_water":
                    session["swim_open_water"] = True
                for src, dst in (("total_distance", "distance"), ("total_timer_time", "moving_time"),
                                 ("total_elapsed_time", "elapsed_time"), ("total_ascent", "total_elevation_gain"),
                                 ("avg_heart_rate", "average_heartrate"), ("max_heart_rate", "max_heartrate"),
                                 ("avg_power", "average_watts"), ("normalized_power", "weighted_average_watts"),
                                 ("avg_cadence", "average_cadence"), ("total_calories", "calories")):
                    v = get(src)
                    if v is not None:
                        session[dst] = float(v)
                st = get("start_time")
                if st is not None:
                    session["start"] = (st if st.tzinfo else st.replace(tzinfo=timezone.utc)).timestamp()
    return {"points": pts, "sport_type": sport, "session": session}


# ---------------------------------------------------------------- summarising
def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(min(1.0, h)))


def summarize(parsed: dict) -> dict:
    """Store fields computed from trackpoints; session values (FIT/TCX totals) win where present."""
    pts = sorted(parsed["points"], key=lambda p: p["t"])
    s = parsed.get("session", {})
    out: dict = {}
    if parsed.get("sport_type"):
        out["sport_type"] = parsed["sport_type"]
    start = s.get("start") or (pts[0]["t"] if pts else None)
    if start is not None:
        out["start_ts"] = start

    if len(pts) >= 2:
        # cumulative distance: device distance if present, otherwise GPS
        cum, d = [0.0], 0.0
        have_dist = sum(1 for p in pts if p.get("dist") is not None) > len(pts) * 0.8
        for a, b in zip(pts, pts[1:]):
            if have_dist and a.get("dist") is not None and b.get("dist") is not None:
                d += max(0.0, b["dist"] - a["dist"])
            elif "lat" in a and "lat" in b:
                d += meters((a["lat"], a["lng"]), (b["lat"], b["lng"]))
            cum.append(d)
        out["elapsed_time"] = pts[-1]["t"] - pts[0]["t"]
        if d > 0:
            out["distance"] = d
            moving = 0.0
            for (a, b, da, db) in zip(pts, pts[1:], cum, cum[1:]):
                dt = b["t"] - a["t"]
                if 0 < dt <= 30 and (db - da) / dt > 0.5:
                    moving += dt
            out["moving_time"] = moving or out["elapsed_time"]
        eles = [p["ele"] for p in pts if p.get("ele") is not None]
        if len(eles) > 5:
            sm = [sum(eles[max(0, i - 2):i + 3]) / len(eles[max(0, i - 2):i + 3]) for i in range(len(eles))]
            out["total_elevation_gain"] = sum(max(0.0, b - a) for a, b in zip(sm, sm[1:]))
        for key, field, agg in (("hr", "average_heartrate", "avg"), ("hr", "max_heartrate", "max"),
                                ("power", "average_watts", "avg"), ("cad", "average_cadence", "avg")):
            vals = [p[key] for p in pts if p.get(key)]
            if vals:
                out[field] = round(max(vals) if agg == "max" else sum(vals) / len(vals), 1)
        route = [(p["lat"], p["lng"]) for p in pts if p.get("lat") is not None]
        if len(route) >= 2:
            out["polyline"] = encode(simplify(route))
        if parsed.get("sport_type") in ("Run", "TrailRun", "VirtualRun") or s.get("sport") == "Run":
            out["best_efforts"] = best_efforts(pts, cum)

    for k in ("distance", "moving_time", "elapsed_time", "total_elevation_gain", "average_heartrate",
              "max_heartrate", "average_watts", "weighted_average_watts", "average_cadence", "calories", "trainer"):
        if s.get(k) is not None:
            out[k] = s[k]
    if out.get("distance") and out.get("moving_time"):
        out["average_speed"] = out["distance"] / out["moving_time"]
    return out


def simplify(route: list[tuple[float, float]], step_m: float = 12, cap: int = 2000) -> list[tuple[float, float]]:
    keep, last = [route[0]], route[0]
    for p in route[1:]:
        if meters(last, p) >= step_m:
            keep.append(p)
            last = p
    if keep[-1] != route[-1]:
        keep.append(route[-1])
    if len(keep) > cap:
        stride = len(keep) / cap
        keep = [keep[int(i * stride)] for i in range(cap)] + [keep[-1]]
    return keep


def best_efforts(pts: list[dict], cum: list[float]) -> list[dict]:
    total, out = cum[-1], []
    t = [p["t"] for p in pts]
    for name, target in EFFORTS:
        if target > total:
            break
        best, i = None, 0
        for j in range(len(pts)):
            while i + 1 < j and cum[j] - cum[i + 1] >= target:
                i += 1
            span = cum[j] - cum[i]
            if span >= target:
                secs = (t[j] - t[i]) * target / span
                if best is None or secs < best:
                    best = secs
        if best:
            out.append({"name": name, "distance": target, "moving_time": round(best), "elapsed_time": round(best)})
    return out
