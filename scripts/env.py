"""Shared helpers: .env loading and saving rotated tokens."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"


def load_env() -> None:
    if not ENV.exists():
        return
    for line in ENV.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def set_env_value(key: str, value: str) -> None:
    lines = [l for l in (ENV.read_text().splitlines() if ENV.exists() else []) if not l.startswith(f"{key}=")]
    lines.append(f"{key}={value}")
    ENV.write_text("\n".join(lines) + "\n")
    os.environ[key] = value


def save_secret(key: str, value: str) -> None:
    """Persist a rotated token: repo secret in GitHub Actions (needs GH_TOKEN), .env locally."""
    if os.environ.get("GITHUB_ACTIONS"):
        if os.environ.get("GH_TOKEN"):
            r = subprocess.run(["gh", "secret", "set", key, "--body", value], capture_output=True, text=True)
            print(f"{key} rotated; secret updated." if r.returncode == 0 else f"{key} rotated but saving failed: {r.stderr.strip()}")
        else:
            print(f"::warning::{key} was rotated. Add a GH_PAT secret so the workflow can save it.")
    else:
        set_env_value(key, value)
        print(f"{key} rotated; .env updated.")
