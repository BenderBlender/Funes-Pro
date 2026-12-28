#!/usr/bin/env python3
"""Non-destructive, idempotent installer for Funes-Pro project-local memory.

Installs isolated Antigravity + Codex + Claude Code session memory strictly
inside each project (`<project>/work/funes/`):
- Copies standalone `tools/funes_pro.py`, `tools/funes_pro_hook.py`,
  `tools/funes_pro_mcp.py`, and generates `tools/funes_pro_config.json`.
- Creates a single skill at `.agents/skills/<slug>-funes/SKILL.md` (never
  duplicated inside the plugin folder).
- Creates `.agents/plugins/<slug>-funes/{plugin.json,mcp_config.json,hooks.json,rules/AGENTS.md}`.
- Non-destructively merges `.agents/plugins.json`, `.codex/config.toml`,
  `.codex/hooks.json`, `.mcp.json`, `.claude/settings.local.json`, and
  `.gitignore` (ensuring `work/funes/` is ignored).
- Standalone by default: every project gets its own `bin/funes(.exe)`,
  `models/hub/`, and `home/` index under `<project>/work/funes/`.
- Supports `--seed-from-engine <DIR>` for a one-time offline byte copy (no
  links left behind) and opt-in `--shared-engine <NEUTRAL_DIR>` only when
  explicitly requested (linking to another project's `work/funes` is blocked
  unless `--allow-cross-project-shared-engine` is passed).
- Never modifies global IDE configs (`~/.gemini/config/`, `~/.codex/`) or `~/.funes`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

SCRIPT_ROOT = Path(__file__).resolve().parent
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from funes_pro import runtime as fp  # noqa: E402

FUNES_BUCKET_ROOT = "https://huggingface.co/buckets/huggingface/funes/resolve"
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_SHA_LINE_RE = re.compile(r"^([0-9a-f]{64})\s+([^\s/]+)$")
_TOML_HEADER_RE = re.compile(r"^\s*(\[\[?[^\[\]]+\]?\]?)\s*(?:#.*)?$")
_MANAGED_COMMENT = "# Funes-Pro project-local MCP server (managed)"


def _bin_name() -> str:
    return "funes.exe" if os.name == "nt" else "funes"


def _detect_release_asset() -> str:
    machine = platform.machine().lower()
    if os.name == "nt":
        if machine in ("amd64", "x86_64"):
            return "funes-x86_64-windows.exe"
        raise RuntimeError(
            f"No prebuilt funes binary for Windows/{machine}. "
            "Build from source: https://github.com/huggingface/funes#building-from-source"
        )
    if sys.platform == "darwin":
        if machine in ("arm64", "aarch64"):
            return "funes-aarch64-darwin"
        return "funes-x86_64-darwin"
    if machine in ("amd64", "x86_64"):
        return "funes-x86_64-linux"
    if machine in ("arm64", "aarch64"):
        return "funes-aarch64-linux"
    raise RuntimeError(
        f"No prebuilt funes binary for {sys.platform}/{machine}. "
        "Build from source: https://github.com/huggingface/funes#building-from-source"
    )


def _download_file(url: str, dest: Path, user_agent: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)


def _read_version_marker(path: Path) -> str:
    vals = [tok for tok in path.read_text(encoding="utf-8").split() if tok]
    if len(vals) != 1 or not _VERSION_RE.match(vals[0]):
        raise RuntimeError(f"Invalid VERSION marker in {path}")
    return vals[0]


def _read_sha256_digest(path: Path, asset: str) -> str:
    seen: set[str] = set()
    digest: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _SHA_LINE_RE.match(line)
        if not m:
            raise RuntimeError("SHA256SUMS is malformed")
        name = m.group(2)
        if name in seen:
            raise RuntimeError(f"SHA256SUMS lists {name} twice")
        seen.add(name)
        if name == asset:
            digest = m.group(1)
    if not digest:
        raise RuntimeError(
            f"SHA256SUMS does not contain {asset}. "
            "Build from source: https://github.com/huggingface/funes#building-from-source"
        )
    return digest


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_replace_binary(staged: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    for stale in target.parent.glob(f"{target.name}.*.old"):
        try:
            stale.unlink()
        except OSError:
            pass
    if not target.exists():
        os.replace(staged, target)
        return
    old = target.parent / f"{target.name}.{os.getpid()}.old"
    os.replace(target, old)
    try:
        os.replace(staged, target)
    except Exception:
        os.replace(old, target)
        raise
    try:
        old.unlink()
    except OSError:
        pass


def _build_isolated_probe_env(staging_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    probe_home = staging_dir / "home"
    probe_home.mkdir(parents=True, exist_ok=True)
    tmp_str = str(staging_dir)
    env.update(
        {
            "FUNES_HOME": str(probe_home),
            "HF_HOME": str(staging_dir / "models"),
            "TEMP": tmp_str,
            "TMP": tmp_str,
            "TMPDIR": tmp_str,
            "DO_NOT_TRACK": "1",
            "FUNES_NO_TELEMETRY": "1",
            "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
            "NO_COLOR": "1",
        }
    )
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACE_TOKEN"):
        env.pop(key, None)
    return env


def _is_other_project_funes_dir(shared_dir: Path, project_root: Path) -> bool:
    root_resolved = project_root.resolve()
    resolved = shared_dir.resolve()
    for cand in (resolved, *resolved.parents):
        if cand.name.lower() == "funes" and cand.parent.name.lower() == "work":
            owner = cand.parent.parent.resolve()
            if owner != root_resolved:
                return True
    return False


def sync_models_ready_metadata(cfg: fp.FunesConfig) -> None:
    """Ensure existing `models_ready.json` never retains stale engine/hub paths."""
    mr_path = cfg.models_ready_path
    if not mr_path.is_file():
        return
    try:
        old = json.loads(mr_path.read_text(encoding="utf-8"))
        if not isinstance(old, dict):
            old = {}
    except (OSError, json.JSONDecodeError):
        old = {}

    old_hub = fp.normalize_path_for_match(str(old.get("hub_cache") or ""))
    cur_hub = fp.normalize_path_for_match(str(cfg.hub_cache))
    old_shared = old.get("shared_engine")
    if old_hub == cur_hub and old_shared is cfg.is_shared_engine:
        return

    cache_info = fp._model_cache_summary(cfg)
    if cfg.engine_bin.is_file() and len(cache_info["dirs"]) >= 2:
        updated = {
            "locked_at_utc": old.get("locked_at_utc"),
            "embedding_model": fp.get_locked_embedding_model(cfg) or cfg.embedding_model,
            "hub_cache": str(cfg.hub_cache),
            "shared_engine": cfg.is_shared_engine,
            "cached_models": cache_info["dirs"],
            "cache_bytes": cache_info["total_bytes"],
        }
        mr_path.write_text(
            json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"Updated models_ready.json -> hub_cache={cfg.hub_cache} (shared={cfg.is_shared_engine})")
    else:
        mr_path.unlink(missing_ok=True)
        print(f"Removed stale models_ready.json (pointed to {old.get('hub_cache')!r})")


def download_funes_binary(target_bin: Path, version: str, temp_dir: Path) -> None:
    asset = _detect_release_asset()
    ua = "funes-pro-installer/1.0"
    staging = temp_dir / f"funes-dl-{uuid.uuid4().hex[:8]}"
    staging.mkdir(parents=True, exist_ok=True)
    try:
        if version == "latest":
            latest_file = staging / "latest-version"
            _download_file(f"{FUNES_BUCKET_ROOT}/VERSION", latest_file, ua)
            wanted = _read_version_marker(latest_file)
        else:
            wanted = version.lstrip("v")
            if not _VERSION_RE.match(wanted):
                raise RuntimeError(f"Invalid --funes-version: {version!r}")

        tag = f"v{wanted}"
        release = f"{FUNES_BUCKET_ROOT}/{tag}"
        rel_ver = staging / "release-version"
        sums = staging / "SHA256SUMS"
        _download_file(f"{release}/VERSION", rel_ver, ua)
        _download_file(f"{release}/SHA256SUMS", sums, ua)
        if _read_version_marker(rel_ver) != wanted:
            raise RuntimeError(f"Release metadata mismatch for {tag}")
        expected_sha = _read_sha256_digest(sums, asset)

        staged_bin = staging / _bin_name()
        print(f"Downloading {asset} ({tag}) from Hugging Face bucket...")
        _download_file(f"{release}/{asset}", staged_bin, ua)
        actual_sha = _sha256_file(staged_bin)
        if actual_sha != expected_sha:
            raise RuntimeError(
                f"SHA-256 mismatch for {asset}: expected {expected_sha}, got {actual_sha}"
            )
        if os.name != "nt":
            staged_bin.chmod(0o755)
        chk = subprocess.run(
            [str(staged_bin), "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_build_isolated_probe_env(staging),
            creationflags=fp.CREATE_NO_WINDOW,
            timeout=15,
        )
        reported = chk.stdout.strip()
        if chk.returncode != 0 or reported != f"funes {wanted}":
            raise RuntimeError(f"Unexpected binary version output: {reported!r} (rc={chk.returncode})")
        _atomic_replace_binary(staged_bin, target_bin)
        print(f"Installed verified binary: {target_bin} ({reported})")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def copy_engine_from_seed(seed_dir: Path, target_funes_dir: Path) -> None:
    src_bin = seed_dir / "bin" / _bin_name()
    if not src_bin.is_file():
        raise FileNotFoundError(f"Seed binary not found: {src_bin}")
    dst_bin = target_funes_dir / "bin" / _bin_name()
    dst_bin.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_bin, dst_bin)
    print(f"Copied funes binary from {src_bin} -> {dst_bin}")

    src_hub = seed_dir / "models" / "hub"
    dst_hub = target_funes_dir / "models" / "hub"
    if src_hub.is_dir():
        dst_hub.mkdir(parents=True, exist_ok=True)
        for item in sorted(src_hub.iterdir()):
            if item.is_dir() and item.name.startswith("models--"):
                dest_item = dst_hub / item.name
                if dest_item.exists():
                    continue
                print(f"Copying offline model cache: {item.name} ...")
                shutil.copytree(item, dest_item, symlinks=False)
        print(f"Seeded model cache into {dst_hub}")


def _toml_str(value: str) -> str:
    if "'" not in value and "\n" not in value and "\r" not in value:
        return f"'{value}'"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{escaped}"'


def _toml_section_name(line: str) -> str | None:
    m = _TOML_HEADER_RE.match(line)
    if not m:
        return None
    raw = m.group(1).strip()
    if raw.startswith("[[") and raw.endswith("]]"):
        return raw[2:-2].strip()
    if raw.startswith("[") and raw.endswith("]"):
        return raw[1:-1].strip()
    return None


def upsert_codex_config_toml(
    config_path: Path, toml_key: str, python_exe: str, mcp_script: Path, project_root: Path
) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    target_section = f"mcp_servers.{toml_key}"
    new_block = [
        _MANAGED_COMMENT,
        f"[{target_section}]",
        f"command = {_toml_str(python_exe)}",
        f'args = ["-B", "-X", "utf8", {_toml_str(str(mcp_script))}]',
        f"cwd = {_toml_str(str(project_root))}",
        "startup_timeout_sec = 60",
        "tool_timeout_sec = 120",
    ]

    if not config_path.is_file():
        config_path.write_text("\n".join(new_block) + "\n", encoding="utf-8", newline="\n")
        return

    existing_lines = config_path.read_text(encoding="utf-8").splitlines()
    kept: list[str] = []
    skipping = False
    for line in existing_lines:
        sec = _toml_section_name(line)
        if sec is not None:
            if sec == target_section:
                if kept and kept[-1].strip() == _MANAGED_COMMENT:
                    kept.pop()
                skipping = True
                continue
            skipping = False
        if not skipping:
            kept.append(line)

    while kept and kept[-1] == "":
        kept.pop()
    if kept:
        kept.append("")
    kept.extend(new_block)
    config_path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def _is_funes_pro_codex_hook(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return False
    for h in hooks:
        if not isinstance(h, dict):
            continue
        cmd = str(h.get("command") or "")
        cmd_win = str(h.get("commandWindows") or "")
        if "funes_pro_hook.py" in cmd or "funes_pro_hook.py" in cmd_win:
            return True
    return False


def upsert_codex_hooks_json(
    hooks_path: Path, python_exe: str, hook_script: Path, project_name: str
) -> None:
    hooks_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if hooks_path.is_file():
        loaded = json.loads(hooks_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    hooks_map = data.get("hooks")
    if not isinstance(hooks_map, dict):
        hooks_map = {}
        data["hooks"] = hooks_map
    stop_list = hooks_map.get("Stop")
    if not isinstance(stop_list, list):
        stop_list = []

    py_posix = Path(python_exe).as_posix()
    hook_posix = hook_script.as_posix()
    new_entry = {
        "hooks": [
            {
                "type": "command",
                "command": f'{py_posix} -B -X utf8 "{hook_posix}" --harness codex',
                "commandWindows": f'{python_exe} -B -X utf8 "{hook_script}" --harness codex',
                "timeout": 15,
                "statusMessage": f"Indexing turn into {project_name} Funes-Pro memory",
            }
        ]
    }
    filtered = [e for e in stop_list if not _is_funes_pro_codex_hook(e)]
    filtered.append(new_entry)
    hooks_map["Stop"] = filtered
    hooks_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def upsert_plugins_json(plugins_json_path: Path) -> None:
    plugins_json_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if plugins_json_path.is_file():
        loaded = json.loads(plugins_json_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    entries = data.get("entries")
    if not isinstance(entries, list):
        entries = []
    if not any(isinstance(e, dict) and e.get("path") == ".agents/plugins" for e in entries):
        entries.append({"path": ".agents/plugins"})
    data["entries"] = entries
    plugins_json_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def upsert_claude_mcp_json(
    mcp_json_path: Path, server_name: str, python_exe: str, mcp_script: Path
) -> None:
    mcp_json_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if mcp_json_path.is_file():
        loaded = json.loads(mcp_json_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    servers[server_name] = {
        "type": "stdio",
        "command": Path(python_exe).as_posix(),
        "args": ["-B", "-X", "utf8", mcp_script.as_posix()],
    }
    mcp_json_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def _is_funes_pro_claude_hook(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return False
    for h in hooks:
        if not isinstance(h, dict):
            continue
        cmd = str(h.get("command") or "")
        args = h.get("args")
        args_str = " ".join(str(x) for x in args) if isinstance(args, list) else ""
        if "funes_pro_hook.py" in cmd or "funes_pro_hook.py" in args_str:
            return True
    return False


def _build_claude_hook_obj(
    python_exe: str, hook_script: Path, status_message: str
) -> dict:
    if os.name == "nt":
        return {
            "type": "command",
            "command": python_exe,
            "args": ["-B", "-X", "utf8", str(hook_script), "--harness", "claude"],
            "timeout": 15,
            "statusMessage": status_message,
        }
    return {
        "type": "command",
        "command": f'{Path(python_exe).as_posix()} -B -X utf8 "{hook_script.as_posix()}" --harness claude',
        "timeout": 15,
        "statusMessage": status_message,
    }


def upsert_claude_settings_local_json(
    settings_path: Path, python_exe: str, hook_script: Path, project_name: str
) -> None:
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if settings_path.is_file():
        loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    hooks_map = data.get("hooks")
    if not isinstance(hooks_map, dict):
        hooks_map = {}
        data["hooks"] = hooks_map
    for event_name, msg in (
        ("Stop", f"Indexing turn into {project_name} Funes-Pro memory"),
        ("SubagentStop", f"Indexing sub-agent turns into {project_name} Funes-Pro memory"),
    ):
        existing = hooks_map.get(event_name)
        if not isinstance(existing, list):
            existing = []
        filtered = [e for e in existing if not _is_funes_pro_claude_hook(e)]
        filtered.append({"hooks": [_build_claude_hook_obj(python_exe, hook_script, msg)]})
        hooks_map[event_name] = filtered
    settings_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def ensure_gitignore_entry(gitignore_path: Path, include_claude: bool = True) -> None:
    work_markers = {"work/funes/", "work/funes", "/work/funes/", "/work/funes", "work/", "work", "/work/", "/work"}
    claude_markers = {
        ".claude/settings.local.json",
        "/.claude/settings.local.json",
        ".claude/",
        ".claude",
        "/.claude/",
        "/.claude",
    }
    if gitignore_path.is_file():
        content = gitignore_path.read_text(encoding="utf-8", errors="replace")
        lines = [line.strip() for line in content.splitlines()]
    else:
        content = ""
        lines = []

    to_add: list[str] = []
    if not any(line in work_markers for line in lines):
        to_add.append("work/funes/")
    if include_claude and not any(line in claude_markers for line in lines):
        to_add.append(".claude/settings.local.json")
    if not to_add:
        return

    if content and not content.endswith("\n"):
        content += "\n"
    if lines and lines[-1] != "":
        content += "\n"
    content += "# Funes-Pro project-local memory (raw chats stay local)\n"
    content += "\n".join(to_add) + "\n"
    gitignore_path.write_text(content, encoding="utf-8", newline="\n")


def write_skill_md(skill_path: Path, cfg: fp.FunesConfig, include_claude: bool = True) -> None:
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    server_codex = f"{fp.slug_to_toml_key(cfg.slug)}_funes"
    server_agy = f"{cfg.slug}-funes_funes"
    server_claude = f"{cfg.slug}-funes"
    hint_line = f" and {cfg.extra_rules_hint.strip()}" if cfg.extra_rules_hint.strip() else ""
    py_exe = cfg.python_exe
    cli_path = cfg.project_root / "tools" / "funes_pro.py"
    servers_line = (
        f"- Antigravity: `{server_agy}` · Codex: `{server_codex}` · Claude Code: `{server_claude}`"
        if include_claude
        else f"- Antigravity: `{server_agy}` · Codex: `{server_codex}`"
    )
    harness_list = "Antigravity + Codex + Claude Code" if include_claude else "Antigravity + Codex"
    harness_filter = '"codex"`, `"agy"`, or `"claude"' if include_claude else '"codex"` or `"agy"'
    text = f"""---
name: {cfg.slug}-funes
description: Project-local historical session memory for {cfg.project_name} ({harness_list}, offline CPU). Use ONLY to recall past debugging history, rationale, dead ends, or work done in another chat/harness — NEVER for active project defaults or rules (which live strictly in {cfg.rules_file}{hint_line}).
---

# `{cfg.slug}-funes` — Project-Local Memory (`{cfg.project_name}` Only)

## Ironclad Authority Rule

- **ACTIVE RULES & DEFAULTS:** ALWAYS read [`{cfg.rules_file}`](../../../{cfg.rules_file}){hint_line}.
- **ARCHIVED HISTORY ONLY:** `funes` is an append-only archive of past chats. Older discussions may cite superseded approaches. Every recall result includes a freshness banner and tags older entries with `⚠ СТАРШЕ {cfg.rules_file}`.

## How to Query

### Via MCP (preferred when connected)
{servers_line}
- Tools: `recall`, `get`, `sessions`, `scan`, `sketch`, `status`
- Tips:
  - For past conclusions/decisions: pass `role: "assistant"`, `block_type: "text"`.
  - Use `oneline: true` first to save context, then drill into a hit with `get(session_id, from, to)`.
  - Filter by harness when handing off between agents: `harness: {harness_filter}`.

### Via CLI Fallback (offline CPU)
```powershell
{py_exe} -B -X utf8 "{cli_path}" recall "your query" --role assistant --type text
{py_exe} -B -X utf8 "{cli_path}" get <session_id> --from 0 --to 20
{py_exe} -B -X utf8 "{cli_path}" scan "exact_phrase" <session_id>
{py_exe} -B -X utf8 "{cli_path}" doctor
```

## Storage & Isolation
- Local index, spools, and state: `{cfg.funes_dir}` (`gitignored`).
- Engine binary: `{cfg.engine_bin}` · Model cache: `{cfg.models_dir}`.
- Never modifies global IDE configs or `~/.funes`.
- Auto-indexed on `Stop` hook for `{cfg.project_name}` sessions only (zero GPU/VRAM, zero cloud push).
"""
    skill_path.write_text(text, encoding="utf-8", newline="\n")


def write_search_bat(bat_path: Path, cfg: fp.FunesConfig) -> None:
    content = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        f'set "TEMP={cfg.temp_dir}"\r\n'
        f'set "TMP={cfg.temp_dir}"\r\n'
        f'set "TMPDIR={cfg.temp_dir}"\r\n'
        'set "SCRIPT=%~dp0tools\\funes_pro.py"\r\n'
        f'set "PYEXE={cfg.python_exe}"\r\n'
        "\r\n"
        'if "%~1"=="" (\r\n'
        f"    echo Поиск по локальной памяти проекта {cfg.project_name} ^(Funes-Pro^)\r\n"
        '    set /p "QUERY=Введите запрос: "\r\n'
        "    if not defined QUERY exit /b 0\r\n"
        '    call "%PYEXE%" -B -X utf8 "%SCRIPT%" recall "%QUERY%"\r\n'
        "    echo.\r\n"
        "    pause\r\n"
        ") else (\r\n"
        '    "%PYEXE%" -B -X utf8 "%SCRIPT%" recall %*\r\n'
        ")\r\n"
    )
    bat_path.write_bytes(content.encode("utf-8"))


def install_project(args: argparse.Namespace) -> int:
    project_root = Path(args.project_dir).resolve()
    if not project_root.is_dir():
        print(f"ERROR: project directory does not exist: {project_root}", file=sys.stderr)
        return 1

    project_name = args.project_name or project_root.name
    slug = fp.sanitize_slug(args.slug or project_name)
    toml_key = f"{fp.slug_to_toml_key(slug)}_funes"
    multilingual = not args.english
    embedding_model = fp.MULTILINGUAL_MODEL_ID if multilingual else fp.ENGLISH_MODEL_ID
    python_exe = str(Path(args.python_exe).resolve()) if args.python_exe else sys.executable

    funes_dir = project_root / "work" / "funes"
    temp_dir = Path(args.temp_dir).resolve() if args.temp_dir else (funes_dir / "tmp")
    temp_dir.mkdir(parents=True, exist_ok=True)

    shared_dir = Path(args.shared_engine).resolve() if args.shared_engine else None
    seed_dir = Path(args.seed_from_engine).resolve() if args.seed_from_engine else None
    if shared_dir and seed_dir:
        print("ERROR: choose either --shared-engine or --seed-from-engine, not both.", file=sys.stderr)
        return 1

    if shared_dir:
        if (
            not args.allow_cross_project_shared_engine
            and _is_other_project_funes_dir(shared_dir, project_root)
        ):
            print(
                f"ERROR: refusing to link --shared-engine to another project's work/funes directory: {shared_dir}\n"
                "Funes-Pro installs strictly standalone per project by default.\n"
                "  - Standalone (download/use own engine): omit --shared-engine\n"
                "  - One-time offline copy without linking: use --seed-from-engine <DIR>\n"
                "  - Dedicated neutral shared folder: pass e.g. D:\\FunesSharedEngine\n"
                "  - Override intentionally (not recommended): add --allow-cross-project-shared-engine",
                file=sys.stderr,
            )
            return 2
        engine_bin = shared_dir / "bin" / _bin_name()
        models_dir = shared_dir / "models"
        if not engine_bin.is_file():
            if args.skip_seed:
                print(f"[warn] shared engine binary missing: {engine_bin}")
            else:
                download_funes_binary(engine_bin, args.funes_version, temp_dir)
    else:
        engine_bin = funes_dir / "bin" / _bin_name()
        models_dir = funes_dir / "models"
        if seed_dir:
            copy_engine_from_seed(seed_dir, funes_dir)
        elif not engine_bin.is_file() and not args.skip_seed:
            download_funes_binary(engine_bin, args.funes_version, temp_dir)

    cfg = fp.FunesConfig(
        project_name=project_name,
        slug=slug,
        project_root=project_root,
        extra_roots=tuple(args.extra_root or ()),
        rules_file=args.rules_file,
        extra_rules_hint=args.extra_rules_hint,
        funes_dir=funes_dir,
        engine_bin=engine_bin,
        models_dir=models_dir,
        temp_dir=temp_dir,
        embedding_model=embedding_model,
        multilingual=multilingual,
        python_exe=python_exe,
    )
    fp.ensure_runtime_dirs(cfg)
    sync_models_ready_metadata(cfg)

    # 1. Copy standalone scripts + config into <project>/tools/
    tools_dir = project_root / "tools"
    tools_dir.mkdir(parents=True, exist_ok=True)
    src_pkg = SCRIPT_ROOT / "funes_pro"
    shutil.copy2(src_pkg / "runtime.py", tools_dir / "funes_pro.py")
    shutil.copy2(src_pkg / "hook.py", tools_dir / "funes_pro_hook.py")
    shutil.copy2(src_pkg / "mcp_proxy.py", tools_dir / "funes_pro_mcp.py")
    config_path = tools_dir / fp.CONFIG_FILENAME
    config_path.write_text(
        json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    include_claude = not args.no_claude

    # 2. Single SKILL.md (never duplicated inside plugin dir)
    write_skill_md(
        project_root / ".agents" / "skills" / f"{slug}-funes" / "SKILL.md",
        cfg,
        include_claude=include_claude,
    )

    # 3. Antigravity project plugin
    plugin_dir = project_root / ".agents" / "plugins" / f"{slug}-funes"
    (plugin_dir / "rules").mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps(
            {"name": f"{slug}-funes", "author": {"name": f"{project_name} Local Memory (Funes-Pro)"}},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    mcp_script = tools_dir / "funes_pro_mcp.py"
    hook_script = tools_dir / "funes_pro_hook.py"
    (plugin_dir / "mcp_config.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "funes": {
                        "command": Path(python_exe).as_posix(),
                        "args": ["-B", "-X", "utf8", mcp_script.as_posix()],
                    }
                }
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (plugin_dir / "hooks.json").write_text(
        json.dumps(
            {
                f"{slug}-funes": {
                    "Stop": [
                        {
                            "type": "command",
                            "command": f'{python_exe} -B -X utf8 "{hook_script}" --harness agy',
                            "timeout": 15,
                        }
                    ]
                }
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    hint = f" {cfg.extra_rules_hint.strip()}" if cfg.extra_rules_hint.strip() else ""
    (plugin_dir / "rules" / "AGENTS.md").write_text(
        f"# `{slug}-funes` Project-Local Memory Rule\n\n"
        f"This repository uses Funes-Pro (`{cfg.funes_dir}`, Antigravity + Codex, offline CPU).\n\n"
        f"- **Authoritative rules and active defaults** live exclusively in `{cfg.rules_file}`{hint}.\n"
        f"- **Use `{slug}-funes` (`recall` / `get`, or CLI `tools/funes_pro.py`) ONLY** for past debugging history, rationale, dead ends, and cross-session continuity.\n"
        f"- Never override current `{cfg.rules_file}` rules based on older hits marked `⚠ СТАРШЕ {cfg.rules_file}`.\n"
        "- Never touch global IDE configs or `~/.funes`.\n",
        encoding="utf-8",
        newline="\n",
    )

    # 4. Non-destructive merges (Antigravity, Codex, and optional Claude Code)
    upsert_plugins_json(project_root / ".agents" / "plugins.json")
    upsert_codex_config_toml(project_root / ".codex" / "config.toml", toml_key, python_exe, mcp_script, project_root)
    upsert_codex_hooks_json(project_root / ".codex" / "hooks.json", python_exe, hook_script, project_name)
    if include_claude:
        upsert_claude_mcp_json(project_root / ".mcp.json", f"{slug}-funes", python_exe, mcp_script)
        upsert_claude_settings_local_json(
            project_root / ".claude" / "settings.local.json", python_exe, hook_script, project_name
        )
        claude_rules_dir = project_root / ".claude" / "rules"
        claude_rules_dir.mkdir(parents=True, exist_ok=True)
        (claude_rules_dir / f"{slug}-funes.md").write_text(
            f"# `{slug}-funes` Project-Local Memory Rule\n\n"
            f"This project uses Funes-Pro (`{cfg.funes_dir}`, shared across Antigravity, Codex, and Claude Code, offline CPU).\n\n"
            f"- **Authoritative rules and active defaults** live exclusively in `{cfg.rules_file}`{hint}.\n"
            f"- **Use MCP server `{slug}-funes` (`recall` / `get`, or CLI `tools/funes_pro.py`) ONLY** for past debugging history, rationale, dead ends, and cross-harness continuity.\n"
            f"- Never override current `{cfg.rules_file}` rules based on older hits marked `⚠ СТАРШЕ {cfg.rules_file}`.\n"
            "- Never touch global IDE configs or `~/.funes`.\n",
            encoding="utf-8",
            newline="\n",
        )
    ensure_gitignore_entry(project_root / ".gitignore", include_claude=include_claude)

    # 5. Windows launcher
    if os.name == "nt":
        write_search_bat(project_root / "search_project_memory.bat", cfg)

    # 6. Optional seed + doctor
    if not args.skip_seed:
        env = fp.build_funes_env(cfg, allow_online=True)
        seed_cmd = [python_exe, "-B", "-X", "utf8", str(tools_dir / "funes_pro.py"), "seed"]
        if args.full_seed:
            seed_cmd.append("--full")
        else:
            seed_cmd += ["--passes", str(max(1, args.seed_passes))]
        print("Running initial seed...")
        rc = subprocess.call(seed_cmd, env=env, cwd=str(project_root))
        if rc != 0:
            print(f"ERROR: seed failed with exit code {rc}", file=sys.stderr)
            return rc
        doc_cmd = [python_exe, "-B", "-X", "utf8", str(tools_dir / "funes_pro.py"), "doctor"]
        rc = subprocess.call(doc_cmd, env=env, cwd=str(project_root))
        if rc != 0:
            print(f"ERROR: doctor reported issues (exit code {rc})", file=sys.stderr)
            return rc

    mcp_summary = f"agy={slug}-funes_funes | codex={toml_key}"
    if include_claude:
        mcp_summary += f" | claude={slug}-funes"
    print("\n=== Funes-Pro installed successfully ===")
    print(f"Project:       {project_name} ({project_root})")
    print(f"Slug / MCP:    {mcp_summary}")
    print(f"Engine bin:    {engine_bin}")
    print(f"Models cache:  {models_dir} (shared={cfg.is_shared_engine})")
    print(f"Index dir:     {cfg.funes_home}")
    print(f"Rules guard:   {cfg.rules_file}")
    print("Next steps:")
    print("  1. Reopen the project in Antigravity (check MCP Servers list).")
    print("  2. In Codex, run `/hooks` once inside this project to approve `.codex/hooks.json`.")
    if include_claude:
        print(f"  3. In Claude Code, approve project MCP server `{slug}-funes` from `.mcp.json` (and optionally add `@{cfg.rules_file}` to `CLAUDE.md`).")
        print(f"  4. Optional: add a 1-line link to `.agents/skills/{slug}-funes/SKILL.md` in the top 24 KB of `{cfg.rules_file}`.")
    else:
        print(f"  3. Optional: add a 1-line link to `.agents/skills/{slug}-funes/SKILL.md` in the top 24 KB of `{cfg.rules_file}`.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Install Funes-Pro into a local project directory")
    p.add_argument("--project-dir", required=True, help="Target project directory")
    p.add_argument("--slug", help="Short lowercase plugin slug (auto-derived from folder name)")
    p.add_argument("--project-name", help="Human-readable project name")
    p.add_argument("--rules-file", default=fp.DEFAULT_RULES_FILE, help="Authoritative rules file (default: AGENTS.md)")
    p.add_argument("--extra-rules-hint", default="", help="Optional extra hint appended to guard banner")
    p.add_argument("--extra-root", action="append", default=[], help="Extra allowed workspace root (repeatable)")
    p.add_argument(
        "--shared-engine",
        help="Opt-in only: dedicated neutral dir with bin/funes(.exe) + models/hub/ (cross-project work/funes is blocked by default)",
    )
    p.add_argument(
        "--allow-cross-project-shared-engine",
        action="store_true",
        help="Explicitly allow --shared-engine to point inside another project's work/funes directory (not recommended)",
    )
    p.add_argument(
        "--seed-from-engine",
        help="One-time offline byte copy of funes binary + models/hub/ into <project>/work/funes/ (no links left behind)",
    )
    p.add_argument("--temp-dir", help="Custom temp directory (default: <project>/work/funes/tmp)")
    p.add_argument("--python-exe", help="Python 3.10+ executable path (default: current interpreter)")
    p.add_argument("--english", action="store_true", help="Use English-only BAAI/bge-small-en-v1.5 instead of multilingual")
    p.add_argument("--funes-version", default="latest", help="Release tag to download (default: latest, e.g. 1.15.0)")
    p.add_argument("--no-claude", action="store_true", help="Skip Claude Code integration (.mcp.json / .claude/)")
    p.add_argument("--skip-seed", action="store_true", help="Write files/configs without downloading/seeding")
    p.add_argument("--full-seed", action="store_true", help="Embed all existing chunks to completion (--yes)")
    p.add_argument("--seed-passes", type=int, default=3, help="Budgeted 60s passes per harness during seed")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        return install_project(build_parser().parse_args(argv))
    except (RuntimeError, FileNotFoundError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
