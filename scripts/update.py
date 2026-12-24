#!/usr/bin/env python3
"""Run every source, then rebuild the outputs. This is what the hourly GitHub Action runs.

  1. import_files.py  - anything dropped in imports/ (Strava export zips, GPX/TCX/FIT)
  2. sync_google.py   - Google Health API (skipped unless GOOGLE_* are set)
  3. sync_strava.py   - Strava API (skipped unless STRAVA_* are set; needs a Strava subscription)
  4. build.py         - dashboard data, summary.json, SQLite
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
failed = []
for step in ("import_files.py", "sync_google.py", "sync_strava.py"):
    if subprocess.run([sys.executable, str(HERE / step)]).returncode != 0:
        failed.append(step)  # keep going: one broken source shouldn't block the others
subprocess.run([sys.executable, str(HERE / "build.py")], check=True)
if failed:
    sys.exit(f"Failed: {', '.join(failed)}")
