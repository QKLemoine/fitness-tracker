#!/usr/bin/env python3
"""Optional (uses Claude with web search): research an event's field benchmarks and save
them as a goal the dashboard compares you against.

  pip install anthropic
  ant auth login   # or set ANTHROPIC_API_KEY
  python scripts/add_goal.py "Publix Atlanta Half Marathon 2027"
  python scripts/add_goal.py "IRONMAN 70.3 Chattanooga" --activate

Writes goals/<id>.json (the same shape as goals/im703-augusta.json) and, with --activate,
adds it to "goals" in config.json. Check the numbers and sources before relying on them;
you can always edit the file by hand. Nothing else in the project needs this script.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

import anthropic

from env import ROOT

MODEL = "claude-opus-5-6"
EXAMPLE = (ROOT / "goals" / "im703-augusta.json").read_text()

PROMPT = """Research benchmark results for this endurance event, for an athlete who wants to compare their training against the field:

EVENT: {event}

Find real published statistics (official results, results-analysis sites such as triathlon.fyi, agegroupstats.com, thefinisherapp.com, keirolabs.com, timezeo.com, athlinks, the race's own site). For each leg (swim/bike/run for triathlons; just the run for running races), get the finish-time distribution across age-group finishers: fastest 10%, fastest 25%, median, 75th percentile and 90th percentile, ideally pooled over the last few editions. Also get transitions (triathlon), overall finish percentiles, the cut-off, course distances and elevation, course character (current, heat, hills), the next edition's date if announced, and how fast the course runs relative to an average course of its type (as a multiplier per leg: 0.9 = 10% faster than average; 1.0 if unknown).

Return ONLY one JSON object in a ```json block, with exactly this shape (this is an example for another event):

{example}

Rules:
- "id": lowercase slug like "im703-augusta" or "atlanta-half-2027".
- "segments[].sport" must be one of "Swim", "Ride", "Run". Distances in metres, times in whole seconds.
- Keep the five level names exactly as in the example. If a percentile isn't published, estimate it from the ones that are and say so in "notes".
- Omit "transitions_s" for single-sport events. Use null for unknown "date" or "cutoff_s".
- Every number must trace to a source in "sources". Put caveats (sample years, estimates) in "notes".
"""


def run(event: str) -> dict:
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": PROMPT.format(event=event, example=EXAMPLE)}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 15}]
    for _ in range(6):  # web search can pause long turns; continue them
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=16000, tools=tools, messages=messages,
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"},
        )
        if resp.stop_reason == "refusal":
            sys.exit("Claude declined this request.")
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        text = "".join(b.text for b in resp.content if b.type == "text")
        m = re.search(r"```json\s*(\{.*\})\s*```", text, re.S) or re.search(r"(\{.*\})", text, re.S)
        if not m:
            sys.exit("Couldn't find JSON in Claude's answer:\n" + text[:2000])
        return json.loads(m.group(1))
    sys.exit("Research didn't finish; try again.")


def check(g: dict) -> None:
    levels = g["levels"]
    for seg in g["segments"]:
        assert seg["sport"] in ("Swim", "Ride", "Run"), seg["sport"]
        times = [seg["benchmarks_s"][l] for l in levels]
        assert times == sorted(times), f"{seg['label']} benchmarks aren't in order"
    assert all(l in g["finish_s"] for l in levels)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("event", help='e.g. "IRONMAN 70.3 Chattanooga" or "Publix Atlanta Half Marathon 2027"')
    ap.add_argument("--activate", action="store_true", help="add it to the dashboard's goals in config.json")
    args = ap.parse_args()

    print(f"Researching {args.event} (a minute or two)...")
    g = run(args.event)
    check(g)
    path = ROOT / "goals" / f"{g['id']}.json"
    path.write_text(json.dumps(g, indent=2) + "\n")
    print(f"Saved {path.relative_to(ROOT)}")
    for seg in g["segments"]:
        med = seg["benchmarks_s"]["Median"]
        print(f"  {seg['label']}: median {med // 3600}:{med % 3600 // 60:02d}:{med % 60:02d}")
    print("  sources: " + ", ".join(g.get("sources", [])[:4]))

    if args.activate:
        cfg_path = ROOT / "config.json"
        cfg = json.loads(cfg_path.read_text())
        if g["id"] not in cfg.setdefault("goals", []):
            cfg["goals"].append(g["id"])
            cfg_path.write_text(json.dumps(cfg, indent=2) + "\n")
        print("Added to config.json goals. Run scripts/build.py (or push) to update the dashboard.")


if __name__ == "__main__":
    main()
