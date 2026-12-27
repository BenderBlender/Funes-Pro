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
1. Не трогай глобальные конфиги (~/.gemini/config/, ~/.codex/, ~/.funes), системный кэш Hugging Face и не меняй ничего внутри проекта-донора движка.
2. Запусти установку с общим движком (экономия ~2,3 ГБ, отдельный индекс проекта):
   python -B -X utf8 "<ПУТЬ_К_FUNES_PRO>\install_project.py" --project-dir "<ПУТЬ_К_ПРОЕКТУ>" --shared-engine "<ПУТЬ_К_ДВИЖКУ_ДОНОРУ>" --rules-file "AGENTS.md"
   (Пример донора: D:\Projects\ProjectA\work\funes или общая папка D:\FunesSharedEngine. Для самого первого проекта на ПК или полностью отдельной копии убери флаг --shared-engine.)
3. Проверь через `tools/funes_pro.py doctor`, что:
   - exit code = 0
   - shared_engine = true (при использовании --shared-engine)
   - chunks_lance_exists = true (индекс внутри work/funes/home/ нового проекта)
   - locked_embedding_model = intfloat/multilingual-e5-small
   - userprofile_dot_funes_exists = false
   - work/funes/ присутствует в .gitignore.
4. Напомни мне активировать интеграцию в тех харнесах, которыми я пользуюсь: переоткрыть проект в Antigravity (MCP Servers), выполнить /hooks в Codex, одобрить MCP-сервер `<slug>-funes` из `.mcp.json` в Claude Code.
```

**Короткие пояснения:**
- **Два режима хранения движка (`--shared-engine` vs автономный):** с флагом `--shared-engine` бинарник `funes.exe` (~246 МБ) и офлайн-модели (~2,08 ГБ) переиспользуются **только для чтения** из одной папки (экономия ~2,3 ГБ на каждом следующем проекте), а база чатов `work/funes/home/`, спулы и логи у каждого проекта остаются полностью отдельными — проекты между собой не смешиваются. Для самого первого проекта на ПК (или если нужна полностью автономная копия) просто уберите флаг `--shared-engine`.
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

**Вариант A — полностью автономный (у проекта свой `funes.exe` и модели ~2.3 ГБ):**
```powershell
python -B -X utf8 install_project.py --project-dir "D:\Projects\MyProject"
```

**Вариант B — экономия места (`--shared-engine`, рекомендуемый для нескольких проектов):**
```powershell
python -B -X utf8 install_project.py `
  --project-dir "D:\Projects\ProjectB" `
  --shared-engine "D:\FunesSharedEngine"
```
> В режиме `--shared-engine` бинарник `funes.exe` (~246 МБ) и офлайн-модели (~2.08 ГБ) хранятся **в одном месте** (read-only), а у каждого проекта остаются полностью раздельные индексы (`work\funes\home\`), спулы и логи.

**Вариант C — перенос с уже существующей локальной копии (без скачивания из интернета):**
```powershell
python -B -X utf8 install_project.py `
  --project-dir "D:\Projects\ProjectB" `
  --seed-from-engine "D:\Projects\ProjectA\work\funes"
```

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
python -B -X utf8 install_project.py --project-dir "D:\Projects\OtherApp" --shared-engine "D:\FunesSharedEngine"
python -B -X utf8 -m unittest discover -s tests -v
```

> **Agent install prompt:** paste the prompt from **"Установка через ИИ-агента"** above (or [`PROMPTS_RU.md`](PROMPTS_RU.md)) into Antigravity/Codex/Claude Code, replacing `<ПУТЬ_К_FUNES_PRO>`, `<ПУТЬ_К_ПРОЕКТУ>`, and optional `<ПУТЬ_К_ДВИЖКУ_ДОНОРУ>` (`--shared-engine` reuses the ~2.3 GB binary + models read-only while keeping each project's index strictly separate under `work/funes/home/`). Then reopen the project in Antigravity, run `/hooks` once in Codex, and approve `<slug>-funes` in Claude Code (`.mcp.json`). Do not run global `funes add` for the same project.

Licensed under **Apache-2.0** (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)). The `funes` binary is **not** bundled in this repository and is downloaded & SHA-256 verified from the official Hugging Face bucket during installation.
