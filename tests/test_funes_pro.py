#!/usr/bin/env python3
"""Offline verification suite for Funes-Pro (pure Python 3.10+ stdlib).

Optional environment variables for live binary integration tests:
- FUNES_PRO_TEST_ENGINE: directory containing bin/funes(.exe) + models/hub/ (read-only reuse)
- FUNES_PRO_TEST_CODEX:  path to codex CLI binary for config validation
- FUNES_PRO_TEST_TMP:    temp root directory (defaults to system tempdir)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from funes_pro import runtime as fp  # noqa: E402
import install_project  # noqa: E402
import uninstall_project  # noqa: E402

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
TEST_ENGINE = os.environ.get("FUNES_PRO_TEST_ENGINE")
TEST_CODEX = os.environ.get("FUNES_PRO_TEST_CODEX") or shutil.which("codex")
TEST_TMP_BASE = os.environ.get("FUNES_PRO_TEST_TMP")


def _make_temp_dir(prefix: str) -> Path:
    if TEST_TMP_BASE:
        base = Path(TEST_TMP_BASE)
        base.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=prefix, dir=str(base)))
    return Path(tempfile.mkdtemp(prefix=prefix))


def _install_with_args(argv: list[str]) -> int:
    return install_project.main(argv)


class FunesProTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_root = _make_temp_dir("funes_pro_test_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    def _create_mock_project(self, name: str = "MockProj") -> Path:
        proj = self.tmp_root / name
        proj.mkdir(parents=True, exist_ok=True)
        (proj / "AGENTS.md").write_text("# Mock Project Rules\n", encoding="utf-8")
        (proj / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
        (proj / ".agents").mkdir(parents=True, exist_ok=True)
        (proj / ".agents" / "plugins.json").write_text(
            json.dumps({"entries": [{"path": ".agents/custom_plugins"}]}, indent=2) + "\n",
            encoding="utf-8",
        )
        (proj / ".codex").mkdir(parents=True, exist_ok=True)
        (proj / ".codex" / "config.toml").write_text(
            'model = "o4-mini"\n\n'
            "[mcp_servers.other_tool]\n"
            'command = "node"\n'
            'args = ["server.js"]\n',
            encoding="utf-8",
        )
        (proj / ".codex" / "hooks.json").write_text(
            json.dumps(
                {
                    "hooks": {
                        "Stop": [
                            {
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "echo unrelated-hook",
                                        "timeout": 5,
                                    }
                                ]
                            }
                        ]
                    }
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (proj / ".mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "unrelated_mcp": {
                            "type": "stdio",
                            "command": "node",
                            "args": ["other.js"],
                        }
                    }
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (proj / ".claude").mkdir(parents=True, exist_ok=True)
        (proj / ".claude" / "settings.local.json").write_text(
            json.dumps(
                {
                    "permissions": {"allow": ["Bash(ls:*)"]},
                    "hooks": {
                        "Stop": [
                            {
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "echo unrelated-claude-hook",
                                        "timeout": 5,
                                    }
                                ]
                            }
                        ]
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return proj

    def _shared_engine_args(self) -> list[str]:
        if TEST_ENGINE and Path(TEST_ENGINE).is_dir():
            return ["--shared-engine", TEST_ENGINE]
        return []

    def test_01_install_merge_idempotency_codex_and_uninstall(self) -> None:
        proj = self._create_mock_project("MockProj")
        tmp_dir = self.tmp_root / "runtime_tmp"
        install_args = [
            "--project-dir",
            str(proj),
            "--slug",
            "mockproj",
            "--temp-dir",
            str(tmp_dir),
            "--skip-seed",
            *self._shared_engine_args(),
        ]
        self.assertEqual(_install_with_args(install_args), 0)
        # Re-run to verify strict idempotency.
        self.assertEqual(_install_with_args(install_args), 0)

        # Single SKILL.md (never duplicated inside plugin dir).
        self.assertTrue((proj / ".agents" / "skills" / "mockproj-funes" / "SKILL.md").is_file())
        self.assertFalse((proj / ".agents" / "plugins" / "mockproj-funes" / "skills").exists())

        # Non-destructive merge checks.
        plugins_json = json.loads((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
        paths = [e["path"] for e in plugins_json["entries"]]
        self.assertEqual(paths.count(".agents/custom_plugins"), 1)
        self.assertEqual(paths.count(".agents/plugins"), 1)

        toml_txt = (proj / ".codex" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.other_tool]", toml_txt)
        self.assertEqual(toml_txt.count("[mcp_servers.mockproj_funes]"), 1)

        hooks_json = json.loads((proj / ".codex" / "hooks.json").read_text(encoding="utf-8"))
        stop_entries = hooks_json["hooks"]["Stop"]
        self.assertEqual(len(stop_entries), 2)
        self.assertIn("unrelated-hook", json.dumps(stop_entries))
        self.assertEqual(json.dumps(stop_entries).count("funes_pro_hook.py"), 2)  # command + commandWindows

        gi_lines = [l.strip() for l in (proj / ".gitignore").read_text(encoding="utf-8").splitlines()]
        self.assertIn("node_modules/", gi_lines)
        self.assertEqual(gi_lines.count("work/funes/"), 1)
        self.assertEqual(gi_lines.count(".claude/settings.local.json"), 1)

        # Claude Code non-destructive merge & idempotency checks.
        mcp_json = json.loads((proj / ".mcp.json").read_text(encoding="utf-8"))
        self.assertIn("unrelated_mcp", mcp_json["mcpServers"])
        self.assertIn("mockproj-funes", mcp_json["mcpServers"])
        self.assertTrue((proj / ".claude" / "rules" / "mockproj-funes.md").is_file())
        claude_settings = json.loads((proj / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
        self.assertEqual(claude_settings["permissions"]["allow"], ["Bash(ls:*)"])
        self.assertEqual(len(claude_settings["hooks"]["Stop"]), 2)
        self.assertEqual(len(claude_settings["hooks"]["SubagentStop"]), 1)
        self.assertIn("unrelated-claude-hook", json.dumps(claude_settings["hooks"]["Stop"]))
        self.assertEqual(json.dumps(claude_settings["hooks"]["Stop"]).count("funes_pro_hook.py"), 1)
        self.assertEqual(json.dumps(claude_settings["hooks"]["SubagentStop"]).count("funes_pro_hook.py"), 1)

        # Validate Codex CLI accepts the generated config via isolated CODEX_HOME (zero global edits).
        if TEST_CODEX and Path(TEST_CODEX).is_file():
            fake_codex_home = self.tmp_root / "codex_home"
            fake_codex_home.mkdir(parents=True, exist_ok=True)
            proj_key = str(proj).replace("\\", "\\\\")
            (fake_codex_home / "config.toml").write_text(
                f'[projects."{proj_key}"]\ntrust_level = "trusted"\n',
                encoding="utf-8",
            )
            codex_env = os.environ.copy()
            codex_env["CODEX_HOME"] = str(fake_codex_home)
            res = subprocess.run(
                [TEST_CODEX, "mcp", "list"],
                cwd=str(proj),
                env=codex_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=30,
            )
            self.assertEqual(res.returncode, 0, msg=f"codex mcp list failed: {res.stderr}")
            self.assertIn("other_tool", res.stdout)
            self.assertIn("mockproj_funes", res.stdout)

        # Uninstall without purge preserves work/funes/ and unrelated configs.
        self.assertEqual(uninstall_project.uninstall_project(proj, purge_data=False), 0)
        self.assertFalse((proj / "tools" / "funes_pro.py").exists())
        self.assertFalse((proj / ".agents" / "skills" / "mockproj-funes").exists())
        self.assertFalse((proj / ".agents" / "plugins" / "mockproj-funes").exists())
        self.assertTrue((proj / "work" / "funes").is_dir())

        toml_after = (proj / ".codex" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.other_tool]", toml_after)
        self.assertNotIn("[mcp_servers.mockproj_funes]", toml_after)

        hooks_after = json.loads((proj / ".codex" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(hooks_after["hooks"]["Stop"]), 1)
        self.assertIn("unrelated-hook", json.dumps(hooks_after))

        mcp_after = json.loads((proj / ".mcp.json").read_text(encoding="utf-8"))
        self.assertIn("unrelated_mcp", mcp_after["mcpServers"])
        self.assertNotIn("mockproj-funes", mcp_after["mcpServers"])
        self.assertFalse((proj / ".claude" / "rules" / "mockproj-funes.md").exists())
        claude_after = json.loads((proj / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
        self.assertEqual(claude_after["permissions"]["allow"], ["Bash(ls:*)"])
        self.assertEqual(len(claude_after["hooks"]["Stop"]), 1)
        self.assertIn("unrelated-claude-hook", json.dumps(claude_after))
        self.assertNotIn("SubagentStop", claude_after["hooks"])

        # Verify --no-claude skips Claude Code artifacts.
        nc_proj = self.tmp_root / "NoClaudeProj"
        nc_proj.mkdir(parents=True, exist_ok=True)
        (nc_proj / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
        self.assertEqual(
            _install_with_args(
                [
                    "--project-dir",
                    str(nc_proj),
                    "--slug",
                    "nocl",
                    "--temp-dir",
                    str(tmp_dir),
                    "--no-claude",
                    "--skip-seed",
                    *self._shared_engine_args(),
                ]
            ),
            0,
        )
        self.assertFalse((nc_proj / ".mcp.json").exists())
        self.assertFalse((nc_proj / ".claude").exists())
        self.assertNotIn(
            ".claude/settings.local.json", (nc_proj / ".gitignore").read_text(encoding="utf-8")
        )

        # Re-install and purge-data check (must never touch shared engine).
        self.assertEqual(_install_with_args(install_args), 0)
        self.assertEqual(uninstall_project.uninstall_project(proj, purge_data=True), 0)
        self.assertFalse((proj / "work" / "funes").exists())
        if TEST_ENGINE:
            self.assertTrue((Path(TEST_ENGINE) / "bin" / "funes.exe").is_file())

    def test_02_converters_boundaries_guard_export_and_live_seed(self) -> None:
        proj = self.tmp_root / "ConvProj"
        proj.mkdir(parents=True, exist_ok=True)
        (proj / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
        cfg = fp.default_config(proj)

        # Path boundary & URL decoding checks.
        encoded_root = "file:///" + proj.as_posix().replace(":", "%3A").lstrip("/")
        self.assertTrue(fp.is_allowed_workspace_path(encoded_root, cfg))
        self.assertTrue(fp.is_allowed_workspace_path(encoded_root + "/sub/dir", cfg))
        self.assertFalse(fp.is_allowed_workspace_path(encoded_root + "2/sub", cfg))
        self.assertFalse(fp.is_allowed_workspace_path(str(self.tmp_root / "OtherProj"), cfg))

        # Freshness banner & older-date tagging (agy, codex, claude).
        sample_out = (
            "[2025-01-01T10:00:00Z] agy proj/abc123 text  score=0.9\n"
            "[2025-02-01T10:00:00Z] claude proj/ghi789 text  score=0.85\n"
            "[2029-05-05T10:00:00Z] codex proj/def456 text  score=0.8\n"
        )
        guarded = fp.apply_freshness_guard(sample_out, cfg, rules_date="2026-06-01")
        self.assertIn("[⚠ PROJECT ARCHIVE GUARD", guarded)
        self.assertIn("⚠ СТАРШЕ AGENTS.md", guarded.splitlines()[1])
        self.assertIn("⚠ СТАРШЕ AGENTS.md", guarded.splitlines()[2])
        self.assertNotIn("⚠ СТАРШЕ AGENTS.md", guarded.splitlines()[3])

        # Converter tests (Cyrillic UTF-8, <USER_REQUEST>, UTC Z, tool_name join).
        agy_src = self.tmp_root / "transcript.jsonl"
        agy_src.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "step_index": 0,
                            "type": "USER_INPUT",
                            "source": "USER_EXPLICIT",
                            "created_at": "2026-05-01T12:00:00+03:00",
                            "content": "<USER_REQUEST>\nПривет, проверь память!\n</USER_REQUEST>",
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "step_index": 1,
                            "type": "PLANNER_RESPONSE",
                            "created_at": "2026-05-01T12:00:05Z",
                            "content": "Память готова.",
                            "tool_calls": [{"name": "status", "args": {"ok": True}}],
                        },
                        ensure_ascii=False,
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        agy_lines = fp.convert_agy_transcript(agy_src, "sess-agy-1", str(proj))
        self.assertEqual(len(agy_lines), 2)
        t0 = json.loads(agy_lines[0])
        self.assertEqual(t0["ts"], "2026-05-01T09:00:00Z")
        self.assertEqual(t0["blocks"][0]["text"], "Привет, проверь память!")

        codex_src = self.tmp_root / "rollout-2026-05-01-test.jsonl"
        codex_src.write_text(
            "\n".join(
                [
                    json.dumps(
                        {"type": "session_meta", "payload": {"id": "sess-codex-1", "cwd": str(proj)}},
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "response_item",
                            "timestamp": "2026-05-01T12:05:00Z",
                            "payload": {
                                "type": "message",
                                "role": "user",
                                "content": [{"type": "input_text", "text": "Проверка кириллицы в Codex"}],
                            },
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "response_item",
                            "timestamp": "2026-05-01T12:05:01Z",
                            "payload": {
                                "type": "function_call",
                                "name": "read_file",
                                "call_id": "call-1",
                                "arguments": '{"path":"AGENTS.md"}',
                            },
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "response_item",
                            "timestamp": "2026-05-01T12:05:02Z",
                            "payload": {
                                "type": "function_call_output",
                                "call_id": "call-1",
                                "output": "OK",
                            },
                        },
                        ensure_ascii=False,
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        r_cwd, codex_lines = fp.convert_codex_rollout(codex_src)
        self.assertEqual(r_cwd, str(proj))
        self.assertEqual(len(codex_lines), 3)
        self.assertEqual(json.loads(codex_lines[2])["blocks"][0]["tool_name"], "read_file")

        # Claude Code converter (user, tool_use, tool_result backfill, human queued_command kept,
        # task-notification & peer handback skipped).
        claude_src = self.tmp_root / "claude-sess-1.jsonl"
        claude_src.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "user",
                            "uuid": "cu1",
                            "timestamp": "2026-05-01T12:10:00Z",
                            "cwd": str(proj),
                            "message": {"role": "user", "content": "Проверь Claude Code память"},
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "assistant",
                            "uuid": "ca1",
                            "parentUuid": "cu1",
                            "timestamp": "2026-05-01T12:10:02Z",
                            "cwd": str(proj),
                            "message": {
                                "role": "assistant",
                                "model": "claude-sonnet-4",
                                "content": [
                                    {"type": "tool_use", "id": "tu-1", "name": "Read", "input": {"file": "AGENTS.md"}}
                                ],
                            },
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "user",
                            "uuid": "ct1",
                            "parentUuid": "ca1",
                            "timestamp": "2026-05-01T12:10:03Z",
                            "cwd": str(proj),
                            "message": {
                                "role": "user",
                                "content": [
                                    {"type": "tool_result", "tool_use_id": "tu-1", "content": "rules ok", "is_error": False}
                                ],
                            },
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "attachment",
                            "uuid": "cq1",
                            "timestamp": "2026-05-01T12:10:04Z",
                            "cwd": str(proj),
                            "attachment": {
                                "type": "queued_command",
                                "commandMode": "prompt",
                                "origin": {"kind": "human"},
                                "prompt": [{"type": "text", "text": "И сохрани вывод в лог"}],
                            },
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "attachment",
                            "uuid": "ctask",
                            "timestamp": "2026-05-01T12:10:05Z",
                            "cwd": str(proj),
                            "attachment": {
                                "type": "queued_command",
                                "commandMode": "task-notification",
                                "prompt": "<task-notification>skip</task-notification>",
                            },
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            "type": "attachment",
                            "uuid": "cpeer",
                            "timestamp": "2026-05-01T12:10:06Z",
                            "cwd": str(proj),
                            "attachment": {
                                "type": "queued_command",
                                "commandMode": "prompt",
                                "origin": {"kind": "peer"},
                                "prompt": "peer handback skip",
                            },
                        },
                        ensure_ascii=False,
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        c_cwd, claude_lines = fp.convert_claude_transcript(claude_src)
        self.assertEqual(c_cwd, str(proj))
        self.assertEqual(len(claude_lines), 4)
        ct_tool = json.loads(claude_lines[2])
        self.assertEqual(ct_tool["role"], "tool")
        self.assertEqual(ct_tool["blocks"][0]["tool_name"], "Read")
        ct_q = json.loads(claude_lines[3])
        self.assertEqual(ct_q["role"], "user")
        self.assertEqual(ct_q["blocks"][0]["text"], "И сохрани вывод в лог")

        # Export elides base64 data URIs cleanly.
        b64_blob = "A" * 160
        fp.ensure_runtime_dirs(cfg)
        fp.write_turns_atomic(
            cfg.spool_agy / "b64.funes.jsonl",
            [json.dumps({"text": f"data:image/png;base64,{b64_blob}"})],
        )
        export_dir = self.tmp_root / "export_out"
        self.assertEqual(fp.cmd_export(cfg, export_dir), 0)
        exported_txt = (export_dir / "agy" / "b64.funes.jsonl").read_text(encoding="utf-8")
        self.assertIn("[elided-base64-data-uri]", exported_txt)
        self.assertNotIn(b64_blob, exported_txt)
        manifest = json.loads((export_dir / "EXPORT_MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["elided_data_uris"], 1)

        if not TEST_ENGINE:
            return

        # Live binary index --check on converted agy + codex + claude + bootstrap turns.
        sample_dir = self.tmp_root / "index_check_sample"
        fp.write_turns_atomic(sample_dir / "agy.funes.jsonl", agy_lines)
        fp.write_turns_atomic(sample_dir / "codex.funes.jsonl", codex_lines)
        fp.write_turns_atomic(sample_dir / "claude.funes.jsonl", claude_lines)
        fp.write_turns_atomic(sample_dir / "boot.funes.jsonl", fp.make_bootstrap_turn_lines(cfg))

        shared_cfg = fp.FunesConfig(
            **{
                **{k: getattr(cfg, k) for k in cfg.__dataclass_fields__},
                "engine_bin": Path(TEST_ENGINE) / "bin" / ("funes.exe" if os.name == "nt" else "funes"),
                "models_dir": Path(TEST_ENGINE) / "models",
                "temp_dir": self.tmp_root / "live_tmp",
            }
        )
        chk = fp.run_funes(shared_cfg, ["index", "--check", str(sample_dir)], allow_online=False, timeout=60)
        self.assertEqual(chk.returncode, 0, msg=f"index --check failed: {chk.stdout}\n{chk.stderr}")
        self.assertIn("0 rejected", chk.stdout)

        # Live install + 0-session bootstrap seed + doctor + positional scan.
        seed_proj = self._create_mock_project("MockSeed")
        seed_tmp = self.tmp_root / "seed_tmp"
        rc = _install_with_args(
            [
                "--project-dir",
                str(seed_proj),
                "--slug",
                "mockseed",
                "--temp-dir",
                str(seed_tmp),
                "--shared-engine",
                TEST_ENGINE,
            ]
        )
        self.assertEqual(rc, 0)
        scan_res = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(seed_proj / "tools" / "funes_pro.py"),
                "scan",
                "Project memory initialized",
                "mockseed-bootstrap",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
            timeout=60,
        )
        self.assertEqual(scan_res.returncode, 0, msg=f"scan failed: {scan_res.stderr}")
        self.assertIn("[⚠ PROJECT ARCHIVE GUARD", scan_res.stdout)
        self.assertIn("Project memory initialized", scan_res.stdout)

    def test_03_stop_hook_schemas_speed_and_cwd_filter(self) -> None:
        proj = self._create_mock_project("HookProj")
        hook_tmp = self.tmp_root / "hook_tmp"
        self.assertEqual(
            _install_with_args(
                [
                    "--project-dir",
                    str(proj),
                    "--slug",
                    "hookproj",
                    "--temp-dir",
                    str(hook_tmp),
                    "--skip-seed",
                    *self._shared_engine_args(),
                ]
            ),
            0,
        )
        hook_py = proj / "tools" / "funes_pro_hook.py"

        for harness, expected_out in (("agy", {"decision": "stop"}), ("codex", {}), ("claude", None)):
            payload = json.dumps({"cwd": str(self.tmp_root / "Unrelated"), "conversationId": "x1"}).encode(
                "utf-8"
            )
            t0 = time.perf_counter()
            res = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(hook_py), "--harness", harness],
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
                timeout=5,
            )
            elapsed = time.perf_counter() - t0
            self.assertEqual(res.returncode, 0)
            self.assertLess(elapsed, 2.0)
            if expected_out is None:
                self.assertEqual(res.stdout, b"")
            else:
                self.assertEqual(json.loads(res.stdout.decode("utf-8").strip()), expected_out)

        # Allow detached worker briefly to write skip log (if engine exists).
        time.sleep(0.5)
        hook_log = proj / "work" / "funes" / "state" / "hook.log"
        if TEST_ENGINE and hook_log.is_file():
            txt = hook_log.read_text(encoding="utf-8")
            self.assertIn("skip", txt)

    def test_04_mcp_proxy_roundtrip_and_cleanup(self) -> None:
        if not TEST_ENGINE:
            self.skipTest("FUNES_PRO_TEST_ENGINE not set")

        proj = self._create_mock_project("McpProj")
        mcp_tmp = self.tmp_root / "mcp_tmp"
        self.assertEqual(
            _install_with_args(
                [
                    "--project-dir",
                    str(proj),
                    "--slug",
                    "mcpproj",
                    "--temp-dir",
                    str(mcp_tmp),
                    "--shared-engine",
                    TEST_ENGINE,
                ]
            ),
            0,
        )
        mcp_py = proj / "tools" / "funes_pro_mcp.py"
        proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", str(mcp_py)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

            def _send(obj: dict) -> None:
                proc.stdin.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
                proc.stdin.flush()

            def _recv() -> dict:
                line = proc.stdout.readline()
                self.assertTrue(line, "Unexpected EOF from MCP proxy")
                return json.loads(line.decode("utf-8"))

            _send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1.0"},
                    },
                }
            )
            init_resp = _recv()
            instr = init_resp["result"].get("instructions", "")
            self.assertIn("McpProj", instr)
            self.assertIn("AGENTS.md", instr)

            _send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            _send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            list_resp = _recv()
            tools = {t["name"]: t["description"] for t in list_resp["result"]["tools"]}
            for guarded in ("recall", "get", "scan", "sketch"):
                if guarded in tools:
                    self.assertTrue(
                        tools[guarded].startswith("[ARCHIVE ONLY — subordinate to AGENTS.md] "),
                        msg=f"Missing guard prefix on {guarded}: {tools[guarded]!r}",
                    )

            _send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "scan",
                        "arguments": {
                            "needle": "Project memory initialized",
                            "session_id": "mcpproj-bootstrap",
                        },
                    },
                }
            )
            call_resp = _recv()
            text_out = call_resp["result"]["content"][0]["text"]
            self.assertIn("[⚠ PROJECT ARCHIVE GUARD", text_out)
            self.assertIn("Project memory initialized", text_out)
        finally:
            if proc.stdin:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
            for pipe in (proc.stdout, proc.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass

    def test_05_public_repo_pii_size_and_isolation_audit(self) -> None:
        forbidden_ci = [
            "djonny" + "_work",
            "cba7" + "ae1e",
            "b52d" + "ac2d",
            "01a2" + "7508",
            "3301" + "d8cd",
            "01a2" + "b63e",
        ]
        forbidden_cs = [
            "hf" + "_",
            "ghp" + "_",
            "github" + "_pat_",
        ]
        bad_exts = {".exe", ".dll", ".safetensors", ".onnx", ".lance"}
        skip_dirs = {".git", "__pycache__", "work", "_tmp", "_shared_engine", "cache"}
        max_bytes = 500 * 1024

        files_checked = 0
        for root, dirs, files in os.walk(REPO_ROOT):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fname in files:
                fpath = Path(root) / fname
                self.assertNotIn(fpath.suffix.lower(), bad_exts, msg=f"Forbidden binary file: {fpath}")
                size = fpath.stat().st_size
                self.assertLessEqual(size, max_bytes, msg=f"File exceeds 500 KB: {fpath} ({size} bytes)")
                raw = fpath.read_text(encoding="utf-8", errors="ignore")
                low = raw.lower()
                for pat in forbidden_ci:
                    self.assertNotIn(pat, low, msg=f"PII/UUID leak {pat!r} found in {fpath}")
                for pat in forbidden_cs:
                    self.assertNotIn(pat, raw, msg=f"Token pattern {pat!r} found in {fpath}")
                files_checked += 1

        self.assertGreaterEqual(files_checked, 10)
        self.assertFalse((fp._user_home() / ".funes").exists(), msg="~/.funes must never be created")

    def test_06_standalone_isolation_cross_project_guard_and_mode_switch(self) -> None:
        # 1. Cross-project `--shared-engine` pointing to another project's work/funes is blocked by default.
        donor_proj = self.tmp_root / "OtherProj"
        donor_funes = donor_proj / "work" / "funes"
        donor_bin = donor_funes / "bin" / ("funes.exe" if os.name == "nt" else "funes")
        donor_bin.parent.mkdir(parents=True, exist_ok=True)
        donor_bin.write_bytes(b"fake-bin")
        for repo in (
            "models--Alibaba-NLP--gte-reranker-modernbert-base",
            "models--intfloat--multilingual-e5-small",
        ):
            repo_dir = donor_funes / "models" / "hub" / repo
            repo_dir.mkdir(parents=True, exist_ok=True)
            (repo_dir / "config.json").write_text("{}", encoding="utf-8")

        proj = self._create_mock_project("IsolatedProj")
        tmp_dir = self.tmp_root / "iso_tmp"
        rc_blocked = _install_with_args(
            [
                "--project-dir",
                str(proj),
                "--slug",
                "isolatedproj",
                "--temp-dir",
                str(tmp_dir),
                "--shared-engine",
                str(donor_funes),
                "--skip-seed",
            ]
        )
        self.assertEqual(rc_blocked, 2)
        self.assertFalse((proj / "tools" / "funes_pro_config.json").exists())

        # Subpath inside another project's work/funes must also be blocked.
        rc_blocked_sub = _install_with_args(
            [
                "--project-dir",
                str(proj),
                "--slug",
                "isolatedproj",
                "--temp-dir",
                str(tmp_dir),
                "--shared-engine",
                str(donor_funes / "models"),
                "--skip-seed",
            ]
        )
        self.assertEqual(rc_blocked_sub, 2)

        # Explicit opt-in flag still works for intentional cross-project sharing.
        rc_allowed = _install_with_args(
            [
                "--project-dir",
                str(proj),
                "--slug",
                "isolatedproj",
                "--temp-dir",
                str(tmp_dir),
                "--shared-engine",
                str(donor_funes),
                "--allow-cross-project-shared-engine",
                "--skip-seed",
            ]
        )
        self.assertEqual(rc_allowed, 0)
        cfg_shared = json.loads((proj / "tools" / "funes_pro_config.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(cfg_shared["engine_bin"]), donor_bin.resolve())

        # Seed a stale models_ready.json reflecting the shared donor engine.
        mr_path = proj / "work" / "funes" / "state" / "models_ready.json"
        mr_path.parent.mkdir(parents=True, exist_ok=True)
        mr_path.write_text(
            json.dumps(
                {
                    "locked_at_utc": "2026-01-01T00:00:00Z",
                    "embedding_model": fp.MULTILINGUAL_MODEL_ID,
                    "hub_cache": str(donor_funes / "models" / "hub"),
                    "shared_engine": True,
                    "cached_models": [
                        "models--Alibaba-NLP--gte-reranker-modernbert-base",
                        "models--intfloat--multilingual-e5-small",
                    ],
                    "cache_bytes": 4,
                }
            )
            + "\n",
            encoding="utf-8",
        )

        # 2. Switch to standalone via `--seed-from-engine --skip-seed`: copies bytes & updates models_ready.json.
        rc_switch = _install_with_args(
            [
                "--project-dir",
                str(proj),
                "--slug",
                "isolatedproj",
                "--temp-dir",
                str(tmp_dir),
                "--seed-from-engine",
                str(donor_funes),
                "--skip-seed",
            ]
        )
        self.assertEqual(rc_switch, 0)
        cfg_local = json.loads((proj / "tools" / "funes_pro_config.json").read_text(encoding="utf-8"))
        expected_bin = (proj / "work" / "funes" / "bin" / donor_bin.name).resolve()
        expected_hub = (proj / "work" / "funes" / "models" / "hub").resolve()
        self.assertEqual(Path(cfg_local["engine_bin"]).resolve(), expected_bin)
        self.assertTrue(expected_bin.is_file())
        self.assertEqual(Path(cfg_local["models_dir"]).resolve(), expected_hub.parent)

        mr_after = json.loads(mr_path.read_text(encoding="utf-8"))
        self.assertFalse(mr_after["shared_engine"])
        self.assertEqual(Path(mr_after["hub_cache"]).resolve(), expected_hub)
        self.assertEqual(mr_after["locked_at_utc"], "2026-01-01T00:00:00Z")

        skill_txt = (proj / ".agents" / "skills" / "isolatedproj-funes" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("OtherProj", skill_txt)
        self.assertNotIn("OtherProj", json.dumps(cfg_local))
        self.assertNotIn("OtherProj", mr_path.read_text(encoding="utf-8"))

        # 3. Switching back to unseeded standalone removes stale mismatched models_ready.json.
        unseeded_proj = self._create_mock_project("UnseededProj")
        unseeded_mr = unseeded_proj / "work" / "funes" / "state" / "models_ready.json"
        unseeded_mr.parent.mkdir(parents=True, exist_ok=True)
        unseeded_mr.write_text(
            json.dumps(
                {
                    "hub_cache": str(donor_funes / "models" / "hub"),
                    "shared_engine": True,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.assertEqual(
            _install_with_args(
                [
                    "--project-dir",
                    str(unseeded_proj),
                    "--slug",
                    "unseededproj",
                    "--temp-dir",
                    str(tmp_dir),
                    "--skip-seed",
                ]
            ),
            0,
        )
        self.assertFalse(unseeded_mr.exists())

        # 4. Probe env helper isolates FUNES_HOME / HF_HOME / TEMP and strips tokens.
        os_env_bak = os.environ.get("HF_TOKEN")
        try:
            os.environ["HF_TOKEN"] = "dummy-should-strip"
            probe_env = install_project._build_isolated_probe_env(tmp_dir / "probe")
        finally:
            if os_env_bak is None:
                os.environ.pop("HF_TOKEN", None)
            else:
                os.environ["HF_TOKEN"] = os_env_bak
        self.assertEqual(probe_env["FUNES_NO_TELEMETRY"], "1")
        self.assertEqual(probe_env["DO_NOT_TRACK"], "1")
        self.assertNotIn("HF_TOKEN", probe_env)
        self.assertTrue(probe_env["FUNES_HOME"].startswith(str(tmp_dir / "probe")))

        # 5. Neutral shared dir (not under work/funes) is still allowed cleanly.
        neutral_dir = self.tmp_root / "FunesSharedEngine"
        (neutral_dir / "bin").mkdir(parents=True, exist_ok=True)
        neutral_proj = self._create_mock_project("NeutralProj")
        self.assertEqual(
            _install_with_args(
                [
                    "--project-dir",
                    str(neutral_proj),
                    "--slug",
                    "neutralproj",
                    "--temp-dir",
                    str(tmp_dir),
                    "--shared-engine",
                    str(neutral_dir),
                    "--skip-seed",
                ]
            ),
            0,
        )
        self.assertTrue((neutral_proj / "tools" / "funes_pro_config.json").is_file())


if __name__ == "__main__":
    unittest.main()
