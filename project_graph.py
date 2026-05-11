#!/usr/bin/env python3
"""project_graph.py — build domain × project graph from PROJECT.md ledgers.

Output: D:/Obsidian/opacity/90_Meta/project-graph.md

CLI:
    py project_graph.py
"""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(r"C:\Users\Leo\Desktop\Claude_experiments")
OBSIDIAN_PROJECTS = Path(r"D:\Obsidian\opacity\40_Projects")
OUTPUT = Path(r"D:\Obsidian\opacity\90_Meta\project-graph.md")

_SKIP_DIRS = {"DEPRECATED", "for_analysis", "zhiz", "_debug", "ESSENTIALS"}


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


def extract_what(text: str, max_chars: int = 1000) -> str:
    """Extract full ## What section, capped at max_chars. Multi-paragraph allowed."""
    m = re.search(r"##\s+What\s*\n+(.+?)(?=\n##|\Z)", text, re.DOTALL)
    if not m:
        return ""
    body = m.group(1).strip()
    return body[:max_chars]


_BOILERPLATE_RE = re.compile(
    r"^(?:This file provides guidance to Claude Code|This document|# CLAUDE\.md|---).*",
    re.IGNORECASE,
)


def _is_useful_paragraph(p: str) -> bool:
    """Reject CLAUDE.md boilerplate, fenced code, HTML, and AI instructions."""
    p = p.strip()
    if not p or len(p) < 60:
        return False
    if p.startswith(("```", "<", "|", "$ ", "# ")):
        return False
    if _BOILERPLATE_RE.match(p):
        return False
    # Skip "Identity / You are / Ты НЕ" instruction blocks
    if re.match(
        r"^(?:You\s+(?:are|do not|NEVER)|Ты\s+(?:НЕ|не отвечаешь)|Identity)\b",
        p,
        re.IGNORECASE,
    ):
        return False
    return True


def extract_first_section_from_claude(text: str, max_chars: int = 800) -> str:
    """Fallback for projects without PROJECT.md — find first useful prose paragraph
    in CLAUDE.md, skipping boilerplate, code blocks, HTML, and AI-instruction blocks.
    Prefers content under headings like '## What', '## Project Purpose', '## Architecture'."""
    # strip frontmatter
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end > 0:
            text = text[end + 5 :]

    # Pass 1: prefer explicit description headings if present
    for heading in (
        r"##\s+What\b",
        r"##\s+Project\s+Purpose\b",
        r"##\s+Architecture\b",
        r"##\s+Overview\b",
        r"##\s+About\b",
    ):
        m = re.search(
            heading + r".*?\n+(.+?)(?=\n#{1,3}\s|\Z)", text, re.DOTALL | re.IGNORECASE
        )
        if m:
            for para in m.group(1).split("\n\n"):
                if _is_useful_paragraph(para):
                    return para.strip()[:max_chars]

    # Pass 2: scan all paragraphs in document, return first useful one
    for para in text.split("\n\n"):
        if _is_useful_paragraph(para):
            return para.strip()[:max_chars]

    return ""


def collect_projects() -> list[dict]:
    projects = []
    seen_dirs: set[str] = set()

    def _ingest_ledger(ledger: Path) -> None:
        d = ledger.parent
        if d.name.startswith(".") or d.name in _SKIP_DIRS:
            return
        try:
            text = ledger.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return
        fm = parse_frontmatter(text)
        seen_dirs.add(d.name)
        projects.append(
            {
                "project": fm.get("project", d.name),
                "domain": fm.get("domain", "?"),
                "status": fm.get("status", "?"),
                "what": extract_what(text),
                "source": "PROJECT.md",
            }
        )

    # Pass 1: PROJECT.md ledgers from all scan roots
    for root in (REPO_ROOT, OBSIDIAN_PROJECTS):
        if root.exists():
            for ledger in root.glob("*/PROJECT.md"):
                _ingest_ledger(ledger)

    # Pass 2: projects with CLAUDE.md but no PROJECT.md (fallback, REPO_ROOT only)
    for claude_md in REPO_ROOT.glob("*/CLAUDE.md"):
        d = claude_md.parent
        if d.name.startswith(".") or d.name in seen_dirs or d.name in _SKIP_DIRS:
            continue
        try:
            text = claude_md.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        what = extract_first_section_from_claude(text)
        if not what:
            continue
        projects.append(
            {
                "project": d.name,
                "domain": "?",
                "status": "active",  # presence of CLAUDE.md implies active
                "what": what,
                "source": "CLAUDE.md",
            }
        )
    return projects


def build_markdown(projects: list[dict]) -> str:
    by_domain: dict[str, list[dict]] = {}
    for p in projects:
        by_domain.setdefault(p["domain"], []).append(p)

    lines = [
        "---",
        "type: meta",
        f"updated: {date.today().isoformat()}",
        "auto_generated: true",
        "---",
        "# Project Graph",
        "",
        f"Auto-generated from PROJECT.md ledgers in `Claude_experiments/`. {len(projects)} projects across {len(by_domain)} domains.",
        "",
    ]

    for domain in sorted(by_domain.keys()):
        members = by_domain[domain]
        lines.append(f"## {domain} ({len(members)} projects)")
        lines.append("")
        for p in members:
            status_icon = {
                "active": "▶",
                "dormant": "💤",
                "archived": "📦",
                "experiment": "🧪",
            }.get(p["status"], "•")
            what_text = p["what"] if p["what"] else "TODO: what"
            # Indent multi-line `what` so Markdown bullet stays intact
            what_indented = what_text.replace("\n", "\n  ")
            lines.append(f"- {status_icon} **{p['project']}** — {what_indented}")
        lines.append("")
        if len(members) >= 2:
            lines.append(
                f"_Cross-pollinate candidates within `{domain}`:_ "
                + ", ".join(p["project"] for p in members)
            )
            lines.append("")

    lines.append("## All projects (alphabetical)")
    lines.append("")
    for p in sorted(projects, key=lambda x: x["project"]):
        lines.append(f"- `{p['project']}` ({p['domain']}, {p['status']})")
    lines.append("")

    return "\n".join(lines)


def main() -> int:
    projects = collect_projects()
    md = build_markdown(projects)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(md, encoding="utf-8")
    print(f"✓ Written: {OUTPUT} ({len(projects)} projects)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
