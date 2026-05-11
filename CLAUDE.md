# second_brain — Claude context

Pipeline собирает контекст из YouGile + Telegram + Obsidian → `daily-briefing.md`. User-facing guide: `USAGE.md`.

## Components

| Файл | Что делает |
|-|-|
| `compile.py` | Компилирует исходники в `D:\Obsidian\opacity\20_Evergreen\*.md` (cached via `.compile_cache.json`) |
| `briefing.py` | Генерит `D:\Obsidian\opacity\daily-briefing.md` (tasks + active chats + AI cross-signals) |
| `action_diff.py` | Diffs briefing-snapshots/<date>.json vs current state, appends к briefing-precision.jsonl. v3. |
| `briefing_weights.py` | Aggregates 7-day rolling action-rates → briefing-weights.json (consumed by briefing.py). v3. |
| `telegram_parser.py` | Telegram HTML export → md chunks в `00_Inbox/` |
| `daily_update.ps1` | Orchestrator. Task Scheduler `DailyUpdate` @ 07:00 GMT+5 |
| `entities.json` | Shared entity list для compile.py |
| `mempalace.yaml` | Wing/room структура для MCP `mempalace` |

**Внешние зависимости:**
- `yougile_sync.py` → **`C:\Users\Leo\.claude\scripts\`** (НЕ в second_brain/, переиспользуется глобально)
- Vault: `D:\Obsidian\opacity\`
- Token: `second_brain/.env` → `YOUGILE_TOKEN=...`

## Commands

```powershell
# Full daily refresh (Task Scheduler runs this @ 07:00)
powershell second_brain\daily_update.ps1

# Cybernetic loop — diff yesterday's briefing snapshot
py second_brain\action_diff.py

# Recompute briefing weights from last 7 days
py second_brain\briefing_weights.py

# Briefing only (быстро, без AI cross-signals)
py second_brain\briefing.py --no-ai --days 7

# Briefing с AI (claude -p, ~30-60s)
py second_brain\briefing.py --days 7

# Компиляция одного домена
py second_brain\compile.py --domain psychology   # или work-dr, work-dbo

# Sync одной задачи YouGile (отладка)
py C:\Users\Leo\.claude\scripts\yougile_sync.py --task-id <uuid>
```

Логи → `second_brain\daily_update.log`.

## Gotchas

- **Python launcher = `py`, НЕ `python`** на этой машине (Windows). `py -X utf8 ...` для unicode-safe stdout.
- **Chat-файл format STRICT**: заголовки сообщений `**ISO_TIMESTAMP — userId**` (regex `MSG_HEADER_RE` в briefing.py). Не менять формат — `scan_active_chats` сломается.
- **`VAULT`**, не `VAULT_ROOT`, в briefing.py. Один корень, несколько подпапок (`INBOX`, `EVERGREEN`, `PROJECTS`, `OUTPUT`).
- **YouGile API v2 quirks** (см. `.planning/`): `description` field отсутствует в `/tasks/<id>`, `afterId` rejected, `fromUserId` не `fromUser`, `msg.id` = ms epoch.
- **PowerShell 5.1 утф8 = BOM** — ломает `\w+` regex. Для credentials пиши через `bash printf` или `-Encoding ascii`.
- **Не редактировать руками** `40_Projects/<project>/tasks.md` или `chats/*.md` — следующий sync перезатрёт.
- **`compile.py` кэш по mtime** — для force-recompile удалить `.compile_cache.json`.
- **v3 cold-start period (started 2026-05-09):** First 14 days после wiring, briefing-weights.json reports `cold_start: true` — uniform rendering, no mutations. Day 15+ (2026-05-23) signals start kicking in. Verify daily via `cat D:\Obsidian\opacity\.cybernetic\briefing-weights.json`. Premature non-uniform rendering = bug, not feature.

## File conventions

- Не коммитить: `.env`, `.compile_cache.json`, `.yougile_chat_cache.json`, `__pycache__/`, `daily_update.log`
- Encoding: UTF-8 везде. `sys.stdout.reconfigure(encoding="utf-8", ...)` в начале каждого скрипта.
- Python ≥ 3.10 (использует `Path.is_relative_to`, type hints `dict[str, list]`).

## GSD planning

Проект под GSD (`.planning/` в repo root, scoped к `second_brain/`). Текущий статус — см. `.planning/STATE.md`.

- **`gsd-sdk` CLI НЕ установлен** на этой машине. `/gsd-execute-phase` workflow вызывает `gsd-sdk query …` — будет fail. Workaround: исполнять plans inline, читая `.planning/phases/<N>-*/...PLAN.md` напрямую, обновлять STATE.md/ROADMAP.md руками.
- Phases маленькие (1 plan, ~4 tasks) → inline быстрее subagent overhead.

## When in doubt

1. Прочти `USAGE.md` для user-facing flow.
2. Прочти `.planning/STATE.md` для project state.
3. Запусти `py briefing.py --no-ai --days 7` — увидишь output формат.
