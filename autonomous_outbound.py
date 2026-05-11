#!/usr/bin/env python3
"""autonomous_outbound.py — gated autonomous YouGile posting (per-subtag, v2.2).

WARNING: Этот компонент posts/closes/archives без human confirmation. Hard gate:
per-subtag precision thresholds. Без data refuses to run.

Subtag gate matrix (AIGATE-02):
- remind:  ≥10 samples, ≥70% precision
- reply:   ≥15 samples, ≥75% precision
- close:   ≥20 samples, ≥80% precision
- archive: ≥15 samples, ≥75% precision
- execute: ≥20 samples, ≥85% precision AND reply+close BOTH UNLOCK (chained)

CLI:
    py autonomous_outbound.py --check-gate                 # 5-row table
    py autonomous_outbound.py --subtag reply --check-gate  # single row
    py autonomous_outbound.py --subtag remind --dry-run    # what would post
    py autonomous_outbound.py --subtag remind --execute    # actual post (gated)
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
PRECISION_DATA = Path.home() / ".claude" / "draft-precision.jsonl"
AUTO_LOG = Path.home() / ".claude" / "autonomous-log.jsonl"
ENV_FILE = Path(r"C:\Users\Leo\Desktop\Claude_experiments\second_brain\.env")

SUBTAG_GATES: dict[str, dict] = {
    "remind": {
        "min_samples": 10,
        "min_precision": 0.70,
        "emoji": "🔔",
        "chained_on": [],
    },
    "reply": {
        "min_samples": 15,
        "min_precision": 0.75,
        "emoji": "💬",
        "chained_on": [],
    },
    "close": {
        "min_samples": 20,
        "min_precision": 0.80,
        "emoji": "✅",
        "chained_on": [],
    },
    "archive": {
        "min_samples": 15,
        "min_precision": 0.75,
        "emoji": "📦",
        "chained_on": [],
    },
    "execute": {
        "min_samples": 20,
        "min_precision": 0.85,
        "emoji": "🚀",
        "chained_on": ["reply", "close"],
    },
}

DRAFT_GLOB_BY_SUBTAG: dict[str, str] = {
    "remind": "40_Projects/*/drafts/*-reminder.md",
    "reply": "40_Projects/*/drafts/*.md",
    "close": "40_Projects/*/drafts/*.md",
    "archive": "40_Projects/*/drafts/*.md",
    "execute": "40_Projects/*/drafts/*.md",
}


def load_token() -> str | None:
    import os

    token = os.environ.get("YOUGILE_TOKEN", "").strip()
    if token:
        return token
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("YOUGILE_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    fm = {}
    for line in text[4:end].splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition(":")
            fm[k.strip()] = v.strip()
    body = text[end + 5 :].strip()
    return fm, body


def _load_samples() -> list[dict]:
    if not PRECISION_DATA.exists():
        return []
    out = []
    for line in PRECISION_DATA.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def check_subtag_gate(subtag: str, samples: list[dict]) -> dict:
    """Returns gate decision for one subtag.

    Status enum: UNLOCK / BLOCK_SAMPLES / BLOCK_PRECISION / BLOCK_CHAINED / NO_DATA.
    Legacy entries (no `subtag` field) счёт в `remind` bucket only.
    """
    if subtag not in SUBTAG_GATES:
        raise ValueError(f"unknown subtag: {subtag}")
    gate = SUBTAG_GATES[subtag]
    if subtag == "remind":
        bucket = [e for e in samples if e.get("subtag") in (None, "remind")]
    else:
        bucket = [e for e in samples if e.get("subtag") == subtag]

    decisions = [
        e for e in bucket if e.get("decision") in ("accepted", "rejected", "archived")
    ]
    total = len(decisions)
    accepted = sum(1 for e in decisions if e["decision"] in ("accepted", "archived"))
    precision = (accepted / total) if total else 0.0

    result = {
        "subtag": subtag,
        "emoji": gate["emoji"],
        "samples": total,
        "accepted": accepted,
        "precision": precision,
        "threshold_samples": gate["min_samples"],
        "threshold_precision": gate["min_precision"],
        "chained_on": gate["chained_on"],
    }

    if total == 0:
        result["status"] = "NO_DATA"
        result["reason"] = "no samples logged"
    elif total < gate["min_samples"]:
        result["status"] = "BLOCK_SAMPLES"
        result["reason"] = f"{total}/{gate['min_samples']} samples"
    elif precision < gate["min_precision"]:
        result["status"] = "BLOCK_PRECISION"
        result["reason"] = f"{precision:.0%} < {gate['min_precision']:.0%}"
    else:
        result["status"] = "UNLOCK"
        result["reason"] = f"{precision:.0%} ({accepted}/{total})"
    return result


def check_all_gates() -> list[dict]:
    """All 5 subtags + execute chained-dependency post-process."""
    samples = _load_samples()
    rows = [check_subtag_gate(st, samples) for st in SUBTAG_GATES]
    by_subtag = {r["subtag"]: r for r in rows}
    exec_row = by_subtag["execute"]
    if exec_row["status"] == "UNLOCK":
        unmet = [
            c for c in exec_row["chained_on"] if by_subtag[c]["status"] != "UNLOCK"
        ]
        if unmet:
            exec_row["status"] = "BLOCK_CHAINED"
            exec_row["reason"] = f"chained: {'+'.join(unmet)} not UNLOCK"
    return rows


def check_gate(subtag: str = "remind") -> tuple[bool, str]:
    """Backward-compatible adapter for Phase 13 callers."""
    samples = _load_samples()
    r = check_subtag_gate(subtag, samples)
    if r["status"] == "UNLOCK" and subtag == "execute":
        unmet = [
            c
            for c in SUBTAG_GATES["execute"]["chained_on"]
            if check_subtag_gate(c, samples)["status"] != "UNLOCK"
        ]
        if unmet:
            return False, f"chained gate blocked: {'+'.join(unmet)} not UNLOCK"
    return r["status"] == "UNLOCK", f"{r['status']}: {r['reason']}"


def render_gate_table(rows: list[dict]) -> str:
    lines = [
        "| Subtag | Samples | Precision | Threshold | Status |",
        "|-|-|-|-|-|",
    ]
    for r in rows:
        chained = " (chained)" if r["chained_on"] else ""
        status_cell = "UNLOCK" if r["status"] == "UNLOCK" else f"BLOCK ({r['reason']})"
        lines.append(
            f"| {r['emoji']} {r['subtag']} "
            f"| {r['samples']}/{r['threshold_samples']} "
            f"| {r['precision']:.0%} "
            f"| ≥{r['threshold_precision']:.0%}{chained} "
            f"| {status_cell} |"
        )
    return "\n".join(lines)


def find_eligible_drafts(subtag: str) -> list[dict]:
    glob_pattern = DRAFT_GLOB_BY_SUBTAG[subtag]
    out = []
    for f in VAULT.glob(glob_pattern):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        fm, body = parse_frontmatter(text)
        if fm.get("posted") == "true":
            continue
        if not fm.get("task_id"):
            continue
        if subtag == "remind":
            days_silent = int(fm.get("days_silent", "0") or 0)
            if days_silent < 14:
                continue
        else:
            if fm.get("action") != subtag:
                continue
        out.append(
            {
                "path": str(f),
                "task_id": fm["task_id"],
                "task_title": fm.get("task_title", "?"),
                "project": fm.get("project", "?"),
                "subtag": subtag,
                "body": body,
            }
        )
    return out


def post_to_yougile(task_id: str, text: str) -> tuple[bool, str]:
    token = load_token()
    if not token:
        return False, "no YOUGILE_TOKEN"
    url = f"https://ru.yougile.com/api-v2/chats/{task_id}/messages"
    data = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status in (200, 201), f"HTTP {resp.status}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def log_autonomous(entry: dict) -> None:
    AUTO_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUTO_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--subtag",
        choices=list(SUBTAG_GATES.keys()),
        default=None,
        help="Per-subtag operation. Default: remind for execute/dry-run; всё table для check-gate без флага.",
    )
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check-gate", action="store_true")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()

    if args.check_gate:
        if args.subtag:
            samples = _load_samples()
            r = check_subtag_gate(args.subtag, samples)
            if args.subtag == "execute" and r["status"] == "UNLOCK":
                unmet = [
                    c
                    for c in r["chained_on"]
                    if check_subtag_gate(c, samples)["status"] != "UNLOCK"
                ]
                if unmet:
                    r["status"] = "BLOCK_CHAINED"
                    r["reason"] = f"chained: {'+'.join(unmet)} not UNLOCK"
            print(render_gate_table([r]))
            return 0 if r["status"] == "UNLOCK" else 1
        rows = check_all_gates()
        print(render_gate_table(rows))
        any_unlock = any(r["status"] == "UNLOCK" for r in rows)
        return 0 if any_unlock else 1

    subtag = args.subtag or "remind"
    samples = _load_samples()
    gate = check_subtag_gate(subtag, samples)
    if subtag == "execute" and gate["status"] == "UNLOCK":
        unmet = [
            c
            for c in gate["chained_on"]
            if check_subtag_gate(c, samples)["status"] != "UNLOCK"
        ]
        if unmet:
            gate["status"] = "BLOCK_CHAINED"
            gate["reason"] = f"chained: {'+'.join(unmet)} not UNLOCK"
    print(f"[gate:{subtag}] {gate['status']}: {gate['reason']}")

    eligible = find_eligible_drafts(subtag)
    print(f"[eligible:{subtag}] {len(eligible)} draft(s)")
    for d in eligible:
        print(f"  - {d['project']}/{d['task_title']}")

    if args.dry_run:
        return 0

    if args.execute:
        if gate["status"] != "UNLOCK":
            print("[execute] REFUSED — gate not UNLOCK", file=sys.stderr)
            return 1
        for d in eligible:
            ok, msg = post_to_yougile(d["task_id"], d["body"])
            log_autonomous(
                {
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "task_id": d["task_id"],
                    "task_title": d["task_title"],
                    "project": d["project"],
                    "subtag": subtag,
                    "result": "ok" if ok else "fail",
                    "detail": msg,
                }
            )
            print(f"  {'✓' if ok else '✗'} {d['task_title']}: {msg}")
        return 0

    print("Dry-run by default. Use --execute to actually post (gated).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
