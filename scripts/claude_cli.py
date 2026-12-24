"""Run a prompt through the Claude Code CLI, so it counts against your Claude subscription
(Pro/Max) instead of paid API credits. Sign in once with `claude auth login` using your
Claude account. ANTHROPIC_API_KEY is removed from the environment so it can't bill the API."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def ask(prompt: str, tools: list[str] | None = None, model: str = "opus", timeout: int = 900) -> str:
    exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
    if not Path(exe).exists():
        sys.exit("Claude Code isn't installed: https://claude.com/claude-code")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [exe, "-p", "--output-format", "json", "--model", model]
    if tools:
        cmd += ["--allowedTools", ",".join(tools)]
    out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, env=env, timeout=timeout)
    try:
        res = json.loads(out.stdout)
    except json.JSONDecodeError:
        sys.exit("Claude Code failed:\n" + (out.stderr or out.stdout)[-1500:])
    if res.get("is_error") or res.get("terminal_reason") == "api_error":
        msg = res.get("result") or "not signed in?"
        sys.exit(f"Claude Code failed ({msg}). Run `claude auth login` and sign in with your Claude account.")
    return res.get("result", "")
