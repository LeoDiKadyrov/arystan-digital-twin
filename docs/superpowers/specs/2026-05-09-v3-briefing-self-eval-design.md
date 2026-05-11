# v3 Milestone — Self-Evaluating Briefing Loop

**Date:** 2026-05-09
**Status:** design approved, plan pending
**Author:** Leo (Arystan) + Claude
**Project:** second_brain
**Maturity target:** stage 5 personal cybernetic (per AI-native 6-stage framework)

## Goal

Add second measurable feedback loop to second_brain. First loop = `/post-draft` precision (1 subtag, ~3 samples). Second loop = daily briefing self-evaluation. Two loops = pattern. Foundation for stage 6 hypothesis-driven mutations.

## Why now

second_brain is at stage 2 ~85% saturation. Stage 3 unreachable (solo project). Stage 5 path = deepen measurable loops. The daily briefing is the central artifact of the pipeline yet has zero feedback signal — it's vibes-based. Making it self-evaluating turns the cybernetic claim into measured fact.

## Non-goals

- Stage 6 hypothesis-test-deploy mechanics (deferred)
- Agent-proposed prompt mutations + A/B testing (deferred)
- Sensor expansion (calendar/sleep/training/mood) (backlog)
- Napkin pattern always-active improvement skill (backlog)
- Verdict-replay self-modifying skill prompts (backlog)
- Team-shared infrastructure (impossible — solo project)

## Scope

**Hybrid milestone:**

1. **Phase 21 (minimum-fix)** — unblock real autonomous loop
   - executor.py vault_write/yougile_post → real LLM content per step
   - archive gate hole reconciliation (archive logs `decision: archived` as accepted)
2. **Phases 22-26 (v3 cybernetic)** — self-evaluating briefing
   - Item ID schema + snapshot write
   - action_diff.py per-handler signal capture
   - briefing_weights.py aggregator
   - briefing.py weight consumption + ranking
   - daily_update.ps1 wiring

Total estimated effort: 20-26h (per phase decomposition table below).

## Architecture

### High-level data flow

```
DAILY CYCLE (07:00 GMT+5)
─────────────────────────
daily_update.ps1
  → briefing.py
       reads briefing-weights.json (or default if missing)
       generates daily-briefing.md WITH ranked sections
       writes briefing-snapshots/<ISO-date>.json (item IDs + section + type)
  → (existing pipeline continues)

DEFERRED CYCLE (next day's daily_update.ps1, ~24h after snapshot)
─────────────────────────
action_diff.py
  reads briefing-snapshots/<yesterday>.json
  per item: dispatch to handler by type prefix
  appends to briefing-precision.jsonl

briefing_weights.py
  reads last 7 days briefing-precision.jsonl
  computes per-section + per-item-type action-rates
  writes briefing-weights.json
```

### Component table

| Module | Status | Purpose | Lines |
|-|-|-|-|
| `briefing.py` | modified | Adds load_weights, write_snapshot, applies thresholds | +80 |
| `action_diff.py` | new | Sensor — diffs snapshot vs current state, logs acted/null | ~150 |
| `briefing_weights.py` | new | Aggregator — 7-day rolling rates → weights JSON | ~80 |
| `daily_update.ps1` | modified | Inserts action_diff + weights between briefing and memory_index | +2 lines |

### Artifact layout

`D:\Obsidian\opacity\.cybernetic\` (new directory in vault, not in repo — no repo `.gitignore` change needed):

| File | Owner | Lifecycle |
|-|-|-|
| `briefing-snapshots/<ISO>.json` | briefing.py | created daily, kept 14 days, manual cleanup |
| `briefing-precision.jsonl` | action_diff.py | append-only, manual rotate >50MB |
| `briefing-weights.json` | briefing_weights.py | overwritten daily, last 7-day rolling |

## Item ID schema

Each item surfaced in briefing gets a stable identifier:

| Section | Type | ID format |
|-|-|-|
| Tasks | yougile_task | `yougile:<task_id>` |
| Active chats | chat | `chat:<task_id>` |
| Inbox | inbox_note | `note:<relative_path>` |
| Evergreen | evergreen_note | `evergreen:<relative_path>` |
| AI-tagged | aitask | `aitask:<task_id>:<subtag>` |
| Cross-signals | cross_signal | `xsig:<sha256(content)[:12]>` |
| Active projects | project | `project:<slug>` |
| Stale chats | stale_chat | `stalechat:<task_id>` |
| Orphans | orphan | `orphan:<path>` |

## Action signal heuristics

| Type | Acted | Not acted | Null |
|-|-|-|-|
| yougile_task | Status changed OR new chat msg from user OR moved column within 24h | No activity | Task deleted/archived externally |
| chat | New msg from user (`fromUserId == 754510403`) within 24h | Last msg unchanged | — |
| aitask:reply | Draft accepted via /post-draft within 48h | Rejected OR no draft action | Skill never invoked |
| aitask:close | Same as reply | — | — |
| aitask:execute | Same | — | Gate locked, draft never created |
| inbox_note | mtime > snapshot_ts OR moved out of 00_Inbox | No edit, still in inbox | File deleted |
| evergreen_note | mtime > snapshot_ts | No edit | — |
| cross_signal | None automatic — always null | — | — |
| project | tasks.md mtime > snapshot_ts | — | — |
| stale_chat | New msg from user | No reply | — |
| orphan | Claimed via /claim-orphan | Still orphan | — |

Signal windows: default 24h. aitask = 48h. orphan = 72h.

### Cross-signal exclusion

Cross-signals are qualitative narrative — no actionable IDs, no automatic acted detection. Always logged with `acted: null`, excluded from rate computation, rendered with default 0.5 weight. Out of scope for v3.

### Action attribution policy

Edits/touches within signal window after surfacing assumed caused by briefing. False-positive risk accepted. Goal: directional signal, not exact causation.

## Mutation rules

Section action-rate thresholds:

| Rate | Render |
|-|-|
| <30% | Collapsed (header + first 2 items only) |
| 30–60% | Normal |
| >60% | Expanded + boost to top |

Items within section sorted by predicted-action-score = item-type weight × freshness multiplier (newer items higher).

### Cold-start

If `briefing-weights.json` missing OR `total_samples < 50` OR `cold_start: true` in file → uniform 0.5 weights, full render. Avoids premature mutations during first 14 days.

### Min sample threshold

Per-bucket (section or item-type): minimum 5 samples in 7-day window. Below → fallback to 0.5. Prevents noisy mutations on rare items (orphans, stale chats).

## Schemas

### `briefing-snapshots/<date>.json`

```json
{
  "snapshot_date": "2026-05-09",
  "briefing_generated_at": "2026-05-09T07:01:15",
  "items": [
    {
      "id": "yougile:abc123",
      "section": "tasks",
      "type": "yougile_task",
      "title": "...",
      "ts": "2026-05-09T07:01:15"
    },
    {
      "id": "xsig:9f3a4b2c8e1d",
      "section": "cross_signals",
      "type": "cross_signal",
      "content_preview": "first 80 chars..."
    }
  ]
}
```

### `briefing-precision.jsonl` entry

```json
{"date": "2026-05-10", "briefing_date": "2026-05-09", "item_id": "yougile:abc123", "section": "tasks", "type": "yougile_task", "acted": true, "evidence": "new_chat_msg_at_2026-05-09T14:32"}
```

### `briefing-weights.json`

```json
{
  "computed_at": "2026-05-09T07:01:23",
  "window_days": 7,
  "total_samples": 87,
  "sections": {"tasks": 0.65, "chats": 0.40, "cross_signals": 0.20},
  "item_types": {"yougile_task": 0.70, "evergreen_note": 0.20},
  "cold_start": false
}
```

## Edge cases

| Case | Behavior |
|-|-|
| Item appears in multiple briefings | Each briefing = separate snapshot entry, independent measurement (ignored 5 days = stronger signal than 1 day) |
| Snapshot missing/corrupt | action_diff.py logs `[ACTION_DIFF_ERROR] missing snapshot for <date>` to stderr, skips. Pipeline continues. health.py marks DEGRADED |
| YouGile API down | Per-item handler catches exception → `acted: null, evidence: "yougile_api_error"`. Re-runnable via `--snapshot <date>` flag |
| Weights file stale (>48h) | briefing.py treats as cold-start, uses uniform |
| User edits daily-briefing.md manually | Lost on next 07:00 overwrite (no change from current behavior) |
| Section has 0 items | Uses 0.5 default, skip rate calc |
| Section has <5 samples in window | Fallback to 0.5 |

## Testing

| Layer | Type | Approach |
|-|-|-|
| briefing.py snapshot write | unit | run `briefing.py --no-ai`, assert snapshot file exists with valid schema, item count matches sections |
| Item ID stability | unit | mock item dicts, assert ID generation deterministic across calls |
| action_diff.py per-handler | unit + mock | mock YouGile API + filesystem mtimes, assert acted/null logic per type |
| action_diff.py idempotency | unit | run twice on same snapshot, assert second run no-op |
| briefing_weights.py aggregation | unit | synthetic precision.jsonl with 50+ entries, assert rates correct + cold-start trigger |
| briefing.py weight application | unit | mock weights JSON, assert collapsed/expanded thresholds |
| End-to-end | integration | seed 14 days fake data → run full daily_update.ps1 → assert briefing renders with mutations |
| Cold-start | manual production observation | first 14 days = uniform render, no mutations |

Test fixtures location: `second_brain/tests/fixtures/cybernetic/`.

## Phase decomposition

| # | Phase | Effort | Tasks |
|-|-|-|-|
| 21.1 | executor.py LLM enhancement | 4-6h | claude -p per step in vault_write + yougile_post handlers |
| 21.2 | archive gate hole reconciliation | 1h | autonomous_outbound.py archive logs `decision: archived` as accepted |
| 22 | Item ID schema + briefing snapshot write | 3h | briefing.py: ID generation per section, snapshot dump, refactor section returns |
| 23 | action_diff.py per-handler + idempotency | 5-7h | New module: per-type handlers, YouGile API integration, jsonl append, idempotency |
| 24 | briefing_weights.py + cold-start | 2-3h | New module: 7-day rolling stats, JSON write, cold-start threshold |
| 25 | briefing.py weight consumption | 3-4h | load_weights, section threshold, item sort, freshness multiplier |
| 26 | daily_update.ps1 wiring + verification | 2h | PS1 changes (insert action_diff + weights commands), 14-day cold-start observation start |

Total: 20-26h.

### Phase dependencies

- 21 independent (minimum-fix, parallel to v3)
- 22 → 23 (action_diff reads snapshots)
- 23 → 24 (weights reads precision.jsonl)
- 24 → 25 (briefing reads weights)
- 25 → 26 (wiring assumes briefing.py changes)

Phases 22-25 strictly sequential. Phase 26 wraps.

## Verification

After 14 days production:

1. `briefing-precision.jsonl` should have ~150-200 entries (10-15 items × 14 days)
2. Per-section action-rate visible in `briefing-weights.json`
3. Manual eyeball: collapsed sections should be those typically ignored
4. Daily `cat briefing-weights.json` to spot trends matching intuition

Day 15 = first non-uniform weights. Briefing visibly different.
Day 30 = weekly review checkpoint, manual eyeball validation.

## Open questions / risks

- **False-positive attribution risk:** Note edits unrelated to briefing surfacing will show as "acted". Acceptable directionally (volume averages out).
- **Cross-signal qualitative gap:** v3 has no signal for cross-signals — they always default to 0.5. Future enhancement: weekly user vote.
- **Cold-start length:** 14 days might feel slow. Could parameterize threshold (currently hardcoded 50 samples).
- **YouGile API rate limits:** action_diff.py queries N tasks per day. If volume grows (>50 items), need batched fetch + caching. Currently expected ≤30 items/day.

## References

- Memory: `reference_ai_native_stages.md` — 6-stage maturity framework
- Memory: `reference_artifact_tracker_pattern.md` — hook→jsonl→aggregator→briefing pattern (proven for /post-draft)
- Memory: `project_v22_pipeline_gaps_surfaced.md` — Phase 21 minimum-fix items
- Memory: `reference_executor_stub_limitation.md` — why executor LLM enhancement matters
- Memory: `reference_pipeline_error_sentinel.md` — error sentinel convention
- Memory: `reference_yougile_api_v2.md` — API quirks (description field absent, msg.id = ms epoch)
