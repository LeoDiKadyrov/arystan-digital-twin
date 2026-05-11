#!/usr/bin/env python3
"""action_diff.py — sensor module for v3 cybernetic core.

Reads briefing-snapshots/<date>.json (yesterday by default), per-item dispatches
к type-specific handler that determines whether user "acted" within signal
window. Appends per-item entry к briefing-precision.jsonl.

Idempotent — skips items already processed for same briefing_date.
Per-item failures non-fatal (logs `acted: null, evidence: <err>`).

CLI:
    py action_diff.py                      # process yesterday's snapshot
    py action_diff.py --snapshot 2026-05-08
    py action_diff.py --all                # process all snapshots not yet diffed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
CYBERNETIC_DIR = VAULT / ".cybernetic"
SNAPSHOTS_DIR = CYBERNETIC_DIR / "briefing-snapshots"
PRECISION_JSONL = CYBERNETIC_DIR / "briefing-precision.jsonl"
PROJECTS_DIR = VAULT / "40_Projects"

YOUGILE_API = "https://ru.yougile.com/api-v2"
TOKEN = os.environ.get("YOUGILE_TOKEN", "")

ALREADY_PROCESSED_KEY = "(briefing_date, item_id)"

# Signal windows per type (hours)
SIGNAL_WINDOW_HOURS = {
    "yougile_task": 24,
    "chat": 24,
    "aitask": 48,
    "inbox_note": 24,
    "evergreen_note": 24,
    "cross_signal": 0,  # always null
    "project": 24,
    "stale_chat": 24,
    "orphan": 72,
}


def _already_processed(jsonl_path: Path, briefing_date: str, item_id: str) -> bool:
    """Scan precision.jsonl for an existing entry matching (briefing_date, item_id)."""
    if not jsonl_path.exists():
        return False
    needle = (briefing_date, item_id)
    for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        if (entry.get("briefing_date"), entry.get("item_id")) == needle:
            return True
    return False


def diff_snapshot(snapshot_date: str, dry_run: bool = False) -> int:
    """Diff one snapshot. Returns number of new entries written.

    Per-item handler returns (acted: bool|None, evidence: str). Wrapped in
    try/except — per-handler exceptions logged as `acted: null, evidence:
    error: <type>: <msg>`. Pipeline continues across items.
    """
    snapshot_path = SNAPSHOTS_DIR / f"{snapshot_date}.json"
    if not snapshot_path.exists():
        print(
            f"[ACTION_DIFF_ERROR] missing snapshot for {snapshot_date}", file=sys.stderr
        )
        return 0
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(
            f"[ACTION_DIFF_ERROR] snapshot parse {snapshot_date}: {e}", file=sys.stderr
        )
        return 0

    items = snapshot.get("items", [])
    snapshot_ts = snapshot.get("briefing_generated_at", "")
    new_count = 0

    PRECISION_JSONL.parent.mkdir(parents=True, exist_ok=True)
    today_iso = date.today().isoformat()

    for item in items:
        item_id = item.get("id", "")
        item_type = item.get("type", "")
        section = item.get("section", "")
        if _already_processed(PRECISION_JSONL, snapshot_date, item_id):
            continue
        try:
            acted, evidence = _dispatch_handler(item, snapshot_ts)
        except Exception as e:
            acted = None
            evidence = f"error: {type(e).__name__}: {e}"
        entry = {
            "date": today_iso,
            "briefing_date": snapshot_date,
            "item_id": item_id,
            "section": section,
            "type": item_type,
            "acted": acted,
            "evidence": evidence[:200],
        }
        if dry_run:
            print(json.dumps(entry, ensure_ascii=False))
        else:
            with PRECISION_JSONL.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        new_count += 1
    return new_count


def _dispatch_handler(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Route item к per-type handler."""
    item_type = item.get("type", "")
    if item_type == "cross_signal":
        return None, "cross_signal_qualitative"
    if item_type in ("inbox_note", "evergreen_note"):
        return _handle_note(item, snapshot_ts)
    if item_type == "project":
        return _handle_project(item, snapshot_ts)
    if item_type == "orphan":
        return _handle_orphan(item, snapshot_ts)
    if item_type in ("yougile_task", "chat", "aitask", "stale_chat"):
        return _handle_yougile_item(item, snapshot_ts)
    return None, f"unknown_type:{item_type}"


def _parse_iso(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


def _handle_note(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    rel = item.get("path", "")
    full = VAULT / rel
    if not full.exists():
        return None, "deleted"
    snap_dt = _parse_iso(snapshot_ts)
    if not snap_dt:
        return None, "bad_snapshot_ts"
    mtime = datetime.fromtimestamp(full.stat().st_mtime)
    if mtime > snap_dt:
        return True, f"mtime {mtime.isoformat()} > snapshot {snap_dt.isoformat()}"
    return False, f"mtime {mtime.isoformat()} ≤ snapshot {snap_dt.isoformat()}"


def _handle_project(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    slug = item.get("slug", "")
    tasks_md = PROJECTS_DIR / slug / "tasks.md"
    if not tasks_md.exists():
        return None, "tasks_md_missing"
    snap_dt = _parse_iso(snapshot_ts)
    if not snap_dt:
        return None, "bad_snapshot_ts"
    mtime = datetime.fromtimestamp(tasks_md.stat().st_mtime)
    if mtime > snap_dt:
        return True, "tasks_md mtime > snapshot"
    return False, "tasks_md mtime ≤ snapshot"


def _handle_orphan(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Orphan = file moved/claimed (no longer at orphan path) within 72h.
    Heuristic: if file no longer exists at orphan path → acted (claimed). If still
    there → not acted.
    """
    path = item.get("path", "")
    if not path:
        return None, "no_path"
    full = Path(path) if Path(path).is_absolute() else VAULT / path
    if not full.exists():
        return True, "orphan_resolved (file moved/claimed)"
    return False, "orphan_still_present"


def _handle_yougile_item(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Check YouGile activity for tasks, chats, aitasks, stale_chats.

    Implementation strategy: for chat-based items, query /chats/<task_id>/messages,
    filter messages newer than snapshot_ts. Acted if any user message present.

    Limitation: requires YOUGILE_TOKEN. If absent → null with `no_token`.
    """
    if not TOKEN:
        return None, "no_yougile_token"
    task_id = item.get("task_id", "")
    if not task_id:
        return None, "no_task_id"
    snap_dt = _parse_iso(snapshot_ts)
    if not snap_dt:
        return None, "bad_snapshot_ts"
    user_id = "754510403"  # see memory: project_telegram_plugin.md / user paired ID
    url = f"{YOUGILE_API}/chats/{task_id}/messages?limit=20"
    try:
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        return None, f"http_error:{e.code}"
    except Exception as e:
        return None, f"yougile_api_error:{type(e).__name__}"

    msgs = data.get("content", []) if isinstance(data, dict) else data
    if not isinstance(msgs, list):
        return None, "unexpected_response_shape"

    snap_ms = int(snap_dt.timestamp() * 1000)
    for m in msgs:
        m_ts = m.get("id", 0)  # YouGile API quirk: msg.id == ms epoch
        if isinstance(m_ts, str):
            try:
                m_ts = int(m_ts)
            except Exception:
                continue
        if m_ts > snap_ms and m.get("fromUserId") == user_id:
            return True, f"user_msg_at_{m_ts}"
    return False, "no_user_msg_in_window"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--snapshot", help="ISO date of snapshot к process. Default: yesterday."
    )
    ap.add_argument(
        "--all", action="store_true", help="Process all unprocessed snapshots."
    )
    ap.add_argument("--dry-run", action="store_true", help="Print entries без writing.")
    args = ap.parse_args()

    if args.all:
        if not SNAPSHOTS_DIR.exists():
            print("[ACTION_DIFF_ERROR] no snapshots dir", file=sys.stderr)
            return 0
        total = 0
        for snap in sorted(SNAPSHOTS_DIR.glob("*.json")):
            d = snap.stem
            total += diff_snapshot(d, dry_run=args.dry_run)
        print(f"[action_diff] processed {total} new entries")
        return 0

    snap_date = args.snapshot or (date.today() - timedelta(days=1)).isoformat()
    new_count = diff_snapshot(snap_date, dry_run=args.dry_run)
    print(f"[action_diff] {snap_date}: {new_count} new entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
