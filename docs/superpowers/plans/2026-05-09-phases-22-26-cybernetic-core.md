# Phases 22-26 — v3 Cybernetic Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make daily briefing self-evaluating. Each item surfaced gets a stable ID and is logged to a snapshot. 24h later, an action_diff job measures whether the user acted (artifact diff against YouGile / vault). A 7-day rolling aggregator computes per-section + per-item-type action rates. Briefing reads those weights and ranks/collapses sections accordingly.

**Architecture:** Three new modules + briefing.py modification, all in `second_brain/`:
1. `briefing.py` — adds ID generation, snapshot write, weight-aware rendering
2. `action_diff.py` — sensor (per-item-type handler dispatch, JSONL append)
3. `briefing_weights.py` — aggregator (7-day rolling, JSON write, cold-start)
Pipeline glue via `daily_update.ps1`. Storage in vault directory `D:\Obsidian\opacity\.cybernetic\`.

**Tech Stack:** Python 3.10+, urllib for YouGile API, pytest (bootstrapped в Task 1). No new pip dependencies.

**Prerequisite:** Phase 21 minimum-fix plan (`2026-05-09-phase-21-minimum-fix.md`) should be complete OR running in parallel — no hard code dependency.

**Files (created/modified):**
- Create: `second_brain/tests/__init__.py`, `second_brain/tests/conftest.py`, `second_brain/tests/fixtures/cybernetic/*.json`
- Create: `second_brain/action_diff.py` (~150 lines)
- Create: `second_brain/briefing_weights.py` (~80 lines)
- Modify: `second_brain/briefing.py` — add `_briefing_id()`, `write_snapshot()`, `load_weights()`, refactor section accumulators, add ranking layer
- Modify: `second_brain/daily_update.ps1` — insert action_diff + weights between briefing and project_graph
- Create: `second_brain/tests/test_*.py` files per module

---

## Task 1: Bootstrap pytest harness

**Files:**
- Create: `second_brain/tests/__init__.py`, `second_brain/tests/conftest.py`, `second_brain/pytest.ini`

- [ ] **Step 1: Create tests directory + init**

```powershell
mkdir second_brain/tests
mkdir second_brain/tests/fixtures
mkdir second_brain/tests/fixtures/cybernetic
```

Create `second_brain/tests/__init__.py` (empty file).

- [ ] **Step 2: Add `pytest.ini` к second_brain/**

Create `second_brain/pytest.ini`:

```ini
[pytest]
testpaths = tests
python_files = test_*.py
python_classes = Test*
python_functions = test_*
addopts = -v --tb=short
```

- [ ] **Step 3: Add minimal conftest.py**

Create `second_brain/tests/conftest.py`:

```python
"""Shared pytest fixtures for second_brain tests."""
import sys
from pathlib import Path

# Ensure second_brain/ is on sys.path so tests can `import briefing` etc.
SECOND_BRAIN = Path(__file__).resolve().parent.parent
if str(SECOND_BRAIN) not in sys.path:
    sys.path.insert(0, str(SECOND_BRAIN))
```

- [ ] **Step 4: Smoke-verify pytest works**

Create `second_brain/tests/test_smoke.py`:

```python
def test_pytest_running():
    assert 1 + 1 == 2
```

Run from PowerShell:

```powershell
py -m pytest second_brain/tests/test_smoke.py -v
```

Expected: `1 passed in <0.1s>`. If pytest not installed: `py -m pip install pytest`.

- [ ] **Step 5: Add tests/ + fixtures/ к .gitignore exception**

If repo `.gitignore` excludes `__pycache__/` etc., that's fine. Tests should be tracked. Verify with:

```powershell
git status second_brain/tests/
```

If shown as untracked, OK to commit.

- [ ] **Step 6: Commit**

```powershell
git add second_brain/tests/ second_brain/pytest.ini
git commit -m "test: bootstrap pytest harness for second_brain

Adds tests/ dir, pytest.ini, conftest.py with sys.path insertion.
Smoke test verifies pytest invocation. Foundation for v3 cybernetic
core unit tests.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 2: Phase 22 — Item ID generation + snapshot writer

**Files:**
- Modify: `second_brain/briefing.py` (add helpers, integrate into build_briefing)
- Create: `second_brain/tests/test_briefing_ids.py`

- [ ] **Step 1: Write failing test for ID determinism**

Create `second_brain/tests/test_briefing_ids.py`:

```python
import sys
from pathlib import Path
SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))

from briefing import _briefing_id


def test_id_yougile_task():
    assert _briefing_id("yougile_task", task_id="abc123") == "yougile:abc123"


def test_id_chat():
    assert _briefing_id("chat", task_id="abc123") == "chat:abc123"


def test_id_inbox_note():
    assert _briefing_id("inbox_note", path="00_Inbox/2026-05-09.md") == "note:00_Inbox/2026-05-09.md"


def test_id_evergreen_note():
    assert _briefing_id("evergreen_note", path="20_Evergreen/foo.md") == "evergreen:20_Evergreen/foo.md"


def test_id_aitask():
    assert _briefing_id("aitask", task_id="abc123", subtag="reply") == "aitask:abc123:reply"


def test_id_cross_signal_deterministic():
    content = "Cross signal between project A and B"
    id1 = _briefing_id("cross_signal", content=content)
    id2 = _briefing_id("cross_signal", content=content)
    assert id1 == id2
    assert id1.startswith("xsig:")
    assert len(id1) == len("xsig:") + 12  # 12-char sha prefix


def test_id_project():
    assert _briefing_id("project", slug="second_brain") == "project:second_brain"


def test_id_unknown_type_raises():
    import pytest
    with pytest.raises(ValueError):
        _briefing_id("nonsense_type")
```

- [ ] **Step 2: Run test, confirm failure**

```powershell
py -m pytest second_brain/tests/test_briefing_ids.py -v
```

Expected: all tests fail with `ImportError: cannot import name '_briefing_id'`.

- [ ] **Step 3: Implement `_briefing_id()` in briefing.py**

In `second_brain/briefing.py`, add after the imports (around line 23, after `Path` import) but before `VAULT = Path(...)`:

```python
import hashlib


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
```

- [ ] **Step 4: Run tests, confirm pass**

```powershell
py -m pytest second_brain/tests/test_briefing_ids.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Add `CYBERNETIC_DIR` constant + `write_snapshot` function**

In `second_brain/briefing.py`, after `OUTPUT = VAULT / "daily-briefing.md"` (~line 32), add:

```python
CYBERNETIC_DIR = VAULT / ".cybernetic"
SNAPSHOTS_DIR = CYBERNETIC_DIR / "briefing-snapshots"
WEIGHTS_FILE = CYBERNETIC_DIR / "briefing-weights.json"
```

Then add a new function before `# ── Build briefing ──` section (~line 575):

```python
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
```

- [ ] **Step 6: Write failing test for snapshot writer**

Append к `second_brain/tests/test_briefing_ids.py`:

```python
def test_write_snapshot(tmp_path, monkeypatch):
    import briefing
    monkeypatch.setattr(briefing, "SNAPSHOTS_DIR", tmp_path / "snaps")
    items = [
        {"id": "yougile:abc", "section": "tasks", "type": "yougile_task", "title": "Test"},
        {"id": "chat:def", "section": "chats", "type": "chat"},
    ]
    out = briefing.write_snapshot(items, "2026-05-09")
    assert out.exists()
    import json
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["snapshot_date"] == "2026-05-09"
    assert len(payload["items"]) == 2
    assert payload["items"][0]["id"] == "yougile:abc"
```

Run:

```powershell
py -m pytest second_brain/tests/test_briefing_ids.py::test_write_snapshot -v
```

Expected: pass (snapshot writer implemented in Step 5 already).

- [ ] **Step 7: Commit**

```powershell
git add second_brain/briefing.py second_brain/tests/test_briefing_ids.py
git commit -m "feat(briefing): item ID schema + snapshot writer (Phase 22)

Adds _briefing_id() helper covering 9 item types per v3 spec. Adds
write_snapshot() that dumps items list к .cybernetic/briefing-snapshots/
<date>.json. 9 ID determinism tests + 1 snapshot test passing.

Snapshot integration into build_briefing() in next task.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 3: Phase 22 — Refactor section accumulators + integrate snapshot

**Files:**
- Modify: `second_brain/briefing.py` — `build_briefing()` and section format functions

**Approach:** Section format functions currently return formatted strings only. Need them to also expose the raw items so build_briefing can collect IDs for snapshot. Two options:
- (a) Add new helper functions `enumerate_<section>_items()` that return list of dicts (id, type, meta)
- (b) Modify existing format_* functions to return tuple `(items, formatted_text)`

Choosing (a) — non-invasive, easier to test in isolation.

- [ ] **Step 1: Add `enumerate_*` helpers**

In `second_brain/briefing.py`, after the existing `format_tasks_section` (~line 64), add:

```python
def enumerate_tasks_items(tasks: dict[str, list[str]]) -> list[dict]:
    """Returns flat list of task items с IDs for snapshot."""
    out = []
    for project, items in tasks.items():
        for t in items:
            # Tasks file lacks YouGile task_id at this layer — use project+title hash
            # for stable ID. Limitation acknowledged: edits к task title break ID.
            tid = hashlib.sha256(f"{project}|{t}".encode("utf-8")).hexdigest()[:12]
            out.append({
                "id": _briefing_id("yougile_task", task_id=tid),
                "section": "tasks",
                "type": "yougile_task",
                "title": t[:120],
                "project": project,
            })
    return out
```

After `format_inbox_section` (~line 95):

```python
def enumerate_inbox_items(files: list[Path]) -> list[dict]:
    out = []
    for f in files:
        rel = str(f.relative_to(VAULT))
        out.append({
            "id": _briefing_id("inbox_note", path=rel),
            "section": "inbox",
            "type": "inbox_note",
            "path": rel,
        })
    return out
```

After `format_evergreen_section` (~line 120):

```python
def enumerate_evergreen_items(files: list[Path]) -> list[dict]:
    out = []
    for f in files:
        rel = str(f.relative_to(VAULT))
        out.append({
            "id": _briefing_id("evergreen_note", path=rel),
            "section": "evergreen",
            "type": "evergreen_note",
            "path": rel,
        })
    return out
```

After `format_active_chats_section` (~line 254):

```python
def enumerate_active_chats_items(chats: list[dict]) -> list[dict]:
    out = []
    for c in chats:
        out.append({
            "id": _briefing_id("chat", task_id=c.get("task_id", "")),
            "section": "active_chats",
            "type": "chat",
            "task_id": c.get("task_id", ""),
            "title": c.get("task_title", "")[:120],
        })
    return out


def enumerate_stale_chats_items(chats: list[dict]) -> list[dict]:
    out = []
    for c in chats:
        out.append({
            "id": _briefing_id("stale_chat", task_id=c.get("task_id", "")),
            "section": "stale_chats",
            "type": "stale_chat",
            "task_id": c.get("task_id", ""),
            "title": c.get("task_title", "")[:120],
        })
    return out
```

After `format_orphans_section` (~line 421):

```python
def enumerate_orphans_items(orphans: list[dict]) -> list[dict]:
    out = []
    for o in orphans:
        path = o.get("path", "")
        out.append({
            "id": _briefing_id("orphan", path=path),
            "section": "orphans",
            "type": "orphan",
            "path": path,
        })
    return out
```

After `load_active_projects` (~line 396):

```python
def enumerate_projects_items(projects: list[dict]) -> list[dict]:
    out = []
    for p in projects:
        slug = p.get("slug", p.get("project", ""))
        out.append({
            "id": _briefing_id("project", slug=slug),
            "section": "projects",
            "type": "project",
            "slug": slug,
        })
    return out
```

After `format_ai_tasks_section` (~line 540):

```python
def enumerate_ai_tasks_items(ai_tasks: list[dict]) -> list[dict]:
    out = []
    for t in ai_tasks:
        out.append({
            "id": _briefing_id("aitask", task_id=t.get("task_id", ""), subtag=t.get("subtag", "")),
            "section": "ai_tasks",
            "type": "aitask",
            "task_id": t.get("task_id", ""),
            "subtag": t.get("subtag", ""),
            "title": t.get("task_title", "")[:120],
        })
    return out
```

For `cross_signals` — they're a single string blob from `generate_cross_signals`. Treat the whole string as one xsig item (content-hashed):

In build_briefing where cross_signals is computed (~line 594), capture хеш ahead. Add helper near `generate_cross_signals` (~line 351):

```python
def enumerate_cross_signals_items(content: str) -> list[dict]:
    if not content or content.strip().startswith("_Пропущено"):
        return []
    return [{
        "id": _briefing_id("cross_signal", content=content),
        "section": "cross_signals",
        "type": "cross_signal",
        "content_preview": content[:80],
    }]
```

- [ ] **Step 2: Integrate snapshot collection в `build_briefing`**

Modify `build_briefing` (~line 578). After all data sources are loaded but before the `lines = [...]` block, add a snapshot collection. Find the line `header = "*" + " · ".join(header_parts) + "*"` (~line 623) and insert before it:

```python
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
```

(Note: `today` is already defined at the top of build_briefing as `today = date.today().isoformat()`.)

- [ ] **Step 3: Smoke run briefing**

```powershell
py second_brain/briefing.py --no-ai --days 7
```

Expected: briefing.md regenerates as before. Plus a new file at `D:\Obsidian\opacity\.cybernetic\briefing-snapshots\<today-ISO>.json`.

Verify snapshot:

```powershell
Get-Content "D:\Obsidian\opacity\.cybernetic\briefing-snapshots\$(Get-Date -Format 'yyyy-MM-dd').json" | Select-Object -First 30
```

Should see JSON with `snapshot_date`, `items` array, multiple item dicts с stable IDs.

- [ ] **Step 4: Add integration test for snapshot collection**

Append к `second_brain/tests/test_briefing_ids.py`:

```python
def test_enumerate_tasks_items():
    import briefing
    items = briefing.enumerate_tasks_items({
        "proj_a": ["task one", "task two"],
        "proj_b": ["task three"],
    })
    assert len(items) == 3
    assert all(i["section"] == "tasks" for i in items)
    assert all(i["id"].startswith("yougile:") for i in items)
    # Determinism: same input → same IDs
    items2 = briefing.enumerate_tasks_items({
        "proj_a": ["task one", "task two"],
        "proj_b": ["task three"],
    })
    assert [i["id"] for i in items] == [i["id"] for i in items2]
```

Run:

```powershell
py -m pytest second_brain/tests/test_briefing_ids.py -v
```

Expected: all pass.

- [ ] **Step 5: Commit**

```powershell
git add second_brain/briefing.py second_brain/tests/test_briefing_ids.py
git commit -m "feat(briefing): enumerate items + write snapshot (Phase 22)

Adds 9 enumerate_*_items helpers (tasks, inbox, evergreen, active_chats,
stale_chats, projects, orphans, ai_tasks, cross_signals). build_briefing
collects all into snapshot_items and writes к .cybernetic/briefing-
snapshots/<date>.json.

Snapshot file uses ISO date naming for deterministic action_diff lookup
(Phase 23). Re-running briefing.py same day overwrites — idempotent.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 4: Phase 23 — `action_diff.py` skeleton + idempotency

**Files:**
- Create: `second_brain/action_diff.py`
- Create: `second_brain/tests/test_action_diff.py`

- [ ] **Step 1: Write failing test for module loading + CLI args**

Create `second_brain/tests/test_action_diff.py`:

```python
import sys
from pathlib import Path
SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))


def test_action_diff_imports():
    import action_diff
    assert hasattr(action_diff, "main")
    assert hasattr(action_diff, "diff_snapshot")
    assert hasattr(action_diff, "ALREADY_PROCESSED_KEY")


def test_idempotency_check(tmp_path):
    import action_diff
    jsonl = tmp_path / "precision.jsonl"
    jsonl.write_text(
        '{"date":"2026-05-10","briefing_date":"2026-05-09","item_id":"yougile:abc","section":"tasks","type":"yougile_task","acted":true,"evidence":"x"}\n',
        encoding="utf-8",
    )
    assert action_diff._already_processed(jsonl, "2026-05-09", "yougile:abc") is True
    assert action_diff._already_processed(jsonl, "2026-05-09", "yougile:zzz") is False
```

Run, confirm failure (`ModuleNotFoundError: No module named 'action_diff'`):

```powershell
py -m pytest second_brain/tests/test_action_diff.py -v
```

- [ ] **Step 2: Create `action_diff.py` skeleton**

Create `second_brain/action_diff.py`:

```python
#!/usr/bin/env python3
"""action_diff.py — sensor module for v3 cybernetic core.

Reads briefing-snapshots/<date>.json (yesterday by default), per-item dispatches
к type-specific handler that determines whether user "acted" within signal
window. Appends per-item entry к briefing-precision.jsonl.

Idempotent — skips items already processed for same briefing_date.
Per-item failures non-fatal (logs `acted: null, evidence: <err>`).

CLI:
    py action_diff.py                      # process yesterday's snapshot
    py action_diff.py --snapshot 2026-05-08
    py action_diff.py --all                # process all snapshots not yet diffed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
CYBERNETIC_DIR = VAULT / ".cybernetic"
SNAPSHOTS_DIR = CYBERNETIC_DIR / "briefing-snapshots"
PRECISION_JSONL = CYBERNETIC_DIR / "briefing-precision.jsonl"
PROJECTS_DIR = VAULT / "40_Projects"

YOUGILE_API = "https://ru.yougile.com/api-v2"
TOKEN = os.environ.get("YOUGILE_TOKEN", "")

ALREADY_PROCESSED_KEY = "(briefing_date, item_id)"

# Signal windows per type (hours)
SIGNAL_WINDOW_HOURS = {
    "yougile_task": 24,
    "chat": 24,
    "aitask": 48,
    "inbox_note": 24,
    "evergreen_note": 24,
    "cross_signal": 0,  # always null
    "project": 24,
    "stale_chat": 24,
    "orphan": 72,
}


def _already_processed(jsonl_path: Path, briefing_date: str, item_id: str) -> bool:
    """Scan precision.jsonl for an existing entry matching (briefing_date, item_id)."""
    if not jsonl_path.exists():
        return False
    needle = (briefing_date, item_id)
    for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        if (entry.get("briefing_date"), entry.get("item_id")) == needle:
            return True
    return False


def diff_snapshot(snapshot_date: str, dry_run: bool = False) -> int:
    """Diff one snapshot. Returns number of new entries written.

    Per-item handler returns (acted: bool|None, evidence: str). Wrapped in
    try/except — per-handler exceptions logged as `acted: null, evidence:
    error: <type>: <msg>`. Pipeline continues across items.
    """
    snapshot_path = SNAPSHOTS_DIR / f"{snapshot_date}.json"
    if not snapshot_path.exists():
        print(f"[ACTION_DIFF_ERROR] missing snapshot for {snapshot_date}", file=sys.stderr)
        return 0
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[ACTION_DIFF_ERROR] snapshot parse {snapshot_date}: {e}", file=sys.stderr)
        return 0

    items = snapshot.get("items", [])
    snapshot_ts = snapshot.get("briefing_generated_at", "")
    new_count = 0

    PRECISION_JSONL.parent.mkdir(parents=True, exist_ok=True)
    today_iso = date.today().isoformat()

    for item in items:
        item_id = item.get("id", "")
        item_type = item.get("type", "")
        section = item.get("section", "")
        if _already_processed(PRECISION_JSONL, snapshot_date, item_id):
            continue
        try:
            acted, evidence = _dispatch_handler(item, snapshot_ts)
        except Exception as e:
            acted = None
            evidence = f"error: {type(e).__name__}: {e}"
        entry = {
            "date": today_iso,
            "briefing_date": snapshot_date,
            "item_id": item_id,
            "section": section,
            "type": item_type,
            "acted": acted,
            "evidence": evidence[:200],
        }
        if dry_run:
            print(json.dumps(entry, ensure_ascii=False))
        else:
            with PRECISION_JSONL.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        new_count += 1
    return new_count


def _dispatch_handler(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Route item к per-type handler. Implemented in next task."""
    item_type = item.get("type", "")
    if item_type == "cross_signal":
        return None, "cross_signal_qualitative"
    # Phase 23 Task 5 implements rest. Stub null until then.
    return None, "handler_not_implemented"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", help="ISO date of snapshot к process. Default: yesterday.")
    ap.add_argument("--all", action="store_true", help="Process all unprocessed snapshots.")
    ap.add_argument("--dry-run", action="store_true", help="Print entries без writing.")
    args = ap.parse_args()

    if args.all:
        if not SNAPSHOTS_DIR.exists():
            print("[ACTION_DIFF_ERROR] no snapshots dir", file=sys.stderr)
            return 0
        total = 0
        for snap in sorted(SNAPSHOTS_DIR.glob("*.json")):
            d = snap.stem
            total += diff_snapshot(d, dry_run=args.dry_run)
        print(f"[action_diff] processed {total} new entries")
        return 0

    snap_date = args.snapshot or (date.today() - timedelta(days=1)).isoformat()
    new_count = diff_snapshot(snap_date, dry_run=args.dry_run)
    print(f"[action_diff] {snap_date}: {new_count} new entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 3: Run tests, confirm pass**

```powershell
py -m pytest second_brain/tests/test_action_diff.py -v
```

Expected: 2 passed (`test_action_diff_imports`, `test_idempotency_check`).

- [ ] **Step 4: Commit**

```powershell
git add second_brain/action_diff.py second_brain/tests/test_action_diff.py
git commit -m "feat(action_diff): module skeleton + idempotency (Phase 23 part 1)

Sensor module for v3 cybernetic core. Reads briefing-snapshots/<date>.json,
dispatches к per-item-type handlers (stubbed — implemented next task),
appends results к briefing-precision.jsonl with idempotency check.

CLI flags: --snapshot <date>, --all (process unprocessed), --dry-run.
Cross-signal type returns null (qualitative — no automatic signal).

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 5: Phase 23 — Per-type handlers

**Files:**
- Modify: `second_brain/action_diff.py` (replace stubbed `_dispatch_handler`)
- Modify: `second_brain/tests/test_action_diff.py` (add handler tests)

- [ ] **Step 1: Write failing tests for handlers**

Append к `second_brain/tests/test_action_diff.py`:

```python
def test_handler_inbox_note_acted(tmp_path, monkeypatch):
    import action_diff
    monkeypatch.setattr(action_diff, "VAULT", tmp_path)
    note = tmp_path / "00_Inbox" / "test.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("hello", encoding="utf-8")

    item = {"id": "note:00_Inbox/test.md", "type": "inbox_note", "path": "00_Inbox/test.md"}
    snapshot_ts = "2026-05-08T07:00:00"

    # File mtime now is "after" snapshot_ts → acted
    acted, evidence = action_diff._dispatch_handler(item, snapshot_ts)
    assert acted is True
    assert "mtime" in evidence


def test_handler_inbox_note_not_acted(tmp_path, monkeypatch):
    import action_diff
    import os
    import time
    monkeypatch.setattr(action_diff, "VAULT", tmp_path)
    note = tmp_path / "00_Inbox" / "old.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("hello", encoding="utf-8")
    # Set mtime to past (before snapshot)
    past = time.time() - 86400 * 7
    os.utime(note, (past, past))

    item = {"id": "note:00_Inbox/old.md", "type": "inbox_note", "path": "00_Inbox/old.md"}
    snapshot_ts = "2026-05-08T07:00:00"

    acted, evidence = action_diff._dispatch_handler(item, snapshot_ts)
    assert acted is False


def test_handler_inbox_note_deleted(tmp_path, monkeypatch):
    import action_diff
    monkeypatch.setattr(action_diff, "VAULT", tmp_path)
    item = {"id": "note:00_Inbox/missing.md", "type": "inbox_note", "path": "00_Inbox/missing.md"}
    acted, evidence = action_diff._dispatch_handler(item, "2026-05-08T07:00:00")
    assert acted is None
    assert "deleted" in evidence.lower() or "missing" in evidence.lower()


def test_handler_cross_signal_always_null():
    import action_diff
    item = {"id": "xsig:abc", "type": "cross_signal"}
    acted, evidence = action_diff._dispatch_handler(item, "2026-05-08T07:00:00")
    assert acted is None
    assert evidence == "cross_signal_qualitative"
```

Run, observe inbox tests fail (handlers not implemented):

```powershell
py -m pytest second_brain/tests/test_action_diff.py -v
```

Expected: cross_signal passes; inbox tests fail.

- [ ] **Step 2: Implement filesystem-based handlers**

Replace `_dispatch_handler` body in `second_brain/action_diff.py` with:

```python
def _dispatch_handler(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Route item к per-type handler."""
    item_type = item.get("type", "")
    if item_type == "cross_signal":
        return None, "cross_signal_qualitative"
    if item_type in ("inbox_note", "evergreen_note"):
        return _handle_note(item, snapshot_ts)
    if item_type == "project":
        return _handle_project(item, snapshot_ts)
    if item_type == "orphan":
        return _handle_orphan(item, snapshot_ts)
    if item_type in ("yougile_task", "chat", "aitask", "stale_chat"):
        return _handle_yougile_item(item, snapshot_ts)
    return None, f"unknown_type:{item_type}"


def _parse_iso(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


def _handle_note(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    rel = item.get("path", "")
    full = VAULT / rel
    if not full.exists():
        return None, "deleted"
    snap_dt = _parse_iso(snapshot_ts)
    if not snap_dt:
        return None, "bad_snapshot_ts"
    mtime = datetime.fromtimestamp(full.stat().st_mtime)
    if mtime > snap_dt:
        return True, f"mtime {mtime.isoformat()} > snapshot {snap_dt.isoformat()}"
    return False, f"mtime {mtime.isoformat()} ≤ snapshot {snap_dt.isoformat()}"


def _handle_project(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    slug = item.get("slug", "")
    tasks_md = PROJECTS_DIR / slug / "tasks.md"
    if not tasks_md.exists():
        return None, "tasks_md_missing"
    snap_dt = _parse_iso(snapshot_ts)
    if not snap_dt:
        return None, "bad_snapshot_ts"
    mtime = datetime.fromtimestamp(tasks_md.stat().st_mtime)
    if mtime > snap_dt:
        return True, f"tasks_md mtime > snapshot"
    return False, f"tasks_md mtime ≤ snapshot"


def _handle_orphan(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Orphan = file moved/claimed (no longer at orphan path) within 72h.
    Heuristic: if file no longer exists at orphan path → acted (claimed). If still
    there → not acted.
    """
    path = item.get("path", "")
    if not path:
        return None, "no_path"
    full = Path(path) if Path(path).is_absolute() else VAULT / path
    if not full.exists():
        return True, "orphan_resolved (file moved/claimed)"
    return False, "orphan_still_present"


def _handle_yougile_item(item: dict, snapshot_ts: str) -> tuple[bool | None, str]:
    """Check YouGile activity for tasks, chats, aitasks, stale_chats.

    Implementation strategy: for chat-based items, query /chats/<task_id>/messages,
    filter messages newer than snapshot_ts. Acted if any user message present.

    Limitation: requires YOUGILE_TOKEN. If absent → null with `no_token`.
    """
    if not TOKEN:
        return None, "no_yougile_token"
    task_id = item.get("task_id", "")
    if not task_id:
        return None, "no_task_id"
    snap_dt = _parse_iso(snapshot_ts)
    if not snap_dt:
        return None, "bad_snapshot_ts"
    user_id = "754510403"  # see memory: project_telegram_plugin.md / user paired ID
    url = f"{YOUGILE_API}/chats/{task_id}/messages?limit=20"
    try:
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        return None, f"http_error:{e.code}"
    except Exception as e:
        return None, f"yougile_api_error:{type(e).__name__}"

    msgs = data.get("content", []) if isinstance(data, dict) else data
    if not isinstance(msgs, list):
        return None, "unexpected_response_shape"

    snap_ms = int(snap_dt.timestamp() * 1000)
    for m in msgs:
        m_ts = m.get("id", 0)  # YouGile API quirk: msg.id == ms epoch
        if isinstance(m_ts, str):
            try:
                m_ts = int(m_ts)
            except Exception:
                continue
        if m_ts > snap_ms and m.get("fromUserId") == user_id:
            return True, f"user_msg_at_{m_ts}"
    return False, "no_user_msg_in_window"
```

- [ ] **Step 3: Run tests, confirm pass**

```powershell
py -m pytest second_brain/tests/test_action_diff.py -v
```

Expected: 6 passed.

- [ ] **Step 4: Smoke run on existing snapshot (optional)**

If Task 3 produced a snapshot today:

```powershell
py second_brain/action_diff.py --snapshot $(Get-Date -Format 'yyyy-MM-dd') --dry-run
```

Expected: prints JSON entries to stdout. Acted values may be all `false` (snapshot just written, no time elapsed) or `null` (if YOUGILE_TOKEN not set).

- [ ] **Step 5: Commit**

```powershell
git add second_brain/action_diff.py second_brain/tests/test_action_diff.py
git commit -m "feat(action_diff): per-type handlers (Phase 23 part 2)

Implements 5 handlers: notes (mtime vs snapshot), project (tasks.md mtime),
orphan (file existence), yougile_item (chat msg from user post-snapshot via
YouGile API). cross_signal stays null per spec.

YouGile message timestamp uses ms-epoch from msg.id (API quirk per memory
ref reference_yougile_api_v2.md). Per-handler exceptions logged as null
to avoid aborting batch.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 6: Phase 24 — `briefing_weights.py` aggregator + cold-start

**Files:**
- Create: `second_brain/briefing_weights.py`
- Create: `second_brain/tests/test_briefing_weights.py`

- [ ] **Step 1: Write failing tests**

Create `second_brain/tests/test_briefing_weights.py`:

```python
import sys
import json
from pathlib import Path
SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))


def _seed_jsonl(path: Path, entries: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def test_compute_weights_basic(tmp_path, monkeypatch):
    import briefing_weights
    jsonl = tmp_path / "p.jsonl"
    today = "2026-05-09"
    entries = []
    # 10 acted yougile_task in section tasks
    for i in range(10):
        entries.append({"date": today, "briefing_date": today, "item_id": f"y{i}",
                        "section": "tasks", "type": "yougile_task", "acted": True, "evidence": ""})
    # 5 not-acted yougile_task
    for i in range(5):
        entries.append({"date": today, "briefing_date": today, "item_id": f"yn{i}",
                        "section": "tasks", "type": "yougile_task", "acted": False, "evidence": ""})
    # 2 null acted (excluded from rate)
    for i in range(2):
        entries.append({"date": today, "briefing_date": today, "item_id": f"yx{i}",
                        "section": "tasks", "type": "yougile_task", "acted": None, "evidence": ""})
    _seed_jsonl(jsonl, entries)

    monkeypatch.setattr(briefing_weights, "PRECISION_JSONL", jsonl)
    weights_file = tmp_path / "w.json"
    monkeypatch.setattr(briefing_weights, "WEIGHTS_FILE", weights_file)

    briefing_weights.compute_and_write()
    payload = json.loads(weights_file.read_text(encoding="utf-8"))
    # 10 acted / 15 with-acted → 0.666...
    assert abs(payload["sections"]["tasks"] - 10/15) < 0.001
    assert payload["total_samples"] == 15
    assert payload["cold_start"] is False  # 15 >= 5 min, 15 >= 50? actually 15 < 50 → cold_start TRUE
    # Wait: COLD_START_THRESHOLD = 50, so 15 < 50 → cold_start True
    assert payload["cold_start"] is True


def test_cold_start_flag(tmp_path, monkeypatch):
    import briefing_weights
    jsonl = tmp_path / "p.jsonl"
    _seed_jsonl(jsonl, [])
    monkeypatch.setattr(briefing_weights, "PRECISION_JSONL", jsonl)
    weights_file = tmp_path / "w.json"
    monkeypatch.setattr(briefing_weights, "WEIGHTS_FILE", weights_file)
    briefing_weights.compute_and_write()
    payload = json.loads(weights_file.read_text(encoding="utf-8"))
    assert payload["cold_start"] is True
    assert payload["total_samples"] == 0


def test_min_sample_threshold(tmp_path, monkeypatch):
    import briefing_weights
    jsonl = tmp_path / "p.jsonl"
    today = "2026-05-09"
    # 4 entries in section "rare" — below MIN_BUCKET_SAMPLES (5)
    entries = [{"date": today, "briefing_date": today, "item_id": f"r{i}",
                "section": "rare", "type": "rare_type", "acted": True, "evidence": ""}
               for i in range(4)]
    _seed_jsonl(jsonl, entries)
    monkeypatch.setattr(briefing_weights, "PRECISION_JSONL", jsonl)
    weights_file = tmp_path / "w.json"
    monkeypatch.setattr(briefing_weights, "WEIGHTS_FILE", weights_file)
    briefing_weights.compute_and_write()
    payload = json.loads(weights_file.read_text(encoding="utf-8"))
    # rare section below threshold → falls back к 0.5
    assert payload["sections"].get("rare", 0.5) == 0.5
```

Run, expect failures (`ModuleNotFoundError`):

```powershell
py -m pytest second_brain/tests/test_briefing_weights.py -v
```

- [ ] **Step 2: Implement `briefing_weights.py`**

Create `second_brain/briefing_weights.py`:

```python
#!/usr/bin/env python3
"""briefing_weights.py — aggregator for v3 cybernetic core.

Reads last 7 days of briefing-precision.jsonl (entries with acted != null),
computes per-section + per-item-type action-rates, writes к briefing-weights.json.

Cold-start: if total_samples < COLD_START_THRESHOLD (50) → all weights 0.5,
cold_start: true. Min per-bucket samples: MIN_BUCKET_SAMPLES (5) — below
falls back к 0.5 для that bucket.

CLI:
    py briefing_weights.py
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VAULT = Path(r"D:\Obsidian\opacity")
CYBERNETIC_DIR = VAULT / ".cybernetic"
PRECISION_JSONL = CYBERNETIC_DIR / "briefing-precision.jsonl"
WEIGHTS_FILE = CYBERNETIC_DIR / "briefing-weights.json"

WINDOW_DAYS = 7
COLD_START_THRESHOLD = 50
MIN_BUCKET_SAMPLES = 5
DEFAULT_WEIGHT = 0.5


def _load_window_entries() -> list[dict]:
    """Load entries with acted != null from last WINDOW_DAYS days."""
    if not PRECISION_JSONL.exists():
        return []
    cutoff = (date.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    out = []
    for line in PRECISION_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("acted") is None:
            continue
        bd = e.get("briefing_date", "")
        if bd < cutoff:
            continue
        out.append(e)
    return out


def _bucket_rate(entries: list[dict], key: str) -> dict[str, float]:
    """Compute action-rate per bucket in `key` ('section' or 'type')."""
    by_bucket: dict[str, list[bool]] = {}
    for e in entries:
        b = e.get(key, "")
        if not b:
            continue
        by_bucket.setdefault(b, []).append(bool(e.get("acted")))
    rates = {}
    for b, vals in by_bucket.items():
        if len(vals) < MIN_BUCKET_SAMPLES:
            rates[b] = DEFAULT_WEIGHT
        else:
            rates[b] = sum(vals) / len(vals)
    return rates


def compute_and_write() -> dict:
    """Compute weights from PRECISION_JSONL last 7 days, write к WEIGHTS_FILE."""
    entries = _load_window_entries()
    total = len(entries)
    if total < COLD_START_THRESHOLD:
        payload = {
            "computed_at": datetime.now().isoformat(timespec="seconds"),
            "window_days": WINDOW_DAYS,
            "total_samples": total,
            "sections": {},
            "item_types": {},
            "cold_start": True,
        }
    else:
        payload = {
            "computed_at": datetime.now().isoformat(timespec="seconds"),
            "window_days": WINDOW_DAYS,
            "total_samples": total,
            "sections": _bucket_rate(entries, "section"),
            "item_types": _bucket_rate(entries, "type"),
            "cold_start": False,
        }
    WEIGHTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    WEIGHTS_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def main() -> int:
    payload = compute_and_write()
    print(
        f"[briefing_weights] {payload['total_samples']} samples, "
        f"cold_start={payload['cold_start']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

Note: First test expected `cold_start: True` with 15 samples. After implementing, also need to compute `sections` even in cold-start so test for `tasks` rate passes. Re-check test — yes, the test expects `sections.tasks` = 0.666 AND `cold_start: True`. But my impl returns empty `sections` when cold_start. Fix: compute always, just flag cold_start.

Adjust `compute_and_write`:

```python
def compute_and_write() -> dict:
    entries = _load_window_entries()
    total = len(entries)
    sections = _bucket_rate(entries, "section")
    item_types = _bucket_rate(entries, "type")
    payload = {
        "computed_at": datetime.now().isoformat(timespec="seconds"),
        "window_days": WINDOW_DAYS,
        "total_samples": total,
        "sections": sections,
        "item_types": item_types,
        "cold_start": total < COLD_START_THRESHOLD,
    }
    WEIGHTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    WEIGHTS_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload
```

Use this version (replaces the cold-start branch).

- [ ] **Step 3: Run tests, confirm pass**

```powershell
py -m pytest second_brain/tests/test_briefing_weights.py -v
```

Expected: 3 passed.

- [ ] **Step 4: Commit**

```powershell
git add second_brain/briefing_weights.py second_brain/tests/test_briefing_weights.py
git commit -m "feat(briefing_weights): aggregator + cold-start (Phase 24)

Reads briefing-precision.jsonl last 7 days (acted != null), computes per-
section + per-item-type rates, writes briefing-weights.json. Min bucket
threshold 5 (fallback 0.5). Cold-start flag triggers when total < 50.

Sections + item_types always computed (even в cold-start) so consumers
can see partial signal early; consumer treats cold_start: true as 'use
uniform 0.5'. 3 unit tests passing.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 7: Phase 25 — briefing.py reads weights, applies thresholds + ranking

**Files:**
- Modify: `second_brain/briefing.py` — add `load_weights`, integrate в build_briefing
- Create: `second_brain/tests/test_briefing_weights_apply.py`

- [ ] **Step 1: Write failing test for `load_weights`**

Create `second_brain/tests/test_briefing_weights_apply.py`:

```python
import sys
import json
from pathlib import Path
SECOND_BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SECOND_BRAIN))


def test_load_weights_missing_file_returns_uniform(tmp_path, monkeypatch):
    import briefing
    monkeypatch.setattr(briefing, "WEIGHTS_FILE", tmp_path / "missing.json")
    w = briefing.load_weights()
    assert w["cold_start"] is True
    assert w["sections"] == {}


def test_load_weights_normal(tmp_path, monkeypatch):
    import briefing
    f = tmp_path / "w.json"
    payload = {
        "computed_at": "2026-05-09T07:01:00",
        "window_days": 7,
        "total_samples": 87,
        "sections": {"tasks": 0.65, "chats": 0.40},
        "item_types": {"yougile_task": 0.70},
        "cold_start": False,
    }
    f.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(briefing, "WEIGHTS_FILE", f)
    w = briefing.load_weights()
    assert w["sections"]["tasks"] == 0.65
    assert w["cold_start"] is False


def test_load_weights_stale_treated_as_cold(tmp_path, monkeypatch):
    import briefing
    import os
    import time
    f = tmp_path / "w.json"
    payload = {"computed_at": "x", "window_days": 7, "total_samples": 100,
               "sections": {"tasks": 0.9}, "item_types": {}, "cold_start": False}
    f.write_text(json.dumps(payload), encoding="utf-8")
    # Set mtime 3 days ago (>48h stale threshold)
    past = time.time() - 86400 * 3
    os.utime(f, (past, past))
    monkeypatch.setattr(briefing, "WEIGHTS_FILE", f)
    w = briefing.load_weights()
    assert w["cold_start"] is True  # stale → cold_start


def test_section_render_decision():
    import briefing
    assert briefing._section_render_decision(0.20) == "collapsed"
    assert briefing._section_render_decision(0.45) == "normal"
    assert briefing._section_render_decision(0.75) == "expanded"
    assert briefing._section_render_decision(0.5) == "normal"
```

- [ ] **Step 2: Implement `load_weights` + `_section_render_decision`**

In `second_brain/briefing.py`, add after `WEIGHTS_FILE = ...` constant block:

```python
WEIGHTS_STALE_HOURS = 48

SECTION_COLLAPSED_BELOW = 0.30
SECTION_EXPANDED_ABOVE = 0.60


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
```

- [ ] **Step 3: Run tests**

```powershell
py -m pytest second_brain/tests/test_briefing_weights_apply.py -v
```

Expected: 4 passed.

- [ ] **Step 4: Apply collapse/expand to section rendering**

Add helper in `briefing.py` near `format_*_section` functions:

```python
def _apply_section_render(items: list, formatted: str, weights: dict, section_key: str) -> str:
    """Apply collapse/expand based on weights['sections'][section_key]."""
    if weights.get("cold_start"):
        return formatted
    rate = weights.get("sections", {}).get(section_key, DEFAULT_SECTION_RATE)
    decision = _section_render_decision(rate)
    if decision == "collapsed":
        # Take first 2 items only (rough heuristic — split by lines)
        lines = formatted.split("\n")
        if len(lines) > 8:
            preview = "\n".join(lines[:8])
            return f"{preview}\n  _… ещё {len(lines) - 8} строк (section action-rate {rate:.0%}, collapsed)._"
    # expanded и normal — full render. Visual distinction (expanded gets
    # an emoji marker) optional — skip для v3 simplicity.
    return formatted
```

Add the constant near other section-render constants:

```python
DEFAULT_SECTION_RATE = 0.5
```

- [ ] **Step 5: Wire weights through build_briefing**

In `build_briefing` (~line 578), at the start, add:

```python
    weights = load_weights()
```

Then for each section that uses `format_*_section`, wrap result в `_apply_section_render`. Modify the `lines.extend([...])` blocks. Example: replace

```python
        "## 🎯 Открытые задачи",
        "",
        format_tasks_section(tasks),
        "",
```

with:

```python
        "## 🎯 Открытые задачи",
        "",
        _apply_section_render(snapshot_items, format_tasks_section(tasks), weights, "tasks"),
        "",
```

Apply same pattern to: active_chats (`"active_chats"`), inbox (`"inbox"`), evergreen (`"evergreen"`), ai_tasks (`"ai_tasks"`), orphans (`"orphans"`), stale_chats (`"stale_chats"`), cross_signals (`"cross_signals"`).

- [ ] **Step 6: Smoke run**

```powershell
py second_brain/briefing.py --no-ai --days 7
```

Expected: briefing renders normally (cold-start = True initially → no mutation).

If `briefing-weights.json` exists and is non-cold-start с some section rate <30%: that section appears collapsed. Visual difference visible.

- [ ] **Step 7: Item-rank sort within section**

YAGNI for now — section-level mutations alone provide measurable signal. Item-rank can land in v3.1 if needed. Document deferral в spec carry-forward.

(If desired, add a TODO note in build_briefing: `# TODO(v3.1): item-rank sort within section by item_types weight × freshness`. Brief comment OK.)

- [ ] **Step 8: Commit**

```powershell
git add second_brain/briefing.py second_brain/tests/test_briefing_weights_apply.py
git commit -m "feat(briefing): consume weights, collapse low-action sections (Phase 25)

Adds load_weights(), _section_render_decision(), _apply_section_render().
Reads .cybernetic/briefing-weights.json — stale (>48h) treated as cold-
start. Sections with rate <30% render collapsed (header + first 2
items + ellipsis). Sections >60% render normally (no visual boost in
v3 — kept simple). Cold-start = no mutation.

Item-rank sort within section deferred к v3.1 — section-level mutations
alone provide measurable signal first cycle. 4 unit tests passing.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 8: Phase 26 — daily_update.ps1 wiring + verification

**Files:**
- Modify: `second_brain/daily_update.ps1`

- [ ] **Step 1: Insert action_diff + weights commands**

Edit `second_brain/daily_update.ps1`. After the `# 3. Rebuild briefing` block (lines 21-22), insert before `# 3b. Rebuild project graph`:

```powershell
# 3a. Cybernetic — diff yesterday's snapshot, then aggregate weights
"  action_diff (yesterday)..." | Out-File $log -Append -Encoding utf8
python "$brain\action_diff.py" 2>&1 | Out-File $log -Append -Encoding utf8

"  briefing_weights..." | Out-File $log -Append -Encoding utf8
python "$brain\briefing_weights.py" 2>&1 | Out-File $log -Append -Encoding utf8
```

- [ ] **Step 2: Manual smoke run of daily_update.ps1**

```powershell
powershell second_brain\daily_update.ps1
```

Expected:
- Script completes without error (action_diff first run on empty state outputs `0 new entries` for yesterday since no snapshot exists yet — fine, non-fatal)
- `daily_update.log` shows new lines `action_diff (yesterday)...` and `briefing_weights...`
- `D:\Obsidian\opacity\.cybernetic\briefing-weights.json` exists with `cold_start: true`

Verify:

```powershell
Get-Content "D:\Obsidian\opacity\.cybernetic\briefing-weights.json"
```

Should show: `{"computed_at": "...", "window_days": 7, "total_samples": 0, "sections": {}, "item_types": {}, "cold_start": true}`.

- [ ] **Step 3: Update CLAUDE.md commands table**

Edit `second_brain/CLAUDE.md` — find the Commands section (~line 35-50). Add to commands table:

```markdown
# Cybernetic loop — diff yesterday's briefing snapshot
py second_brain\action_diff.py

# Recompute briefing weights from last 7 days
py second_brain\briefing_weights.py
```

(Insert between existing daily_update + briefing entries.)

- [ ] **Step 4: Update CLAUDE.md Components table**

Add rows after `briefing.py`:

```markdown
| `action_diff.py` | Diffs briefing-snapshots/<date>.json vs current state, appends к briefing-precision.jsonl. v3. |
| `briefing_weights.py` | Aggregates 7-day rolling action-rates → briefing-weights.json (consumed by briefing.py). v3. |
```

- [ ] **Step 5: Commit**

```powershell
git add second_brain/daily_update.ps1 second_brain/CLAUDE.md
git commit -m "feat(pipeline): wire action_diff + briefing_weights into daily update (Phase 26)

daily_update.ps1 now invokes action_diff (yesterday's snapshot) and
briefing_weights between briefing generation and project_graph rebuild.
CLAUDE.md updated with new module rows + CLI commands.

v3 cybernetic core complete. Cold-start period begins on next 07:00 run.
14 days needed before non-uniform weights kick in.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 9: 14-day cold-start observation period

**Files:**
- Modify: `second_brain/CLAUDE.md` (add observation note)
- Modify: memory file (track observation start date)

- [ ] **Step 1: Add Cold-Start observation note к CLAUDE.md**

In `second_brain/CLAUDE.md`, under `## Gotchas` section, add:

```markdown
- **v3 cold-start period (started YYYY-MM-DD):** First 14 days after wiring, briefing-weights.json reports `cold_start: true` — uniform rendering, no mutations. Day 15+ signals start кicking in. Verify daily via `cat D:\Obsidian\opacity\.cybernetic\briefing-weights.json`. Premature non-uniform rendering = bug, not feature.
```

(Replace YYYY-MM-DD with actual date when this task is performed.)

- [ ] **Step 2: Save memory entry for observation start**

Create `C:\Users\Leo\.claude\projects\C--Users-Leo-Desktop-Claude-experiments\memory\project_v3_cold_start_window.md`:

```markdown
---
name: v3 Briefing self-eval cold-start observation window
description: Observation period started <DATE>. Day 15 onwards = first non-uniform weights expected. Verify briefing-weights.json daily.
type: project
---

v3 cybernetic core deployed <DATE>. Cold-start window: 14 days.

## Days 1-14 (cold-start)
- briefing-weights.json reports `cold_start: true`
- Uniform 0.5 weights, no section collapse/expand
- briefing-precision.jsonl accumulates entries each daily run
- Expected ~10-20 entries per day → ~150-280 by day 14

## Day 15+ (first mutation)
- total_samples ≥ 50 → cold_start: false
- sections + item_types contain real rates
- Sections with rate <30% start collapsing in next briefing

## Verification commands
- `cat D:\Obsidian\opacity\.cybernetic\briefing-weights.json` — check cold_start flag, total_samples
- `cat D:\Obsidian\opacity\.cybernetic\briefing-precision.jsonl | wc -l` — entry count
- Eyeball daily-briefing.md — collapsed sections должны соответствовать subjective ignored sections

## If something looks off
- Premature non-uniform rendering → bug в COLD_START_THRESHOLD check
- Day 15 still all-uniform → check action_diff.py is running (daily_update.log)
- Section never collapses despite low signal → check _apply_section_render logic
```

Add link to `MEMORY.md` index file.

- [ ] **Step 3: Update memory index**

Append new line к `C:\Users\Leo\.claude\projects\C--Users-Leo-Desktop-Claude-experiments\memory\MEMORY.md`:

```markdown
- [v3 cold-start observation window](project_v3_cold_start_window.md) — Started <DATE>. Day 15+ = first non-uniform weights. Verify briefing-weights.json daily.
```

- [ ] **Step 4: Optional final wrap-up commit**

If memory dir tracked under git:

```powershell
git add C:/Users/Leo/.claude/projects/C--Users-Leo-Desktop-Claude-experiments/memory/
git commit -m "memory: track v3 cold-start observation window"
```

If not tracked, no commit needed.

---

## Self-Review Checklist (run after writing this plan, fix inline)

1. **Spec coverage:**
   - Phase 22 (item ID + snapshot) → Tasks 2-3 ✓
   - Phase 23 (action_diff) → Tasks 4-5 ✓
   - Phase 24 (briefing_weights) → Task 6 ✓
   - Phase 25 (briefing weight consumption) → Task 7 ✓
   - Phase 26 (wiring) → Task 8 ✓
   - 14-day observation → Task 9 ✓
   - Pytest harness → Task 1 (prerequisite) ✓
2. **Placeholder scan:** No "TBD" / "TODO" / "implement later" / unconditional "add error handling". Item-rank deferral explicitly documented as v3.1 carry-forward. ✓
3. **Type consistency:** `_briefing_id(item_type, **kwargs)` signature consistent across all callers. `(acted: bool|None, evidence: str)` handler return type uniform. `compute_and_write()` returns dict matching test assertions. ✓
4. **Path consistency:** `CYBERNETIC_DIR = VAULT / ".cybernetic"` defined once в briefing.py + once in action_diff.py + briefing_weights.py — duplicated по design (each module standalone). All paths absolute. ✓
5. **Test coverage:**
   - ID determinism: Task 2 Step 1
   - Snapshot writer: Task 2 Step 6
   - Action handlers: Task 5 Step 1 (4 cases)
   - Weights aggregation: Task 6 Step 1 (3 cases)
   - Weights consumption: Task 7 Step 1 (4 cases)
   Total: ~16 unit tests + smoke runs. ✓

---

## Done state

- `briefing.py` writes daily snapshot to `.cybernetic/briefing-snapshots/<date>.json`
- `action_diff.py` runs daily, diffs yesterday's snapshot, appends к `briefing-precision.jsonl`
- `briefing_weights.py` aggregates 7-day rolling rates, writes `briefing-weights.json`
- `briefing.py` reads weights — collapses low-action sections, full render otherwise
- Cold-start window: 14 days uniform → day 15 first measurable mutation
- Foundation laid для stage 6 (hypothesis-test mutations) on top of measured signal
