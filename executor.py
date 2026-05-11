#!/usr/bin/env python3
"""executor.py — autonomous executor for approved AI:execute drafts.

Reads draft с executed plan + approved frontmatter. Parses steps. For each step:
- Determines scope ({vault, git, api, yougile})
- Executes via scope-specific handler
- Logs action to ~/.claude/autonomous-log.jsonl

Initial scope (v2.2 Phase 18):
- vault: writes within D:\\Obsidian\\opacity\\
- git: commits in C:\\Users\\Leo\\Desktop\\Claude_experiments\\
- api: read-only HTTP GET (web search via WebFetch-style)
- yougile: POST chats/<id>/messages только

Each step result: {success: bool, output: str, error: str|None}.

CLI:
    py executor.py --draft <path>     # execute one approved draft
    py executor.py --dry              # parse + show steps без execution
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
PROJECTS = VAULT / "40_Projects"
REPO = Path(r"C:\Users\Leo\Desktop\Claude_experiments")
LOG_FILE = Path.home() / ".claude" / "autonomous-log.jsonl"
CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
CLAUDE_TIMEOUT_SEC = 120

YOUGILE_API = "https://ru.yougile.com/api-v2"
TOKEN = os.environ.get("YOUGILE_TOKEN", "")

STEP_RE = re.compile(r"^\s*(\d+)\.\s+\[(\w+)\]\s+(.+?)\s*$", re.MULTILINE)


def log_action(
    kind: str,
    scope: str,
    step_no: int,
    action: str,
    success: bool,
    output: str = "",
    error: str = "",
) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
        "scope": scope,
        "step": step_no,
        "action": action[:200],
        "success": success,
        "output": output[:500],
        "error": error[:500],
    }
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load_draft(path: Path) -> tuple[dict, str]:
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


def parse_steps(body: str) -> list[dict]:
    """Extract numbered steps from Execution Plan section.

    Format expected: `N. [SCOPE] Action description` where SCOPE ∈ {vault, git, api, yougile}.
    Uses LAST `## Execution Plan` occurrence (auto-generated section appended by planner).
    """
    marker = "## Execution Plan (auto-generated)"
    if marker not in body:
        if "## Execution Plan" not in body:
            return []
        marker = "## Execution Plan"
    plan_section = body.rsplit(marker, 1)[1]
    # Cap at next ## section if any
    next_h = re.search(r"\n## \w", plan_section)
    if next_h:
        plan_section = plan_section[: next_h.start()]
    # Steps subsection
    if "### Steps" in plan_section:
        steps_section = plan_section.split("### Steps", 1)[1]
        next_h = re.search(r"\n### \w", steps_section)
        if next_h:
            steps_section = steps_section[: next_h.start()]
    else:
        steps_section = plan_section

    steps = []
    for m in STEP_RE.finditer(steps_section):
        steps.append(
            {
                "no": int(m.group(1)),
                "scope": m.group(2).lower(),
                "action": m.group(3).strip(),
            }
        )
    return steps


def claude_generate(prompt: str, max_tokens: int = 1500) -> tuple[bool, str]:
    """Invoke `claude -p <prompt>` as subprocess, return (success, content_or_error).

    Used by vault_write + yougile_post to generate real content per step instead
    of stub. Subprocess invocation MUST go through Python subprocess.run directly
    — Claude Code's Bash tool mangles `claude -p` output (memory: feedback_bash_
    blocks_claude_p_subprocess.md). When executor.py runs from cron / scheduled
    task / direct CLI, that's not an issue.
    """
    # max_tokens currently unused — claude CLI lacks --max-tokens flag; encoded for callers to express intent.
    try:
        result = subprocess.run(
            [CLAUDE_BIN, "-p", prompt],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=CLAUDE_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        return False, f"claude -p timeout after {CLAUDE_TIMEOUT_SEC}s"
    except FileNotFoundError:
        return False, f"claude binary not found at '{CLAUDE_BIN}'"
    except Exception as e:
        return False, f"claude subprocess error: {type(e).__name__}: {e}"

    if result.returncode != 0:
        return False, f"claude rc={result.returncode}: {result.stderr[:300]}"
    out = (result.stdout or "").strip()
    if not out:
        return False, "claude returned empty stdout"
    return True, out


def execute_vault_write(
    action: str, task_id: str, step_no: int = 0, task_title: str = ""
) -> dict:
    """Vault scope: extract target file path from action, invoke claude -p to
    generate real markdown content for that step, write/append к vault.

    Falls back к stub content только if claude_generate fails — keeps executor
    runnable when claude CLI down, but logs the degradation в output field.
    """
    m = re.search(
        r"(?:create|write|append)\s+(?:file\s+)?[`\"']?([^`\"']+\.(?:md|txt|json))[`\"']?",
        action,
        re.IGNORECASE,
    )
    if not m:
        return {
            "success": False,
            "error": "no clear file path в action — needs manual review",
        }
    rel_path = m.group(1).strip()
    full_path = (
        VAULT / rel_path
        if not rel_path.startswith("D:") and not rel_path.startswith("/")
        else Path(rel_path)
    )

    # Path safety guard (added 2026-05-09 after ABDRAMETAVERSE root pollution incident).
    # Reject any vault write whose immediate parent is VAULT root — plans must land in
    # named subfolder like 40_Projects/<x>/, 90_Meta/, 10_Projects/. Direct vault root
    # children created by mistaken plans (lore/, characters/, README.md overwrite) are
    # blocked here. Allow если файл в существующей top-level subfolder OR ниже.
    try:
        full_path_resolved = full_path.resolve()
        vault_resolved = VAULT.resolve()
        if full_path_resolved.parent == vault_resolved:
            return {
                "success": False,
                "error": (
                    f"path safety: refused write to vault root child {full_path.name}. "
                    f"Plan must specify subfolder (40_Projects/, 90_Meta/, 10_Projects/, etc.)."
                ),
            }
        if not str(full_path_resolved).startswith(str(vault_resolved)):
            return {
                "success": False,
                "error": f"path safety: refused write outside vault: {full_path}",
            }
    except Exception as e:
        return {"success": False, "error": f"path safety check failed: {e}"}

    safe_action = action.replace("\n", " ").replace("\r", " ").strip()[:1500]
    safe_title = task_title.replace("\n", " ").replace("\r", " ").strip()[:200]
    prompt = (
        f"You are generating Obsidian markdown content for a single step in an "
        f"autonomous task execution plan.\n\n"
        f"Task: {safe_title or '(unspecified)'} (id {task_id[:8]})\n"
        f"Step {step_no} action: {safe_action}\n"
        f"Target file: {full_path.name}\n\n"
        f"Output ONLY the markdown body to write to the file. No frontmatter. "
        f"No explanation. No code fences around the output. Be concrete and "
        f"specific to the action — if it says 'create overview table', output "
        f"a real table; if 'append summary', output a real summary paragraph. "
        f"Keep output focused (~100-400 words unless action implies longer)."
    )
    ok, content = claude_generate(prompt)
    if not ok:
        # Degraded fallback — log but still produce minimal artifact
        content = (
            f"# Auto-generated stub (executor.py task {task_id[:8]})\n\n"
            f"Action: {action}\n\n"
            f"[claude_generate failed: {content}]\n\n"
            f"Generated: {datetime.now().isoformat()}\n"
        )
        degraded_marker = " [DEGRADED:stub]"
    else:
        degraded_marker = ""

    try:
        full_path.parent.mkdir(parents=True, exist_ok=True)
        if full_path.exists():
            with full_path.open("a", encoding="utf-8") as f:
                f.write("\n\n" + content + "\n")
            return {
                "success": True,
                "output": f"appended to {full_path}{degraded_marker}",
            }
        else:
            full_path.write_text(content + "\n", encoding="utf-8")
            return {"success": True, "output": f"created {full_path}{degraded_marker}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def execute_git_commit(
    action: str, task_id: str, step_no: int = 0, task_title: str = ""
) -> dict:
    """Git scope: only commit IF there are staged changes — НЕ stages anything автоматически.

    Conservative — actual git commits should already be staged via vault writes etc.
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(REPO), "diff", "--cached", "--name-only"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if not result.stdout.strip():
            return {
                "success": False,
                "error": "no staged changes — execute vault writes first",
            }
        # Auto-commit message from action
        msg = f"feat(autonomous): {action[:80]} (task {task_id[:8]})"
        result = subprocess.run(
            ["git", "-C", str(REPO), "commit", "-m", msg],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if result.returncode == 0:
            return {"success": True, "output": result.stdout[:200]}
        return {"success": False, "error": result.stderr[:200]}
    except Exception as e:
        return {"success": False, "error": str(e)}


def execute_api_read(
    action: str, task_id: str, step_no: int = 0, task_title: str = ""
) -> dict:
    """API scope: read-only GET requests. Extract URL from action."""
    m = re.search(r"https?://[^\s)\"'`]+", action)
    if not m:
        return {"success": False, "error": "no URL в action"}
    url = m.group(0)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "executor.py/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            content = resp.read(50000).decode("utf-8", errors="replace")
        return {"success": True, "output": f"GET {url} → {len(content)} bytes"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def execute_yougile_post(
    action: str, task_id: str, step_no: int = 0, task_title: str = ""
) -> dict:
    """YouGile scope: generate real chat message via claude -p, POST к /chats/<id>/messages.

    SAFETY: only allowed когда draft frontmatter explicitly approved (action=execute).
    Caller (execute_draft) verified subtag and gate ahead of dispatch.
    """
    if not TOKEN:
        return {"success": False, "error": "YOUGILE_TOKEN not set"}

    safe_action = action.replace("\n", " ").replace("\r", " ").strip()[:1500]
    safe_title = task_title.replace("\n", " ").replace("\r", " ").strip()[:200]
    prompt = (
        f"You are writing a brief YouGile chat message ON BEHALF of the task owner "
        f"as part of an autonomous step execution.\n\n"
        f"Task: {safe_title or '(unspecified)'} (id {task_id[:8]})\n"
        f"Step {step_no} action: {safe_action}\n\n"
        f"Output ONLY the message body — no greeting, no signature, no markdown "
        f"fences. Plain text or simple inline markdown (bold/italic/links). "
        f"Match a peer-to-peer Russian work register (lowercase ok, technical "
        f"directness preferred). Keep it 1-3 sentences unless action clearly "
        f"requires longer. Do not say 'I am Claude' or any meta-commentary."
    )
    ok, msg = claude_generate(prompt, max_tokens=400)
    if not ok:
        return {"success": False, "error": f"claude_generate failed: {msg[:200]}"}

    url = f"{YOUGILE_API}/chats/{task_id}/messages"
    body = json.dumps({"text": msg}).encode("utf-8")
    try:
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
        return {
            "success": True,
            "output": f"posted msg id {data.get('id')} ({len(msg)} chars)",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


SCOPE_HANDLERS = {
    "vault": execute_vault_write,
    "git": execute_git_commit,
    "api": execute_api_read,
    "yougile": execute_yougile_post,
}


def execute_draft(path: Path, dry: bool = False) -> int:
    fm, body = load_draft(path)
    if fm.get("subtag") != "execute":
        print(f"ERROR: {path} not subtag=execute", file=sys.stderr)
        return 1
    if fm.get("posted") == "true":
        print(f"WARN: already executed (posted=true), skipping")
        return 0
    task_id = fm.get("task_id", "")
    task_title = fm.get("task_title", "")
    steps = parse_steps(body)
    if not steps:
        print(f"ERROR: no parseable steps в plan section", file=sys.stderr)
        return 1
    print(f"Task: {task_title} (id {task_id[:8]})")
    print(f"Steps: {len(steps)}\n")

    if dry:
        for s in steps:
            print(f"  [{s['scope']}] {s['no']}. {s['action']}")
        print("\nDry run — no execution.")
        return 0

    success_count = 0
    fail_count = 0
    for s in steps:
        scope = s["scope"]
        handler = SCOPE_HANDLERS.get(scope)
        if not handler:
            print(f"  ✗ step {s['no']}: unknown scope '{scope}'")
            log_action(
                kind="execute",
                scope=scope,
                step_no=s["no"],
                action=s["action"],
                success=False,
                error=f"unknown scope {scope}",
            )
            fail_count += 1
            continue
        result = handler(s["action"], task_id, s["no"], task_title)
        if result.get("success"):
            print(f"  ✓ step {s['no']} [{scope}]: {result.get('output', '')[:100]}")
            success_count += 1
        else:
            print(f"  ✗ step {s['no']} [{scope}]: {result.get('error', '')[:100]}")
            fail_count += 1
        log_action(
            kind="execute",
            scope=scope,
            step_no=s["no"],
            action=s["action"],
            success=result.get("success", False),
            output=result.get("output", ""),
            error=result.get("error", ""),
        )

    print(f"\n{success_count} succeeded, {fail_count} failed.")

    # Update frontmatter
    fm["posted"] = "true"
    fm["posted_at"] = datetime.now().isoformat(timespec="seconds")
    fm["decision"] = "executed" if fail_count == 0 else "partial"
    fm_lines = ["---"] + [f"{k}: {v}" for k, v in fm.items()] + ["---", ""]
    path.write_text("\n".join(fm_lines) + body.lstrip(), encoding="utf-8")
    return 0 if fail_count == 0 else 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--draft", required=True, help="Absolute path к approved execute-draft"
    )
    ap.add_argument(
        "--dry", action="store_true", help="Parse + show steps, no execution"
    )
    args = ap.parse_args()
    return execute_draft(Path(args.draft), dry=args.dry)


if __name__ == "__main__":
    sys.exit(main())
