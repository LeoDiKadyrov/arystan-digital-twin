#!/usr/bin/env python3
"""meta_freshness.py — flag 90_Meta synthesis files older than threshold.

Surfaces meta-syntheses needing manual refresh. No auto-regen — those syntheses
have unique prompts; hand-craft is the right pattern. This module surfaces gap.

CLI:
    py meta_freshness.py [--days N]   # default 30
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

META_DIR = Path(r"D:\Obsidian\opacity\90_Meta")
DEFAULT_THRESHOLD_DAYS = 30

SKIP_PATTERNS = {".pdf"}  # binary, not regenerated


def find_stale(threshold_days: int) -> list[dict]:
    cutoff = datetime.now() - timedelta(days=threshold_days)
    out = []
    if not META_DIR.exists():
        return out
    for f in sorted(META_DIR.iterdir()):
        if not f.is_file() or f.suffix.lower() in SKIP_PATTERNS:
            continue
        if f.name == "project-graph.md":
            continue  # auto-generated daily, skip
        mtime = datetime.fromtimestamp(f.stat().st_mtime)
        if mtime >= cutoff:
            continue
        days_old = (datetime.now() - mtime).days
        out.append({
            "path": str(f),
            "name": f.stem,
            "days_old": days_old,
            "mtime": mtime.isoformat(timespec="seconds"),
        })
    out.sort(key=lambda x: -x["days_old"])
    return out


def format_briefing_section(stale: list[dict]) -> str:
    if not stale:
        return ""
    lines = ["## 🧊 Stale meta-syntheses (>30d)", ""]
    for s in stale[:10]:
        lines.append(f"- [[90_Meta/{s['name']}]] — {s['days_old']}d ago")
    if len(stale) > 10:
        lines.append(f"- … ещё {len(stale) - 10}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=DEFAULT_THRESHOLD_DAYS)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--briefing", action="store_true")
    args = ap.parse_args()

    stale = find_stale(args.days)
    if args.json:
        print(json.dumps(stale, indent=2))
        return 0
    if args.briefing:
        print(format_briefing_section(stale))
        return 0
    if not stale:
        print(f"No stale meta-syntheses (threshold {args.days}d).")
        return 0
    print(f"{len(stale)} stale meta-syntheses (>{args.days}d):")
    for s in stale:
        print(f"  {s['name']} — {s['days_old']}d old")
    return 0


if __name__ == "__main__":
    sys.exit(main())
