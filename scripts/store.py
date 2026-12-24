"""The activity store: data/activities.jsonl, one JSON object per activity.

Every source (Strava export, Google Health, Strava API, loose GPX/TCX/FIT files)
hands records to `upsert`, which merges the same workout arriving from several
sources (e.g. a Fitbit run that also synced to Strava) into one record.

Record shape (all optional except id, start_date, sport_type):
  id                 "strava:123" | "google:abc" | "file:<sha>"   (first source seen)
  aliases            every source id merged into this record
  source             source of the fields currently shown (highest priority wins)
  name, sport_type, start_date (UTC ISO), start_date_local (ISO, no offset)
  distance (m), moving_time (s), elapsed_time (s), total_elevation_gain (m)
  average_speed (m/s), average_heartrate, max_heartrate, average_watts,
  weighted_average_watts, average_cadence, trainer, manual, calories
  polyline (Google encoded), best_efforts [{name, distance, moving_time, elapsed_time}]
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from env import load_env

ROOT = Path(__file__).resolve().parent.parent
load_env()
# Where records live: Supabase when SUPABASE_URL + SUPABASE_SECRET_KEY are set (the normal
# case), else a local JSONL file. ACTIVITIES_FILE forces a file (tests, sample data).
STORE = Path(os.environ.get("ACTIVITIES_FILE", ROOT / "data" / "activities.jsonl"))
USE_SUPABASE = bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SECRET_KEY")
                    and not os.environ.get("ACTIVITIES_FILE"))

PRIORITY = {"strava_api": 3, "strava_export": 2, "file": 1, "google_health": 1}
MATCH_WINDOW_S = 180  # same sport starting within 3 minutes = same workout

SPORTS = {
    "Run": {"Run", "TrailRun", "VirtualRun", "Treadmill"},
    "Ride": {"Ride", "MountainBikeRide", "GravelRide", "VirtualRide", "EBikeRide", "EMountainBikeRide", "Velomobile"},
    "Swim": {"Swim", "OpenWaterSwim"},
}


def sport_family(sport_type: str | None) -> str:
    t = (sport_type or "").replace(" ", "")
    return next((s for s, names in SPORTS.items() if t in names), "Other")


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


# ------------------------------------------------------------------ Supabase
def supabase(method: str, path: str, body=None, prefer: str | None = None):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/" + path
    key = os.environ["SUPABASE_SECRET_KEY"]
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
    for k, v in (("apikey", key), ("Authorization", f"Bearer {key}"), ("Content-Type", "application/json"),
                 ("User-Agent", "fitness-tracker/1.0")):
        req.add_header(k, v)
    if prefer:
        req.add_header("Prefer", prefer)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Supabase {e.code} on {method} {path}: {e.read().decode()[:300]}")


def put_document(table: str, data: dict) -> None:
    """Upsert the single-row tables (dashboard, public_summary)."""
    supabase("POST", table, [{"id": 1, "data": data, "updated_at": datetime.utcnow().isoformat() + "Z"}],
             prefer="resolution=merge-duplicates,return=minimal")


def get_document(table: str) -> dict | None:
    rows = supabase("GET", f"{table}?select=data&id=eq.1")
    return rows[0]["data"] if rows else None


# ------------------------------------------------------------------ load / save
def _normalise(r: dict) -> dict:
    r["id"] = str(r["id"]) if ":" in str(r["id"]) else f"strava:{r['id']}"
    r.setdefault("aliases", [r["id"]])
    return r


def load() -> list[dict]:
    if USE_SUPABASE:
        recs, offset = [], 0
        while True:
            page = supabase("GET", f"activities?select=data&order=start_date.asc,id.asc&limit=1000&offset={offset}")
            recs += [_normalise(p["data"]) for p in page]
            if len(page) < 1000:
                return recs
            offset += 1000
    if not STORE.exists():
        return []
    return [_normalise(json.loads(l)) for l in STORE.read_text().splitlines() if l.strip()]


def _dump(r: dict) -> str:
    return json.dumps(r, separators=(",", ":"), sort_keys=True)


def save(recs: list[dict], changed: list[dict] | None = None) -> None:
    if USE_SUPABASE:
        rows = [{"id": r["id"], "start_date": r["start_date"], "sport_type": r.get("sport_type"),
                 "source": r.get("source"), "data": r, "updated_at": datetime.utcnow().isoformat() + "Z"}
                for r in (recs if changed is None else changed)]
        for i in range(0, len(rows), 200):
            supabase("POST", "activities", rows[i:i + 200], prefer="resolution=merge-duplicates,return=minimal")
        return
    STORE.parent.mkdir(parents=True, exist_ok=True)
    recs = sorted(recs, key=lambda r: (r["start_date"], r["id"]))
    STORE.write_text("".join(_dump(r) + "\n" for r in recs))


class Store:
    """Load once, upsert many, save once."""

    def __init__(self):
        self.recs = load()
        self._before = {r["id"]: _dump(r) for r in self.recs}
        self.by_alias = {a: r for r in self.recs for a in r["aliases"]}
        self.added = self.merged = self.updated = 0

    def has(self, source_id: str) -> bool:
        return source_id in self.by_alias

    def get(self, source_id: str) -> dict | None:
        return self.by_alias.get(source_id)

    def _match(self, new: dict) -> dict | None:
        fam, t = sport_family(new.get("sport_type")), _ts(new["start_date"])
        best, best_dt = None, MATCH_WINDOW_S + 1
        for r in self.recs:
            dt = abs(_ts(r["start_date"]) - t)
            if dt < best_dt and sport_family(r.get("sport_type")) == fam:
                best, best_dt = r, dt
        return best

    def upsert(self, new: dict) -> dict:
        """new must have id, source, start_date, sport_type."""
        sid = new["id"]
        existing = self.by_alias.get(sid) or self._match(new)
        if existing is None:
            rec = dict(new, aliases=[sid])
            self.recs.append(rec)
            self.by_alias[sid] = rec
            self.added += 1
            return rec

        if sid in existing["aliases"]:
            self.updated += 1
        else:
            existing["aliases"].append(sid)
            self.by_alias[sid] = existing
            self.merged += 1
        wins = PRIORITY.get(new["source"], 0) >= PRIORITY.get(existing.get("source"), 0)
        for k, v in new.items():
            if k in ("id", "aliases") or v is None:
                continue
            if k == "source":
                if wins:
                    existing["source"] = v
            elif wins or k not in existing:
                existing[k] = v
        return existing

    def summary(self) -> str:
        return f"{self.added} new, {self.merged} merged with an existing activity, {self.updated} refreshed, {len(self.recs)} total"

    def save(self) -> None:
        changed = [r for r in self.recs if self._before.get(r["id"]) != _dump(r)]
        save(self.recs, changed)
        self._before = {r["id"]: _dump(r) for r in self.recs}
