#!/usr/bin/env python3
"""ai_tagged_handler.py — generate drafts for AI-tagged tasks.

Reads `.yougile_ai_tags.json` (populated by yougile_sync), generates per-subtag
draft files in `<vault>/40_Projects/<project>/drafts/`. User reviews via
`/post-draft <path>` skill — accept posts to YouGile, reject logs precision.

Subtags (mapped from YouGile sticker states in `ai_tag_map.json`):
- `remind` — short polite reminder for silent task
- `reply`  — structured response to last chat message
- `close`  — wrap-up + statement "закрываю" (action: close → /post-draft confirms heavier move)

CLI:
    py ai_tagged_handler.py [--limit N] [--no-ai] [--subtag remind|reply|close]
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
AI_TAG_CACHE_FILE = Path(__file__).parent / ".yougile_ai_tags.json"

MSG_HEADER_RE = re.compile(
    r"^\*\*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\s+—\s+([^*]+)\*\*\s*$",
    re.MULTILINE,
)


def slugify(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s.lower(), flags=re.UNICODE).strip()
    return re.sub(r"[\s_]+", "-", s)[:80] or "draft"


def load_ai_cache() -> dict:
    if not AI_TAG_CACHE_FILE.exists():
        return {}
    try:
        return json.loads(AI_TAG_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def find_chat_file(project: str, task_id: str, task_title: str) -> Path | None:
    chats_dir = PROJECTS / project / "chats"
    if not chats_dir.exists():
        return None
    slug = slugify(task_title)[:80]
    candidate = chats_dir / f"{slug}.md"
    if candidate.exists():
        return candidate
    for f in chats_dir.glob("*.md"):
        text = f.read_text(encoding="utf-8", errors="replace")
        if f"task_id: {task_id}" in text:
            return f
    return None


def extract_last_messages(chat_path: Path, count: int = 3) -> list[dict]:
    """Return last N messages as [{ts, author, text}, ...]."""
    text = chat_path.read_text(encoding="utf-8", errors="replace")
    messages: list[dict] = []
    matches = list(MSG_HEADER_RE.finditer(text))
    for i, m in enumerate(matches):
        body_start = m.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[body_start:body_end].strip()
        messages.append({"ts": m.group(1), "author": m.group(2).strip(), "text": body})
    return messages[-count:]


def days_since(iso_ts: str | None) -> int | None:
    if not iso_ts:
        return None
    try:
        return (datetime.now() - datetime.fromisoformat(iso_ts)).days
    except ValueError:
        return None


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
            timeout=45,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        text = result.stdout.strip()
        return text or None
    except Exception:
        return None


def gen_remind_text(
    task_title: str, days_silent: int | None, last_msgs: list[dict], use_ai: bool
) -> str:
    """AIDRAFT-02: short reminder with context."""
    if use_ai:
        ctx = ""
        if last_msgs:
            ctx = "\n\nКонтекст последних сообщений:\n" + "\n".join(
                f"- {m['ts']} ({m['author']}): {m['text'][:200]}" for m in last_msgs
            )
        days_part = f" (тишина {days_silent} дней)" if days_silent else ""
        prompt = (
            f'Сгенерируй короткое вежливое напоминание по задаче "{task_title}"{days_part}. '
            f"1-2 предложения, конкретное действие или вопрос. Только текст сообщения.{ctx}"
        )
        text = call_claude(prompt, "ai-tagged-remind")
        if text:
            return text
    days_part = f" — нет движений уже {days_silent} дней" if days_silent else ""
    return f'Привет! Задача "{task_title}"{days_part}. Что-то блокирует, или можем закрывать?'


def gen_reply_text(
    task_title: str, last_msgs: list[dict], use_ai: bool, kind: str = "reply"
) -> str:
    """AIDRAFT-03: structured response. Branches on `kind`:
    - "reply" (default): team-chat response, formal tone
    - "develop-idea": personal idea-board, develop the idea (zhiz)
    """
    if not last_msgs:
        return f'По задаче "{task_title}" — пока нет сообщений для ответа.'
    if use_ai:
        ctx = "\n".join(f"- {m['ts']} ({m['author']}): {m['text']}" for m in last_msgs)
        if kind == "develop-idea":
            prompt = (
                f'Идея/задача из personal idea-backlog: "{task_title}".\n\n'
                f"Содержимое чата (источники, ссылки, сама идея):\n{ctx}\n\n"
                f"Развей эту идею — НЕ ответ на чужое сообщение, а проработка для себя. Структурируй:\n"
                f"1) Что конкретно вынести из материала (3-5 пунктов с конкретикой)\n"
                f"2) Декомпозиция: какие конкретные next-steps?\n"
                f"3) Связи: с какими другими твоими проектами/идеями пересекается?\n"
                f"4) Сомнения/риски: что может не сработать или требует проверки?\n\n"
                f"Тон: личные заметки, не корпоративные. Конкретика > общие фразы. Без 'спасибо', 'материал в копилку', 'посмотрю как-нибудь'. "
                f"Если упоминаешь действие — указывай КАК и КОГДА. 6-12 предложений."
            )
        else:
            prompt = (
                f'Задача в YouGile: "{task_title}".\n\nПоследние сообщения в чате:\n{ctx}\n\n'
                f"Сгенерируй ответ на последнее сообщение от лица владельца задачи. "
                f"Деловой тон, по существу, 1-3 предложения. Только текст ответа."
            )
        text = call_claude(prompt, f"ai-tagged-reply-{kind}")
        if text:
            return text
    return f'По задаче "{task_title}" — нужна проработка контекста из чата.'


def gen_close_text(
    task_title: str, last_msgs: list[dict], use_ai: bool, kind: str = "reply"
) -> str:
    """AIDRAFT-04: closing summary + statement. Branches on `kind`."""
    if use_ai:
        ctx = ""
        if last_msgs:
            ctx = "\n\nИстория задачи (последние сообщения):\n" + "\n".join(
                f"- {m['ts']} ({m['author']}): {m['text'][:200]}" for m in last_msgs
            )
        if kind == "develop-idea":
            prompt = (
                f'Идея/задача из personal idea-backlog: "{task_title}". Закрываю — выношу инсайт + закрываю thread.{ctx}\n\n'
                f"Сгенерируй closing note для personal idea-board:\n"
                f"1) Что вынес из этой идеи (1-3 пункта конкретно — не 'материал собран' а реальные insights/decisions)\n"
                f"2) Почему закрываю (сделано / отложено / неактуально / переехало в X)\n"
                f"3) Если идея ещё имеет жизнь — куда она переходит (другая задача, проект, заметка)\n\n"
                f"Тон: личные заметки, конкретика. 3-6 предложений. Без 'отработана', 'если что-то осталось'."
            )
        else:
            prompt = (
                f'Задача в YouGile: "{task_title}". Закрываю.{ctx}\n\n'
                f"Сгенерируй короткое closing message: 1) что сделано (1 предложение), "
                f'2) явное "закрываю". 2-3 предложения суммарно. Только текст.'
            )
        text = call_claude(prompt, f"ai-tagged-close-{kind}")
        if text:
            return text
    return f'Закрываю "{task_title}".'


def draft_filename(subtag: str, task_title: str) -> str:
    slug = slugify(task_title)
    return f"{slug}-{subtag}.md"


def write_draft(
    entry: dict, subtag: str, use_ai: bool, tag_map: dict | None = None
) -> Path | None:
    """AIDRAFT-01: один draft per task (idempotent)."""
    project = entry["project"]
    task_id = entry["task_id"]
    task_title = entry.get("task_title", task_id[:8])
    project_dir = PROJECTS / project
    drafts_dir = project_dir / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    out_path = drafts_dir / draft_filename(subtag, task_title)
    if out_path.exists():
        return None  # idempotent: skip if draft already exists

    # Resolve template kind based on board/project (v2.1+ board-aware)
    if tag_map is None:
        cache_path = Path(__file__).parent / "ai_tag_map.json"
        try:
            tag_map = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            tag_map = {}
    kind = tag_map.get("board_template_kind", {}).get(project) or tag_map.get(
        "default_template_kind", "reply"
    )

    chat_path = find_chat_file(project, task_id, task_title)
    last_msgs = extract_last_messages(chat_path) if chat_path else []
    silent_days = None
    if last_msgs:
        try:
            last_ts = datetime.fromisoformat(last_msgs[-1]["ts"])
            silent_days = (datetime.now() - last_ts).days
        except ValueError:
            silent_days = None

    if subtag == "remind":
        text = gen_remind_text(task_title, silent_days, last_msgs, use_ai)
        action = "post"
    elif subtag == "reply":
        text = gen_reply_text(task_title, last_msgs, use_ai, kind=kind)
        action = "post"
    elif subtag == "close":
        text = gen_close_text(task_title, last_msgs, use_ai, kind=kind)
        action = "close"
    elif subtag == "archive":
        # AIARCH (v2.2 Phase 19): silent archive — minimal text, /post-draft skips chat comment
        text = f'Архивирую "{task_title}". Без сообщения в чат.'
        action = "archive"
    elif subtag == "execute":
        # AIEXEC (v2.2 Phase 18): autonomous execution — body будет augmented via execution_planner.py
        # Phase 17 stub: пишет placeholder. Phase 18 заменит на полный execution plan.
        text = (
            f'# Execute task "{task_title}"\n\n'
            f"_Phase 17 stub. Phase 18 fills с execution plan via execution_planner.py._\n\n"
            f"## Execution Plan\n_TBD_\n\n"
            f"## Scope changes\n_TBD_\n\n"
            f"## Cost estimate\n_TBD_\n\n"
            f"## Rollback path\n_TBD_"
        )
        action = "execute"
    else:
        return None

    body = (
        f"---\n"
        f"type: ai-tagged-draft\n"
        f"subtag: {subtag}\n"
        f"action: {action}\n"
        f"project: {project}\n"
        f"task_id: {task_id}\n"
        f"task_title: {task_title}\n"
        f"created: {datetime.now().isoformat(timespec='seconds')}\n"
        f"posted: false\n"
        f"---\n\n"
        f"{text}\n"
    )
    out_path.write_text(body, encoding="utf-8")
    return out_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--limit", type=int, default=5, help="Max drafts per run (cost guard)"
    )
    ap.add_argument(
        "--no-ai", action="store_true", help="Use template text, no claude -p"
    )
    ap.add_argument(
        "--subtag",
        choices=["remind", "reply", "close", "archive", "execute"],
        help="Filter by subtag",
    )
    args = ap.parse_args()

    cache = load_ai_cache()
    entries = list(cache.values())
    if args.subtag:
        entries = [e for e in entries if e.get("ai_tag") == args.subtag]
    print(f"AI-tagged tasks: {len(entries)}")

    created = 0
    skipped = 0
    for e in entries[: args.limit]:
        subtag = e.get("ai_tag")
        if not subtag:
            continue
        out = write_draft(e, subtag, use_ai=not args.no_ai)
        if out:
            rel = out.relative_to(VAULT) if out.is_relative_to(VAULT) else out
            print(f"  draft [{subtag}]: {rel}")
            created += 1
        else:
            skipped += 1
    print(f"\n{created} drafts created, {skipped} skipped (already exist).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
