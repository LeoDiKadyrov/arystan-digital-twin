#!/usr/bin/env python3
"""orphan_aggregator.py — find unclaimed artifacts.

Logic:
1. Read ~/.claude/orphan-artifacts.jsonl
2. Concatenate all <repo>/<subdir>/PROJECT.md content
3. For each ledger entry: if path appears in project_md_blob → mark claimed=true
4. Remaining unclaimed AND age >24h → orphan list

CLI:
    py orphan_aggregator.py [--reconcile] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

LEDGER = Path.home() / ".claude" / "orphan-artifacts.jsonl"
REPO_ROOT = Path(r"C:\Users\Leo\Desktop\Claude_experiments")
ORPHAN_AGE_HOURS = 24


def read_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    entries = []
    for line in LEDGER.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except Exception:
            continue
    return entries


def write_ledger(entries: list[dict]) -> None:
    LEDGER.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n",
        encoding="utf-8",
    )


def collect_project_md_blob(repo: Path) -> str:
    parts = []
    for ledger in repo.glob("*/PROJECT.md"):
        try:
            parts.append(ledger.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            pass
    blob = "\n".join(parts)
    return blob.replace("\\", "/").lower()


def is_claimed_in_project_md(path: str, blob: str) -> bool:
    norm = path.replace("\\", "/").lower()
    if norm in blob:
        return True
    name = norm.rsplit("/", 1)[-1]
    return f"`{name}`" in blob or f" {name} " in blob


def is_within_project_dir(path: str, repo: Path) -> bool:
    """Auto-claim files inside a project dir (project owns them implicitly)."""
    norm = path.replace("\\", "/").lower()
    repo_str = str(repo).replace("\\", "/").lower()
    if not norm.startswith(repo_str + "/"):
        return False
    rel = norm[len(repo_str) + 1:]
    if "/" not in rel:
        return False
    project_slug = rel.split("/", 1)[0]
    return (repo / project_slug / "PROJECT.md").exists()


def suggest_project(entry: dict, known_slugs: list[str]) -> str | None:
    cwd = (entry.get("cwd") or "").replace("\\", "/").lower()
    path = (entry.get("path") or "").replace("\\", "/").lower()
    for slug in known_slugs:
        s = slug.lower()
        if s in cwd or s in path:
            return slug
    return None


def find_orphans(reconcile: bool = False) -> list[dict]:
    entries = read_ledger()
    if not entries:
        return []
    blob = collect_project_md_blob(REPO_ROOT)
    known_slugs = [d.name for d in REPO_ROOT.iterdir() if d.is_dir() and (d / "PROJECT.md").exists()]
    cutoff = datetime.now() - timedelta(hours=ORPHAN_AGE_HOURS)
    orphans = []
    changed = False
    for e in entries:
        if e.get("claimed"):
            continue
        path = e.get("path", "")
        if is_within_project_dir(path, REPO_ROOT) or is_claimed_in_project_md(path, blob):
            e["claimed"] = True
            changed = True
            continue
        try:
            ts = datetime.fromisoformat(e["ts"])
        except (KeyError, ValueError):
            continue
        if ts > cutoff:
            continue
        orphans.append({**e, "suggested_project": suggest_project(e, known_slugs)})
    if reconcile and changed:
        write_ledger(entries)
    return orphans


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reconcile", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    orphans = find_orphans(reconcile=args.reconcile)
    if args.json:
        print(json.dumps(orphans, ensure_ascii=False, indent=2))
        return 0

    if not orphans:
        print("No orphan artifacts.")
        return 0
    print(f"Found {len(orphans)} orphan(s):")
    for o in orphans:
        sp = o.get("suggested_project") or "?"
        print(f"  {o['path']} (suggest: {sp}) — {o['ts']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
