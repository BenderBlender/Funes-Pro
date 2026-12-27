#!/usr/bin/env python3
"""Cleanly uninstall Funes-Pro from a project without touching unrelated configs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

SCRIPT_ROOT = Path(__file__).resolve().parent
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from funes_pro import runtime as fp  # noqa: E402

_TOML_HEADER_RE = re.compile(r"^\s*(\[\[?[^\[\]]+\]?\]?)\s*(?:#.*)?$")
_MANAGED_COMMENT = "# Funes-Pro project-local MCP server (managed)"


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


def _remove_codex_config_section(config_path: Path, toml_key: str) -> None:
    if not config_path.is_file():
        return
    target = f"mcp_servers.{toml_key}"
    lines = config_path.read_text(encoding="utf-8").splitlines()
    kept: list[str] = []
    skipping = False
    for line in lines:
        sec = _toml_section_name(line)
        if sec is not None:
            if sec == target:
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
        config_path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    else:
        config_path.unlink()


def _is_funes_pro_codex_hook(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return False
    for h in hooks:
        if not isinstance(h, dict):
            continue
        if "funes_pro_hook.py" in str(h.get("command") or "") or "funes_pro_hook.py" in str(
            h.get("commandWindows") or ""
        ):
            return True
    return False


def _remove_codex_hook(hooks_path: Path) -> None:
    if not hooks_path.is_file():
        return
    data = json.loads(hooks_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return
    hooks_map = data.get("hooks")
    if not isinstance(hooks_map, dict):
        return
    stop_list = hooks_map.get("Stop")
    if isinstance(stop_list, list):
        remaining = [e for e in stop_list if not _is_funes_pro_codex_hook(e)]
        if remaining:
            hooks_map["Stop"] = remaining
        else:
            hooks_map.pop("Stop", None)
    if not hooks_map:
        data.pop("hooks", None)
    if data:
        hooks_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    else:
        hooks_path.unlink()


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


def _remove_claude_mcp(mcp_json_path: Path, server_name: str) -> None:
    if not mcp_json_path.is_file():
        return
    data = json.loads(mcp_json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return
    servers = data.get("mcpServers")
    if isinstance(servers, dict):
        servers.pop(server_name, None)
        if not servers:
            data.pop("mcpServers", None)
    if data:
        mcp_json_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    else:
        mcp_json_path.unlink()


def _remove_claude_hooks(settings_path: Path) -> None:
    if not settings_path.is_file():
        return
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return
    hooks_map = data.get("hooks")
    if isinstance(hooks_map, dict):
        for event_name in ("Stop", "SubagentStop"):
            lst = hooks_map.get(event_name)
            if isinstance(lst, list):
                remaining = [e for e in lst if not _is_funes_pro_claude_hook(e)]
                if remaining:
                    hooks_map[event_name] = remaining
                else:
                    hooks_map.pop(event_name, None)
        if not hooks_map:
            data.pop("hooks", None)
    if data:
        settings_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    else:
        settings_path.unlink()


def _clean_plugins_json(project_root: Path) -> None:
    plugins_json = project_root / ".agents" / "plugins.json"
    plugins_dir = project_root / ".agents" / "plugins"
    if not plugins_json.is_file():
        return
    other_plugins_exist = plugins_dir.is_dir() and any(plugins_dir.iterdir())
    if other_plugins_exist:
        return
    data = json.loads(plugins_json.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return
    entries = data.get("entries")
    if isinstance(entries, list):
        remaining = [e for e in entries if not (isinstance(e, dict) and e.get("path") == ".agents/plugins")]
        if remaining:
            data["entries"] = remaining
            plugins_json.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
            return
    plugins_json.unlink()


def uninstall_project(project_dir: Path, slug_override: str | None = None, purge_data: bool = False) -> int:
    project_root = project_dir.resolve()
    if not project_root.is_dir():
        print(f"ERROR: project directory does not exist: {project_root}", file=sys.stderr)
        return 1

    cfg_path = project_root / "tools" / fp.CONFIG_FILENAME
    slug = slug_override
    if not slug and cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("slug"), str):
                slug = fp.sanitize_slug(data["slug"])
        except (OSError, json.JSONDecodeError):
            pass
    if not slug:
        slug = fp.sanitize_slug(project_root.name)
    toml_key = f"{fp.slug_to_toml_key(slug)}_funes"

    for rel in (
        "tools/funes_pro.py",
        "tools/funes_pro_hook.py",
        "tools/funes_pro_mcp.py",
        f"tools/{fp.CONFIG_FILENAME}",
        "search_project_memory.bat",
        f".claude/rules/{slug}-funes.md",
    ):
        target = project_root / rel
        if target.is_file():
            target.unlink()
            print(f"Removed {target}")

    for rel_dir in (
        f".agents/skills/{slug}-funes",
        f".agents/plugins/{slug}-funes",
    ):
        d = project_root / rel_dir
        if d.is_dir():
            shutil.rmtree(d)
            print(f"Removed {d}")

    _clean_plugins_json(project_root)
    _remove_codex_config_section(project_root / ".codex" / "config.toml", toml_key)
    _remove_codex_hook(project_root / ".codex" / "hooks.json")
    _remove_claude_mcp(project_root / ".mcp.json", f"{slug}-funes")
    _remove_claude_hooks(project_root / ".claude" / "settings.local.json")

    # Remove empty dirs created solely by Funes-Pro.
    for maybe_empty in (
        project_root / ".agents" / "plugins",
        project_root / ".agents" / "skills",
        project_root / ".agents",
        project_root / ".codex",
        project_root / ".claude" / "rules",
        project_root / ".claude",
    ):
        try:
            if maybe_empty.is_dir() and not any(maybe_empty.iterdir()):
                maybe_empty.rmdir()
        except OSError:
            pass

    if purge_data:
        funes_dir = project_root / "work" / "funes"
        if funes_dir.is_dir():
            shutil.rmtree(funes_dir)
            print(f"Purged project memory data: {funes_dir}")
    else:
        print(f"Preserved memory data in {project_root / 'work' / 'funes'} (pass --purge-data to delete).")

    print("Funes-Pro uninstalled cleanly (unrelated configs preserved; .gitignore left untouched).")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Uninstall Funes-Pro from a local project")
    p.add_argument("--project-dir", required=True, help="Target project directory")
    p.add_argument("--slug", help="Override slug if funes_pro_config.json was already deleted")
    p.add_argument("--purge-data", action="store_true", help="Also delete <project>/work/funes/")
    args = p.parse_args(argv)
    return uninstall_project(Path(args.project_dir), slug_override=args.slug, purge_data=args.purge_data)


if __name__ == "__main__":
    raise SystemExit(main())
