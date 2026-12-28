# Funes-Pro

Усиленная проектно-локальная обёртка над [`huggingface/funes`](https://github.com/huggingface/funes) для одновременной работы в **Antigravity**, **Codex CLI (0.180+)** и **Claude Code (2.1.139+)**.

Позволяет дать каждому локальному проекту **собственную изолированную память прошлых чатов** (RU + EN, офлайн на CPU, без GPU/VRAM и облака), не трогая глобальные настройки IDE (`~/.gemini/config/`, `~/.codex/`, `~/.funes`).

> **Зачем `Funes-Pro`, а не «голый» `funes`?**
> При живом аудите вскрылись 7 критических проблем совместимости и безопасности: разные JSON-схемы `Stop`-хуков в Antigravity и Codex, утечки глобального `HF_HOME` и `TEMP`, URL-кодированные пути `file:///m%3A/...`, риск подмены свежих правил `AGENTS.md` старыми чатами, дублирование `SKILL.md`, зависания пайпов и зомби-процессы `funes.exe`, плюс риск закрепить английскую модель вместо многоязычной. Все 7 проблем исправлены в `Funes-Pro` (подробно: [`docs/ARCHITECTURE_AND_AUDIT_RU.md`](docs/ARCHITECTURE_AND_AUDIT_RU.md)).

---

## Установка через ИИ-агента (готовый промт)

Самый простой способ — открыть нужный проект в **Antigravity** или **Codex** и вставить этот промт:

```text
Установи проектно-локальную память Funes-Pro в текущий проект.
Репозиторий установщика: <ПУТЬ_К_FUNES_PRO> (например, D:\Tools\Funes-Pro; если нет локально — склонируй https://github.com/BenderBlender/Funes-Pro.git).

Требования:
1. Ставь строго АВТОНОМНО внутрь текущего проекта (`<ПУТЬ_К_ПРОЕКТУ>\work\funes\`) — НЕ используй `--shared-engine` и НЕ привязывай этот проект к `work\funes\` других проектов!
2. Не трогай глобальные конфиги (~/.gemini/config/, ~/.codex/, ~/.funes), системный кэш Hugging Face и не запускай `funes.exe` напрямую вне `tools/funes_pro.py` (иначе он создаст `~/.funes/install-id`).
3. Запусти автономную установку (свой бинарник `bin/funes.exe`, свои модели `models/hub/`, свой индекс `home/` внутри проекта):
   python -B -X utf8 "<ПУТЬ_К_FUNES_PRO>\install_project.py" --project-dir "<ПУТЬ_К_ПРОЕКТУ>" --rules-file "AGENTS.md"
   (Только если пользователь сам явно попросил не качать ~2,3 ГБ из сети, можно добавить разовое офлайн-копирование `--seed-from-engine "<ПУТЬ_К_ДВИЖКУ>"` — оно копирует файлы байт-в-байт и не оставляет ссылок на источник.)
4. Проверь через `tools/funes_pro.py doctor`, что:
   - exit code = 0
   - shared_engine = false
   - engine_bin и models_dir лежат строго внутри `work/funes/` текущего проекта
   - models_ready_matches_config = true
   - chunks_lance_exists = true (индекс внутри `work/funes/home/` текущего проекта)
   - locked_embedding_model = intfloat/multilingual-e5-small
   - userprofile_dot_funes_exists = false
   - work/funes/ присутствует в .gitignore.
5. Напомни мне активировать интеграцию в тех харнесах, которыми я пользуюсь: переоткрыть проект в Antigravity (MCP Servers), выполнить /hooks в Codex, одобрить MCP-сервер `<slug>-funes` из `.mcp.json` в Claude Code.
```

**Короткие пояснения:**
- **Автономный режим по умолчанию (строго под свой проект):** каждый проект получает собственную независимую копию `bin/funes.exe` (~246 МБ), офлайн-моделей `models/hub/` (~2,03 ГБ) и базы чатов `home/` внутри `<проект>/work/funes/`. Проекты никак не зависят друг от друга и не ломаются при удалении/перемещении соседних папок.
- **Разовое копирование без привязки (`--seed-from-engine`):** если не хотите повторно скачивать модели из сети, передайте `--seed-from-engine "<папка>"` — файлы скопируются байт-в-байт (без симлинков и ссылок на источник).
- **Общий движок (`--shared-engine`) — только по явному запросу:** допускается для нейтральной общей папки (например, `D:\FunesSharedEngine`). Привязка к `work/funes/` **другого проекта** заблокирована установщиком по умолчанию (разрешается только явным флагом `--allow-cross-project-shared-engine`).
- **Активация после установки:** (1) переоткройте проект в **Antigravity** (`MCP Servers` → `<slug>-funes_funes`); (2) в **Codex** один раз выполните `/hooks` внутри проекта; (3) в **Claude Code** подтвердите проектный MCP-сервер `<slug>-funes` из `.mcp.json` (если Claude Code не нужен, добавьте флаг `--no-claude`).
- **Приватность и GitHub:** `work/funes/` и `.claude/settings.local.json` автоматически добавляются в `.gitignore`, поэтому сырые чаты никогда не попадут в публичный репозиторий. Для бэкапа и переноса на другой ПК используйте `python -B -X utf8 tools/funes_pro.py export <папка>` (остальные готовые промты — честная 4-точечная проверка с контрольным маяком, приватный бэкап и глобальный режим — лежат в [`PROMPTS_RU.md`](PROMPTS_RU.md)).

---

## Одновременная работа нескольких харнесов в одном проекте (Antigravity + Codex + Claude Code)

`install_project.py` **за один запуск** подключает проект сразу ко всем трём харнесам — вы можете переключаться между ними или держать открытыми 2–3 окна параллельно. **База памяти у них общая** (`work/funes/home/memory/chunks.lance/`): разбор бага в Antigravity сразу виден в Codex и Claude Code, и наоборот.

| Харнес | Что создаёт / обновляет установщик | Имя MCP-сервера | Одноразовая активация |
|---|---|---|---|
| **Antigravity** | `.agents/plugins/<slug>-funes/`, `.agents/plugins.json`, `.agents/skills/<slug>-funes/SKILL.md` | `<slug>-funes_funes` | Переоткрыть папку проекта, проверить `MCP Servers` |
| **Codex CLI (0.180+)** | `.codex/config.toml`, `.codex/hooks.json` | `<slug>_funes` | Выполнить `/hooks` один раз внутри проекта |
| **Claude Code (2.1.139+)** | `.mcp.json`, `.claude/settings.local.json` (`Stop` + `SubagentStop`), `.claude/rules/<slug>-funes.md` | `<slug>-funes` | Подтвердить проектный MCP-сервер при первом запуске |

> **Совет для Claude Code:** чтобы все три харнеса подчинялись одному актуальному файлу правил, добавьте строку `@AGENTS.md` в `CLAUDE.md` вашего проекта. Если Claude Code не используется, передайте установщику флаг `--no-claude`.

### Почему параллельная работа безопасна
1. **Раздельные входные очереди:** каждый харнес пишет только в свой спул (`work/funes/home/spool/agy/`, `spool/codex/`, `spool/claude/`) через атомарную замену временного файла (не `.jsonl`).
2. **Сериализация записи без блокировки чтения:** фоновые `Stop`-хуки берут межпроцессный замок `work/funes/state/index.lock` (`msvcrt`/`fcntl`); если два агента завершились в одну секунду, второй не падает — его ходы подхватятся на следующем ходу. Чтение через MCP (`recall` / `get` / `scan`) не блокируется записью.
3. **Совместимые протоколы хуков:** `funes_pro_hook.py` возвращает `{"decision":"stop"}` для `agy`, `{}` для `codex` и пустой `stdout` (exit `0`) для `claude`.

### Как передавать контекст между харнесами
- Сквозной поиск по всем агентам сразу: просто `recall("ваш запрос")` (без фильтра `harness`).
- Найти, что делал конкретный агент: передайте `harness: "agy"`, `harness: "codex"` или `harness: "claude"` (в CLI: `--harness agy|codex|claude`).
- **Важно:** **не** запускайте глобальные команды `funes add agy` / `funes add codex` / `funes add claude` для этого же проекта — иначе глобальный плагин начнёт писать в `~/.funes` параллельно с проектной базой `work/funes/`.

---

## Быстрый старт вручную (Windows / Python 3.10+)

### 1. Склонируйте `Funes-Pro`
```powershell
git clone https://github.com/BenderBlender/Funes-Pro.git
```

### 2. Установите память в нужный проект

**Вариант A — полностью автономный (по умолчанию и рекомендуемый — всё строго внутри проекта):**
```powershell
python -B -X utf8 install_project.py --project-dir "D:\Projects\MyProject"
```

**Вариант B — автономная установка с разовым офлайн-копированием (без скачивания и без привязки к источнику):**
```powershell
python -B -X utf8 install_project.py `
  --project-dir "D:\Projects\ProjectB" `
  --seed-from-engine "D:\FunesSeedCache"
```

**Вариант C — opt-in общий движок (`--shared-engine`, только для нейтральной папки, не для чужого проекта):**
```powershell
python -B -X utf8 install_project.py `
  --project-dir "D:\Projects\ProjectB" `
  --shared-engine "D:\FunesSharedEngine"
```
> Привязка `--shared-engine` внутрь чужого `<OtherProject>\work\funes\` заблокирована установщиком по умолчанию (передавайте `--allow-cross-project-shared-engine` только если делаете это осознанно). При переключении режима с `--shared-engine` на автономный (например, через `--seed-from-engine`) установщик автоматически обновляет `work\funes\state\models_ready.json`.

**Вариант D — интерактивно через `.bat` (можно перетащить папку проекта на файл):**
`install_to_project.bat`

### 3. Активация в IDE
1. Переоткройте папку проекта в **Antigravity** — в списке `MCP Servers` появится `<slug>-funes_funes`.
2. В **Codex** один раз выполните `/hooks` внутри проекта и подтвердите доверие к `.codex/hooks.json`.
3. В **Claude Code** подтвердите проектный MCP-сервер `<slug>-funes` из `.mcp.json` (если не нужен — ставьте с `--no-claude`).
4. *(По желанию)* Добавьте ссылку на `.agents/skills/<slug>-funes/SKILL.md` в первые 24 КБ вашего `AGENTS.md`, а в `CLAUDE.md` — строку `@AGENTS.md`.

---

## Что создаётся внутри проекта

- `tools/funes_pro.py`, `tools/funes_pro_hook.py`, `tools/funes_pro_mcp.py`, `tools/funes_pro_config.json`
- `search_project_memory.bat` *(на Windows)* — быстрый ручной поиск по памяти
- `.agents/skills/<slug>-funes/SKILL.md` — **ровно одна** копия скилла (без дубля внутри плагина)
- `.agents/plugins/<slug>-funes/{plugin.json,mcp_config.json,hooks.json,rules/AGENTS.md}`
- Бережное (неразрушающее) слияние в `.agents/plugins.json`, `.codex/config.toml`, `.codex/hooks.json`, `.mcp.json`, `.claude/settings.local.json` (`Stop` + `SubagentStop`), `.claude/rules/<slug>-funes.md` и `.gitignore` (`work/funes/` и `.claude/settings.local.json` добавляются автоматически)

Глобальные конфиги пользователя и `~/.funes` **не изменяются**.

---

## Основные CLI-команды

```powershell
# Проверка здоровья, изоляции и закреплённой модели (читает Lance manifest!)
python -B -X utf8 tools/funes_pro.py doctor

# Поиск по прошлым чатам (с баннером свежести и метками "⚠ СТАРШЕ AGENTS.md")
python -B -X utf8 tools/funes_pro.py recall "почему отказались от подхода X" --role assistant --type text

# Прочитать соседние реплики сессии
python -B -X utf8 tools/funes_pro.py get <session_id> --from 0 --to 20

# Точный текстовый поиск (позиционный session_id, как требует funes.exe)
python -B -X utf8 tools/funes_pro.py scan "ТОЧНАЯ_ФРАЗА" <session_id>

# Доиндексация / полная дозаливка векторов / сжатие
python -B -X utf8 tools/funes_pro.py index
python -B -X utf8 tools/funes_pro.py index --full
python -B -X utf8 tools/funes_pro.py compact

# Экспорт очищенных текстовых спулов (.funes.jsonl) для приватного бэкапа
python -B -X utf8 tools/funes_pro.py export "D:\Backups\MyProject_Funes"
```

### Удаление из проекта
```powershell
# Убрать только интеграцию (данные work/funes сохранятся)
python -B -X utf8 uninstall_project.py --project-dir "D:\Projects\MyProject"

# Убрать интеграцию и удалить индекс проекта (общий --shared-engine НЕ трогается)
python -B -X utf8 uninstall_project.py --project-dir "D:\Projects\MyProject" --purge-data
```

---

## Бэкап и перенос на другой ПК

Папка `work/funes/` намеренно добавляется в `.gitignore`, чтобы сырые чаты не утекли в публичный GitHub. Для переноса истории используйте `export` → приватный репозиторий или зашифрованный архив → на новом ПК выполните `install_project.py` и скопируйте `.funes.jsonl` обратно в `work/funes/home/spool/{agy,codex}/`, затем `index --full`.

---

## Документация

- [`PROMPTS_RU.md`](PROMPTS_RU.md) — 5 готовых промтов для агентов (установка, `--shared-engine`, честная проверка, бэкап, глобальный режим)
- [`docs/ARCHITECTURE_AND_AUDIT_RU.md`](docs/ARCHITECTURE_AND_AUDIT_RU.md) — схема потоков и все 7 исправлений аудита
- [`docs/GLOBAL_MODE_BLUEPRINT_RU.md`](docs/GLOBAL_MODE_BLUEPRINT_RU.md) — план глобальной установки на весь ПК

---

## English Quickstart

`Funes-Pro` wraps [`huggingface/funes`](https://github.com/huggingface/funes) into a hardened, zero-dependency Python 3.10+ project-local memory layer shared simultaneously across **Antigravity**, **Codex CLI (0.180+)**, and **Claude Code (2.1.139+)** — isolated `FUNES_HOME`/`HF_HOME`/`TEMP`, offline CPU multilingual embeddings, separate `spool/{agy,codex,claude}/` queues with OS write lock, guarded MCP proxy with live `AGENTS.md` freshness tags, harness-specific `Stop` hooks, non-destructive installer/uninstaller (`--no-claude` to opt out), and `--shared-engine` model reuse.

```powershell
git clone https://github.com/BenderBlender/Funes-Pro.git
python -B -X utf8 install_project.py --project-dir "D:\Projects\MyApp"
python -B -X utf8 install_project.py --project-dir "D:\Projects\OtherApp" --seed-from-engine "D:\FunesSeedCache"
python -B -X utf8 -m unittest discover -s tests -v
```

> **Agent install prompt:** paste the prompt from **"Установка через ИИ-агента"** above (or [`PROMPTS_RU.md`](PROMPTS_RU.md)) into Antigravity/Codex/Claude Code, replacing `<ПУТЬ_К_FUNES_PRO>` and `<ПУТЬ_К_ПРОЕКТУ>`. By default, `Funes-Pro` installs **strictly standalone** inside `<project>/work/funes/` (`shared_engine: false`, no cross-project dependencies). `--shared-engine` is opt-in for a dedicated neutral folder only; linking to another project's `work/funes/` is rejected unless `--allow-cross-project-shared-engine` is passed. Never invoke `funes.exe` directly outside `tools/funes_pro.py` (otherwise it creates `~/.funes/install-id`). Then reopen the project in Antigravity, run `/hooks` once in Codex, and approve `<slug>-funes` in Claude Code (`.mcp.json`). Do not run global `funes add` for the same project.

Licensed under **Apache-2.0** (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)). The `funes` binary is **not** bundled in this repository and is downloaded & SHA-256 verified from the official Hugging Face bucket during installation.
