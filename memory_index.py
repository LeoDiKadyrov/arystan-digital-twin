#!/usr/bin/env python3
"""memory_index.py — federated index of memories across all projects.

Scans ~/.claude/projects/*/memory/*.md, parses frontmatter (name, description, type),
writes to ~/.claude/memory-index.jsonl. Used by /recall skill для cross-project search.

CLI:
    py memory_index.py rebuild        # regenerate index
    py memory_index.py search <query> # text search
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECTS_DIR = Path.home() / ".claude" / "projects"
INDEX = Path.home() / ".claude" / "memory-index.jsonl"


def parse_frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}
    out = {}
    for line in text[4:end].splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition(":")
            out[k.strip()] = v.strip()
    return out


def rebuild_index() -> int:
    entries = []
    for project_dir in sorted(PROJECTS_DIR.iterdir()):
        if not project_dir.is_dir():
            continue
        memory_dir = project_dir / "memory"
        if not memory_dir.exists():
            continue
        for f in sorted(memory_dir.glob("*.md")):
            if f.name == "MEMORY.md":
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            fm = parse_frontmatter(text)
            entries.append({
                "project": project_dir.name,
                "file": str(f),
                "name": fm.get("name", f.stem),
                "description": fm.get("description", ""),
                "type": fm.get("type", "unknown"),
            })
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n",
        encoding="utf-8",
    )
    return len(entries)


def read_index() -> list[dict]:
    if not INDEX.exists():
        return []
    out = []
    for line in INDEX.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def search(query: str) -> list[dict]:
    q = query.lower()
    out = []
    for e in read_index():
        haystack = " ".join([
            e.get("name", ""),
            e.get("description", ""),
            e.get("project", ""),
            e.get("type", ""),
        ]).lower()
        if q in haystack:
            out.append(e)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rebuild")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.cmd == "rebuild":
        n = rebuild_index()
        print(f"Indexed {n} memory entries → {INDEX}")
        return 0
    if args.cmd == "search":
        results = search(args.query)
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 0
        if not results:
            print(f"No memories match '{args.query}'")
            return 1
        print(f"Found {len(results)} match(es):")
        for r in results:
            print(f"  [{r['project']}] {r['name']} ({r['type']})")
            print(f"    {r['description'][:120]}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
