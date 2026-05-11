# Phase 21 Minimum-Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Unblock real autonomous outbound by replacing `executor.py` stub content with real LLM-generated content per step; reconcile archive gate spec contradiction so archive flow accumulates samples toward `archive: ≥15 / ≥75%` threshold.

**Architecture:**
- `executor.py` `vault_write` + `yougile_post` handlers gain a `claude_generate(prompt)` helper that invokes `claude -p` as subprocess (Python `subprocess.run`, NOT via Claude Code's Bash tool — the tool mangles subprocess output, see memory `feedback_bash_blocks_claude_p_subprocess.md`). Per-handler prompts shape real markdown content / chat message text from step description + task context.
- `post-draft` SKILL.md instruction для archive flow gains an explicit "append precision entry `{subtag: archive, decision: archived}`" step. `autonomous_outbound.py` filter widens to count `archived` decisions as positive samples in precision math.

**Tech Stack:** Python 3.10+, `claude` CLI (already installed), `urllib`, `subprocess`. No new dependencies.

**Testing strategy:** Project currently has zero `tests/` dir and no pytest infra. Plan 1 uses pragmatic smoke verification: synthetic JSONL fixtures + `--dry` runs + manual `--check-gate` assertions. Plan 2 (v3 cybernetic core) bootstraps pytest harness per spec testing section.

**Scope:** Phase 21.1 (executor LLM enhancement) + Phase 21.2 (archive gate hole reconciliation). Total ~5-7h.

**Files:**
- Modify: `second_brain/executor.py:128-243` (vault_write + yougile_post handlers), `second_brain/executor.py:39-46` (top-of-file imports + new constants)
- Modify: `second_brain/autonomous_outbound.py:137-141` (gate filter)
- Modify: `~/.claude/skills/post-draft/SKILL.md` (archive flow instructions)
- Create: `second_brain/.test-fixtures/sample-execute-draft.md` (smoke test artifact, gitignored)
- Create: `second_brain/.test-fixtures/synthetic-precision.jsonl` (gate progression fixture, gitignored)

---

## Task 1: Add `claude_generate()` helper to executor.py

**Files:**
- Modify: `second_brain/executor.py:39-46` (add constant), `second_brain/executor.py:127` (add new function before `execute_vault_write`)

- [ ] **Step 1: Add `CLAUDE_BIN` constant**

In `second_brain/executor.py`, after line 42 (`LOG_FILE = ...`), insert:

```python
CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
CLAUDE_TIMEOUT_SEC = 120
```

- [ ] **Step 2: Add `claude_generate()` function**

In `second_brain/executor.py`, before `def execute_vault_write` (around line 128), insert:

```python
def claude_generate(prompt: str, max_tokens: int = 1500) -> tuple[bool, str]:
    """Invoke `claude -p <prompt>` as subprocess, return (success, content_or_error).

    Used by vault_write + yougile_post to generate real content per step instead
    of stub. Subprocess invocation MUST go through Python subprocess.run directly
    — Claude Code's Bash tool mangles `claude -p` output (memory: feedback_bash_
    blocks_claude_p_subprocess.md). When executor.py runs from cron / scheduled
    task / direct CLI, that's not an issue.
    """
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
```

- [ ] **Step 3: Smoke-verify `claude_generate` in interactive Python**

Run from PowerShell (not via Claude Code's Bash tool — it mangles subprocess output):

```powershell
py -c "from second_brain.executor import claude_generate; ok, out = claude_generate('Say HELLO_OK and nothing else'); print(ok, repr(out)[:120])"
```

Expected: `True 'HELLO_OK'` (or similar with exact "HELLO_OK" string in output).

If `False` returned with `claude binary not found` → set `CLAUDE_BIN` env var to absolute path. If timeout → check claude CLI auth (`claude --version`).

- [ ] **Step 4: Commit**

```powershell
git add second_brain/executor.py
git commit -m "feat(executor): add claude_generate helper for LLM content per step

Wraps `claude -p <prompt>` subprocess with timeout + error handling.
Used by vault_write + yougile_post (next tasks) to replace stub content.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 2: Wire `vault_write` to use `claude_generate`

**Files:**
- Modify: `second_brain/executor.py:128-163` (rewrite `execute_vault_write`)

- [ ] **Step 1: Replace `execute_vault_write` body**

In `second_brain/executor.py`, replace the entire function `execute_vault_write` (lines 128-163) with:

```python
def execute_vault_write(action: str, task_id: str, step_no: int = 0, task_title: str = "") -> dict:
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

    prompt = (
        f"You are generating Obsidian markdown content for a single step in an "
        f"autonomous task execution plan.\n\n"
        f"Task: {task_title or '(unspecified)'} (id {task_id[:8]})\n"
        f"Step {step_no} action: {action}\n"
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
            return {"success": True, "output": f"appended to {full_path}{degraded_marker}"}
        else:
            full_path.write_text(content + "\n", encoding="utf-8")
            return {"success": True, "output": f"created {full_path}{degraded_marker}"}
    except Exception as e:
        return {"success": False, "error": str(e)}
```

- [ ] **Step 2: Update `execute_draft` call site to pass new args**

In `second_brain/executor.py`, locate `result = handler(s["action"], task_id)` (around line 294) and change к:

```python
        result = handler(s["action"], task_id, s["no"], task_title)
```

- [ ] **Step 3: Update `SCOPE_HANDLERS` signature contract**

The remaining 3 handlers (`execute_git_commit`, `execute_api_read`, `execute_yougile_post`) currently accept `(action, task_id)`. Add `step_no=0, task_title=""` к their signatures так dispatch table works uniformly.

In `second_brain/executor.py` change handler signatures:

```python
def execute_git_commit(action: str, task_id: str, step_no: int = 0, task_title: str = "") -> dict:
```

```python
def execute_api_read(action: str, task_id: str, step_no: int = 0, task_title: str = "") -> dict:
```

```python
def execute_yougile_post(action: str, task_id: str, step_no: int = 0, task_title: str = "") -> dict:
```

(Bodies unchanged для git_commit + api_read. yougile_post body changes в Task 3.)

- [ ] **Step 4: Smoke verify --dry still parses**

```powershell
py second_brain/executor.py --dry --draft second_brain/.test-fixtures/sample-execute-draft.md
```

Wait — fixture not yet created. Create it now:

```powershell
mkdir second_brain/.test-fixtures -Force
```

Create file `second_brain/.test-fixtures/sample-execute-draft.md` with content:

```markdown
---
type: ai-tagged-draft
subtag: execute
action: execute
task_id: smoketest12345678
task_title: Smoke test executor LLM
project: test
posted: false
---

# Smoke test for executor.py

Plan steps below.

## Execution Plan (auto-generated)

### Steps

1. [vault] create file 40_Projects/test/smoke-overview.md describing смысл задачи
2. [vault] append 40_Projects/test/smoke-overview.md with table of next-step options
3. [yougile] post comment "Test message from executor smoke run"
```

Now run:

```powershell
py second_brain/executor.py --dry --draft second_brain/.test-fixtures/sample-execute-draft.md
```

Expected:
```
Task: Smoke test executor LLM (id smoketes)
Steps: 3

  [vault] 1. create file 40_Projects/test/smoke-overview.md describing смысл задачи
  [vault] 2. append 40_Projects/test/smoke-overview.md with table of next-step options
  [yougile] 3. post comment "Test message from executor smoke run"

Dry run — no execution.
```

- [ ] **Step 5: Commit**

```powershell
git add second_brain/executor.py
git commit -m "feat(executor): vault_write generates real content via claude -p

Replaces stub timestamp-based content with claude_generate(prompt) per step.
Falls back к stub if claude CLI fails (logs DEGRADED marker in output).
Adds step_no + task_title args to all scope handlers for uniform dispatch.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 3: Wire `yougile_post` to use `claude_generate`

**Files:**
- Modify: `second_brain/executor.py:213-243` (rewrite `execute_yougile_post`)

- [ ] **Step 1: Replace `execute_yougile_post` body**

In `second_brain/executor.py`, replace the entire function `execute_yougile_post` (was lines 213-243, now a few lines later after Task 2 edits) with:

```python
def execute_yougile_post(action: str, task_id: str, step_no: int = 0, task_title: str = "") -> dict:
    """YouGile scope: generate real chat message via claude -p, POST к /chats/<id>/messages.

    SAFETY: only allowed когда draft frontmatter explicitly approved (action=execute).
    Caller (execute_draft) verified subtag and gate ahead of dispatch.
    """
    if not TOKEN:
        return {"success": False, "error": "YOUGILE_TOKEN not set"}

    prompt = (
        f"You are writing a brief YouGile chat message ON BEHALF of the task owner "
        f"as part of an autonomous step execution.\n\n"
        f"Task: {task_title or '(unspecified)'} (id {task_id[:8]})\n"
        f"Step {step_no} action: {action}\n\n"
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
        return {"success": True, "output": f"posted msg id {data.get('id')} ({len(msg)} chars)"}
    except Exception as e:
        return {"success": False, "error": str(e)}
```

- [ ] **Step 2: Smoke verify draft still parses + dispatches**

```powershell
py second_brain/executor.py --dry --draft second_brain/.test-fixtures/sample-execute-draft.md
```

Same expected output as Task 2 Step 4.

- [ ] **Step 3: Live smoke run on smoke-test draft (optional but recommended)**

This actually invokes `claude -p` × 3 + posts to YouGile (~$0.10-0.15, 1 real chat message in YouGile chat for `smoketest12345678` task).

⚠ This will only work if YouGile actually has a task `smoketest12345678`. Skip if no such task exists. Otherwise edit fixture's `task_id` к real test task id (e.g. dedicated `executor-smoke-test` task you create в YouGile beforehand).

Once fixture has real task_id:

```powershell
py second_brain/executor.py --draft second_brain/.test-fixtures/sample-execute-draft.md
```

Expected:
- 2 real markdown files written к vault (40_Projects/test/smoke-overview.md + appended)
- 1 real chat message posted к YouGile test task
- Console: `2 succeeded, 1 succeeded` (assuming YouGile task exists)
- Eyeball: vault file content is REAL prose, not `Action: ... Generated: ...` stub
- Eyeball: YouGile chat message is REAL Russian peer-to-peer text, not action description literal

- [ ] **Step 4: Commit**

```powershell
git add second_brain/executor.py
git commit -m "feat(executor): yougile_post generates real chat message via claude -p

Replaces literal-action-as-message anti-pattern with claude_generate-shaped
peer-to-peer Russian work register. Stays gated by TOKEN presence + caller's
draft approval check.

Resolves stub limitation tracked в memory reference_executor_stub_limitation.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 4: Reconcile archive gate filter в autonomous_outbound.py

**Files:**
- Modify: `second_brain/autonomous_outbound.py:137-141` (extend filter to include `archived`)

- [ ] **Step 1: Inspect current filter**

Confirm current behavior at `second_brain/autonomous_outbound.py:137`:

```python
    decisions = [e for e in bucket if e.get("decision") in ("accepted", "rejected")]
    total = len(decisions)
    accepted = sum(1 for e in decisions if e["decision"] == "accepted")
```

Bug: archive samples (when SKILL.md will start logging them in Task 5) need `decision == "archived"` to count toward both `total` and `accepted`. Otherwise gate stays `NO_DATA` forever.

- [ ] **Step 2: Update filter**

Replace lines 137-141 with:

```python
    decisions = [e for e in bucket if e.get("decision") in ("accepted", "rejected", "archived")]
    total = len(decisions)
    accepted = sum(1 for e in decisions if e["decision"] in ("accepted", "archived"))
    precision = (accepted / total) if total else 0.0
```

Rationale: archive = silent positive signal (user implicitly approved by triggering archive flow). Treated symmetrically with `accepted`. Maintains AIGATE-02 semantics (≥75% precision, ≥15 samples) without spec change.

- [ ] **Step 3: Synthetic fixture verify gate progression**

Create `second_brain/.test-fixtures/synthetic-precision.jsonl`:

```jsonl
{"task_id":"a","subtag":"archive","decision":"archived","ts":"2026-05-09T10:00:00"}
{"task_id":"b","subtag":"archive","decision":"archived","ts":"2026-05-09T10:01:00"}
{"task_id":"c","subtag":"archive","decision":"archived","ts":"2026-05-09T10:02:00"}
{"task_id":"d","subtag":"archive","decision":"archived","ts":"2026-05-09T10:03:00"}
{"task_id":"e","subtag":"archive","decision":"archived","ts":"2026-05-09T10:04:00"}
{"task_id":"f","subtag":"archive","decision":"archived","ts":"2026-05-09T10:05:00"}
{"task_id":"g","subtag":"archive","decision":"archived","ts":"2026-05-09T10:06:00"}
{"task_id":"h","subtag":"archive","decision":"archived","ts":"2026-05-09T10:07:00"}
{"task_id":"i","subtag":"archive","decision":"archived","ts":"2026-05-09T10:08:00"}
{"task_id":"j","subtag":"archive","decision":"archived","ts":"2026-05-09T10:09:00"}
{"task_id":"k","subtag":"archive","decision":"archived","ts":"2026-05-09T10:10:00"}
{"task_id":"l","subtag":"archive","decision":"archived","ts":"2026-05-09T10:11:00"}
{"task_id":"m","subtag":"archive","decision":"archived","ts":"2026-05-09T10:12:00"}
{"task_id":"n","subtag":"archive","decision":"archived","ts":"2026-05-09T10:13:00"}
{"task_id":"o","subtag":"archive","decision":"archived","ts":"2026-05-09T10:14:00"}
{"task_id":"p","subtag":"archive","decision":"rejected","ts":"2026-05-09T10:15:00","reason":"junk archive"}
{"task_id":"q","subtag":"archive","decision":"rejected","ts":"2026-05-09T10:16:00","reason":"junk archive"}
{"task_id":"r","subtag":"archive","decision":"rejected","ts":"2026-05-09T10:17:00","reason":"junk archive"}
{"task_id":"s","subtag":"archive","decision":"rejected","ts":"2026-05-09T10:18:00","reason":"junk archive"}
```

15 archived (treated as accepted) + 4 rejected = 19 total, 15/19 = 79% precision. Should UNLOCK (≥15 samples, ≥75% precision).

Run gate check against fixture:

```powershell
$env:HOME_PRECISION_OVERRIDE = (Resolve-Path second_brain/.test-fixtures/synthetic-precision.jsonl)
py -c "from pathlib import Path; from second_brain import autonomous_outbound as ao; ao.PRECISION_DATA = Path(r'second_brain/.test-fixtures/synthetic-precision.jsonl'); samples = ao._load_samples(); r = ao.check_subtag_gate('archive', samples); print(r['status'], r['samples'], f\"{r['precision']:.0%}\")"
```

Expected output: `UNLOCK 19 79%`

If output is `BLOCK_PRECISION` or `NO_DATA` — filter not applied correctly. Re-check lines 137-141.

- [ ] **Step 4: Commit**

```powershell
git add second_brain/autonomous_outbound.py
git commit -m "fix(autonomous): archive filter counts \"archived\" decisions

Closes spec contradiction between AIARCH-01 (archive = silent decision, no
precision log) and AIGATE-02 (archive ≥15 samples, ≥75% precision).
Archive samples now flow к gate via decision=archived treated symmetrically
with accepted. Skill instructions update next task.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Task 5: Update `post-draft` SKILL.md archive flow logs precision

**Files:**
- Modify: `~/.claude/skills/post-draft/SKILL.md` (archive section, around line 45-50, also relevant doc lines 80, 87, 110)

- [ ] **Step 1: Locate archive section**

Read `~/.claude/skills/post-draft/SKILL.md` and find the "### `action: archive`" section (around line 45-50). Current content states "No precision log entry."

- [ ] **Step 2: Replace archive section instructions**

Replace the existing archive-action section (~line 45-50) with:

```markdown
### `action: archive` (archive subtag, v2.2 / fixed v2.3)

1. Move task в archived column (no chat POST — archive is silent move).
2. Update draft frontmatter: `posted: true, posted_at: <ISO>, decision: archived`.
3. **Append к `~/.claude/draft-precision.jsonl`:** `{"task_id": <id>, "subtag": "archive", "decision": "archived", "ts": <ISO>}`. This gates archive gate progression (AIGATE-02). Treated symmetrically с `accepted` in precision math.
```

- [ ] **Step 3: Update precision log spec block**

Find the precision log JSONL schema doc (around line 80) — currently:

```
{"task_id": "abc", "subtag": "remind|reply|close|archive|execute|null", "decision": "accepted|rejected|archived|executed|partial", "ts": "ISO", "reason": "..."}
```

This is already correct (lists `archived` in decision enum). No change needed unless it doesn't match. Verify it does.

- [ ] **Step 4: Update line 110 contradiction**

Find line 110 area: `"No precision log entry (archive не считается decision на quality)"`. Replace:

```markdown
- Precision log: `{subtag: archive, decision: archived}` — counts toward archive gate as positive sample.
```

- [ ] **Step 5: Commit**

```powershell
git add ~/.claude/skills/post-draft/SKILL.md
git commit -m "docs(post-draft): archive flow logs precision entry

Resolves spec contradiction with AIGATE-02. Archive is now a silent positive
signal that flows toward gate progression. Companion change in
autonomous_outbound.py filter accepts archived decision.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

Note: `~/.claude/skills/` may live outside the second_brain repo. If so, commit in whichever repo tracks `~/.claude/` (or skip git for SKILL.md if untracked) — only second_brain changes need go through this repo's git.

---

## Task 6: End-to-end verification

**Files:**
- No source changes. Manual verification only.

- [ ] **Step 1: Verify executor smoke output**

If Task 3 Step 3 was skipped (no real test task in YouGile), manually trigger executor against a real existing task:

1. Create a draft via existing AI-tagged flow (e.g. via `autonomous_outbound.py --subtag execute --dry-run` if any execute drafts exist).
2. Run `py second_brain/executor.py --draft <path>` against an APPROVED execute-draft.
3. Verify: vault files contain real prose (not stub), YouGile chats contain real text (not action literals).

- [ ] **Step 2: Verify archive gate progression**

After running 1-2 real archives via `/post-draft` skill:

```powershell
py second_brain/autonomous_outbound.py --subtag archive --check-gate
```

Expected: `samples > 0, status = BLOCK_SAMPLES (1/15)` (or similar — proves filter sees archive entries).

Without performing real archives, verify with synthetic fixture instead via Task 4 Step 3 expected output.

- [ ] **Step 3: Update memory**

Update `C:\Users\Leo\.claude\projects\C--Users-Leo-Desktop-Claude-experiments\memory\reference_executor_stub_limitation.md` to mark stub limitation RESOLVED v2.3-Phase21. Add resolution date + commit hashes.

- [ ] **Step 4: Final commit if memory updated**

```powershell
git add C:/Users/Leo/.claude/projects/C--Users-Leo-Desktop-Claude-experiments/memory/reference_executor_stub_limitation.md
git commit -m "memory: mark executor stub limitation resolved (Phase 21.1)"
```

(Memory dir may live outside repo — if so, no commit needed.)

---

## Self-Review Checklist (run after writing this plan, fix inline)

1. **Spec coverage:** Phase 21.1 (executor LLM) → Tasks 1-3. Phase 21.2 (archive gate) → Tasks 4-5. Verification → Task 6. ✓
2. **Placeholder scan:** No "TBD" / "TODO" / "implement later" / "add appropriate error handling" found. ✓
3. **Type consistency:** `claude_generate` returns `tuple[bool, str]` consistently. `(action, task_id, step_no, task_title)` handler signature applied uniformly across all 4 SCOPE_HANDLERS. ✓
4. **Path consistency:** `second_brain/.test-fixtures/` created in Task 2, referenced in Task 4. Paths absolute where ambiguity possible. ✓
5. **Risk acknowledged:** Task 3 Step 3 live run consumes real tokens + posts real chat — explicit "skip if no test task exists" guard. ✓

---

## Done state

- `executor.py` runs end-to-end with real LLM content per step (vault notes + YouGile chats)
- Archive flow логирует к `~/.claude/draft-precision.jsonl`
- `autonomous_outbound.py --subtag archive --check-gate` advances samples count after each archive
- Foundation для v3 cybernetic milestone (Plan 2)
