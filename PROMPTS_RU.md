# Готовые промты для агентов (`Funes-Pro`)

Скопируйте нужный блок и отправьте агенту (в Antigravity или Codex).

---

## 1. Автономная установка строго в свой проект (рекомендуется)

```text
Установи проектно-локальную память Funes-Pro в текущий проект СТРОГО АВТОНОМНО.
Репозиторий установщика: <ПУТЬ_К_FUNES_PRO> (если нет локально — склонируй https://github.com/BenderBlender/Funes-Pro.git).

Требования:
1. НЕ используй `--shared-engine` и НЕ привязывай этот проект к `work\funes\` других проектов.
2. Не трогай глобальные конфиги (~/.gemini/config/, ~/.codex/, ~/.funes), системный кэш Hugging Face и не вызывай `funes.exe` напрямую вне `tools/funes_pro.py` (иначе появится `~/.funes/install-id`).
3. Запусти:
   python -B -X utf8 "<ПУТЬ_К_FUNES_PRO>\install_project.py" --project-dir "<ПУТЬ_К_ПРОЕКТУ>" --rules-file "AGENTS.md" --temp-dir "<ПУТЬ_К_ВРЕМЕННОЙ_ПАПКЕ>"
   (Если нужно избежать скачивания из сети, можно добавить `--seed-from-engine "<ПАПКА>"` для разового офлайн-копирования байт-в-байт без привязки к источнику.)
4. Проверь, что `tools/funes_pro.py doctor` вернул:
   - `exit 0`
   - `shared_engine` = `false`
   - `engine_bin` и `models_dir` находятся внутри `<ПУТЬ_К_ПРОЕКТУ>\work\funes\`
   - `models_ready_matches_config` = `true`
   - `locked_embedding_model` = `intfloat/multilingual-e5-small`
   - `userprofile_dot_funes_exists` = `false`
   - `work/funes/` добавлен в `.gitignore`.
5. Напомни мне активировать интеграцию в используемых харнесах: переоткрыть проект в Antigravity, выполнить `/hooks` в Codex и подтвердить MCP-сервер `<slug>-funes` из `.mcp.json` в Claude Code (если он не нужен — передай `--no-claude`).
```

---

## 2. Opt-in: нейтральный общий движок (`--shared-engine`, только по явному запросу)

```text
Подключи память Funes-Pro к этому проекту через нейтральную общую папку движка (`--shared-engine`), НЕ привязывая его к `work\funes\` какого-либо другого проекта.

1. Нейтральная общая папка: <ПУТЬ_К_НЕЙТРАЛЬНОМУ_ДВИЖКУ> (например, `D:\FunesSharedEngine`, внутри которой есть `bin\funes.exe` и `models\hub\`).
2. Запусти:
   python -B -X utf8 "<ПУТЬ_К_FUNES_PRO>\install_project.py" --project-dir "<ПУТЬ_К_ПРОЕКТУ>" --shared-engine "<ПУТЬ_К_НЕЙТРАЛЬНОМУ_ДВИЖКУ>"
   (Если вместо общей папки нужна полная автономия без повторного скачивания, используй `--seed-from-engine`.)
3. Проверь через `tools/funes_pro.py doctor`, что:
   - `shared_engine` = `true`
   - `models_ready_matches_config` = `true`
   - `chunks_lance_exists` = `true` (индекс лежит внутри `work/funes/home/` именно этого проекта)
   - `locked_embedding_model` = `intfloat/multilingual-e5-small`
   - `userprofile_dot_funes_exists` = `false`.
4. Ничего не меняй в исходной папке движка.
```

---

## 3. Честная проверка работы памяти (тест для нового чата)

```text
Проведи честную 4-точечную проверку локальной памяти Funes-Pro в этом проекте (не читай сырые файлы напрямую вместо поиска — проверяй именно MCP/CLI):

1. Проверь доступность MCP-сервера (`<slug>-funes_funes` в Antigravity, `<slug>_funes` в Codex или `<slug>-funes` в Claude Code) через инструмент `status`. Покажи количество сессий и чанков.
2. Запусти `tools/funes_pro.py doctor` и подтверди `userprofile_dot_funes_exists: false` и модель `intfloat/multilingual-e5-small`.
3. Выполни `recall` по любому реальному вопросу из этого проекта (при необходимости отфильтруй по `harness: "agy" | "codex" | "claude"`, чтобы проверить передачу контекста между разными агентами) и проверь, что в ответе присутствует баннер `[⚠ PROJECT ARCHIVE GUARD ...]` и (для старых чатов) метка `⚠ СТАРШЕ AGENTS.md`.
4. В самом конце своего ответа выведи контрольный маяк отдельной строкой:
   КОНТРОЛЬНЫЙ МАЯК ПАМЯТИ: ПРОВЕРКА-774
   (В следующем новом чате мы найдём эту строку через `scan "ПРОВЕРКА-774" <session_id>`, чтобы подтвердить работу `Stop`-хука!)
```

---

## 4. Приватный бэкап и восстановление на другом ПК

```text
Сделай чистый текстовый экспорт локальной памяти Funes-Pro (без картинок base64 и без моделей 2 ГБ):
1. Запусти:
   python -B -X utf8 tools/funes_pro.py export "<ПАПКА_ПРИВАТНОГО_БЭКАПА>"
2. Проверь `EXPORT_MANIFEST.json`: количество файлов, суммарный объём и отсутствие файлов > 50 МБ.
3. Сохрани папку `<ПАПКА_ПРИВАТНОГО_БЭКАПА>` только в ПРИВАТНЫЙ репозиторий или зашифрованный архив (никогда не пушь чаты в публичный GitHub).

Для восстановления на новом ПК:
1. Выполни `install_project.py --project-dir "<НОВЫЙ_ПУТЬ>" --skip-seed` (или без `--skip-seed`, чтобы скачать свежий `funes.exe` и модели).
2. Скопируй `agy\*.funes.jsonl`, `codex\*.funes.jsonl` и `claude\*.funes.jsonl` в `work\funes\home\spool\{agy,codex,claude}\`.
3. Запусти `python -B -X utf8 tools/funes_pro.py index --full` и проверь `doctor`.
```

---

## 5. Опциональный переход на глобальную память на весь ПК

```text
Ознакомься с `docs/GLOBAL_MODE_BLUEPRINT_RU.md` в репозитории Funes-Pro.
Подготовь план (БЕЗ автоматического изменения файлов!) для перевода нескольких локальных проектов на единую базу `M:\Projects\Funes` с сохранением фильтрации по `cwd`, прокси свежести `AGENTS.md`, раздельных `Stop`-хуков (`agy` vs `codex`) и отключением дублирования в проектных папках. Сначала покажи план и дождись подтверждения.
```
