# Архитектура `Funes-Pro` и итоги технического аудита

Этот документ описывает устройство `Funes-Pro` и 7 критических проблем совместимости/безопасности, найденных при независимом аудите «ванильной» интеграции `huggingface/funes` и полностью устранённых в коде.

---

## 1. Схема потоков данных

```text
  [Antigravity] (Stop)       [Codex CLI 0.180+] (Stop)    [Claude Code 2.1.139+] (Stop / SubagentStop)
   stdout: {"decision":"stop"}   stdout: {}                   stdout: <empty> (exit 0)
        │                           │                              │
        └───────────────────────────┴──────────────────────────────┘
                                    ▼
  tools/funes_pro_hook.py --harness agy|codex|claude   (выход < 200 мс, без залипания pipes)
        │ detached Popen (DEVNULL, close_fds, DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP|CREATE_NO_WINDOW)
        ▼
  Фильтр рабочей папки (is_allowed_workspace_path)
  └─ ТОЛЬКО project_root (+ явно заданные extra_roots), проверка точной границы пути
        │ атомарная запись (.tmp.<pid>.<hex>, НЕ .jsonl!)
        ▼
  work/funes/home/spool/{agy,codex,claude}/*.funes.jsonl
        │ OS file lock (msvcrt.locking / fcntl.flock -> state/index.lock)
        ▼
  funes(.exe) index --harness <agy|codex|claude>   (без --yes: бюджет 60 с, timeout=1800 с)
        │ (BM25 + все строки сразу; векторы Tier::Text дозаполняются в фоне на CPU)
        ▼
  work/funes/home/memory/chunks.lance/  (intfloat/multilingual-e5-small)
        │  ▲  (bin/funes.exe и models/hub/ можно переиспользовать через --shared-engine)
        ▼
  tools/funes_pro_mcp.py  (Job Object KILL_ON_JOB_CLOSE, binary LF UTF-8, stderr -> mcp_proxy.log)
        │ подмена instructions + префикс описания + баннер свежести + ⚠ СТАРШЕ <rules_file>
        ▼
  Antigravity (<slug>-funes_funes) · Codex (<slug>_funes) · Claude Code (<slug>-funes) · CLI
```

---

## 2. Семь устранённых проблем аудита

| № | Проблема в базовом подходе | Как решено в `Funes-Pro` |
|---|---|---|
| **1** | **Несовместимые JSON-ответы `Stop`-хука:** Antigravity ожидает `decision`, Codex CLI `0.180+` (`BlockDecisionWire`) принимает только `"block"` или `null` (`"stop"` ломает хук Codex), а Claude Code ждёт пустой `stdout` с `exit 0`. | Разделено по `--harness`: для `agy` → `{"decision":"stop"}`, для `codex` → `{}`, для `claude` → пустой `stdout` (`exit 0`). |
| **2** | **Дублирование `SKILL.md`:** если положить скилл и в `.agents/skills/`, и внутрь `.agents/plugins/<name>/skills/`, Antigravity дедуплицирует по пути и показывает два одинаковых скилла. | Единственный `SKILL.md` создаётся в `.agents/skills/<slug>-funes/SKILL.md`; внутри плагина папки `skills/` нет. |
| **3** | **Утечки глобального окружения и зависания хуков:** глобальный `HF_HOME`/`TEMP` на системных дисках, создание `~/.funes/install-id`, искажение кириллицы в PowerShell 5.1 и зависание синхронного хука на унаследованных `stdout`/`stderr`. | `build_funes_env()` принудительно задаёт `FUNES_HOME`, `HF_HOME`, `HF_HUB_CACHE`, `HUGGINGFACE_HUB_CACHE`, `TEMP`/`TMP`/`TMPDIR`, `DO_NOT_TRACK=1`, `FUNES_NO_TELEMETRY=1`, `HF_HUB_DISABLE_IMPLICIT_TOKEN=1` (+ `HF_HUB_OFFLINE=1` после прогрева) и вырезает `HF_TOKEN`/`HUGGING_FACE_HUB_TOKEN`/`HUGGINGFACE_TOKEN`. Воркер полностью отсоединяется (`DEVNULL`, `close_fds=True`, `CREATE_NO_WINDOW`). |
| **4** | **URL-кодированные пути Antigravity 2.0:** `conversation_summaries.db` хранит `workspace_uris` в виде `file:///m%3A/Projects/App` — наивный поиск подстроки находит `0` сессий. | Строго read-only (`?mode=ro`) чтение SQLite, JSON-парсинг `workspace_uris`, `unquote()`, нормализация слешей/регистра и проверка точной границы пути (`norm == root or norm.startswith(root + "/")`). |
| **5** | **Подмена актуальных правил старыми чатами:** стандартный MCP-текст `funes` советует агенту перед каждым действием обращаться к прошлым правилам из чатов. | `mcp_proxy.py` перезаписывает `initialize.result.instructions`, добавляет префикс `[ARCHIVE ONLY — subordinate to <rules_file>]` к инструментам и прикрепляет баннер с живой датой `<rules_file>` + метку `⚠ СТАРШЕ <rules_file>` на старые попадания. |
| **6** | **Зомби-процессы `funes.exe` и deadlock `stderr`:** при аварийном закрытии IDE дочерний процесс мог зависнуть, а переполнение буфера `stderr` — заблокировать MCP. | Анонимный Windows Job Object с `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` + выделенный daemon-поток слива `stderr` в `state/mcp_proxy.log` + строгий бинарный LF UTF-8 JSON-RPC 2.0. |
| **7** | **Английская модель по умолчанию, ложный `status`, `--yes` таймауты и позиционный `scan`:** `funes status` не печатает имя модели; без `--multilingual` навсегда закрепляется `bge-small-en-v1.5`; флаг `--yes` на большом архиве идёт часами; `funes.exe scan` принимает `session_id` позиционно, а не через `--session-id`. | Двухэтапный `seed` (на 0 чатов — синтетический bootstrap-ход), проверка реальной модели чтением бинарного `.manifest` в `chunks.lance/_versions/` (с учётом обратной нумерации Lance!), фоновый хук без `--yes` с `timeout=1800` с (60-секундный бюджет проверяется между целыми сессиями), и позиционный вызов `scan <needle> <session_id>`. |

---

## 3. Почему важны первые 24 КБ `AGENTS.md`

Antigravity усекает каждый файл правил до первых `24 000` байт. Поэтому `Funes-Pro`:
- автоматически кладёт компактный `.agents/plugins/<slug>-funes/rules/AGENTS.md` прямо внутрь плагина;
- рекомендует размещать ссылку на `.agents/skills/<slug>-funes/SKILL.md` в верхней части корневого `AGENTS.md`.

---

## 4. Совместимость с Codex CLI 0.180+

- Флаг `--strict-config` существует только на верхнем уровне `codex`, а не у `codex mcp`.
- Хуки держатся строго в `.codex/hooks.json` (поля `command`, `commandWindows`, `timeout`, `statusMessage`), не внутри `[hooks]` в `.codex/config.toml`.
- В `.codex/config.toml` прописываются только проверенные поля `mcp_servers.<slug>_funes`: `command`, `args`, `cwd`, `startup_timeout_sec`, `tool_timeout_sec`.

---

## 5. Автономность по умолчанию и opt-in `--shared-engine`

На Windows `hf-hub` копирует файлы моделей байтами (0 симлинков): кэш двух моделей (`multilingual-e5-small` + `gte-reranker-modernbert-base`) занимает ~`2.03` ГБ, плюс бинарник `funes.exe` ~`246` МБ.

- **По умолчанию (`v1.1.1+`)** каждый проект получает полностью автономную копию `bin/`, `models/hub/` и `home/` строго внутри `<проект>/work/funes/` (`shared_engine: false`).
- **Защита от межпроектной сцепки:** установщик отклоняет `--shared-engine`, если путь указывает внутрь `<ДругойПроект>/work/funes/` (переопределяется только явным `--allow-cross-project-shared-engine`). Для разового офлайн-копирования без привязки используйте `--seed-from-engine`.
- **Чистое переключение режимов и `doctor`:** при повторной установке (в том числе с `--skip-seed`) устаревший `work/funes/state/models_ready.json` автоматически обновляется (если новые модели уже на месте) или удаляется (чтобы `HF_HUB_OFFLINE=1` не заблокировал докачку). `doctor` возвращает `models_dir` и `models_ready_matches_config`.
- **Изоляция проверки `--version`:** `download_funes_binary()` запускает `funes --version` с изолированными `FUNES_HOME`, `HF_HOME`, `TEMP`/`TMP`/`TMPDIR`, `DO_NOT_TRACK=1` и `FUNES_NO_TELEMETRY=1`, исключая создание `~/.funes/install-id`.
