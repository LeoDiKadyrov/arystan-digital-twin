#!/usr/bin/env python3
"""draft_generator.py — generate reminder drafts for stale tasks.

For each stale chat (>14d silent), creates a draft markdown file at
`<vault>/40_Projects/<project>/drafts/<task-slug>-reminder.md` for human review.

User reviews → invokes /post-draft skill to send via YouGile API.

CLI:
    py draft_generator.py [--limit N] [--no-ai]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
PROJECTS = VAULT / "40_Projects"

MSG_HEADER_RE = re.compile(r"^\*\*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\s+—\s+([^*]+)\*\*\s*$", re.MULTILINE)


def slugify(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s.lower(), flags=re.UNICODE).strip()
    return re.sub(r"[\s_]+", "-", s)[:80] or "draft"


def parse_chat_meta(chat_path: Path) -> dict:
    text = chat_path.read_text(encoding="utf-8", errors="replace")
    meta = {}
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end > 0:
            for line in text[4:end].splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    meta[k.strip()] = v.strip()
    last_ts = None
    for m in MSG_HEADER_RE.finditer(text):
        try:
            ts = datetime.fromisoformat(m.group(1))
            if last_ts is None or ts > last_ts:
                last_ts = ts
        except ValueError:
            continue
    meta["last_ts"] = last_ts
    return meta


def gen_draft_text(task_title: str, days_silent: int, use_ai: bool = False) -> str:
    if use_ai:
        prompt = (
            f'Сгенерируй короткий вежливый reminder по задаче "{task_title}" '
            f'(нет активности {days_silent} дней). 1-2 предложения, без воды, '
            f'предлагай конкретное действие или вопрос. Только текст сообщения, без markdown.'
        )
        try:
            from cost_ledger import log_call
            log_call("draft-reminder", prompt, project="second_brain")
        except Exception:
            pass
        try:
            result = subprocess.run(
                ["claude", "-p", prompt],
                capture_output=True, text=True, timeout=30,
                encoding="utf-8", stdin=subprocess.DEVNULL,
            )
            text = result.stdout.strip()
            if text:
                return text
        except Exception:
            pass
    return f"Привет! Задача \"{task_title}\" — нет движений уже {days_silent} дней. Что-то блокирует, или можем закрывать?"


def find_stale_chats(stale_days: int = 14) -> list[dict]:
    cutoff = datetime.now()
    out = []
    for chat_file in sorted(PROJECTS.glob("*/chats/*.md")):
        if chat_file.parent.parent.name == "_debug":
            continue
        meta = parse_chat_meta(chat_file)
        last_ts = meta.get("last_ts")
        if not last_ts or (cutoff - last_ts).days < stale_days:
            continue
        out.append({
            "project": chat_file.parent.parent.name,
            "task_id": meta.get("task_id", ""),
            "task_title": meta.get("task_title", chat_file.stem),
            "chat_path": chat_file,
            "days_silent": (cutoff - last_ts).days,
        })
    out.sort(key=lambda x: -x["days_silent"])
    return out


def write_draft(stale: dict, use_ai: bool) -> Path | None:
    project_dir = PROJECTS / stale["project"]
    drafts_dir = project_dir / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(stale["task_title"])
    out_path = drafts_dir / f"{slug}-reminder.md"
    if out_path.exists():
        return None  # already drafted
    text = gen_draft_text(stale["task_title"], stale["days_silent"], use_ai=use_ai)
    body = (
        f"---\n"
        f"type: draft-reminder\n"
        f"project: {stale['project']}\n"
        f"task_id: {stale['task_id']}\n"
        f"task_title: {stale['task_title']}\n"
        f"days_silent: {stale['days_silent']}\n"
        f"created: {datetime.now().isoformat(timespec='seconds')}\n"
        f"posted: false\n"
        f"---\n\n"
        f"{text}\n"
    )
    out_path.write_text(body, encoding="utf-8")
    return out_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5, help="Max drafts per run (cost guard)")
    ap.add_argument("--no-ai", action="store_true", help="Use template text, no claude -p")
    ap.add_argument("--stale-days", type=int, default=30, help="Threshold for stale (default 30)")
    args = ap.parse_args()

    stale = find_stale_chats(args.stale_days)
    print(f"Found {len(stale)} stale chats (>{args.stale_days}d).")
    created = 0
    for s in stale[:args.limit]:
        out = write_draft(s, use_ai=not args.no_ai)
        if out:
            print(f"  draft: {out.relative_to(VAULT) if out.is_relative_to(VAULT) else out}")
            created += 1
    print(f"\n{created} drafts created.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
