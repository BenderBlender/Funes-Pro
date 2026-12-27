# Funes-Pro

Усиленная проектно-локальная обёртка над [`huggingface/funes`](https://github.com/huggingface/funes) для **Antigravity** и **Codex CLI (0.180+)**.

Позволяет дать каждому локальному проекту **собственную изолированную память прошлых чатов** (RU + EN, офлайн на CPU, без GPU/VRAM и облака), не трогая глобальные настройки IDE (`~/.gemini/config/`, `~/.codex/`, `~/.funes`).

> **Зачем `Funes-Pro`, а не «голый» `funes`?**
> При живом аудите вскрылись 7 критических проблем совместимости и безопасности: разные JSON-схемы `Stop`-хуков в Antigravity и Codex, утечки глобального `HF_HOME` и `TEMP`, URL-кодированные пути `file:///m%3A/...`, риск подмены свежих правил `AGENTS.md` старыми чатами, дублирование `SKILL.md`, зависания пайпов и зомби-процессы `funes.exe`, плюс риск закрепить английскую модель вместо многоязычной. Все 7 проблем исправлены в `Funes-Pro` (подробно: [`docs/ARCHITECTURE_AND_AUDIT_RU.md`](docs/ARCHITECTURE_AND_AUDIT_RU.md)).

---

## Быстрый старт (Windows / Python 3.10+)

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
3. *(По желанию)* Добавьте ссылку на `.agents/skills/<slug>-funes/SKILL.md` в первые 24 КБ вашего `AGENTS.md`.

---

## Что создаётся внутри проекта

- `tools/funes_pro.py`, `tools/funes_pro_hook.py`, `tools/funes_pro_mcp.py`, `tools/funes_pro_config.json`
- `search_project_memory.bat` *(на Windows)* — быстрый ручной поиск по памяти
- `.agents/skills/<slug>-funes/SKILL.md` — **ровно одна** копия скилла (без дубля внутри плагина)
- `.agents/plugins/<slug>-funes/{plugin.json,mcp_config.json,hooks.json,rules/AGENTS.md}`
- Бережное (неразрушающее) слияние в `.agents/plugins.json`, `.codex/config.toml`, `.codex/hooks.json`, `.gitignore` (`work/funes/` добавляется автоматически)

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

`Funes-Pro` wraps [`huggingface/funes`](https://github.com/huggingface/funes) into a hardened, zero-dependency Python 3.10+ project-local memory layer for Antigravity and Codex CLI 0.180+ (isolated `FUNES_HOME`/`HF_HOME`/`TEMP`, offline CPU multilingual embeddings, guarded MCP proxy with live `AGENTS.md` freshness tags, compatible `Stop` hooks, non-destructive installer/uninstaller, and `--shared-engine` model reuse).

```powershell
git clone https://github.com/BenderBlender/Funes-Pro.git
python -B -X utf8 install_project.py --project-dir "D:\Projects\MyApp"
python -B -X utf8 install_project.py --project-dir "D:\Projects\OtherApp" --shared-engine "D:\FunesSharedEngine"
python -B -X utf8 -m unittest discover -s tests -v
```

Licensed under **Apache-2.0** (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)). The `funes` binary is **not** bundled in this repository and is downloaded & SHA-256 verified from the official Hugging Face bucket during installation.
