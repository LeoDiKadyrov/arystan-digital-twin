#!/usr/bin/env python3
"""
compile.py — Second brain compiler

Reads domain sources → creates new Evergreen notes → builds domain index.
Does NOT overwrite existing Evergreen notes (preserves manual writing).

Usage:
    python compile.py --domain psychology
    python compile.py --domain work-dr
    python compile.py --domain work-dbo
    python compile.py --all
    python compile.py --domain psychology --dry-run
    python compile.py --domain psychology --index-only  # rebuild index without processing sources
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

# Windows console UTF-8
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── Paths ──────────────────────────────────────────────────────────────────────

VAULT = Path(r"D:\Obsidian\opacity")
SOURCES = VAULT / "10_Sources"
EVERGREEN = VAULT / "20_Evergreen"
MAPS = VAULT / "30_Maps"
PROJECTS = VAULT / "40_Projects"
CACHE_FILE = Path(__file__).parent / ".compile_cache.json"

DR_ROOT = Path(r"C:\Users\Leo\Desktop\Claude_experiments\Digital_ruble")
DBO_ROOT = Path(r"C:\Users\Leo\Desktop\Claude_experiments\DBO_Faktura_KB")

DOMAIN_CONFIG = {
    "psychology": {
        "source_dirs": [SOURCES],
        "extra_files": [],
        "source_glob": "*.md",
        "evergreen_dir": EVERGREEN,
        "index_file": MAPS / "psychology-index.md",
        "index_title": "Psychology Knowledge Map",
        "index_description": "Все концепции по психологии, кризису репликации и когнитивной науке.",
        "language": "ru",
    },
    "work-dr": {
        "source_dirs": [DR_ROOT / "Description"],
        "extra_files": [
            DR_ROOT / "FAQ.md",
            DR_ROOT / "MISTAKES.md",
            DR_ROOT / "MAP.md",
        ],
        "source_glob": "*.md",
        "evergreen_dir": PROJECTS / "digital-ruble",
        "index_file": PROJECTS / "digital-ruble" / "wiki.md",
        "index_title": "Цифровой Рубль — Knowledge Wiki",
        "index_description": "Операции, ошибки, архитектура, FAQ по интеграции ЦР.",
        "language": "ru",
    },
    "work-dbo": {
        "source_dirs": [DBO_ROOT / "processed" / "functional"],
        "extra_files": [],
        "source_glob": "*.md",
        "evergreen_dir": PROJECTS / "dbo-faktura",
        "index_file": PROJECTS / "dbo-faktura" / "wiki.md",
        "index_title": "DBO Faktura — Knowledge Wiki",
        "index_description": "Функциональные операции и интеграции DBO Faktura.",
        "language": "ru",
    },
    "telegram": {
        "source_dirs": [SOURCES / "telegram"],
        "extra_files": [],
        "source_glob": "*.md",
        "evergreen_dir": EVERGREEN,
        "index_file": MAPS / "telegram-index.md",
        "index_title": "Telegram Channel — Ideas Map",
        "index_description": "Идеи, мысли и наблюдения из личного Telegram канала.",
        "language": "ru",
    },
}

# ── Cache ──────────────────────────────────────────────────────────────────────

def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def save_cache(cache: dict) -> None:
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

def file_hash(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()

# ── Source loading ─────────────────────────────────────────────────────────────

MAX_SOURCE_CHARS = 12_000  # truncate very long files before sending to LLM

def collect_sources(config: dict) -> list[Path]:
    files = []
    for d in config["source_dirs"]:
        if d.exists():
            files.extend(sorted(d.glob(config["source_glob"])))
    for f in config.get("extra_files", []):
        if f.exists():
            files.append(f)
    return files

def read_source(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > MAX_SOURCE_CHARS:
        text = text[:MAX_SOURCE_CHARS] + "\n\n[... truncated ...]"
    return text

# ── LLM extraction ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Ты — составитель заметок для личной базы знаний.
Твоя задача: прочитать источник и создать одну атомарную "вечнозелёную" заметку
в формате Obsidian. Пиши на русском, в личном разговорном стиле — как умный человек
объясняет другу, а не академический текст. Прямо. Без воды. Без восторга."""

NOTE_TEMPLATE = """---
тип:
  - вечнозеленая
обновлено: {today}
теги: {tags}
создано: {today}
источник: compiled
---
# {title}

{body}

---
## 🌱 Истоки идеи
- [[{source_name}]]

## 🔗 Связанные идеи
{links}"""

def claude_available() -> bool:
    return shutil.which("claude") is not None

def extract_note(source_path: Path, content: str, config: dict) -> dict | None:
    """Call `claude -p` (subscription auth) to extract concept → dict."""
    prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"Источник: {source_path.stem}\n\n"
        f"Содержание:\n{content}\n\n"
        "---\n"
        "Верни ТОЛЬКО JSON (без markdown-обёртки) со следующими полями:\n"
        '- "title": название концепции (кратко, точно)\n'
        '- "tags": 1-3 тега через запятую, строчными, без #\n'
        '- "body": 2-5 абзацев. Разговорный русский. Живо. Без "данная статья рассматривает".\n'
        '- "links": список 3-5 связанных концепций в формате [[Название]], каждый с новой строки\n\n'
        "Если источник — большая книга/курс, выбери ОДНУ главную концепцию."
    )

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
        if not text:
            raise ValueError(result.stderr.strip() or "empty response")
        # Strip markdown code fences if present
        text = re.sub(r"^```[a-z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text.strip())
        return json.loads(text.strip())
    except subprocess.TimeoutExpired:
        print(f"  ⚠ Timeout: {source_path.stem}", file=sys.stderr)
        return None
    except (json.JSONDecodeError, Exception) as e:
        print(f"  ⚠ Error for {source_path.stem}: {e}", file=sys.stderr)
        return None

def build_note(data: dict, source_path: Path) -> str:
    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    links_raw = data.get("links", "")
    if isinstance(links_raw, list):
        links = "\n".join(f"- {l}" for l in links_raw)
    else:
        links = "\n".join(f"- {l.strip()}" for l in str(links_raw).split("\n") if l.strip())
    return NOTE_TEMPLATE.format(
        today=today,
        tags=data.get("tags", ""),
        title=data.get("title", source_path.stem),
        body=data.get("body", ""),
        source_name=source_path.stem,
        links=links or "- ",
    )

def note_path(evergreen_dir: Path, title: str) -> Path:
    safe = re.sub(r'[<>:"/\\|?*]', "", title).strip()
    return evergreen_dir / f"{safe}.md"

# ── Index building ─────────────────────────────────────────────────────────────

def build_index(config: dict) -> str:
    evergreen_dir: Path = config["evergreen_dir"]
    today = date.today().isoformat()

    notes = sorted(evergreen_dir.glob("*.md"), key=lambda p: p.stem)
    if not notes:
        return ""

    # Group by first letter / tag if possible
    lines = [
        "---",
        "тип:",
        "  - карта",
        f"обновлено: {today}",
        "---",
        f"# {config['index_title']}",
        "",
        f"*{config['index_description']}*",
        f"*Обновлено: {today} · Заметок: {len(notes)}*",
        "",
    ]

    for note in notes:
        # Extract title from H1 if present, else use filename
        text = note.read_text(encoding="utf-8", errors="replace")
        h1 = re.search(r"^# (.+)$", text, re.MULTILINE)
        display = h1.group(1) if h1 else note.stem
        lines.append(f"- [[{note.stem}|{display}]]")

    return "\n".join(lines)

# ── Main processing ────────────────────────────────────────────────────────────

def process_domain(domain: str, config: dict, dry_run: bool, index_only: bool, force: bool) -> None:
    print(f"\n{'='*60}")
    print(f"Domain: {domain}")
    print(f"{'='*60}")

    evergreen_dir: Path = config["evergreen_dir"]
    evergreen_dir.mkdir(parents=True, exist_ok=True)
    config["index_file"].parent.mkdir(parents=True, exist_ok=True)

    if not index_only:
        if not claude_available():
            print("ERROR: 'claude' CLI not found in PATH. Install Claude Code CLI.", file=sys.stderr)
            sys.exit(1)

        cache = load_cache()
        domain_cache = cache.setdefault(domain, {})

        sources = collect_sources(config)
        print(f"Sources found: {len(sources)}")

        new_count = 0
        skipped_exists = 0
        skipped_cached = 0

        for src in sources:
            h = file_hash(src)
            target = note_path(evergreen_dir, src.stem)

            # Skip if Evergreen note already exists (preserves manual writing)
            if target.exists():
                skipped_exists += 1
                continue

            # Skip if source unchanged since last compile
            if not force and domain_cache.get(str(src)) == h:
                skipped_cached += 1
                continue

            print(f"  Processing: {src.stem[:60]}")
            content = read_source(src)
            data = extract_note(src, content, config)

            if data is None:
                continue

            note_text = build_note(data, src)
            title = data.get("title", src.stem)
            out_path = note_path(evergreen_dir, title)

            if not dry_run:
                out_path.write_text(note_text, encoding="utf-8")
                domain_cache[str(src)] = h
                save_cache(cache)
                print(f"    ✓ Written: {out_path.name}")
            else:
                print(f"    [dry-run] Would write: {out_path.name}")
                print(f"    Title: {title}")

            new_count += 1

        print(f"\nResults: {new_count} new | {skipped_exists} existing (preserved) | {skipped_cached} unchanged (cached)")

    # Always rebuild index
    print(f"\nBuilding index: {config['index_file'].name}")
    index_text = build_index(config)
    if index_text:
        if not dry_run:
            config["index_file"].write_text(index_text, encoding="utf-8")
            print(f"  ✓ Index written: {config['index_file']}")
        else:
            print(f"  [dry-run] Would write index ({len(index_text)} chars)")
    else:
        print("  No notes found for index.")

# ── CLI ────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Second brain compiler")
    parser.add_argument("--domain", choices=list(DOMAIN_CONFIG.keys()), help="Domain to compile")
    parser.add_argument("--all", action="store_true", help="Compile all domains")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing files")
    parser.add_argument("--index-only", action="store_true", help="Rebuild index without processing sources")
    parser.add_argument("--force", action="store_true", help="Reprocess all sources (ignore cache)")
    args = parser.parse_args()

    if not args.domain and not args.all:
        parser.print_help()
        sys.exit(1)

    if args.dry_run:
        print("[DRY RUN — no files will be written]")

    domains = list(DOMAIN_CONFIG.keys()) if args.all else [args.domain]
    for domain in domains:
        process_domain(domain, DOMAIN_CONFIG[domain], args.dry_run, args.index_only, args.force)

    print("\nDone.")

if __name__ == "__main__":
    main()
