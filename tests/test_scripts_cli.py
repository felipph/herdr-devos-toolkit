"""End-to-end CLI tests for scripts/run-agent.sh, scripts/worktree.sh, and scripts/devos."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_AGENT = REPO_ROOT / "scripts" / "run-agent.sh"
WORKTREE = REPO_ROOT / "scripts" / "worktree.sh"
DEVOS = REPO_ROOT / "scripts" / "devos"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "test@devos.local")
    _git(path, "config", "user.name", "Test User")
    (path / "README.md").write_text("# demo\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "init")


def _make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class ScriptsCliTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.fake_home = self.tmp / "home"
        self.fake_home.mkdir()
        self.fake_bin = self.tmp / "bin"
        self.fake_bin.mkdir()
        self.base_env = {
            **os.environ,
            "HOME": str(self.fake_home),
            "XDG_STATE_HOME": str(self.tmp / "state"),
            "XDG_CONFIG_HOME": str(self.tmp / "config"),
            "PATH": f"{self.fake_bin}:{os.environ.get('PATH', '')}",
        }
        self.base_env.pop("DEVOS_MODEL", None)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_run_agent_blocks_worktree_mode_on_main_and_resolves_models(self) -> None:
        proj = self.tmp / "cli-app"
        _init_git_repo(proj)
        (proj / ".devos").mkdir()
        (proj / ".devos" / "config.toml").write_text(
            '[plane]\nproject = "CLI"\n\n'
            '[models]\ndev = "proj-primary-model"\n\n'
            '[fallback_models]\ndev = "proj-fallback-model"\n',
            encoding="utf-8",
        )

        # 1. On main, ws-mode=worktree MUST exit 12
        r_block = subprocess.run(
            [str(RUN_AGENT), "dev", "--ws-mode", "worktree", "--", "echo", "should-not-run"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_block.returncode, 12)
        self.assertIn("bloqueado na branch 'main'", r_block.stderr)

        # 2. Switch to feature branch: primary uses [models.dev]
        _git(proj, "checkout", "-b", "feat/CLI-1-demo")
        r_primary = subprocess.run(
            [
                str(RUN_AGENT),
                "dev",
                "--ws-mode",
                "worktree",
                "--default-model",
                "yaml-default",
                "--",
                "printf",
                "%s|",
            ],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_primary.returncode, 0)
        self.assertIn("--model|proj-primary-model|", r_primary.stdout)

        # 3. Fallback uses [fallback_models.dev], NOT [models.dev]
        r_fb = subprocess.run(
            [
                str(RUN_AGENT),
                "dev-fallback",
                "--ws-mode",
                "worktree",
                "--default-model",
                "yaml-fb",
                "--",
                "printf",
                "%s|",
            ],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_fb.returncode, 0)
        self.assertIn("--model|proj-fallback-model|", r_fb.stdout)

        # 4. DEVOS_MODEL env var beats everything
        env_override = {**self.base_env, "DEVOS_MODEL": "env-override-model"}
        r_env = subprocess.run(
            [
                str(RUN_AGENT),
                "dev",
                "--ws-mode",
                "worktree",
                "--default-model",
                "yaml-default",
                "--",
                "printf",
                "%s|",
            ],
            cwd=proj,
            env=env_override,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_env.returncode, 0)
        self.assertIn("--model|env-override-model|", r_env.stdout)

    def test_worktree_create_syncs_skills_and_removes(self) -> None:
        proj = self.tmp / "wt-cli-app"
        _init_git_repo(proj)

        r_init = subprocess.run(
            [str(DEVOS), "init", "-p", "WTCLI", "--repo", str(proj), "--use-default-plane"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_init.returncode, 0, r_init.stderr)

        local_skill = proj / ".devos" / "skills" / "custom-rule"
        local_skill.mkdir(parents=True, exist_ok=True)
        (local_skill / "SKILL.md").write_text("# Custom Rule\n", encoding="utf-8")

        r_create = subprocess.run(
            [str(WORKTREE), "create", str(proj), "WT-7", "Add Login", "main"],
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_create.returncode, 0, r_create.stderr)
        wt_path = Path(r_create.stdout.strip())
        self.assertTrue(wt_path.is_dir())
        self.assertTrue((wt_path / ".agents" / "skills" / "custom-rule").is_symlink())

        r_rm = subprocess.run(
            [str(WORKTREE), "remove", str(proj), "WT-7"],
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_rm.returncode, 0, r_rm.stderr)
        self.assertFalse(wt_path.exists())

    def test_devos_run_role_blocks_done_and_retro_cards_without_force(self) -> None:
        proj = self.tmp / "gate-cli-app"
        _init_git_repo(proj)

        # Fake planecli returning configurable JSON via FAKE_PLANE_JSON env var
        _make_executable(
            self.fake_bin / "planecli",
            '#!/usr/bin/env bash\nprintf "%s\\n" "${FAKE_PLANE_JSON}"\n',
        )

        r_init = subprocess.run(
            [str(DEVOS), "init", "-p", "GATE", "--repo", str(proj), "--use-default-plane"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_init.returncode, 0, r_init.stderr)

        # 1. Done card with --role MUST be blocked (exit 2)
        env_done = {
            **self.base_env,
            "FAKE_PLANE_JSON": json.dumps({"name": "Finished task", "state_detail": {"name": "Done"}}),
        }
        r_done = subprocess.run(
            [str(DEVOS), "run", "GATE-1", "--role", "dev-backend", "--repo", str(proj)],
            cwd=proj,
            env=env_done,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_done.returncode, 2)
        self.assertIn("bloqueado pelo gate", r_done.stderr)

        # 2. Retro/doc card even in In Progress MUST be blocked (exit 2)
        env_retro = {
            **self.base_env,
            "FAKE_PLANE_JSON": json.dumps(
                {
                    "name": "Retrospectiva Sprint 3",
                    "state_detail": {"name": "In Progress"},
                    "label_details": [{"name": "retro"}],
                }
            ),
        }
        r_retro = subprocess.run(
            [str(DEVOS), "run", "GATE-2", "--role", "dev-backend", "--repo", str(proj)],
            cwd=proj,
            env=env_retro,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_retro.returncode, 2)
        self.assertIn("retro", r_retro.stderr)

    def test_devos_doctor_and_playbooks_cli(self) -> None:
        proj = self.tmp / "doctor-app"
        _init_git_repo(proj)

        r_init = subprocess.run(
            [
                str(DEVOS),
                "init",
                "-p",
                "DOC",
                "--repo",
                str(proj),
                "--playbook",
                "angular",
                "--use-default-plane",
            ],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_init.returncode, 0, r_init.stderr)

        r_doc = subprocess.run(
            [str(DEVOS), "doctor", "--repo", str(proj), "--no-live", "--json"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_doc.returncode, 0, r_doc.stderr)
        payload = json.loads(r_doc.stdout)
        self.assertEqual(payload["summary"]["error"], 0)

        r_pb = subprocess.run(
            [str(DEVOS), "playbooks", "ls", "--repo", str(proj)],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_pb.returncode, 0, r_pb.stderr)
        self.assertIn("angular", r_pb.stdout)

    def test_devos_init_base_url_workspace_and_run_agent_propagates_plane_env(self) -> None:
        proj = self.tmp / "remote-cli-app"
        _init_git_repo(proj)

        ws = f"ws-remote-{os.getpid()}"
        instance_key = f"api.plane.so__{ws}"
        instance_dir = REPO_ROOT / "secrets" / "plane-tokens" / "instances" / instance_key

        clean_env = dict(self.base_env)
        for k in (
            "DEVOS_PLANE_BASE_URL",
            "DEVOS_PLANE_WORKSPACE",
            "PLANE_BASE_URL",
            "PLANE_WORKSPACE",
            "PLANE_API_KEY",
        ):
            clean_env.pop(k, None)

        _make_executable(
            self.fake_bin / "planecli",
            "#!/usr/bin/env bash\n"
            'printf "PLANE_BASE_URL=%s\\nPLANE_WORKSPACE=%s\\nPLANE_API_KEY=%s\\n" '
            '"${PLANE_BASE_URL:-}" "${PLANE_WORKSPACE:-}" "${PLANE_API_KEY:-}"\n'
            'exit "${FAKE_PLANECLI_RC:-0}"\n',
        )

        try:
            r_init = subprocess.run(
                [
                    str(DEVOS),
                    "init",
                    "-p",
                    "REM",
                    "--base-url",
                    "https://api.plane.so",
                    "--workspace",
                    ws,
                    "--repo",
                    str(proj),
                    "--use-default-plane",
                ],
                cwd=proj,
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_init.returncode, 0, r_init.stderr)

            with (proj / ".devos" / "config.toml").open("rb") as f:
                cfg = tomllib.load(f)
            self.assertEqual(cfg["plane"]["base_url"], "https://api.plane.so")
            self.assertEqual(cfg["plane"]["workspace"], ws)

            r_set = subprocess.run(
                [
                    str(DEVOS),
                    "plane",
                    "auth",
                    "set",
                    "--default",
                    "--token",
                    "tok-remote-123",
                    "--repo",
                    str(proj),
                ],
                cwd=proj,
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_set.returncode, 0, r_set.stderr)

            r_status = subprocess.run(
                [str(DEVOS), "plane", "auth", "status", "--repo", str(proj), "--json"],
                cwd=proj,
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_status.returncode, 0, r_status.stderr)
            status_payload = json.loads(r_status.stdout)
            self.assertEqual(status_payload["instance_key"], instance_key)
            self.assertTrue(status_payload["default_token"]["scoped_exists"])

            r_run_agent = subprocess.run(
                [
                    str(RUN_AGENT),
                    "dev",
                    "--ws-mode",
                    "repo",
                    "--",
                    "bash",
                    "-c",
                    'printf "%s|%s|%s\\n" "${PLANE_BASE_URL:-}" "${PLANE_WORKSPACE:-}" "${PLANE_API_KEY:-}"',
                    "_",
                ],
                cwd=proj,
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_run_agent.returncode, 0, r_run_agent.stderr)
            self.assertEqual(
                r_run_agent.stdout.strip(),
                f"https://api.plane.so|{ws}|tok-remote-123",
            )

            r_board = subprocess.run(
                [str(DEVOS), "board", "--repo", str(proj)],
                cwd=proj,
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_board.returncode, 0, r_board.stderr)
            self.assertIn("PLANE_BASE_URL=https://api.plane.so", r_board.stdout)
            self.assertIn(f"PLANE_WORKSPACE={ws}", r_board.stdout)
            self.assertIn("PLANE_API_KEY=tok-remote-123", r_board.stdout)

            r_check_ok = subprocess.run(
                [str(DEVOS), "plane", "auth", "check", "--repo", str(proj)],
                cwd=proj,
                env=clean_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_check_ok.returncode, 0, r_check_ok.stderr)

            r_check_fail = subprocess.run(
                [str(DEVOS), "plane", "auth", "check", "--repo", str(proj)],
                cwd=proj,
                env={**clean_env, "FAKE_PLANECLI_RC": "1"},
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_check_fail.returncode, 1)
        finally:
            if (proj / ".devos").is_dir():
                subprocess.run(
                    [str(DEVOS), "plane", "auth", "remove", "--default", "--repo", str(proj)],
                    cwd=proj,
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
            shutil.rmtree(instance_dir, ignore_errors=True)
            for parent in (
                REPO_ROOT / "secrets" / "plane-tokens" / "instances",
                REPO_ROOT / "secrets" / "plane-tokens",
                REPO_ROOT / "secrets",
            ):
                try:
                    parent.rmdir()
                except OSError:
                    pass

    def test_devos_doctor_cli_no_docker_by_default_and_sandbox_flag(self) -> None:
        proj = self.tmp / "doctor-sandbox-app"
        _init_git_repo(proj)

        r_init = subprocess.run(
            [str(DEVOS), "init", "-p", "DOCSB", "--repo", str(proj), "--use-default-plane"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_init.returncode, 0, r_init.stderr)

        r_default = subprocess.run(
            [str(DEVOS), "doctor", "--repo", str(proj), "--no-live", "--json"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_default.returncode, 0, r_default.stderr)
        default_checks = {c["check"] for c in json.loads(r_default.stdout)["checks"]}
        self.assertNotIn("tool:docker", default_checks)
        self.assertNotIn("live:plane-docker", default_checks)

        r_sandbox = subprocess.run(
            [str(DEVOS), "doctor", "--repo", str(proj), "--no-live", "--sandbox", "--json"],
            cwd=proj,
            env=self.base_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_sandbox.returncode, 0, r_sandbox.stderr)
        sandbox_checks = {c["check"] for c in json.loads(r_sandbox.stdout)["checks"]}
        self.assertIn("tool:docker", sandbox_checks)


if __name__ == "__main__":
    unittest.main()
