#!/usr/bin/env python3
"""briefing_weights.py — aggregator for v3 cybernetic core.

Reads last 7 days of briefing-precision.jsonl (entries with acted != null),
computes per-section + per-item-type action-rates, writes к briefing-weights.json.

Cold-start: if total_samples < COLD_START_THRESHOLD (50) → cold_start: true.
Min per-bucket samples: MIN_BUCKET_SAMPLES (5) — below falls back к 0.5 для that bucket.

CLI:
    py briefing_weights.py
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
CYBERNETIC_DIR = VAULT / ".cybernetic"
PRECISION_JSONL = CYBERNETIC_DIR / "briefing-precision.jsonl"
WEIGHTS_FILE = CYBERNETIC_DIR / "briefing-weights.json"

WINDOW_DAYS = 7
COLD_START_THRESHOLD = 50
MIN_BUCKET_SAMPLES = 5
DEFAULT_WEIGHT = 0.5


def _load_window_entries() -> list[dict]:
    """Load entries with acted != null from last WINDOW_DAYS days."""
    if not PRECISION_JSONL.exists():
        return []
    cutoff = (date.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    out = []
    for line in PRECISION_JSONL.read_text(
        encoding="utf-8", errors="replace"
    ).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("acted") is None:
            continue
        bd = e.get("briefing_date", "")
        if bd < cutoff:
            continue
        out.append(e)
    return out


def _bucket_rate(entries: list[dict], key: str) -> dict[str, float]:
    """Compute action-rate per bucket in `key` ('section' or 'type')."""
    by_bucket: dict[str, list[bool]] = {}
    for e in entries:
        b = e.get(key, "")
        if not b:
            continue
        by_bucket.setdefault(b, []).append(bool(e.get("acted")))
    rates = {}
    for b, vals in by_bucket.items():
        if len(vals) < MIN_BUCKET_SAMPLES:
            rates[b] = DEFAULT_WEIGHT
        else:
            rates[b] = sum(vals) / len(vals)
    return rates


def compute_and_write() -> dict:
    """Compute weights from PRECISION_JSONL last 7 days, write к WEIGHTS_FILE."""
    entries = _load_window_entries()
    total = len(entries)
    sections = _bucket_rate(entries, "section")
    item_types = _bucket_rate(entries, "type")
    payload = {
        "computed_at": datetime.now().isoformat(timespec="seconds"),
        "window_days": WINDOW_DAYS,
        "total_samples": total,
        "sections": sections,
        "item_types": item_types,
        "cold_start": total < COLD_START_THRESHOLD,
    }
    WEIGHTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    WEIGHTS_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def main() -> int:
    payload = compute_and_write()
    print(
        f"[briefing_weights] {payload['total_samples']} samples, "
        f"cold_start={payload['cold_start']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
