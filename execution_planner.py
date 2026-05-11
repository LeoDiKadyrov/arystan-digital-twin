#!/usr/bin/env python3
"""execution_planner.py — generate execution plans for AI:execute drafts.

Reads ai-tagged-draft с `subtag: execute`, генерит detailed execution plan
appended ниже body. Plan содержит 4 sub-sections (Steps / Scope / Cost / Rollback).

User reviews plan → /post-draft skill → approve → executor.py runs.

CLI:
    py execution_planner.py [--limit N] [--no-ai] [--task-id <id>]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
PROJECTS = VAULT / "40_Projects"

PLAN_HEADER = "## Execution Plan (auto-generated)"


def load_draft(path: Path) -> tuple[dict, str]:
    """Parse frontmatter + body from draft file. Returns (frontmatter_dict, body_str)."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    fm_text = text[4:end]
    body = text[end + 5 :]
    fm: dict = {}
    for line in fm_text.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fm[k.strip()] = v.strip()
    return fm, body


def already_planned(body: str) -> bool:
    """Check if Execution Plan section already exists в body."""
    return PLAN_HEADER in body


def call_claude(prompt: str, kind: str) -> str | None:
    try:
        from cost_ledger import log_call

        log_call(kind, prompt, project="second_brain")
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["claude", "-p", prompt],
            capture_output=True,
            text=True,
            timeout=90,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        text = result.stdout.strip()
        return text or None
    except Exception:
        return None


def gen_execution_plan(task_title: str, body: str, use_ai: bool) -> str:
    """Generate execution plan section. AI mode reads draft body as input.

    Returns markdown string starting с PLAN_HEADER.
    """
    if not use_ai:
        return (
            f"{PLAN_HEADER}\n\n"
            f"### Steps\n"
            f"1. _TBD — manual fill-in_\n\n"
            f"### Scope changes\n"
            f"- Files touched: _TBD_\n"
            f"- APIs called: _TBD_\n"
            f"- YouGile actions: _TBD_\n\n"
            f"### Cost estimate\n"
            f"- claude -p tokens: _TBD_\n"
            f"- Time: _TBD_\n"
            f"- Money: _TBD_\n\n"
            f"### Rollback path\n"
            f"_TBD_\n"
        )

    prompt = (
        f'Задача: "{task_title}"\n\n'
        f"Контекст / draft с идеями:\n{body[:3000]}\n\n"
        f"Сгенерируй детальный execution plan для autonomous agent. ОБЯЗАТЕЛЬНО используй EXACTLY такую структуру (4 sections):\n\n"
        f"### Steps\n"
        f"_Numbered steps (5-10), каждый = atomic action_. Format: `1. [SCOPE] Action description`. SCOPE ∈ {{vault, git, api, yougile}}.\n\n"
        f"### Scope changes\n"
        f"- Files touched: список paths которые будут изменены\n"
        f"- APIs called: список endpoints или libraries\n"
        f"- YouGile actions: posts comments / move column / etc.\n\n"
        f"### Cost estimate\n"
        f"- claude -p tokens: примерно X токенов на K calls\n"
        f"- Time: X-Y минут wall-clock\n"
        f"- Money: X₽ если applicable\n\n"
        f"### Rollback path\n"
        f"Конкретные команды/действия для отката если что-то пошло не так.\n\n"
        f"Тон: technical, concrete. Не давай abstract steps типа 'analyze' — давай action steps типа 'run X', 'create file Y', 'POST to Z'."
    )
    text = call_claude(prompt, "ai-tagged-execute-plan")
    if not text:
        return gen_execution_plan(task_title, body, use_ai=False)
    return f"{PLAN_HEADER}\n\n{text}\n"


def append_plan(path: Path, use_ai: bool) -> bool:
    """Append execution plan to draft. Returns True если plan was appended, False если skipped."""
    fm, body = load_draft(path)
    if fm.get("subtag") != "execute":
        return False
    if already_planned(body):
        return False
    task_title = fm.get("task_title", path.stem)
    plan = gen_execution_plan(task_title, body, use_ai)

    # Reconstruct draft с appended plan
    fm_lines = ["---"] + [f"{k}: {v}" for k, v in fm.items()] + ["---", ""]
    new_text = "\n".join(fm_lines) + body.rstrip() + "\n\n" + plan
    path.write_text(new_text, encoding="utf-8")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5, help="Max plans per run")
    ap.add_argument("--no-ai", action="store_true", help="Use template, no claude -p")
    ap.add_argument("--task-id", help="Process only specific task_id")
    args = ap.parse_args()

    drafts = list(PROJECTS.glob("*/drafts/*-execute.md"))
    if args.task_id:
        drafts = [
            d for d in drafts if args.task_id in load_draft(d)[0].get("task_id", "")
        ]

    print(f"Found {len(drafts)} execute-drafts.")
    planned = 0
    skipped = 0
    for d in drafts[: args.limit]:
        if append_plan(d, use_ai=not args.no_ai):
            try:
                rel = d.relative_to(VAULT)
            except ValueError:
                rel = d
            print(f"  planned: {rel}")
            planned += 1
        else:
            skipped += 1
    print(f"\n{planned} planned, {skipped} skipped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
