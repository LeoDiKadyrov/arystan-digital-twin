# Второй мозг — руководство

Pipeline собирает контекст из YouGile, Telegram-канала и Obsidian-заметок, превращает в `daily-briefing.md` к утру.

---

## Архитектура одной картинкой

```
YouGile API ─┐
             ├──> yougile_sync.py ──> 40_Projects/<project>/{tasks.md, chats/*.md}
Telegram HTML ─> telegram_parser.py ──> 00_Inbox/*.md (chunks)
Obsidian заметки (00_Inbox, 30_Sources) ─┐
                                         ├──> compile.py ──> 20_Evergreen/*.md
Domain configs (psychology/work-dr/...) ─┘

40_Projects/* + 20_Evergreen/* + 00_Inbox/* + chats/*
                  │
                  ▼
            briefing.py ──> daily-briefing.md (с AI cross-signals)
```

Авто-запуск: **Task Scheduler `DailyUpdate` @ 07:00 GMT+5** → `second_brain\daily_update.ps1`.

---

## Ежедневный цикл (что делать тебе)

### Утро (7:00–8:30)

1. Открой `D:\Obsidian\opacity\daily-briefing.md`. Там:
   - 🎯 Открытые задачи по проектам (из YouGile `tasks.md`)
   - 🔥 Активные задачи (по чатам) — что бурлит за последние 7 дней
   - 📥 Последние сессии (из `00_Inbox/`)
   - 🧠 Новые знания (из `20_Evergreen/`)
   - 🔗 Перекрёстные сигналы (AI-генерация — связи между всем выше)
   - ⚡ Хронотип сегодня
2. Запусти Claude Code в `Claude_experiments/` — `CLAUDE.md` хук авто-читает briefing в контекст.
3. Работай.

### В течение дня

- **Сессия с Claude** заканчивается — SessionEnd хук пишет summary в `00_Inbox/<session>.md` и синкает с YouGile (если задача упомянута).
- **Чат в YouGile** — продолжай как обычно. Ночной sync поднимет в `40_Projects/<project>/chats/<task-slug>.md`.
- **Заметка/мысль** — кидай в `00_Inbox/` (любое имя `.md`). При следующем `compile.py --all` поднимется в Evergreen, если попадёт под доменный конфиг.
- **Новый домен знаний** — добавь mempalace.yaml wing + compile config.

### Вечер (опционально)

- `py second_brain/briefing.py --days 3` — пересобрать briefing с коротким окном, увидеть только сегодня-вчера.

---

## Команды по задачам

### Принудительный full-sync прямо сейчас

```powershell
powershell second_brain\daily_update.ps1
# или поэтапно:
python C:\Users\Leo\.claude\scripts\yougile_sync.py --all
python second_brain\compile.py --all
python second_brain\briefing.py
```

Лог → `second_brain\daily_update.log`.

### Перегенерить briefing без AI (быстро)

```powershell
py second_brain\briefing.py --no-ai --days 7
```

### Синкнуть одну задачу YouGile (отладка)

```powershell
python C:\Users\Leo\.claude\scripts\yougile_sync.py --task-id <uuid>
```

### Парсить Telegram-экспорт

```powershell
python second_brain\telegram_parser.py <path-to-html-export>
```
Чанки → `00_Inbox/`. Дальше `compile.py` подхватит.

### Recompile одного домена

```powershell
py second_brain\compile.py --domain psychology
py second_brain\compile.py --domain work-dr
py second_brain\compile.py --domain work-dbo
```

Кэш `second_brain/.compile_cache.json` пропускает неизменённые исходники. Удали кэш для force-recompile.

### Поиск по второму мозгу

MCP `mempalace`:
- `/mempalace:search <query>` — semantic search
- `/mempalace:status` — состояние палаты
- `/mempalace:mine` — добавить новый источник в палату

---

## Структура vault

```
D:\Obsidian\opacity\
├── 00_Inbox/          # сырые заметки, session summaries — поднимаются в Evergreen
├── 20_Evergreen/      # компилированные знания (compile.py output)
├── 30_Sources/        # книги, статьи, raw материалы
├── 40_Projects/       # YouGile sync target
│   └── <project>/
│       ├── tasks.md   # tasks list (заголовки)
│       └── chats/
│           └── <task-slug>.md   # переписка по задаче
├── 90_Meta/           # синтезы — например Telegram channel digest
└── daily-briefing.md  # генерируется briefing.py
```

---

## Ключевые файлы конфига

| Файл | Назначение |
|-|-|
| `second_brain/entities.json` | shared entity list (имена, проекты) для compile.py |
| `second_brain/mempalace.yaml` | wing/room структура палаты для MCP |
| `second_brain/.compile_cache.json` | mtime cache compile.py — НЕ коммитить |
| `second_brain/.yougile_chat_cache.json` | last-msg-id per task — НЕ коммитить |
| `second_brain/.env` | `YOUGILE_TOKEN=...` — НЕ коммитить |
| `C:\Users\Leo\.claude\CLAUDE.md` | global instructions, читает briefing в каждой сессии |

---

## Расширение

### Добавить новый проект в YouGile sync

Sync пуллит **все** проекты, у которых есть задачи в YouGile. Создай проект в YouGile UI → следующий ночной sync создаст `40_Projects/<slug>/`.

### Добавить новый домен компиляции

1. Положи исходники в новую папку (например `60_NewDomain/raw/`).
2. Обнови compile.py (или его конфиг — зависит от текущей структуры) — задай domain с input dir, output dir, prompt.
3. Запусти `py compile.py --domain newdomain`.

### Изменить window briefing'а

`briefing.py --days N`. Default = 7. Активные чаты используют тот же `--days`.

---

## Troubleshooting

| Симптом | Причина | Фикс |
|-|-|-|
| `daily-briefing.md` не обновился утром | Task Scheduler не запустил | Проверь `daily_update.log` mtime; запусти руками |
| `yougile_sync.py` падает на 401 | `YOUGILE_TOKEN` истёк | Перевыпустить в YouGile, обновить `.env` |
| Активные чаты пустые | Нет messages с ts > now − 7d, ИЛИ regex `MSG_HEADER_RE` не парсит формат | `py briefing.py --days 30`. Если всё равно пусто — проверь формат `**ISO — userId**` в chat-файле |
| `compile.py` пропускает изменённый файл | Кэш считает mtime неизменённым | Удали `.compile_cache.json` |
| Cross-signals = "_Timeout_" | `claude -p` >60s | Норм, briefing всё равно записан; запусти `--no-ai` если повторяется |
| Wiki-link `[[40_Projects/.../чат]]` не открывается | Obsidian не любит \\ в путях | Уже handled — replace в format_active_chats_section |

---

## GSD workflow (планирование расширений)

Проект под `/gsd-*` командами. `.planning/` хранит ROADMAP, STATE, requirements, phase planы.

- `/gsd-progress` — где сейчас
- `/gsd-new-milestone <name>` — новый milestone
- `/gsd-plan-phase N` — детальный план фазы
- `/gsd-execute-phase N` — исполнить (на этой машине **inline**, `gsd-sdk` CLI отсутствует)

Текущий статус (2026-05-07): Milestone v1.1 ✓ COMPLETE. Phase 2 (yougile chat sync) + Phase 3 (briefing chat integration) сделаны.

---

## Что НЕ делать

- Не редактируй `tasks.md` или `chats/*.md` руками — следующий sync перезатрёт.
- Не коммить `.env`, `.compile_cache.json`, `.yougile_chat_cache.json`.
- Не меняй формат заголовков сообщений в chat-файлах (`**ISO — userId**`) — `MSG_HEADER_RE` сломается.
- Не запускай `compile.py` параллельно с `daily_update.ps1` — race condition на кэше.

---

# v2.0 Cybernetic Layer — что добавилось и как использовать

Pipeline теперь **self-aware** (видит свои сбои/cost), **cross-project linked** (ledgers, memory router) и **outbound-capable** (drafts → gated autonomous). Всё компонуется в один daily-briefing.

## Mental model: 4 петли обратной связи

```
┌─────────────────── SENSE ───────────────────┐
│ health.py    → pipeline status (healthy/    │
│                degraded/failed)             │
│ cost ledger  → claude -p токены/неделя      │
│ orphan hook  → файлы Claude писал но никто  │
│                их не claim'ит               │
│ stale chats  → задачи >14d без активности   │
└─────────────────────────────────────────────┘
                      ↓
┌────────────────── PLAN ─────────────────────┐
│ briefing.py header: pipeline healthy ·      │
│   N projects · M chats · ⏰ stale ·         │
│   📝 drafts · ⚠ orphans                     │
│ project-graph.md → cross-pollinate hints    │
│ memory-index    → cross-project recall      │
└─────────────────────────────────────────────┘
                      ↓
┌────────────────── ACT ──────────────────────┐
│ /post-draft      → human-gated outbound     │
│ /claim-orphan    → assign файл к проекту    │
│ /recall <q>      → найти memory в любом     │
│                    проекте                  │
│ autonomous_outbound (gated, dormant)        │
└─────────────────────────────────────────────┘
                      ↓
┌────────────────── LEARN ────────────────────┐
│ draft-precision.jsonl — accept/reject       │
│ → когда ≥10 samples + ≥70% precision        │
│ → Phase 13 gate UNLOCK → autonomous live    │
└─────────────────────────────────────────────┘
```

## Новые компоненты (карта)

| Файл | Роль | Trigger |
|-|-|-|
| `health.py` | pipeline status detector + Telegram alerter | daily_update.ps1 pre/post |
| `cost_ledger.py` | wrap `claude -p` calls | briefing AI cross-signals |
| `log_artifact.py` | PostToolUse hook → orphan ledger | каждый Write/Edit/MultiEdit |
| `orphan_aggregator.py` | reconcile orphans vs PROJECT.md | briefing |
| `project_graph.py` | domain × projects → 90_Meta/project-graph.md | daily |
| `meta_freshness.py` | стейл meta-syntheses | briefing |
| `draft_generator.py` | генерит reminder drafts для stale задач | manual |
| `memory_index.py` | aggregate `~/.claude/projects/*/memory/*.md` | daily |
| `autonomous_outbound.py` | gated YouGile poster | dormant до unlock |

| Skill (внешний `~/.claude/skills/`) | Что делает |
|-|-|
| `/health-check` | aggregate dashboard всего выше |
| `/post-draft <path>` | постит draft в YouGile + лог precision |
| `/claim-orphan` | assigns orphan file → PROJECT.md |
| `/recall <query>` | search across все memories |
| `/ledger-clean` | компактит JSONL ledgers (USER-only) |

| Subagent (`.claude/agents/`) | Когда |
|-|-|
| `briefing-auditor` | после `daily_update.ps1` — проверить секции briefing на месте |
| `precision-tracker` | weekly — trend draft accept/reject |

| Hook (`~/.claude/hooks/`) | Event |
|-|-|
| `log_artifact.py` | PostToolUse Write/Edit/MultiEdit |
| `guard-ledger-edits.py` | PreToolUse — блокирует ручной Edit JSONL ledgers |
| `format-python.py` | PostToolUse — `ruff format` на .py в second_brain/ |

---

## Ramp-up план — как разогнать систему до Stage 3

Сейчас Stage 2, ~95% saturation. Phase 13 gate BLOCK (1 sample). Чтобы pipeline стал autonomous (Stage 3) — нужны данные.

### Неделя 1: набрать precision data

**Цель:** 10+ samples в `~/.claude/draft-precision.jsonl`, precision ≥70%.

| День | Действие | Команда |
|-|-|-|
| 1 | сгенерить 5 drafts на топ-stale задачах | `py second_brain/draft_generator.py --limit 5` |
| 1 | review каждый — `/post-draft <path>` decide accept/reject | `/post-draft D:\Obsidian\opacity\40_Projects\<proj>\drafts\<task>-reminder.md` |
| 2-3 | повторить 5 ещё | `py second_brain/draft_generator.py --limit 5` |
| 4 | проверить gate | spawn `precision-tracker` subagent |
| 5+ | если precision <70% — refine `draft_generator.py` template (см. rejection patterns) | edit template |

**Что делать с rejected драфтами:** `/post-draft` лог пишет почему ты reject'ил. Если паттерн ("слишком формально", "не та задача", "не нужен напомин") — кодируй в `draft_generator.py`:
- черный список задач (`SKIP_TASK_IDS`)
- tone адаптация per-domain
- `--no-ai` mode для коротких напоминаний

### Неделя 2: ежедневная инспекция

**Утром:**

1. Открой `daily-briefing.md`. Header строка читается так:
   ```
   pipeline healthy · 14 active projects · 23 tasks · 7 chats · 41 notes · 3 sessions · ⏰ 5 stale · 📝 2 drafts · ⚠ 1 orphans
   ```
2. Каждая иконка = action point:
   - `⏰ 5 stale` → может пора reach out? `/post-draft` или просто свайпнуть в YouGile.
   - `📝 2 drafts` → review pending drafts.
   - `⚠ 1 orphans` → `/claim-orphan` → файл получает home в PROJECT.md.
3. Если `pipeline DEGRADED` — Telegram alert уже пришёл; check `daily_update.log`.

**В сессии Claude Code:**

- Стартуешь работу → `/recall <topic>` ищет в всех проектах. Например `/recall yougile API` найдёт ноты из любого репо где упоминалось.
- Пишешь файл вне `Claude_experiments/<project>/` → orphan hook ловит → завтра briefing покажет ⚠.

### Неделя 3: автоматизация анализа

**Subagents weekly:**

```
spawn briefing-auditor      # проверить что все секции briefing на месте
spawn precision-tracker     # тренд драфтов, gate readiness
```

(Через Claude — "spawn briefing-auditor", он сам прочитает.)

**Maintenance:**

```
/ledger-clean   # компактит orphan/cost ledgers (precision НЕ trim — keep all)
```

### Неделя 4: gate unlock

Когда `precision-tracker` показывает PASS:

1. `autonomous_outbound.py` сам перейдёт в LIVE mode (читает gate).
2. Только narrow trigger: stale ≥14d + single assignee + no activity.
3. Каждый autonomous post → `~/.claude/autonomous-log.jsonl` (audit trail).
4. Если precision потом упадёт <70% — gate auto-BLOCK обратно.

После gate unlock — Stage 3.

---

## Daily commands cheat sheet

| Что хочу | Команда |
|-|-|
| Полный smoke прогон | `powershell second_brain\daily_update.ps1` |
| Только briefing (no AI) | `py second_brain\briefing.py --no-ai --days 7` |
| Health status | `py second_brain\health.py check` или `/health-check` |
| Cost за неделю | `py second_brain\cost_ledger.py` |
| Orphans список | `py second_brain\orphan_aggregator.py` |
| Memory search | `/recall <query>` |
| Сгенерить N drafts | `py second_brain\draft_generator.py --limit N` |
| Review draft | `/post-draft <path>` |
| Project graph | `py second_brain\project_graph.py` → `D:\Obsidian\opacity\90_Meta\project-graph.md` |
| Stale meta files | `py second_brain\meta_freshness.py` |
| Rebuild memory index | `py second_brain\memory_index.py` |
| Compact ledgers | `/ledger-clean` |

---

## Что в дашборде каждое утро

Открыл `daily-briefing.md` — увидел:

1. **Header badge** — pipeline status одним глазом.
2. **🎯 Открытые задачи** — YouGile активные (по проектам).
3. **🔥 Активные задачи (по чатам)** — что бурлит за `--days N`.
4. **⏰ Подвисшие задачи** *(если >0)* — кандидаты для draft/post.
5. **📝 Pending drafts** *(если >0)* — что готово но не запостилось.
6. **⚠ Orphan artifacts** *(если >0)* — `/claim-orphan` queue.
7. **💰 Cost (last 7d)** — сколько токенов pipeline жрёт.
8. **🧊 Stale meta-syntheses** — `90_Meta/` файлы старше 30d.
9. **📥 Последние сессии** — `00_Inbox/` свежие session summaries.
10. **🧠 Новые знания** — `20_Evergreen/` за окно `--days`.
11. **🔗 Перекрёстные сигналы** — AI читает всё выше + chat-контекст + cross-pollinate hints из project-graph.md, выдаёт связи и suggestions.
12. **⚡ Хронотип сегодня** — твой prime time slot (19-21 GMT+5).

---

## Open follow-ups (накопил, надо закрыть)

1. **5 PROJECT.md с weak `## What`** — `ai_interview_coach`, `intercept`, `psyskills`, `DBO_Faktura_KB`, `Digital_ruble`. Bootstrap взял boilerplate. Refine руками.
2. **Cross-pollinate sections** в большинстве PROJECT.md — TODO. Заполняй когда видишь связь.
3. **Phase 13 unlock** — нужны 9+ accept/reject samples. См. ramp-up неделя 1.
4. **Some projects = `dormant`, не `active`** — flip frontmatter если не трогал >30d.

---

## Когда что-то ломается

| Симптом | Куда смотреть |
|-|-|
| Briefing не сгенерился утром | `daily_update.log` mtime; `health.py check` |
| Telegram alert пришёл | прочти текст; обычно указывает component |
| Pipeline DEGRADED но Telegram молчит | `.health_state.json` — fire-once дедуп; reset = удали файл |
| `/post-draft` 401 | `YOUGILE_TOKEN` env var (НЕ `.env` `YOUGILE_API_KEY`) |
| Orphan ledger растёт быстро | skip filter в `log_artifact.py` слишком широкий; добавь exclude |
| Memory index не находит | `py memory_index.py` принудительно; проверь frontmatter `name`/`description` |

---

*v2.0 ramp-up guide — добавлено 2026-05-07 после autonomous milestone.*
