#!/usr/bin/env python3
"""
briefing.py — Daily context briefing generator for second brain.

Reads: YouGile tasks, recent Inbox notes, recent Evergreen notes.
Writes: D:\\Obsidian\\opacity\\daily-briefing.md

Usage:
    python briefing.py              # generate briefing
    python briefing.py --no-ai     # skip claude -p cross-signals (fast)
    python briefing.py --days 3    # look back N days for new notes (default 7)
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _briefing_id(item_type: str, **kwargs) -> str:
    """Generate stable ID для briefing item.

    See spec docs/superpowers/specs/2026-05-09-v3-briefing-self-eval-design.md
    section "Item ID schema" for the format per type.
    """
    if item_type == "yougile_task":
        return f"yougile:{kwargs['task_id']}"
    if item_type == "chat":
        return f"chat:{kwargs['task_id']}"
    if item_type == "inbox_note":
        return f"note:{kwargs['path']}"
    if item_type == "evergreen_note":
        return f"evergreen:{kwargs['path']}"
    if item_type == "aitask":
        return f"aitask:{kwargs['task_id']}:{kwargs['subtag']}"
    if item_type == "cross_signal":
        h = hashlib.sha256(kwargs["content"].encode("utf-8")).hexdigest()[:12]
        return f"xsig:{h}"
    if item_type == "project":
        return f"project:{kwargs['slug']}"
    if item_type == "stale_chat":
        return f"stalechat:{kwargs['task_id']}"
    if item_type == "orphan":
        return f"orphan:{kwargs['path']}"
    raise ValueError(f"unknown briefing item_type: {item_type}")


VAULT = Path(r"D:\Obsidian\opacity")
INBOX = VAULT / "00_Inbox"
EVERGREEN = VAULT / "20_Evergreen"
PROJECTS = VAULT / "40_Projects"
OUTPUT = VAULT / "daily-briefing.md"
CYBERNETIC_DIR = VAULT / ".cybernetic"
SNAPSHOTS_DIR = CYBERNETIC_DIR / "briefing-snapshots"
WEIGHTS_FILE = CYBERNETIC_DIR / "briefing-weights.json"
REPO_ROOT = Path(r"C:\Users\Leo\Desktop\Claude_experiments")

WEIGHTS_STALE_HOURS = 48

SECTION_COLLAPSED_BELOW = 0.30
SECTION_EXPANDED_ABOVE = 0.60
DEFAULT_SECTION_RATE = 0.5


def load_weights() -> dict:
    """Read briefing-weights.json. Return uniform/cold-start dict if missing/stale."""
    cold_default = {
        "sections": {},
        "item_types": {},
        "cold_start": True,
        "total_samples": 0,
    }
    if not WEIGHTS_FILE.exists():
        return cold_default
    try:
        age_hours = (datetime.now().timestamp() - WEIGHTS_FILE.stat().st_mtime) / 3600
        if age_hours > WEIGHTS_STALE_HOURS:
            return cold_default
        return json.loads(WEIGHTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return cold_default


def _section_render_decision(rate: float) -> str:
    """rate -> 'collapsed' | 'normal' | 'expanded'."""
    if rate < SECTION_COLLAPSED_BELOW:
        return "collapsed"
    if rate > SECTION_EXPANDED_ABOVE:
        return "expanded"
    return "normal"


def _apply_section_render(
    items: list, formatted: str, weights: dict, section_key: str
) -> str:
    """Apply collapse/expand based on weights['sections'][section_key]."""
    if weights.get("cold_start"):
        return formatted
    rate = weights.get("sections", {}).get(section_key, DEFAULT_SECTION_RATE)
    decision = _section_render_decision(rate)
    if decision == "collapsed":
        lines = formatted.split("\n")
        if len(lines) > 8:
            preview = "\n".join(lines[:8])
            return f"{preview}\n  _… ещё {len(lines) - 8} строк (section action-rate {rate:.0%}, collapsed)._"
    return formatted


CHRONOTYPE = """
| Время | Энергия | Использование |
|-|-|-|
| 07:00–08:30 | 🔥 высокая | глубокая работа |
| 09:00–10:00 | 😐 яма | митинги |
| 11:00–12:00 | 🔥 высокая | если нет митингов |
| 14:00–17:00 | 😐 яма | тренировка (15:30–17:00) |
| 19:00–21:00 | 🔥 PRIME | сайд-проекты |
""".strip()


# ── Tasks ──────────────────────────────────────────────────────────────────────


def load_open_tasks(projects_dir: Path) -> dict[str, list[str]]:
    """Read all tasks.md files, extract unchecked tasks."""
    result = {}
    for tasks_file in sorted(projects_dir.glob("*/tasks.md")):
        project = tasks_file.parent.name
        lines = tasks_file.read_text(encoding="utf-8", errors="replace").splitlines()
        open_tasks = [
            re.sub(r"- \[ \] ", "", l).split("<!--")[0].strip()
            for l in lines
            if re.match(r"- \[ \]", l)
        ]
        if open_tasks:
            result[project] = open_tasks
    return result


def format_tasks_section(tasks: dict[str, list[str]]) -> str:
    if not tasks:
        return "_Нет открытых задач._"
    lines = []
    for project, items in tasks.items():
        total = len(items)
        preview = items[:5]
        lines.append(f"**{project}** ({total} открытых)")
        for t in preview:
            lines.append(f"  - {t}")
        if total > 5:
            lines.append(f"  - … ещё {total - 5}")
        lines.append("")
    return "\n".join(lines).strip()


def enumerate_tasks_items(tasks: dict[str, list[str]]) -> list[dict]:
    """Returns flat list of task items с IDs for snapshot."""
    out = []
    for project, items in tasks.items():
        for t in items:
            # Hash project+title як faux-task_id (no YouGile UUID at this layer).
            # Title edits → new ID. action_diff returns null для unknown UUID.
            tid = hashlib.sha256(f"{project}|{t}".encode("utf-8")).hexdigest()[:12]
            out.append(
                {
                    "id": _briefing_id("yougile_task", task_id=tid),
                    "section": "tasks",
                    "type": "yougile_task",
                    "title": t[:120],
                    "project": project,
                }
            )
    return out


# ── Inbox ──────────────────────────────────────────────────────────────────────


def recent_inbox(inbox_dir: Path, days: int) -> list[Path]:
    cutoff = datetime.now() - timedelta(days=days)
    files = []
    if inbox_dir.exists():
        for f in sorted(
            inbox_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            if datetime.fromtimestamp(f.stat().st_mtime) >= cutoff:
                files.append(f)
    return files


def format_inbox_section(files: list[Path]) -> str:
    if not files:
        return "_Нет новых сессий за период._"
    lines = []
    for f in files[:7]:
        mtime = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d")
        lines.append(f"- [[{f.stem}]] ({mtime})")
    return "\n".join(lines)


# Path-based items (inbox/evergreen/orphan/project) omit "title" field by design —
# path/slug is the human-readable identifier; no separate title needed per spec.
def enumerate_inbox_items(files: list[Path]) -> list[dict]:
    out = []
    for f in files:
        rel = str(f.relative_to(VAULT))
        out.append(
            {
                "id": _briefing_id("inbox_note", path=rel),
                "section": "inbox",
                "type": "inbox_note",
                "path": rel,
            }
        )
    return out


# ── Evergreen ──────────────────────────────────────────────────────────────────


def recent_evergreen(evergreen_dir: Path, days: int) -> list[Path]:
    cutoff = datetime.now() - timedelta(days=days)
    files = []
    if evergreen_dir.exists():
        for f in sorted(
            evergreen_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            if datetime.fromtimestamp(f.stat().st_mtime) >= cutoff:
                files.append(f)
    return files


def format_evergreen_section(files: list[Path]) -> str:
    if not files:
        return "_Нет новых заметок за период._"
    lines = []
    for f in files[:10]:
        lines.append(f"- [[{f.stem}]]")
    if len(files) > 10:
        lines.append(f"- … ещё {len(files) - 10}")
    return "\n".join(lines)


def enumerate_evergreen_items(files: list[Path]) -> list[dict]:
    out = []
    for f in files:
        rel = str(f.relative_to(VAULT))
        out.append(
            {
                "id": _briefing_id("evergreen_note", path=rel),
                "section": "evergreen",
                "type": "evergreen_note",
                "path": rel,
            }
        )
    return out


# ── Chats (yougile sync) ───────────────────────────────────────────────────────

CHATS_GLOB = "*/chats/*.md"
MSG_HEADER_RE = re.compile(
    r"^\*\*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\s+—\s+([^*]+)\*\*\s*$", re.MULTILINE
)


def scan_active_chats(projects_dir: Path, days: int) -> list[dict]:
    """Scan 40_Projects/*/chats/*.md. Return active chats (msg ts > now - days)."""
    cutoff = datetime.now() - timedelta(days=days)
    results = []
    for chat_file in sorted(projects_dir.glob(CHATS_GLOB)):
        try:
            text = chat_file.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        meta = {}
        if text.startswith("---\n"):
            end = text.find("\n---\n", 4)
            if end > 0:
                for line in text[4:end].splitlines():
                    if ":" in line:
                        k, _, v = line.partition(":")
                        meta[k.strip()] = v.strip()
                text = text[end + 5 :]
        new_msgs = []
        last_ts = None
        for m in MSG_HEADER_RE.finditer(text):
            ts_str = m.group(1)
            try:
                ts = datetime.fromisoformat(ts_str)
            except ValueError:
                continue
            if last_ts is None or ts > last_ts:
                last_ts = ts
            if ts > cutoff:
                new_msgs.append((ts, m.start()))
        if not new_msgs:
            continue
        last_pos = new_msgs[-1][1]
        excerpt_block = text[last_pos:].split("\n\n", 2)
        excerpt = excerpt_block[1].strip() if len(excerpt_block) > 1 else ""
        excerpt = excerpt[:300]
        project = chat_file.parent.parent.name
        results.append(
            {
                "project": project,
                "task_title": meta.get("task_title", chat_file.stem),
                "task_id": meta.get("task_id", ""),
                "chat_path": chat_file,
                "new_msg_count": len(new_msgs),
                "last_ts": last_ts,
                "excerpt": excerpt,
            }
        )
    results.sort(
        key=lambda r: (r["new_msg_count"], r["last_ts"] or datetime.min), reverse=True
    )
    return results


def scan_stale_chats(projects_dir: Path, stale_days: int = 14) -> list[dict]:
    """Chats existing but no msg in last `stale_days`."""
    cutoff = datetime.now() - timedelta(days=stale_days)
    results = []
    for chat_file in sorted(projects_dir.glob(CHATS_GLOB)):
        try:
            text = chat_file.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        meta = {}
        if text.startswith("---\n"):
            end = text.find("\n---\n", 4)
            if end > 0:
                for line in text[4:end].splitlines():
                    if ":" in line:
                        k, _, v = line.partition(":")
                        meta[k.strip()] = v.strip()
                text = text[end + 5 :]
        last_ts = None
        for m in MSG_HEADER_RE.finditer(text):
            try:
                ts = datetime.fromisoformat(m.group(1))
            except ValueError:
                continue
            if last_ts is None or ts > last_ts:
                last_ts = ts
        if last_ts is None or last_ts >= cutoff:
            continue
        days_silent = (datetime.now() - last_ts).days
        results.append(
            {
                "project": chat_file.parent.parent.name,
                "task_title": meta.get("task_title", chat_file.stem),
                "chat_path": chat_file,
                "last_ts": last_ts,
                "days_silent": days_silent,
            }
        )
    results.sort(key=lambda r: r["days_silent"], reverse=True)
    return results


def format_stale_chats_section(chats: list[dict]) -> str:
    if not chats:
        return ""
    lines = ["## ⏰ Подвисшие задачи (нет активности >14d)", ""]
    for c in chats[:10]:
        chat_path = c["chat_path"]
        try:
            rel = chat_path.relative_to(VAULT)
        except ValueError:
            rel = chat_path
        link_target = str(rel).replace("\\", "/").rsplit(".md", 1)[0]
        lines.append(
            f"- **{c['task_title']}** ({c['project']}) — silent {c['days_silent']}d · [[{link_target}|чат]] · _suggest: remind / close / archive_"
        )
    if len(chats) > 10:
        lines.append(f"- … ещё {len(chats) - 10}")
    return "\n".join(lines)


def format_active_chats_section(chats: list[dict]) -> str:
    if not chats:
        return "_Нет активности в чатах за период._"
    lines = []
    for c in chats[:15]:
        chat_path = c["chat_path"]
        try:
            rel = chat_path.relative_to(VAULT)
        except ValueError:
            rel = chat_path
        link_target = str(rel).replace("\\", "/").rsplit(".md", 1)[0]
        ts = c["last_ts"].date().isoformat() if c["last_ts"] else "?"
        lines.append(
            f"- **{c['task_title']}** ({c['project']}) — {c['new_msg_count']} new · {ts} · [[{link_target}|чат]]"
        )
    return "\n".join(lines)


def enumerate_active_chats_items(chats: list[dict]) -> list[dict]:
    out = []
    for c in chats:
        out.append(
            {
                "id": _briefing_id("chat", task_id=c.get("task_id", "")),
                "section": "active_chats",
                "type": "chat",
                "task_id": c.get("task_id", ""),
                "title": c.get("task_title", "")[:120],
            }
        )
    return out


def enumerate_stale_chats_items(chats: list[dict]) -> list[dict]:
    out = []
    for c in chats:
        out.append(
            {
                "id": _briefing_id("stale_chat", task_id=c.get("task_id", "")),
                "section": "stale_chats",
                "type": "stale_chat",
                "task_id": c.get("task_id", ""),
                "title": c.get("task_title", "")[:120],
            }
        )
    return out


# ── AI cross-signals ───────────────────────────────────────────────────────────


def generate_cross_signals(
    tasks: dict,
    inbox_files: list,
    evergreen_files: list,
    active_chats: list,
    active_projects: list,
) -> str:
    """Call claude -p to find cross-domain connections."""
    task_summary = (
        "\n".join(
            f"- {project}: {', '.join(items[:3])}" for project, items in tasks.items()
        )
        or "нет открытых задач"
    )

    ev_summary = (
        "\n".join(f"- {f.stem}" for f in evergreen_files[:15]) or "нет новых заметок"
    )

    inbox_summary = (
        "\n".join(f"- {f.stem}" for f in inbox_files[:5]) or "нет новых сессий"
    )

    chat_summary = (
        "\n".join(
            f"- {c['project']}/{c['task_title']} ({c['new_msg_count']} new): {c['excerpt'][:200]}"
            for c in active_chats[:5]
        )
        or "нет активных чатов"
    )

    project_summary = (
        "\n".join(
            f"- {p['project']} ({p['domain']}): {p['what'][:120]}"
            for p in active_projects[:15]
        )
        or "нет активных проектов"
    )

    prompt = (
        "Ты помогаешь человеку увидеть связи между его проектами и знаниями.\n\n"
        f"Активные проекты пользователя:\n{project_summary}\n\n"
        f"Открытые задачи по проектам:\n{task_summary}\n\n"
        f"Активные чаты (последние сообщения):\n{chat_summary}\n\n"
        f"Новые знания (Evergreen заметки):\n{ev_summary}\n\n"
        f"Последние сессии:\n{inbox_summary}\n\n"
        "Найди 2-4 неочевидных перекрёстных связи между задачами, чатами, проектами и знаниями. "
        "Если один проект мог бы помочь другому — подсветить. "
        "Формат: одна строка на связь, начиная с →. Пиши конкретно, без воды. "
        "Если связей нет — напиши только: нет перекрёстных сигналов."
    )

    try:
        from cost_ledger import log_call

        log_call("cross-signals", prompt, project="second_brain")
    except Exception:
        pass

    try:
        result = subprocess.run(
            ["claude", "-p", prompt],
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        text = result.stdout.strip()
        return text if text else "_claude -p вернул пустой ответ._"
    except subprocess.TimeoutExpired:
        return "_Timeout при генерации сигналов._"
    except Exception as e:
        return f"_Ошибка: {e}_"


def enumerate_cross_signals_items(content: str) -> list[dict]:
    if not content or content.strip().startswith("_Пропущено"):
        return []
    # ID stability tied к content hash — AI rephrasing changes ID.
    # Acceptable: cross_signal qualitative, excluded из rate calc per spec.
    return [
        {
            "id": _briefing_id("cross_signal", content=content),
            "section": "cross_signals",
            "type": "cross_signal",
            "content_preview": content[:80],
        }
    ]


# ── Project ledgers ────────────────────────────────────────────────────────────


def _parse_frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}
    result = {}
    for line in text[4:end].splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition(":")
            result[k.strip()] = v.strip()
    return result


def load_active_projects(repo_root: Path) -> list[dict]:
    """Scan <repo>/<subdir>/PROJECT.md, return list of dicts for status=active."""
    results = []
    for ledger in repo_root.glob("*/PROJECT.md"):
        if ledger.parent.name.startswith("."):
            continue
        try:
            text = ledger.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        fm = _parse_frontmatter(text)
        if fm.get("status") != "active":
            continue
        what = ""
        m = re.search(r"##\s+What\s*\n+(.+?)(?=\n##|\Z)", text, re.DOTALL)
        if m:
            what = m.group(1).strip().split("\n\n")[0].replace("\n", " ")[:200]
        results.append(
            {
                "project": fm.get("project", ledger.parent.name),
                "domain": fm.get("domain", "?"),
                "what": what,
            }
        )
    results.sort(key=lambda p: (p["domain"], p["project"]))
    return results


def enumerate_projects_items(projects: list[dict]) -> list[dict]:
    out = []
    for p in projects:
        slug = p.get("slug", p.get("project", ""))
        out.append(
            {
                "id": _briefing_id("project", slug=slug),
                "section": "projects",
                "type": "project",
                "slug": slug,
            }
        )
    return out


# ── Health badge ───────────────────────────────────────────────────────────────


def load_orphans() -> list[dict]:
    """Run orphan_aggregator.py, return JSON-parsed orphan list."""
    try:
        result = subprocess.run(
            [
                "py",
                str(Path(__file__).parent / "orphan_aggregator.py"),
                "--reconcile",
                "--json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        return json.loads(result.stdout)
    except Exception:
        return []


def format_orphans_section(orphans: list[dict]) -> str:
    if not orphans:
        return ""
    lines = ["## ⚠ Orphan artifacts (нужен claim)", ""]
    for o in orphans[:10]:
        sp = o.get("suggested_project") or "?"
        ts = o.get("ts", "?")
        lines.append(f"- `{o['path']}` (suggest: **{sp}**) — created {ts}")
    if len(orphans) > 10:
        lines.append(f"- … ещё {len(orphans) - 10}")
    return "\n".join(lines)


def enumerate_orphans_items(orphans: list[dict]) -> list[dict]:
    out = []
    for o in orphans:
        path = o.get("path", "")
        out.append(
            {
                "id": _briefing_id("orphan", path=path),
                "section": "orphans",
                "type": "orphan",
                "path": path,
            }
        )
    return out


def count_pending_drafts() -> int:
    try:
        return sum(1 for _ in PROJECTS.glob("*/drafts/*.md"))
    except Exception:
        return 0


# ── AI-tagged tasks (Phase 16) ─────────────────────────────────────────────────


def _slugify_for_draft(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s.lower(), flags=re.UNICODE).strip()
    return re.sub(r"[\s_]+", "-", s)[:80] or "draft"


def load_ai_tagged_tasks() -> list[dict]:
    """AIBRIEF-01: read .yougile_ai_tags.json + check draft + posted state per task."""
    cache_file = Path(__file__).parent / ".yougile_ai_tags.json"
    if not cache_file.exists():
        return []
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except Exception:
        return []

    subtag_emoji = {"remind": "🔔", "reply": "💬", "close": "✅"}
    out: list[dict] = []
    for entry in cache.values():
        subtag = entry.get("ai_tag")
        if not subtag:
            continue
        project = entry.get("project", "")
        title = entry.get("task_title", "")
        slug = _slugify_for_draft(title)
        draft_path = PROJECTS / project / "drafts" / f"{slug}-{subtag}.md"
        posted_path = PROJECTS / project / "drafts" / "posted" / f"{slug}-{subtag}.md"
        if posted_path.exists():
            status = "posted"
            # Phase 19 (v2.2): differentiate archived from regular post via decision field
            try:
                ptext = posted_path.read_text(encoding="utf-8", errors="replace")
                if "decision: archived" in ptext:
                    status = "archived"
                elif "decision: executed" in ptext:
                    status = "executed"
                elif "decision: partial" in ptext:
                    status = "partial"
            except Exception:
                pass
        elif draft_path.exists():
            status = "drafted"
        else:
            status = "pending"
        out.append(
            {
                "subtag": subtag,
                "emoji": subtag_emoji.get(subtag, "🤖"),
                "project": project,
                "task_title": title,
                "task_id": entry.get("task_id", ""),
                "status": status,
                "draft_path": draft_path if draft_path.exists() else None,
                "first_seen_at": entry.get("first_seen_at", ""),
            }
        )
    # AIBRIEF-02: sort by recency (newest sticker first)
    out.sort(key=lambda x: x["first_seen_at"], reverse=True)
    return out


def format_ai_tasks_section(ai_tasks: list[dict]) -> str:
    if not ai_tasks:
        return ""
    archived_count = sum(1 for t in ai_tasks if t["status"] == "archived")
    executed_count = sum(1 for t in ai_tasks if t["status"] in ("executed", "partial"))
    header = "## 🤖 AI-задачи в работе"
    extras = []
    if archived_count:
        extras.append(f"📦 {archived_count} archived")
    if executed_count:
        extras.append(f"🚀 {executed_count} executed")
    if extras:
        header += f" ({' · '.join(extras)})"
    lines = [header, ""]
    status_marker = {
        "pending": "⏳ pending",
        "drafted": "📝 drafted",
        "posted": "✓ posted",
        "archived": "📦 archived",
        "executed": "🚀 executed",
        "partial": "⚠ partial",
    }
    for t in ai_tasks:
        marker = status_marker.get(t["status"], t["status"])
        proj = t["project"] or "?"
        line = (
            f"- {t['emoji']} `{t['subtag']}` **{t['task_title']}** ({proj}) — {marker}"
        )
        if t["draft_path"]:
            try:
                rel = t["draft_path"].relative_to(VAULT)
                line += f" `{rel}`"
            except (ValueError, AttributeError):
                pass
        lines.append(line)
    return "\n".join(lines)


def enumerate_ai_tasks_items(ai_tasks: list[dict]) -> list[dict]:
    out = []
    for t in ai_tasks:
        out.append(
            {
                "id": _briefing_id(
                    "aitask", task_id=t.get("task_id", ""), subtag=t.get("subtag", "")
                ),
                "section": "ai_tasks",
                "type": "aitask",
                "task_id": t.get("task_id", ""),
                "subtag": t.get("subtag", ""),
                "title": t.get("task_title", "")[:120],
            }
        )
    return out


def stale_meta_section() -> str:
    try:
        from meta_freshness import find_stale, format_briefing_section

        return format_briefing_section(find_stale(30))
    except Exception:
        return ""


def cost_summary() -> str:
    try:
        from cost_ledger import format_briefing_summary

        return format_briefing_summary()
    except Exception:
        return ""


def health_badge() -> str:
    state_file = Path(__file__).parent / ".health_state.json"
    if not state_file.exists():
        return ""
    try:
        s = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return ""
    status = s.get("status", "UNKNOWN")
    if status == "HEALTHY":
        return "✓ pipeline healthy"
    since = s.get("since", "?")
    return f"⚠ pipeline {status} (since {since})"


def write_snapshot(items: list[dict], today_iso: str) -> Path:
    """Write briefing snapshot к .cybernetic/briefing-snapshots/<date>.json.

    items: list of dicts with at minimum {id, section, type}. Optional fields
    (title, path, content_preview, ts) preserved for debugging.

    Idempotent — overwrites existing snapshot for same date (safe to re-run
    briefing.py manually).
    """
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "snapshot_date": today_iso,
        "briefing_generated_at": datetime.now().isoformat(timespec="seconds"),
        "items": items,
    }
    snapshot_path = SNAPSHOTS_DIR / f"{today_iso}.json"
    snapshot_path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return snapshot_path


# ── Build briefing ─────────────────────────────────────────────────────────────


def build_briefing(days: int, use_ai: bool) -> str:
    today = date.today().isoformat()
    weights = load_weights()

    tasks = load_open_tasks(PROJECTS)
    inbox_files = recent_inbox(INBOX, days)
    ev_files = recent_evergreen(EVERGREEN, days)
    active_chats = scan_active_chats(PROJECTS, days)
    stale_chats = scan_stale_chats(PROJECTS, stale_days=14)
    active_projects = load_active_projects(REPO_ROOT)
    orphans = load_orphans()

    total_tasks = sum(len(v) for v in tasks.values())
    total_projects = len(tasks)

    if use_ai and (tasks or ev_files or active_chats):
        print("  Генерирую перекрёстные сигналы через claude -p...")
        cross_signals = generate_cross_signals(
            tasks, inbox_files, ev_files, active_chats, active_projects
        )
    else:
        cross_signals = "_Пропущено (--no-ai)._"

    badge = health_badge()
    header_parts = []
    if badge:
        header_parts.append(badge)
    header_parts.extend(
        [
            f"{len(active_projects)} активных проектов",
            f"{total_tasks} открытых задач в {total_projects} проектах",
            f"{len(active_chats)} активных чатов",
            f"{len(ev_files)} новых заметок",
            f"{len(inbox_files)} сессий за {days} дней",
        ]
    )
    if orphans:
        header_parts.append(f"⚠ {len(orphans)} orphan artifacts")
    if stale_chats:
        header_parts.append(f"⏰ {len(stale_chats)} stale tasks")
    pending_drafts = count_pending_drafts()
    if pending_drafts:
        header_parts.append(f"📝 {pending_drafts} drafts pending")
    ai_tasks = load_ai_tagged_tasks()
    if ai_tasks:
        header_parts.append(f"🤖 {len(ai_tasks)} AI-tasks")
    # Phase 22: collect items for snapshot
    snapshot_items = (
        enumerate_tasks_items(tasks)
        + enumerate_inbox_items(inbox_files)
        + enumerate_evergreen_items(ev_files)
        + enumerate_active_chats_items(active_chats)
        + enumerate_stale_chats_items(stale_chats)
        + enumerate_projects_items(active_projects)
        + enumerate_orphans_items(orphans)
        + enumerate_ai_tasks_items(ai_tasks)
        + enumerate_cross_signals_items(cross_signals)
    )
    write_snapshot(snapshot_items, today)
    # TODO(v3.1): item-rank sort within section by item_types weight × freshness
    header = "*" + " · ".join(header_parts) + "*"

    lines = [
        "---",
        "type: брифинг",
        f"обновлено: {today}",
        "---",
        f"# Daily Briefing — {today}",
        "",
        header,
        "",
        "## 🎯 Открытые задачи",
        "",
        _apply_section_render(
            snapshot_items, format_tasks_section(tasks), weights, "tasks"
        ),
        "",
        "## 🔥 Активные задачи (по чатам)",
        "",
        _apply_section_render(
            snapshot_items,
            format_active_chats_section(active_chats),
            weights,
            "active_chats",
        ),
        "",
    ]
    orphans_section = format_orphans_section(orphans)
    if orphans_section:
        lines.extend(
            [
                _apply_section_render(
                    snapshot_items, orphans_section, weights, "orphans"
                ),
                "",
            ]
        )
    stale_section = format_stale_chats_section(stale_chats)
    if stale_section:
        lines.extend(
            [
                _apply_section_render(
                    snapshot_items, stale_section, weights, "stale_chats"
                ),
                "",
            ]
        )
    ai_tasks_section = format_ai_tasks_section(ai_tasks)
    if ai_tasks_section:
        lines.extend(
            [
                _apply_section_render(
                    snapshot_items, ai_tasks_section, weights, "ai_tasks"
                ),
                "",
            ]
        )
    lines.extend(
        [
            "## 📥 Последние сессии",
            "",
            _apply_section_render(
                snapshot_items, format_inbox_section(inbox_files), weights, "inbox"
            ),
            "",
            f"## 🧠 Новые знания (последние {days} дней)",
            "",
            _apply_section_render(
                snapshot_items, format_evergreen_section(ev_files), weights, "evergreen"
            ),
            "",
            "## 🔗 Перекрёстные сигналы",
            "",
            _apply_section_render(
                snapshot_items, cross_signals, weights, "cross_signals"
            ),
            "",
            "## ⚡ Хронотип сегодня",
            "",
            CHRONOTYPE,
            "",
        ]
    )
    cost = cost_summary()
    if cost:
        lines.extend(["## 💰 Cost (last 7d)", "", cost, ""])
    stale_meta = stale_meta_section()
    if stale_meta:
        lines.extend([stale_meta, ""])
    return "\n".join(lines)


# ── CLI ────────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="Generate daily briefing for Obsidian")
    parser.add_argument(
        "--no-ai", action="store_true", help="Skip claude -p cross-signals"
    )
    parser.add_argument(
        "--days", type=int, default=7, help="Look-back window in days (default 7)"
    )
    args = parser.parse_args()

    print(f"Building daily briefing (look-back: {args.days} days)...")
    content = build_briefing(days=args.days, use_ai=not args.no_ai)

    OUTPUT.write_text(content, encoding="utf-8")
    print(f"✓ Written: {OUTPUT}")

    # Quick summary
    tasks = load_open_tasks(PROJECTS)
    total = sum(len(v) for v in tasks.values())
    print(f"  Tasks: {total} open across {len(tasks)} projects")
    print(
        f"  Evergreen: {len(recent_evergreen(EVERGREEN, args.days))} new in {args.days}d"
    )


if __name__ == "__main__":
    main()
