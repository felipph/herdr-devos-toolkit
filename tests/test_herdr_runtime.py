"""Unit tests for scripts/herdr_runtime.py."""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import herdr_runtime  # noqa: E402
import tracker_adapter  # noqa: E402


def _init_git_repo(path: Path, branch: str = "main") -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(path), "init", "-b", branch], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@devos.local"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], check=True, capture_output=True)
    (path / "README.md").write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.md"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "init"], check=True, capture_output=True)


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

    def test_detect_herdr_agent_kind(self) -> None:
        self.assertEqual(
            herdr_runtime.detect_herdr_agent_kind("agy --dangerously-skip-permissions"),
            ("agy", ["--dangerously-skip-permissions"]),
        )
        self.assertEqual(
            herdr_runtime.detect_herdr_agent_kind("/usr/local/bin/claude --permission-mode bypassPermissions"),
            ("claude", ["--permission-mode", "bypassPermissions"]),
        )
        self.assertEqual(
            herdr_runtime.detect_herdr_agent_kind("codex --full-auto"),
            ("codex", ["--full-auto"]),
        )
        self.assertEqual(
            herdr_runtime.detect_herdr_agent_kind("cursor-agent --trust --approve-mcps -f"),
            ("cursor", ["--trust", "--approve-mcps", "-f"]),
        )
        self.assertEqual(herdr_runtime.detect_herdr_agent_kind("my-custom-cli --flag"), (None, []))
        self.assertEqual(herdr_runtime.detect_herdr_agent_kind(""), (None, []))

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

    def test_get_issue_state_passes_tracker_env_from_project_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj = tmp / "proj"
            (proj / ".devos").mkdir(parents=True)
            (proj / ".devos" / "config.toml").write_text(
                '[tracker]\n'
                'provider = "plane"\n'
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
                "XDG_STATE_HOME": str(tmp / "state"),
                "XDG_CONFIG_HOME": str(tmp / "config"),
                "XDG_DATA_HOME": str(tmp / "data"),
                "DEVOS_TRACKER_BASE_URL": "",
                "DEVOS_TRACKER_WORKSPACE": "",
                "DEVOS_PLANE_BASE_URL": "",
                "DEVOS_PLANE_WORKSPACE": "",
                "PLANE_BASE_URL": "",
                "PLANE_WORKSPACE": "",
                "PLANE_API_KEY": "",
            }
            with (
                mock.patch.dict(os.environ, clean_env, clear=False),
                mock.patch.object(
                    tracker_adapter,
                    "_plane_tokens_base_dir",
                    return_value=tmp / "secrets" / "plane-tokens",
                ),
                mock.patch.object(tracker_adapter.shutil, "which", return_value="/usr/bin/planecli"),
                mock.patch.object(tracker_adapter.subprocess, "run", side_effect=fake_run),
            ):
                state = herdr_runtime._get_issue_state("HRD-42", repo_dir=str(proj))

            self.assertEqual(state, "In Progress")
            self.assertEqual(
                captured["cmd"],
                ["planecli", "--no-cache", "wi", "show", "HRD-42", "--json"],
            )
            env = captured["env"]
            self.assertIsInstance(env, dict)
            assert isinstance(env, dict)
            self.assertEqual(env.get("PLANE_BASE_URL"), "https://plane.custom.local")
            self.assertEqual(env.get("PLANE_WORKSPACE"), "ws-herdr")

    def test_herdr_start_agent_native_mode_guards_main_and_propagates_tracker_env(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj = tmp / "proj"
            _init_git_repo(proj, branch="main")
            (proj / ".devos").mkdir(parents=True)
            (proj / ".devos" / "config.toml").write_text(
                '[tracker]\n'
                'provider = "plane"\n'
                'base_url = "https://api.plane.so"\n'
                'workspace = "ws-native"\n'
                'project = "HRD"\n',
                encoding="utf-8",
            )
            tokens_dir = tmp / "secrets" / "plane-tokens"
            inst_dir = tokens_dir / "instances" / "api.plane.so__ws-native"
            (inst_dir / "by-email").mkdir(parents=True)
            (inst_dir / "by-email" / "dev_devos.local.token").write_text("tok-dev-native\n", encoding="utf-8")

            tpl = tmp / "proj--dev.md"
            tpl.write_text("---\ncommand: devos-agent-exec dev -- agy\n---\n\nSystem instructions.\n", encoding="utf-8")
            tpl.with_suffix(".meta.json").write_text(
                json.dumps(
                    {
                        "full_command": "devos-agent-exec dev --ws-mode worktree --tracker-email dev@devos.local --default-model gemini-4-neon-high --model-flag --model -- agy --dangerously-skip-permissions",
                        "command": "agy --dangerously-skip-permissions",
                        "model": "gemini-4-neon-high",
                        "model_flag": "--model",
                        "ws_mode": "worktree",
                        "tracker_email": "dev@devos.local",
                        "is_fallback": False,
                        "is_strong": False,
                    }
                ),
                encoding="utf-8",
            )

            clean_env = {
                "HOME": str(tmp / "home"),
                "XDG_STATE_HOME": str(tmp / "state"),
                "XDG_CONFIG_HOME": str(tmp / "config"),
                "XDG_DATA_HOME": str(tmp / "data"),
                "DEVOS_HOME": str(REPO_ROOT),
                "DEVOS_MODEL": "",
                "DEVOS_HERDR_SESSION": "",
                "HERDR_WORKSPACE_ID": "",
                "HERDR_PANE_ID": "",
                "DEVOS_TRACKER_BASE_URL": "",
                "DEVOS_TRACKER_WORKSPACE": "",
                "DEVOS_PLANE_BASE_URL": "",
                "DEVOS_PLANE_WORKSPACE": "",
                "PLANE_BASE_URL": "",
                "PLANE_WORKSPACE": "",
                "PLANE_API_KEY": "",
            }
            (tmp / "home").mkdir(exist_ok=True)

            # 1. Deterministic guardrail: worktree agent on main exits 12
            with (
                mock.patch.dict(os.environ, clean_env, clear=False),
                mock.patch.object(herdr_runtime, "_herdr_server_running", return_value=True),
                mock.patch.object(herdr_runtime, "_resolve_herdr_target", return_value=(None, None, None)),
                self.assertRaises(SystemExit) as exc_ctx,
            ):
                herdr_runtime.herdr_start_agent(
                    term_name="dev-hrd-1",
                    role="dev",
                    template_path=tpl,
                    template_name="proj--dev",
                    cwd=str(proj),
                    repo_dir=str(proj),
                    task_prompt="Implement HRD-1",
                    issue_id="HRD-1",
                )
            self.assertEqual(exc_ctx.exception.code, 12)

            # 2. On feature branch: starts natively with `herdr agent start --kind agy --pane ...` and tracker --env
            subprocess.run(["git", "-C", str(proj), "checkout", "-b", "feat/HRD-1-native"], check=True, capture_output=True)
            recorded_cmds: list[list[str]] = []

            def fake_subproc(cmd: list[str], **_kwargs: object) -> mock.Mock:
                recorded_cmds.append(list(cmd))
                if cmd[:3] == ["herdr", "pane", "list"]:
                    return mock.Mock(returncode=0, stdout=json.dumps({"result": {"panes": [{"pane_id": "p-mgr", "tab_id": "t-1", "workspace_id": "ws-1", "focused": True}]}}), stderr="")
                if cmd[:3] == ["herdr", "workspace", "list"]:
                    return mock.Mock(returncode=0, stdout=json.dumps({"result": {"workspaces": [{"workspace_id": "ws-1", "focused": True}]}}), stderr="")
                if cmd[:3] == ["herdr", "pane", "split"]:
                    return mock.Mock(returncode=0, stdout=json.dumps({"result": {"pane": {"pane_id": "p-dev", "tab_id": "t-1"}}}), stderr="")
                if cmd[:3] == ["herdr", "pane", "process-info"]:
                    return mock.Mock(returncode=0, stdout=json.dumps({"result": {"foreground_pid": 999}}), stderr="")
                if cmd[:3] == ["herdr", "agent", "start"]:
                    return mock.Mock(returncode=0, stdout=json.dumps({"result": {"agent": {"name": "dev-hrd-1"}}}), stderr="")
                if cmd[:3] in (["herdr", "pane", "rename"], ["herdr", "agent", "prompt"]):
                    return mock.Mock(returncode=0, stdout="{}", stderr="")
                return mock.Mock(returncode=0, stdout="{}", stderr="")

            with (
                mock.patch.dict(os.environ, clean_env, clear=False),
                mock.patch.object(tracker_adapter, "_plane_tokens_base_dir", return_value=tokens_dir),
                mock.patch.object(herdr_runtime, "_herdr_server_running", return_value=True),
                mock.patch.object(herdr_runtime, "subprocess") as mock_sub,
                mock.patch.object(herdr_runtime.time, "sleep", return_value=None),
            ):
                # Keep real git branch check working while mocking herdr invocations
                real_run = subprocess.run

                def router(cmd: list[str], **kwargs: object) -> object:
                    if cmd[0] == "git":
                        return real_run(cmd, **kwargs)
                    return fake_subproc(cmd, **kwargs)

                mock_sub.run.side_effect = router
                res = herdr_runtime.herdr_start_agent(
                    term_name="dev-hrd-1",
                    role="dev",
                    template_path=tpl,
                    template_name="proj--dev",
                    cwd=str(proj),
                    repo_dir=str(proj),
                    task_prompt="Implement HRD-1",
                    issue_id="HRD-1",
                )

            self.assertFalse(res["reused"])
            self.assertTrue(res["native_agent"])
            self.assertEqual(res["pane_id"], "p-dev")

            split_cmd = next(c for c in recorded_cmds if c[:3] == ["herdr", "pane", "split"])
            self.assertIn("PLANE_BASE_URL=https://api.plane.so", split_cmd)
            self.assertIn("PLANE_WORKSPACE=ws-native", split_cmd)
            self.assertIn("PLANE_API_KEY=tok-dev-native", split_cmd)

            start_cmd = next(c for c in recorded_cmds if c[:3] == ["herdr", "agent", "start"])
            self.assertIn("--kind", start_cmd)
            self.assertEqual(start_cmd[start_cmd.index("--kind") + 1], "agy")
            self.assertEqual(start_cmd[start_cmd.index("--pane") + 1], "p-dev")
            self.assertIn("--model", start_cmd)
            self.assertIn("gemini-4-neon-high", start_cmd)

    def test_wait_herdr_slices_agent_wait_and_detects_issue_transition(self) -> None:
        wait_cmds: list[list[str]] = []
        issue_states = ["In Progress", "QA / Review"]

        def fake_run_json(cmd: list[str]) -> dict[str, object]:
            wait_cmds.append(list(cmd))
            if cmd[:3] == ["herdr", "agent", "wait"]:
                return {"result": {"agent": {"agent_status": "working"}}}
            if cmd[:3] == ["herdr", "agent", "get"]:
                return {"result": {"agent": {"agent_status": "working"}}}
            return {}

        entry = {"pane_id": "p-1", "agent_name": "dev-hrd-42", "native_agent": True, "repo": "/tmp/repo"}
        pane_info = {"pane_id": "p-1", "agent_status": "working"}
        buf = io.StringIO()
        with (
            mock.patch.object(herdr_runtime, "_resolve_herdr_target", return_value=("p-1", entry, pane_info)),
            mock.patch.object(herdr_runtime, "_get_issue_state", side_effect=lambda *_a, **_kw: issue_states.pop(0)),
            mock.patch.object(herdr_runtime, "_run_json", side_effect=fake_run_json),
            mock.patch.object(herdr_runtime.time, "sleep", return_value=None),
            redirect_stdout(buf),
        ):
            rc = herdr_runtime._wait_herdr("dev-hrd-42", timeout=60, watch_issue="HRD-42", auto_fallback=False, devos_bin="/fake/devos")

        self.assertEqual(rc, 0)
        self.assertIn("HRD-42 mudou de estado no tracker", buf.getvalue())
        agent_wait = next(c for c in wait_cmds if c[:3] == ["herdr", "agent", "wait"])
        self.assertIn("dev-hrd-42", agent_wait)
        # Sliced timeout (<= HERDR_WAIT_SLICE_SECONDS * 1000 = 15000 ms) rather than full 60000 ms
        t_val = int(agent_wait[agent_wait.index("--timeout") + 1])
        self.assertLessEqual(t_val, int(herdr_runtime.HERDR_WAIT_SLICE_SECONDS * 1000))

    def test_cmd_ps_and_cmd_watch_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            state_dir = tmp / "state" / "devos"
            state_dir.mkdir(parents=True)
            (state_dir / "herdr-sessions.json").write_text(
                json.dumps(
                    {
                        "dev-hrd-9": {
                            "name": "dev-hrd-9",
                            "pane_id": "p-9",
                            "tab_id": "t-1",
                            "role": "dev",
                            "issue": "HRD-9",
                            "fallback": False,
                            "native_agent": True,
                            "agent_kind": "agy",
                            "cwd": "/tmp/wt/HRD-9",
                        }
                    }
                ),
                encoding="utf-8",
            )
            live_panes = {"p-9": {"pane_id": "p-9", "tab_id": "t-1", "foreground_cwd": "/tmp/wt/HRD-9", "agent_status": "working"}}
            live_agents = {"p-9": {"pane_id": "p-9", "name": "dev-hrd-9", "agent_status": "working"}}

            with (
                mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(tmp / "state"), "DEVOS_HERDR_SESSION": ""}, clear=False),
                mock.patch.object(herdr_runtime, "_herdr_live_panes", return_value=live_panes),
                mock.patch.object(herdr_runtime, "_herdr_live_agents", return_value=live_agents),
                mock.patch.object(herdr_runtime, "_herdr_server_running", return_value=True),
            ):
                ps_buf = io.StringIO()
                with redirect_stdout(ps_buf):
                    rc_ps = herdr_runtime.cmd_ps(argparse.Namespace(runtime="herdr", json_out=True))
                self.assertEqual(rc_ps, 0)
                ps_data = json.loads(ps_buf.getvalue())
                self.assertEqual(ps_data["runtime"], "herdr")
                self.assertEqual(ps_data["managed_count"], 1)
                self.assertEqual(ps_data["agents"][0]["agent_kind"], "agy")
                self.assertEqual(ps_data["agents"][0]["status"], "working")

                watch_buf = io.StringIO()
                with redirect_stdout(watch_buf):
                    rc_watch = herdr_runtime.cmd_watch(argparse.Namespace(runtime="herdr", json_out=True))
                self.assertEqual(rc_watch, 0)
                watch_data = json.loads(watch_buf.getvalue())
                self.assertEqual(watch_data["runtime"], "herdr")
                self.assertTrue(watch_data["ok"])
                self.assertEqual(watch_data["managed_count"], 1)
                self.assertEqual(watch_data["agents"][0]["pane_id"], "p-9")


if __name__ == "__main__":
    unittest.main()
