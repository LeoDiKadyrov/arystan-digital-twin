#!/usr/bin/env python3
"""
telegram_parser.py
Converts Telegram channel HTML export → chunked .md files for compile.py.

Usage:
    python telegram_parser.py
    python telegram_parser.py --chunk-size 40  # messages per chunk
    python telegram_parser.py --out-dir custom/path
"""

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

EXPORT_DIR = Path(r"C:\Users\Leo\Desktop\Claude_experiments\telegram_channel_export")
DEFAULT_OUT = Path(r"D:\Obsidian\opacity\10_Sources\telegram")
HTML_FILES = ["messages.html", "messages2.html", "messages3.html"]
CHUNK_SIZE = 50


class TelegramParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.messages = []
        self._in_text = False
        self._in_date = False
        self._cur_text = []
        self._cur_date = ""

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class", "").split()
        if tag == "div" and "text" in classes:
            self._in_text = True
            self._cur_text = []
        if "date" in classes:
            self._in_date = True

    def handle_endtag(self, tag):
        if self._in_text and tag == "div":
            text = " ".join(self._cur_text).strip()
            text = re.sub(r"\s+", " ", text)
            if len(text) > 20:
                self.messages.append({"date": self._cur_date, "text": text})
            self._in_text = False

    def handle_data(self, data):
        stripped = data.strip()
        if self._in_text and stripped:
            self._cur_text.append(stripped)
        if self._in_date and stripped:
            self._cur_date = stripped
            self._in_date = False


def parse_all_files(export_dir: Path) -> list[dict]:
    parser = TelegramParser()
    for fname in HTML_FILES:
        fpath = export_dir / fname
        if not fpath.exists():
            print(f"  Skip (not found): {fname}", file=sys.stderr)
            continue
        text = fpath.read_text(encoding="utf-8", errors="replace")
        parser.feed(text)
        print(f"  Parsed {fname}: {len(parser.messages)} total messages so far")
    return parser.messages


def write_chunks(messages: list[dict], out_dir: Path, chunk_size: int) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    chunks = [messages[i : i + chunk_size] for i in range(0, len(messages), chunk_size)]
    for i, chunk in enumerate(chunks, 1):
        fname = out_dir / f"Telegram — часть {i:03d}.md"
        lines = [
            f"# Telegram канал — часть {i} из {len(chunks)}",
            f"Сообщения {(i-1)*chunk_size+1}–{min(i*chunk_size, len(messages))} из {len(messages)}",
            "",
        ]
        for msg in chunk:
            date = msg["date"] or "?"
            lines.append(f"**{date}**")
            lines.append(msg["text"])
            lines.append("")
        fname.write_text("\n".join(lines), encoding="utf-8")
    return len(chunks)


def main():
    parser = argparse.ArgumentParser(description="Convert Telegram HTML export to Obsidian sources")
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE, help="Messages per chunk file")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT, help="Output directory")
    parser.add_argument("--export-dir", type=Path, default=EXPORT_DIR, help="Telegram export directory")
    args = parser.parse_args()

    print(f"Parsing Telegram export from: {args.export_dir}")
    messages = parse_all_files(args.export_dir)
    print(f"\nTotal messages extracted: {len(messages)}")

    print(f"\nWriting chunks ({args.chunk_size} msgs each) to: {args.out_dir}")
    n_chunks = write_chunks(messages, args.out_dir, args.chunk_size)
    print(f"✓ Written: {n_chunks} chunk files")
    print(f"\nNext: add 'telegram' domain to compile.py or run:")
    print(f"  python compile.py --domain telegram")


if __name__ == "__main__":
    main()
