#!/usr/bin/env python3
"""log_artifact.py — PostToolUse hook for Write/Edit/MultiEdit.

Reads Claude Code hook JSON from stdin, appends file path to
~/.claude/orphan-artifacts.jsonl unless path matches skip filter.

Silent on success. Exit 0 always (don't block tool flow).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

LEDGER = Path.home() / ".claude" / "orphan-artifacts.jsonl"

SKIP_PATTERNS = [
    re.compile(r"[Dd]:/[Oo]bsidian/"),
    re.compile(r"/node_modules/"),
    re.compile(r"/__pycache__/"),
    re.compile(r"/\.git/"),
    re.compile(r"/\.venv/"),
    re.compile(r"/\.planning/"),
    re.compile(r"/\.claude/"),
    re.compile(r"/Claude_experiments/scripts/"),
    re.compile(r"/AppData/"),
]

ALLOWED_TOOLS = {"Write", "Edit", "MultiEdit"}


def should_skip(path: str) -> bool:
    norm = path.replace("\\", "/")
    return any(p.search(norm) for p in SKIP_PATTERNS)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    tool = payload.get("tool_name", "")
    if tool not in ALLOWED_TOOLS:
        return 0
    file_path = payload.get("tool_input", {}).get("file_path", "")
    if not file_path or should_skip(file_path):
        return 0
    entry = {
        "path": file_path,
        "tool": tool,
        "cwd": payload.get("cwd", ""),
        "session_id": payload.get("session_id", ""),
        "ts": datetime.now().isoformat(timespec="seconds"),
        "claimed": False,
    }
    try:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
