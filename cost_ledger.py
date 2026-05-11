#!/usr/bin/env python3
"""cost_ledger.py — track Claude usage estimates.

CLI:
    py cost_ledger.py log <kind>             # reads prompt from stdin, logs entry
    py cost_ledger.py weekly                 # JSON summary of last 7d
    py cost_ledger.py briefing               # markdown summary for daily-briefing.md
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

LEDGER = Path.home() / ".claude" / "cost-ledger.jsonl"


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def log_call(kind: str, prompt: str = "", model: str = "unknown", project: str = "unknown") -> None:
    entry = {
        "kind": kind,
        "model": model,
        "project": project,
        "prompt_tokens_est": estimate_tokens(prompt),
        "ts": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    out = []
    for line in LEDGER.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def weekly_summary() -> dict:
    cutoff = datetime.now() - timedelta(days=7)
    recent = []
    for e in read_ledger():
        try:
            ts = datetime.fromisoformat(e["ts"])
        except (KeyError, ValueError):
            continue
        if ts >= cutoff:
            recent.append(e)
    total = sum(e.get("prompt_tokens_est", 0) for e in recent)
    by_kind: dict[str, int] = {}
    for e in recent:
        k = e.get("kind", "?")
        by_kind[k] = by_kind.get(k, 0) + e.get("prompt_tokens_est", 0)
    return {"calls_7d": len(recent), "tokens_7d": total, "by_kind": by_kind}


def format_briefing_summary() -> str:
    s = weekly_summary()
    if s["calls_7d"] == 0:
        return ""
    lines = [f"**Last 7d:** {s['calls_7d']} calls, ~{s['tokens_7d']:,} prompt tokens"]
    for k, t in sorted(s["by_kind"].items(), key=lambda x: -x[1]):
        lines.append(f"- {k}: ~{t:,} tokens")
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    if cmd == "log":
        kind = sys.argv[2] if len(sys.argv) > 2 else "unknown"
        prompt = sys.stdin.read() if not sys.stdin.isatty() else ""
        log_call(kind, prompt)
        return 0
    if cmd == "weekly":
        print(json.dumps(weekly_summary(), indent=2))
        return 0
    if cmd == "briefing":
        print(format_briefing_summary())
        return 0
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
