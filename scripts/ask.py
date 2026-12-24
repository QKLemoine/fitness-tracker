#!/usr/bin/env python3
"""Optional: ask Claude about your training. Nothing else in the project depends on this.

  pip install anthropic
  python scripts/ask.py "How has my running fitness changed over the last 3 months?"
  python scripts/ask.py --days 30 "Write a short recap of this month"

Sends only a compact table of activities from the chosen window (no routes).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
MODEL = "claude-opus-5-6"


def table(days: int) -> str:
    data = json.loads((ROOT / "site" / "data.json").read_text())["activities"]
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    lines = ["date,sport,name,km,moving_min,pace_or_speed,avg_hr,avg_watts,elev_m,best_5k_s"]
    for a in data:
        if a["date"] < cutoff:
            continue
        km, mins = a["dist"] / 1000, a["time"] / 60
        if a["sport"] == "Run" and km:
            ps = f"{a['time'] / km / 60:.2f} min/km"
        elif a["sport"] == "Swim" and a["dist"]:
            ps = f"{a['time'] / (a['dist'] / 100) / 60:.2f} min/100m"
        else:
            ps = f"{km / (mins / 60):.1f} km/h" if mins else ""
        lines.append(",".join(str(x) for x in (
            a["date"][:10], a["sport"], a["name"].replace(",", " "), f"{km:.2f}", f"{mins:.0f}", ps,
            a.get("hr", ""), a.get("watts", ""), a["elev"], (a.get("efforts") or {}).get("5k", ""))))
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--days", type=int, default=120, help="how far back to include (default 120)")
    args = ap.parse_args()

    client = anthropic.Anthropic()
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        extra_body={"fallbacks": "default"},
        system="You are a concise endurance-sports coach analysing one athlete's own training log. "
               "Ground every claim in the numbers given, and say when the data is too thin to tell.",
        messages=[{"role": "user", "content":
                   f"My activities from the last {args.days} days (CSV):\n\n{table(args.days)}\n\n{args.question}"}],
    )
    if resp.stop_reason == "refusal":
        sys.exit("Claude declined this request.")
    print("".join(b.text for b in resp.content if b.type == "text"))


if __name__ == "__main__":
    main()
