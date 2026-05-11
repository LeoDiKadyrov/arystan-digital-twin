#!/usr/bin/env python3
"""health.py — pipeline health check + Telegram alerter for daily_update.

CLI:
    py second_brain/health.py check        # determine status, write state, alert if changed
    py second_brain/health.py status       # print current status (no side effects)
    py second_brain/health.py test-alert   # send a test message to verify Bot API works
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).parent
LOG = ROOT / "daily_update.log"
STATE = ROOT / ".health_state.json"
ENV = Path.home() / ".claude" / "channels" / "telegram" / ".env"
CHAT_ID = 754510403
STALE_HOURS = 26

LOG_LINE_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\]\s+(Starting|Done)", re.MULTILINE
)
ERROR_RE = re.compile(r"\bERROR\b|\[YOUGILE_ERROR\]|Traceback", re.IGNORECASE)


# ── Status detection ──────────────────────────────────────────────────────────


def parse_log() -> dict:
    if not LOG.exists():
        return {
            "last_starting": None,
            "last_done": None,
            "last_error_line": None,
            "raw_tail": "",
        }
    text = LOG.read_text(encoding="utf-8", errors="replace")
    last_start = None
    last_done = None
    for m in LOG_LINE_RE.finditer(text):
        ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
        kind = m.group(2)
        if kind == "Starting":
            last_start = ts
        else:
            last_done = ts
    last_err = None
    if last_start:
        marker = last_start.strftime("%Y-%m-%d %H:%M")
        cutoff_idx = text.rfind(marker)
        recent = text[cutoff_idx:] if cutoff_idx >= 0 else text
        for line in recent.splitlines():
            if ERROR_RE.search(line):
                last_err = line.strip()
    return {
        "last_starting": last_start,
        "last_done": last_done,
        "last_error_line": last_err,
        "raw_tail": "\n".join(text.splitlines()[-15:]),
    }


def determine_status(parsed: dict, now: datetime | None = None) -> tuple[str, str]:
    now = now or datetime.now()
    cutoff = now - timedelta(hours=STALE_HOURS)
    last_start = parsed["last_starting"]
    last_done = parsed["last_done"]
    last_err = parsed["last_error_line"]

    if last_start is None and last_done is None:
        return "UNKNOWN", "log empty or missing"
    if (
        last_start
        and last_start > cutoff
        and (last_done is None or last_done < last_start)
    ):
        return "DEGRADED", f"started at {last_start} but no Done yet"
    if last_done is None or last_done < cutoff:
        if last_start is None or last_start < cutoff:
            return (
                "FAILED",
                f"no Starting in last {STALE_HOURS}h — Task Scheduler not running?",
            )
        return "STALE", f"last Done at {last_done or 'never'}"
    if last_err and last_done > cutoff:
        return "DEGRADED", f"last run had error: {last_err[:200]}"
    return "HEALTHY", f"last Done {last_done}"


# ── State persistence ─────────────────────────────────────────────────────────


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "status": "UNKNOWN",
        "since": None,
        "last_alert": None,
        "last_alert_status": None,
    }


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8")


# ── Telegram ──────────────────────────────────────────────────────────────────


def load_bot_token() -> str | None:
    if not ENV.exists():
        return None
    for line in ENV.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("TELEGRAM_BOT_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def send_telegram(text: str) -> bool:
    token = load_bot_token()
    if not token:
        print("WARN: no TELEGRAM_BOT_TOKEN, skipping alert", file=sys.stderr)
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode(
        {
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "Markdown",
        }
    ).encode("utf-8")
    try:
        with urllib.request.urlopen(url, data=data, timeout=10) as resp:
            return resp.status == 200
    except Exception as e:
        print(f"WARN: telegram send failed: {e}", file=sys.stderr)
        return False


# ── Alert formatting ──────────────────────────────────────────────────────────

EMOJI = {
    "HEALTHY": "✅",
    "STALE": "⏰",
    "DEGRADED": "⚠️",
    "FAILED": "🚨",
    "UNKNOWN": "❓",
}


def format_alert(status: str, reason: str, parsed: dict) -> str:
    return "\n".join(
        [
            f"{EMOJI.get(status, '•')} *Pipeline {status}*",
            f"_{reason}_",
            "",
            "Recent log tail:",
            f"```\n{parsed['raw_tail'][-800:]}\n```",
        ]
    )


def format_recovery(prev_status: str) -> str:
    return f"{EMOJI['HEALTHY']} *Pipeline восстановлен* (был {prev_status})"


# ── CLI ───────────────────────────────────────────────────────────────────────


def cmd_check() -> int:
    parsed = parse_log()
    status, reason = determine_status(parsed)
    state = load_state()
    prev_status = state.get("status", "UNKNOWN")
    now = datetime.now().isoformat(timespec="seconds")

    print(f"[{now}] status={status} reason={reason}")

    state_changed = status != prev_status
    new_state = {
        "status": status,
        "reason": reason,
        "since": state.get("since") if not state_changed else now,
        "last_alert": state.get("last_alert"),
        "last_alert_status": state.get("last_alert_status"),
    }

    if state_changed and prev_status != "UNKNOWN":
        msg = (
            format_recovery(prev_status)
            if status == "HEALTHY"
            else format_alert(status, reason, parsed)
        )
        if send_telegram(msg):
            new_state["last_alert"] = now
            new_state["last_alert_status"] = status
            print("alert sent")
        else:
            print("alert send failed — state still saved")

    save_state(new_state)
    return 0 if status == "HEALTHY" else 1


def cmd_status() -> int:
    parsed = parse_log()
    status, reason = determine_status(parsed)
    print(f"{status}: {reason}")
    return 0 if status == "HEALTHY" else 1


def cmd_test_alert() -> int:
    msg = f"{EMOJI['HEALTHY']} *Test alert* from `health.py` at {datetime.now().isoformat(timespec='seconds')}"
    return 0 if send_telegram(msg) else 1


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    if cmd == "check":
        return cmd_check()
    if cmd == "status":
        return cmd_status()
    if cmd == "test-alert":
        return cmd_test_alert()
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
