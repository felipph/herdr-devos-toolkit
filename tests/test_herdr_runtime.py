"""Unit tests for scripts/herdr_runtime.py."""

from __future__ import annotations

import argparse
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import herdr_runtime  # noqa: E402


class HerdrRuntimeTestCase(unittest.TestCase):
    def test_detect_runtime_respects_explicit_and_env(self) -> None:
        self.assertEqual(herdr_runtime.detect_runtime("herdr"), "herdr")
        self.assertEqual(herdr_runtime.detect_runtime("tui"), "herdr")
        self.assertEqual(herdr_runtime.detect_runtime("hc"), "hc")
        self.assertEqual(herdr_runtime.detect_runtime("herdr-app"), "hc")

        with (
            mock.patch.dict(os.environ, {"HERDR_ENV": "1", "DEVOS_RUNTIME": ""}, clear=False),
            mock.patch.object(herdr_runtime.shutil, "which", side_effect=lambda b: f"/usr/bin/{b}" if b == "herdr" else None),
        ):
            self.assertEqual(herdr_runtime.detect_runtime("auto"), "herdr")

        with (
            mock.patch.dict(os.environ, {"HERDR_ENV": "", "HC_TERMINAL_ID": "t-1", "DEVOS_RUNTIME": ""}, clear=False),
            mock.patch.object(herdr_runtime.shutil, "which", side_effect=lambda b: f"/usr/bin/{b}" if b == "hc" else None),
        ):
            self.assertEqual(herdr_runtime.detect_runtime("auto"), "hc")

    def test_find_credit_error_detects_real_errors_and_ignores_code_lines(self) -> None:
        reason, matched = herdr_runtime._find_credit_error("Error: HTTP 429 Too Many Requests\n")
        self.assertEqual(reason, "rate_limit")
        self.assertIn("429", matched)

        reason, _ = herdr_runtime._find_credit_error("API failed: RESOURCE_EXHAUSTED quota exceeded")
        self.assertEqual(reason, "quota_exceeded")

        reason, _ = herdr_runtime._find_credit_error("You have hit your monthly usage limit")
        self.assertEqual(reason, "usage_limit")

        # Diff / comment / test lines should NOT trigger false positives
        code_output = (
            "+ def test_quota_exceeded():\n"
            "// assert out of credits handling\n"
            "# quota_exceeded test fixture\n"
            "All 12 tests passed.\n"
        )
        reason, matched = herdr_runtime._find_credit_error(code_output)
        self.assertEqual(reason, "")
        self.assertEqual(matched, "")

    def test_sanitize_herdr_agent_name(self) -> None:
        self.assertEqual(herdr_runtime._sanitize_herdr_agent_name("dev-backend-PKX-12"), "dev-backend-pkx-12")
        self.assertEqual(herdr_runtime._sanitize_herdr_agent_name("!!!"), "agent")
        self.assertLessEqual(len(herdr_runtime._sanitize_herdr_agent_name("a" * 80)), 40)

    def test_read_template_parts_parses_frontmatter_and_body(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tpl = Path(td) / "demo.md"
            tpl.write_text(
                "---\n"
                "command: devos-agent-exec dev -- cursor-agent\n"
                "ready: quiet\n"
                "---\n\n"
                "Prompt body line 1\nPrompt body line 2\n",
                encoding="utf-8",
            )
            fm, body = herdr_runtime._read_template_parts(tpl)
            self.assertEqual(fm["full_command"], "devos-agent-exec dev -- cursor-agent")
            self.assertEqual(body, "Prompt body line 1\nPrompt body line 2")

    def test_cmd_wait_triggers_auto_fallback_on_credit_error(self) -> None:
        args = argparse.Namespace(
            runtime="hc",
            target="dev-sys-1",
            timeout=10,
            issue="",
            auto_fallback=True,
            devos_bin="/fake/devos",
        )

        # First loop: finished with credit error -> auto_fallback runs and succeeds
        # Second loop: finished cleanly -> returns 0
        get_responses = [
            mock.Mock(returncode=0, stdout='{"state": "finished", "status": "error", "labels": {"devos_fallback": "0"}}'),
            mock.Mock(returncode=0, stdout='{"state": "finished", "status": "done", "labels": {"devos_fallback": "1"}}'),
        ]
        read_responses = [
            mock.Mock(returncode=0, stdout="Error: out of credits on plan"),
            mock.Mock(returncode=0, stdout="Task completed cleanly."),
        ]
        fallback_calls: list[list[str]] = []

        def fake_run(cmd: list[str], **kwargs: object) -> mock.Mock:
            if cmd[:2] == ["hc", "get"]:
                return get_responses.pop(0)
            if cmd[:2] == ["hc", "read"]:
                return read_responses.pop(0)
            if cmd[0] == "/fake/devos":
                fallback_calls.append(cmd)
                return mock.Mock(returncode=0)
            raise AssertionError(f"Unexpected command: {cmd}")

        buf = io.StringIO()
        with (
            mock.patch.object(herdr_runtime.subprocess, "run", side_effect=fake_run),
            mock.patch.object(herdr_runtime.time, "sleep", return_value=None),
            redirect_stdout(buf),
        ):
            rc = herdr_runtime.cmd_wait(args)

        self.assertEqual(rc, 0)
        self.assertEqual(fallback_calls, [["/fake/devos", "fallback", "dev-sys-1"]])

    def test_cmd_wait_returns_42_when_already_in_fallback_and_out_of_credits(self) -> None:
        args = argparse.Namespace(
            runtime="hc",
            target="dev-sys-1",
            timeout=10,
            issue="",
            auto_fallback=True,
            devos_bin="/fake/devos",
        )

        def fake_run(cmd: list[str], **kwargs: object) -> mock.Mock:
            if cmd[:2] == ["hc", "get"]:
                return mock.Mock(
                    returncode=0,
                    stdout='{"state": "finished", "status": "error", "labels": {"devos_fallback": "1"}}',
                )
            if cmd[:2] == ["hc", "read"]:
                return mock.Mock(returncode=0, stdout="HTTP 402 Payment Required")
            raise AssertionError(f"Unexpected command: {cmd}")

        buf = io.StringIO()
        with (
            mock.patch.object(herdr_runtime.subprocess, "run", side_effect=fake_run),
            redirect_stdout(buf),
        ):
            rc = herdr_runtime.cmd_wait(args)

        self.assertEqual(rc, 42)
        self.assertIn("credit_exhausted", buf.getvalue())

    def test_get_issue_state_passes_plane_env_from_project_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj = tmp / "proj"
            (proj / ".devos").mkdir(parents=True)
            (proj / ".devos" / "config.toml").write_text(
                '[plane]\n'
                'base_url = "https://plane.custom.local/"\n'
                'workspace = "ws-herdr"\n'
                'project = "HRD"\n',
                encoding="utf-8",
            )
            fake_home = tmp / "home"
            fake_home.mkdir()

            captured: dict[str, object] = {}

            def fake_run(cmd: list[str], **kwargs: object) -> mock.Mock:
                captured["cmd"] = cmd
                captured["env"] = kwargs.get("env")
                return mock.Mock(returncode=0, stdout='{"state": "In Progress"}')

            clean_env = {
                "HOME": str(fake_home),
                "DEVOS_PLANE_BASE_URL": "",
                "DEVOS_PLANE_WORKSPACE": "",
                "PLANE_BASE_URL": "",
                "PLANE_WORKSPACE": "",
                "PLANE_API_KEY": "",
            }
            with (
                mock.patch.dict(os.environ, clean_env, clear=False),
                mock.patch.object(
                    herdr_runtime.devos_lib,
                    "_plane_tokens_base_dir",
                    return_value=tmp / "secrets" / "plane-tokens",
                ),
                mock.patch.object(herdr_runtime.subprocess, "run", side_effect=fake_run),
            ):
                state = herdr_runtime._get_issue_state("HRD-42", repo_dir=str(proj))

            self.assertEqual(state, "In Progress")
            self.assertEqual(
                captured["cmd"],
                ["planecli", "--no-cache", "wi", "show", "HRD-42", "--no-comments", "--json"],
            )
            env = captured["env"]
            self.assertIsInstance(env, dict)
            assert isinstance(env, dict)
            self.assertEqual(env.get("PLANE_BASE_URL"), "https://plane.custom.local")
            self.assertEqual(env.get("PLANE_WORKSPACE"), "ws-herdr")


if __name__ == "__main__":
    unittest.main()
