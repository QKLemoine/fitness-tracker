#!/usr/bin/env python3
"""Import a Strava account export, or loose GPX / TCX / FIT files, into the store.

  python scripts/import_files.py ~/Downloads/export_12345678.zip   # Strava "Download your data" zip
  python scripts/import_files.py ~/Downloads/export_12345678/      # ...or the unzipped folder
  python scripts/import_files.py ride.gpx run.fit.gz               # single activity files
  python scripts/import_files.py ~/Downloads/strava-pull-2026-12-28.json  # from the Strava bookmarklet
  python scripts/import_files.py                                   # everything waiting in imports/ (local only, gitignored)
                                                                   # plus any strava-pull-*.json in ~/Downloads

Files in imports/ are moved to imports/done/ once imported. Run this on your own machine;
activity files never go in the repo. Re-importing is safe:
activities already in the store are refreshed, not duplicated, and the same workout
from another source (e.g. Google Health) is merged.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from env import ROOT
from store import Store
from tracks import read_bytes, summarize

INBOX = ROOT / "imports"
DOWNLOADS = Path.home() / "Downloads"
DONE = INBOX / "done"
TRACK_EXT = (".gpx", ".tcx", ".fit", ".gpx.gz", ".tcx.gz", ".fit.gz")
CONFIG = json.loads((ROOT / "config.json").read_text())
TZ = ZoneInfo(CONFIG.get("timezone", "America/New_York"))


def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_local(ts: float) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%dT%H:%M:%S")


def num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


# ------------------------------------------------------------ Strava export
class Export:
    """Reads files from a Strava export zip or folder by their relative path."""

    def __init__(self, path: Path):
        self.path = path
        self.zip = zipfile.ZipFile(path) if path.is_file() else None
        if self.zip:
            names = self.zip.namelist()
            csvs = [n for n in names if n.endswith("activities.csv")]
            self.prefix = csvs[0][: -len("activities.csv")] if csvs else ""
        else:
            self.prefix = ""

    def read(self, rel: str) -> bytes | None:
        try:
            if self.zip:
                return self.zip.read(self.prefix + rel)
            return (self.path / rel).read_bytes()
        except (KeyError, FileNotFoundError):
            return None


def strava_rows(text: str):
    """activities.csv repeats some headers (Distance in km, then in metres). Keep the last of each."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader)
    for row in reader:
        yield {h: v for h, v in zip(header, row)}  # later duplicates overwrite earlier ones


def parse_strava_date(s: str) -> float:
    for fmt in ("%b %d, %Y, %I:%M:%S %p", "%d %b %Y, %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s.strip(), fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    raise ValueError(f"unrecognised Activity Date: {s!r}")


def import_strava_export(path: Path, store: Store) -> None:
    ex = Export(path)
    raw = ex.read("activities.csv")
    if raw is None:
        raise SystemExit(f"{path} doesn't look like a Strava export (no activities.csv).")
    rows = list(strava_rows(raw.decode("utf-8-sig")))
    failed = 0
    for i, row in enumerate(rows, 1):
        ts = parse_strava_date(row["Activity Date"])
        rec = {
            "id": f"strava:{row['Activity ID']}", "source": "strava_export",
            "name": row.get("Activity Name") or "", "sport_type": (row.get("Activity Type") or "Workout").replace(" ", ""),
            "start_date": iso_utc(ts), "start_date_local": iso_local(ts),
            "distance": num(row.get("Distance")), "moving_time": num(row.get("Moving Time")),
            "elapsed_time": num(row.get("Elapsed Time")), "total_elevation_gain": num(row.get("Elevation Gain")),
            "average_heartrate": num(row.get("Average Heart Rate")), "max_heartrate": num(row.get("Max Heart Rate")),
            "average_watts": num(row.get("Average Watts")), "weighted_average_watts": num(row.get("Weighted Average Power")),
            "average_cadence": num(row.get("Average Cadence")), "calories": num(row.get("Calories")),
            "commute": row.get("Commute", "").lower() == "true" or None,
        }
        fname = row.get("Filename") or ""
        if fname:
            data = ex.read(fname)
            if data:
                try:
                    trk = summarize(read_bytes(fname, data))
                    for k in ("polyline", "best_efforts", "average_heartrate", "max_heartrate",
                              "average_cadence", "average_watts", "total_elevation_gain", "trainer"):
                        if rec.get(k) is None and trk.get(k) is not None:
                            rec[k] = trk[k]
                except Exception as e:  # one bad file shouldn't stop a 1,000-activity import
                    failed += 1
                    print(f"  could not read {fname}: {e}", file=sys.stderr)
        else:
            rec["manual"] = True
        if rec["moving_time"] and rec["distance"]:
            rec["average_speed"] = rec["distance"] / rec["moving_time"]
        store.upsert({k: v for k, v in rec.items() if v is not None})
        if i % 200 == 0:
            print(f"  {i}/{len(rows)}")
    print(f"Strava export {path.name}: {len(rows)} activities read" + (f", {failed} files unreadable" if failed else ""))


# ------------------------------------------------------------ Strava bookmarklet pull
def import_strava_pull(path: Path, store: Store) -> None:
    """A strava-pull-*.json saved by tools/strava-bookmarklet.html from strava.com in your browser."""
    doc = json.loads(path.read_text())
    if doc.get("kind") != "strava-pull":
        raise ValueError("not a Strava bookmarklet file")
    gpx = doc.get("gpx") or {}
    for a in doc["activities"]:
        ts = datetime.strptime(a["start_time"], "%Y-%m-%dT%H:%M:%S%z").timestamp()
        rec = {
            "id": f"strava:{a['id']}", "source": "strava_export",
            "name": a.get("name") or "", "sport_type": (a.get("sport_type") or "Workout").replace(" ", ""),
            "start_date": iso_utc(ts), "start_date_local": iso_local(ts),
            "distance": num(a.get("distance_raw")), "moving_time": num(a.get("moving_time_raw")),
            "elapsed_time": num(a.get("elapsed_time_raw")), "total_elevation_gain": num(a.get("elevation_gain_raw")),
            "trainer": bool(a.get("trainer")) or None, "commute": bool(a.get("commute")) or None,
        }
        text = gpx.get(str(a["id"]))
        if text:
            try:
                trk = summarize(read_bytes(f"{a['id']}.gpx", text.encode()))
                for k in ("polyline", "best_efforts", "average_heartrate", "max_heartrate",
                          "average_cadence", "average_watts", "total_elevation_gain"):
                    if rec.get(k) is None and trk.get(k) is not None:
                        rec[k] = trk[k]
            except Exception as e:
                print(f"  could not read route of {a['id']}: {e}", file=sys.stderr)
        if rec["moving_time"] and rec["distance"]:
            rec["average_speed"] = rec["distance"] / rec["moving_time"]
        store.upsert({k: v for k, v in rec.items() if v is not None})
    print(f"Strava pull {path.name}: {len(doc['activities'])} activities, {len(gpx)} routes")


# ------------------------------------------------------------ loose files
def import_track(name: str, data: bytes, store: Store) -> bool:
    parsed = read_bytes(name, data)
    trk = summarize(parsed)
    if "start_ts" not in trk:
        print(f"  {name}: no timestamps, skipped", file=sys.stderr)
        return False
    ts = trk.pop("start_ts")
    stem = Path(name).name
    for ext in TRACK_EXT:
        stem = stem[: -len(ext)] if stem.lower().endswith(ext) else stem
    sport = trk.pop("sport_type", None) or "Workout"
    rec = {"id": "file:" + hashlib.sha1(data).hexdigest()[:16], "source": "file",
           "name": stem.replace("_", " ").strip() if not stem.isdigit() else f"{sport}",
           "sport_type": sport, "start_date": iso_utc(ts), "start_date_local": iso_local(ts), **trk}
    store.upsert(rec)
    return True


def main() -> None:
    args = [Path(a).expanduser() for a in sys.argv[1:]]
    from_inbox = not args
    if from_inbox:
        args = sorted(p for p in INBOX.glob("*") if p.is_file() and not p.name.startswith("."))
        args += sorted(DOWNLOADS.glob("strava-pull-*.json"))
        if not args:
            print("imports/: nothing to import.")
            return

    store = Store()
    done = []
    for p in args:
        low = p.name.lower()
        if low.startswith("strava-pull") and low.endswith(".json"):
            import_strava_pull(p, store)
            done.append(p)
        elif p.is_dir() or low.endswith(".zip"):
            import_strava_export(p, store)
            done.append(p)
        elif low.endswith(TRACK_EXT):
            try:
                if import_track(p.name, p.read_bytes(), store):
                    done.append(p)
            except Exception as e:
                print(f"  {p.name}: {e}", file=sys.stderr)
        else:
            print(f"  {p.name}: not a zip, folder, GPX, TCX or FIT file; skipped", file=sys.stderr)
    store.save()
    print(f"Import: {store.summary()}")

    if from_inbox:
        DONE.mkdir(parents=True, exist_ok=True)
        for p in done:
            shutil.move(str(p), DONE / p.name)


if __name__ == "__main__":
    main()
