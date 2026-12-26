"""Unit and integration tests for scripts/devos_lib.py."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import devos_lib  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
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


class DevosLibTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.fake_home = self.tmp / "home"
        self.fake_home.mkdir()
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.fake_home),
                "XDG_STATE_HOME": str(self.tmp / "state"),
                "XDG_CONFIG_HOME": str(self.tmp / "config"),
            },
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self._tmp.cleanup()

    def test_init_creates_per_project_structure_and_compiles_templates(self) -> None:
        proj = self.tmp / "my-app"
        _init_git_repo(proj)

        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            res = devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="My App",
                test_cmd="pytest",
                lint_cmd="ruff check .",
                build_cmd="echo ok",
                playbooks=["java-spring"],
                quiet=True,
            )

        self.assertEqual(res["project"], "My App")
        self.assertFalse(res["migrated_legacy"])
        self.assertTrue((proj / ".devos" / "config.toml").is_file())
        self.assertTrue((proj / ".devos" / "plane.yaml").is_file())
        self.assertTrue((proj / ".devos" / "skills.yaml").is_file())
        self.assertTrue((proj / ".devos" / "playbooks" / "java-spring.md").is_file())
        self.assertTrue((proj / ".ai-memory.toml").is_file())
        self.assertIn("my-app--dev", res["compiled"])
        self.assertIn("my-app--dev-strong", res["compiled"])
        self.assertIn("my-app--dev-fallback", res["compiled"])

        compiled_arch = (proj / ".devos" / "templates" / "my-app--architect.md").read_text(encoding="utf-8")
        self.assertIn("## Playbooks de Stack e Arquitetura (Projeto)", compiled_arch)
        self.assertIn("java-spring", compiled_arch)
        self.assertNotIn("{{PLAYBOOKS_DIR}}", compiled_arch)

    def test_legacy_devos_toml_migration_preserves_models_and_commands(self) -> None:
        proj = self.tmp / "legacy-app"
        _init_git_repo(proj)
        (proj / ".devos.toml").write_text(
            '[plane]\nproject = "Legacy"\n\n'
            '[git]\nbase_branch = "develop"\n\n'
            '[commands]\ntest = "npm test"\n\n'
            '[models]\ndev-backend = "claude-opus-5-5-high"\n',
            encoding="utf-8",
        )

        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            res = devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                quiet=True,
            )

        self.assertTrue(res["migrated_legacy"])
        self.assertFalse((proj / ".devos.toml").exists())
        cfg = devos_lib.load_toml_file(proj / ".devos" / "config.toml")
        self.assertEqual(cfg["plane"]["project"], "Legacy")
        self.assertEqual(cfg["git"]["base_branch"], "develop")
        self.assertEqual(cfg["commands"]["test"], "npm test")
        self.assertEqual(cfg["models"]["dev-backend"], "claude-opus-5-5-high")

    def test_resolve_context_from_git_worktree_finds_main_repo_devos(self) -> None:
        proj = self.tmp / "wt-app"
        _init_git_repo(proj)
        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="WT App",
                quiet=True,
            )

        wt_dir = self.tmp / "worktrees" / "WT-1"
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        _git(proj, "worktree", "add", "-b", "feat/WT-1-test", str(wt_dir), "main")

        ctx = devos_lib.resolve_project_context(REPO_ROOT, wt_dir)
        self.assertTrue(ctx.is_project)
        self.assertTrue(ctx.has_devos_dir)
        self.assertEqual(ctx.repo_root, proj.resolve())
        self.assertEqual(ctx.plane_project, "WT App")

    def test_check_plane_gate_blocks_human_gates_terminal_states_and_doc_labels(self) -> None:
        proj = self.tmp / "gate-app"
        _init_git_repo(proj)
        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="Gate App",
                quiet=True,
            )
        ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)

        # Normal active state is not blocked
        blocked, _ = devos_lib.check_plane_gate(ctx, "In Progress")
        self.assertFalse(blocked)

        # Human gates are blocked
        blocked, msg = devos_lib.check_plane_gate(ctx, "Blocked")
        self.assertTrue(blocked)
        self.assertIn("Blocked", msg)

        blocked, _ = devos_lib.check_plane_gate(ctx, "Ready to Merge")
        self.assertTrue(blocked)

        # Terminal state (Done / Cancelled) is blocked even without explicit human_gate
        blocked, _ = devos_lib.check_plane_gate(ctx, "Done")
        self.assertTrue(blocked)
        blocked, _ = devos_lib.check_plane_gate(ctx, "Cancelled")
        self.assertTrue(blocked)

        # Document / retro label blocks even on In Progress
        blocked, msg = devos_lib.check_plane_gate(ctx, "In Progress", labels=["feature", "retro"])
        self.assertTrue(blocked)
        self.assertIn("retro", msg)

    def test_skills_resolution_and_sync(self) -> None:
        proj = self.tmp / "skills-app"
        _init_git_repo(proj)
        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="Skills App",
                quiet=True,
            )

        # Create a local skill inside .devos/skills/
        local_skill = proj / ".devos" / "skills" / "domain-check"
        local_skill.mkdir(parents=True, exist_ok=True)
        (local_skill / "SKILL.md").write_text(
            "---\nname: domain-check\ndescription: Domain checks\n---\n# Domain Check\n",
            encoding="utf-8",
        )
        # Create a user global skill in fake HOME
        user_skill = self.fake_home / ".agents" / "skills" / "tdd-demo"
        user_skill.mkdir(parents=True, exist_ok=True)
        (user_skill / "SKILL.md").write_text(
            "---\nname: tdd-demo\ndescription: TDD workflow\n---\n# TDD\n",
            encoding="utf-8",
        )

        (proj / ".devos" / "skills.yaml").write_text(
            yaml.safe_dump(
                {
                    "sync_to_repo": True,
                    "inherit_all_local": True,
                    "skills": ["tdd-demo"],
                    "optional_skills": ["nonexistent-opt"],
                    "agents": {"qa": {"remove": ["tdd-demo"]}},
                }
            ),
            encoding="utf-8",
        )

        ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)
        dev_skills, dev_missing = devos_lib.resolve_agent_skills(ctx, "dev", {})
        qa_skills, _ = devos_lib.resolve_agent_skills(ctx, "qa", {})
        self.assertEqual(dev_missing, [])
        self.assertEqual(sorted(s["id"] for s in dev_skills), ["domain-check", "tdd-demo"])
        self.assertEqual([s["id"] for s in qa_skills], ["domain-check"])

        sync_res = devos_lib.sync_repo_skills(ctx)
        self.assertEqual(sorted(sync_res["synced"]), ["domain-check", "tdd-demo"])
        self.assertTrue((proj / ".agents" / "skills" / "domain-check").is_symlink())
        self.assertTrue((proj / ".agents" / "skills" / "tdd-demo").is_symlink())

    def test_playbooks_resolution_and_agent_overrides(self) -> None:
        proj = self.tmp / "pb-app"
        _init_git_repo(proj)
        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="PB App",
                quiet=True,
            )

        local_pb = proj / ".devos" / "playbooks" / "python-fastapi.md"
        local_pb.write_text("# Playbook — Python FastAPI\n", encoding="utf-8")

        # Also enable a toolkit playbook via config.toml
        cfg = devos_lib.load_toml_file(proj / ".devos" / "config.toml")
        cfg["playbooks"] = {"enabled": ["angular"]}
        (proj / ".devos" / "config.toml").write_text(devos_lib.dump_toml(cfg), encoding="utf-8")

        ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)
        pbs, missing = devos_lib.resolve_project_playbooks(ctx)
        self.assertEqual(missing, [])
        self.assertEqual([p["id"] for p in pbs], ["python-fastapi", "angular"])
        self.assertEqual(pbs[0]["source"], "project")
        self.assertEqual(pbs[1]["source"], "toolkit")

        # Per-agent override (only)
        be_pbs, _ = devos_lib.resolve_project_playbooks(ctx, {"playbooks": {"only": ["python-fastapi"]}})
        self.assertEqual([p["id"] for p in be_pbs], ["python-fastapi"])

    def test_compute_plane_diff_create_update_delete(self) -> None:
        live = {
            "states": [
                {"id": "s1", "name": "Backlog", "group": "backlog", "color": "#111111", "description": ""},
                {"id": "s2", "name": "Obsolete", "group": "unstarted", "color": "#222222", "description": ""},
            ],
            "labels": [{"id": "l1", "name": "bug", "color": "#FF0000", "description": ""}],
            "modules": [],
            "features": {"cycles": False, "modules": False, "estimates": {"enabled": False}},
        }
        desired = {
            "states": [
                {"name": "Backlog", "group": "backlog", "color": "#94A3B8", "description": "Updated"},
                {"name": "In Progress", "group": "started", "color": "#F59E0B", "description": "Active"},
            ],
            "labels": [
                {"name": "bug", "color": "#FF0000", "description": ""},
                {"name": "feature", "color": "#3B82F6", "description": "New"},
            ],
            "modules": [{"name": "Core", "description": "Core module"}],
            "features": {"cycles": True, "modules": True, "estimates": {"enabled": True, "values": ["1", "2"]}},
        }

        plan = devos_lib.compute_plane_diff(live, desired)
        self.assertGreater(plan["summary"]["total"], 0)
        self.assertGreater(plan["summary"]["destructive"], 0)
        self.assertEqual([s["name"] for s in plan["states"]["create"]], ["In Progress"])
        self.assertEqual([s["desired"]["name"] for s in plan["states"]["update"]], ["Backlog"])
        self.assertEqual([s["name"] for s in plan["states"]["delete"]], ["Obsolete"])
        self.assertEqual([l["name"] for l in plan["labels"]["create"]], ["feature"])
        self.assertEqual([m["name"] for m in plan["modules"]["create"]], ["Core"])

    def test_run_doctor_reports_health_and_unmatched_triggers(self) -> None:
        proj = self.tmp / "doc-app"
        _init_git_repo(proj)
        with mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="Doc App",
                test_cmd="pytest",
                quiet=True,
            )

        ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)
        report = devos_lib.run_doctor(ctx, live_checks=False)
        self.assertEqual(report["summary"]["error"], 0)
        checks_by_name = {c["check"]: c for c in report["checks"]}
        self.assertEqual(checks_by_name["project:structure"]["status"], "ok")
        self.assertEqual(checks_by_name["agents:templates"]["status"], "ok")
        self.assertEqual(checks_by_name["memory:marker"]["status"], "ok")

        # Introduce an unmatched trigger to verify doctor catches it
        po_path = proj / ".devos" / "agents" / "po.yaml"
        po_data = yaml.safe_load(po_path.read_text(encoding="utf-8"))
        po_data["plane"]["triggers"].append("EstadoInexistente")
        po_path.write_text(yaml.safe_dump(po_data), encoding="utf-8")

        report2 = devos_lib.run_doctor(ctx, live_checks=False)
        checks2 = {c["check"]: c for c in report2["checks"]}
        self.assertEqual(checks2["agents:triggers"]["status"], "warn")
        self.assertIn("EstadoInexistente", checks2["agents:triggers"]["detail"])

    def test_plane_remote_config_and_instance_key(self) -> None:
        proj = self.tmp / "remote-core"
        _init_git_repo(proj)

        clean_env = {
            "DEVOS_PLANE_BASE_URL": "",
            "DEVOS_PLANE_WORKSPACE": "",
            "PLANE_BASE_URL": "",
            "PLANE_WORKSPACE": "",
        }
        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None),
        ):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="Core",
                plane_base_url="https://api.plane.so/",
                plane_workspace="org-alpha",
                quiet=True,
            )

            cfg = devos_lib.load_toml_file(proj / ".devos" / "config.toml")
            self.assertEqual(cfg["plane"]["base_url"], "https://api.plane.so")
            self.assertEqual(cfg["plane"]["workspace"], "org-alpha")
            self.assertEqual(cfg["plane"]["project"], "Core")

            ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)
            self.assertEqual(ctx.plane_base_url, "https://api.plane.so")
            self.assertEqual(ctx.plane_workspace, "org-alpha")
            self.assertEqual(ctx.effective_plane_base_url, "https://api.plane.so")
            self.assertEqual(ctx.effective_plane_workspace, "org-alpha")
            self.assertEqual(ctx.plane_instance_key, "api.plane.so__org-alpha")

            # Precedence: DEVOS_PLANE_* > .devos/config.toml > PLANE_* > ~/.plane_api
            (self.fake_home / ".plane_api").write_text(
                'base_url = "http://localhost:8080/"\nworkspace = "rc-ws"\napi_key = "rc-key"\n',
                encoding="utf-8",
            )

            # Project without base_url/workspace falls back to PLANE_* then ~/.plane_api
            proj_plain = self.tmp / "plain-app"
            _init_git_repo(proj_plain)
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj_plain,
                project_name="Plain",
                quiet=True,
            )
            ctx_plain = devos_lib.resolve_project_context(REPO_ROOT, proj_plain)
            self.assertEqual(ctx_plain.effective_plane_base_url, "http://localhost:8080")
            self.assertEqual(ctx_plain.effective_plane_workspace, "rc-ws")

            with mock.patch.dict(
                os.environ,
                {"PLANE_BASE_URL": "https://env.plane.so/", "PLANE_WORKSPACE": "env-ws"},
                clear=False,
            ):
                self.assertEqual(ctx_plain.effective_plane_base_url, "https://env.plane.so")
                self.assertEqual(ctx_plain.effective_plane_workspace, "env-ws")
                # .devos/config.toml beats PLANE_BASE_URL / PLANE_WORKSPACE and ~/.plane_api
                self.assertEqual(ctx.effective_plane_base_url, "https://api.plane.so")
                self.assertEqual(ctx.effective_plane_workspace, "org-alpha")

            with mock.patch.dict(
                os.environ,
                {
                    "DEVOS_PLANE_BASE_URL": "https://override.plane.so/",
                    "DEVOS_PLANE_WORKSPACE": "override-ws",
                    "PLANE_BASE_URL": "https://env.plane.so/",
                    "PLANE_WORKSPACE": "env-ws",
                },
                clear=False,
            ):
                # DEVOS_PLANE_* beats .devos/config.toml
                self.assertEqual(ctx.effective_plane_base_url, "https://override.plane.so")
                self.assertEqual(ctx.effective_plane_workspace, "override-ws")

            # Re-init without --base-url / --workspace preserves existing values in .devos/config.toml
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                quiet=True,
            )
            cfg_after = devos_lib.load_toml_file(proj / ".devos" / "config.toml")
            self.assertEqual(cfg_after["plane"]["base_url"], "https://api.plane.so")
            self.assertEqual(cfg_after["plane"]["workspace"], "org-alpha")
            self.assertEqual(cfg_after["plane"]["project"], "Core")

    def test_plane_tokens_isolated_per_instance_and_default_fallback(self) -> None:
        proj_a = self.tmp / "proj-org-a"
        proj_b = self.tmp / "proj-org-b"
        _init_git_repo(proj_a)
        _init_git_repo(proj_b)

        tokens_root = self.tmp / "secrets" / "plane-tokens"
        clean_env = {
            "DEVOS_PLANE_BASE_URL": "",
            "DEVOS_PLANE_WORKSPACE": "",
            "PLANE_BASE_URL": "",
            "PLANE_WORKSPACE": "",
            "PLANE_API_KEY": "",
        }

        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
            mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None),
        ):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj_a,
                project_name="OrgA",
                plane_base_url="https://api.plane.so",
                plane_workspace="org-a",
                quiet=True,
            )
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj_b,
                project_name="OrgB",
                plane_base_url="https://plane.example.com",
                plane_workspace="org-b",
                quiet=True,
            )

            # ~/.plane_api pointing to localhost:8080 + local-ws
            rc_file = self.fake_home / ".plane_api"
            rc_file.write_text(
                'base_url = "http://localhost:8080"\nworkspace = "local-ws"\napi_key = "local-rc-key"\n',
                encoding="utf-8",
            )

            # Legacy token that must NOT leak to explicit remote instances
            po_email_key = devos_lib.sanitize_email_key("po@devos.local")
            legacy_dir = tokens_root / "by-email"
            legacy_dir.mkdir(parents=True, exist_ok=True)
            (legacy_dir / f"{po_email_key}.token").write_text("legacy-po-token\n", encoding="utf-8")

            ctx_a = devos_lib.resolve_project_context(REPO_ROOT, proj_a)
            ctx_b = devos_lib.resolve_project_context(REPO_ROOT, proj_b)

            # 1. Without configured token for org-a, neither legacy nor mismatched ~/.plane_api leaks
            res_missing = devos_lib.resolve_plane_env(ctx_a, base_agent="po")
            self.assertEqual(res_missing["token_source"], "missing")
            self.assertEqual(res_missing["PLANE_API_KEY"], "")

            # 2. _default.token for org-a applies to all agents of org-a, while org-b stays missing
            inst_a_dir = tokens_root / "instances" / "api.plane.so__org-a"
            inst_a_dir.mkdir(parents=True, exist_ok=True)
            (inst_a_dir / "_default.token").write_text("tok-org-a-default\n", encoding="utf-8")

            res_a_po = devos_lib.resolve_plane_env(ctx_a, base_agent="po")
            res_a_dev = devos_lib.resolve_plane_env(ctx_a, base_agent="dev")
            res_b_po = devos_lib.resolve_plane_env(ctx_b, base_agent="po")
            self.assertEqual(res_a_po["token_source"], "scoped:default")
            self.assertEqual(res_a_po["PLANE_API_KEY"], "tok-org-a-default")
            self.assertEqual(res_a_dev["token_source"], "scoped:default")
            self.assertEqual(res_a_dev["PLANE_API_KEY"], "tok-org-a-default")
            self.assertEqual(res_b_po["token_source"], "missing")
            self.assertEqual(res_b_po["PLANE_API_KEY"], "")

            # 3. Individual token for po overrides _default.token while dev stays on scoped:default
            inst_a_email = inst_a_dir / "by-email"
            inst_a_email.mkdir(parents=True, exist_ok=True)
            (inst_a_email / f"{po_email_key}.token").write_text("tok-po-org-a\n", encoding="utf-8")

            res_a_po2 = devos_lib.resolve_plane_env(ctx_a, base_agent="po")
            res_a_dev2 = devos_lib.resolve_plane_env(ctx_a, base_agent="dev")
            self.assertEqual(res_a_po2["token_source"], "scoped:email")
            self.assertEqual(res_a_po2["PLANE_API_KEY"], "tok-po-org-a")
            self.assertEqual(res_a_dev2["token_source"], "scoped:default")
            self.assertEqual(res_a_dev2["PLANE_API_KEY"], "tok-org-a-default")

            # 4. When ~/.plane_api has the SAME base_url and workspace as org-b, plane_api fallback is accepted
            rc_file.write_text(
                'base_url = "https://plane.example.com"\nworkspace = "org-b"\napi_key = "matched-rc-key"\n',
                encoding="utf-8",
            )
            res_b_match = devos_lib.resolve_plane_env(ctx_b, base_agent="dev")
            self.assertEqual(res_b_match["token_source"], "plane_api")
            self.assertEqual(res_b_match["PLANE_API_KEY"], "matched-rc-key")

    def test_fetch_and_apply_plane_are_api_only_without_docker(self) -> None:
        proj = self.tmp / "api-only-app"
        _init_git_repo(proj)

        tokens_root = self.tmp / "secrets" / "plane-tokens"
        clean_env = {
            "DEVOS_PLANE_BASE_URL": "",
            "DEVOS_PLANE_WORKSPACE": "",
            "PLANE_BASE_URL": "",
            "PLANE_WORKSPACE": "",
            "PLANE_API_KEY": "",
        }

        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
            mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None),
        ):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="API App",
                plane_base_url="https://api.plane.so",
                plane_workspace="org-api",
                quiet=True,
            )

        # Write a deterministic .devos/plane.yaml where only features differ from live Plane
        (proj / ".devos" / "plane.yaml").write_text(
            yaml.safe_dump(
                {
                    "project": "API App",
                    "features": {"cycles": True, "modules": True, "estimates": {"enabled": True}},
                    "states": [
                        {"name": "Backlog", "group": "backlog", "color": "#94A3B8", "human_gate": False},
                    ],
                    "labels": [
                        {"name": "bug", "color": "#EF4444", "description": "Bug"},
                    ],
                    "modules": [
                        {"name": "Core", "description": "Core module"},
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)
        recorded_cmds: list[tuple[list[str], dict[str, str] | None]] = []

        def fake_run(cmd: list[str], **kwargs: object) -> mock.Mock:
            env = kwargs.get("env")
            recorded_cmds.append((list(cmd), dict(env) if isinstance(env, dict) else None))
            if cmd[:4] == ["planecli", "--no-cache", "project", "show"]:
                return mock.Mock(
                    returncode=0,
                    stdout=json.dumps(
                        {
                            "id": "p1",
                            "name": "API App",
                            "identifier": "API",
                            "cycle_view": False,
                            "module_view": False,
                            "estimate": False,
                        }
                    ),
                    stderr="",
                )
            if cmd[:4] == ["planecli", "--no-cache", "state", "ls"]:
                return mock.Mock(
                    returncode=0,
                    stdout=json.dumps(
                        [{"id": "s1", "name": "Backlog", "group": "backlog", "color": "#94A3B8", "description": ""}]
                    ),
                    stderr="",
                )
            if cmd[:4] == ["planecli", "--no-cache", "label", "ls"]:
                return mock.Mock(
                    returncode=0,
                    stdout=json.dumps(
                        [{"id": "l1", "name": "bug", "color": "#EF4444", "description": "Bug"}]
                    ),
                    stderr="",
                )
            if cmd[:4] == ["planecli", "--no-cache", "module", "ls"]:
                return mock.Mock(
                    returncode=0,
                    stdout=json.dumps([{"id": "m1", "name": "Core", "description": "Core module"}]),
                    stderr="",
                )
            raise AssertionError(f"Unexpected subprocess command: {cmd}")

        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
            mock.patch("shutil.which", return_value="/usr/bin/planecli"),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            live = devos_lib.fetch_live_plane_state("API App", ctx=ctx)
            self.assertIsNotNone(live)
            assert live is not None
            self.assertEqual(live["project"], "API App")
            self.assertGreater(len(recorded_cmds), 0)
            for cmd, env in recorded_cmds:
                self.assertEqual(cmd[0], "planecli")
                self.assertNotEqual(cmd[0], "docker")
                self.assertIsNotNone(env)
                assert env is not None
                self.assertEqual(env.get("PLANE_BASE_URL"), "https://api.plane.so")
                self.assertEqual(env.get("PLANE_WORKSPACE"), "org-api")

            recorded_cmds.clear()
            with mock.patch("sys.stdin", io.StringIO("")):
                rc_no_tty = devos_lib.apply_plane_structure(ctx, auto_yes=False)
            self.assertEqual(rc_no_tty, 0)
            for cmd, _ in recorded_cmds:
                self.assertNotEqual(cmd[0], "docker")

            recorded_cmds.clear()
            rc_yes = devos_lib.apply_plane_structure(ctx, auto_yes=True)
            self.assertEqual(rc_yes, 0)
            for cmd, _ in recorded_cmds:
                self.assertNotEqual(cmd[0], "docker")

    def test_run_doctor_api_first_and_sandbox_opt_in(self) -> None:
        proj = self.tmp / "doc-api-app"
        _init_git_repo(proj)

        tokens_root = self.tmp / "secrets" / "plane-tokens"
        clean_env = {
            "DEVOS_PLANE_BASE_URL": "",
            "DEVOS_PLANE_WORKSPACE": "",
            "PLANE_BASE_URL": "",
            "PLANE_WORKSPACE": "",
            "PLANE_API_KEY": "",
        }

        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
            mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None),
        ):
            devos_lib.init_or_migrate_project(
                devos_home=REPO_ROOT,
                repo_dir=proj,
                project_name="Doc API",
                plane_base_url="https://api.plane.so",
                plane_workspace="org-doc",
                quiet=True,
            )

        ctx = devos_lib.resolve_project_context(REPO_ROOT, proj)

        # 1. Default live_checks=False, check_sandbox=False: plane:connection present, no docker checks
        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
        ):
            rep_no_live = devos_lib.run_doctor(ctx, live_checks=False)
        checks_no_live = {c["check"]: c for c in rep_no_live["checks"]}
        self.assertIn("plane:connection", checks_no_live)
        self.assertNotIn("tool:docker", checks_no_live)
        self.assertNotIn("live:plane-docker", checks_no_live)

        # 2. live_checks=True, check_sandbox=False with mocked planecli
        planecli_envs: list[dict[str, str] | None] = []

        def fake_live_run(cmd: list[str], **kwargs: object) -> mock.Mock:
            env = kwargs.get("env")
            if cmd[0] == "planecli":
                planecli_envs.append(dict(env) if isinstance(env, dict) else None)
                if "whoami" in cmd:
                    return mock.Mock(returncode=0, stdout="po@devos.local\n", stderr="")
                if cmd[:4] == ["planecli", "--no-cache", "project", "show"]:
                    return mock.Mock(returncode=0, stdout='{"id": "p1", "name": "Doc API"}', stderr="")
            if cmd[0] == "docker":
                return mock.Mock(returncode=0, stdout="true\n", stderr="")
            return mock.Mock(returncode=1, stdout="", stderr="")

        def fake_which_no_docker(tool: str) -> str | None:
            if tool == "docker":
                return None
            if tool in ("python3", "git", "planecli"):
                return f"/usr/bin/{tool}"
            return None

        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
            mock.patch("shutil.which", side_effect=fake_which_no_docker),
            mock.patch("subprocess.run", side_effect=fake_live_run),
        ):
            rep_live = devos_lib.run_doctor(ctx, live_checks=True, check_sandbox=False)
        checks_live = {c["check"]: c for c in rep_live["checks"]}
        self.assertEqual(checks_live["live:plane-api"]["status"], "ok")
        self.assertEqual(checks_live["live:plane-project"]["status"], "ok")
        self.assertNotIn("tool:docker", checks_live)
        self.assertNotIn("live:plane-docker", checks_live)
        self.assertGreater(len(planecli_envs), 0)
        for env in planecli_envs:
            self.assertIsNotNone(env)
            assert env is not None
            self.assertEqual(env.get("PLANE_BASE_URL"), "https://api.plane.so")
            self.assertEqual(env.get("PLANE_WORKSPACE"), "org-doc")

        # 3. live_checks=True, check_sandbox=True with mocked docker
        def fake_which_with_docker(tool: str) -> str | None:
            if tool in ("python3", "git", "planecli", "docker"):
                return f"/usr/bin/{tool}"
            return None

        with (
            mock.patch.dict(os.environ, clean_env, clear=False),
            mock.patch.object(devos_lib, "_plane_tokens_base_dir", return_value=tokens_root),
            mock.patch("shutil.which", side_effect=fake_which_with_docker),
            mock.patch("subprocess.run", side_effect=fake_live_run),
        ):
            rep_sb = devos_lib.run_doctor(ctx, live_checks=True, check_sandbox=True)
        checks_sb = {c["check"]: c for c in rep_sb["checks"]}
        self.assertEqual(checks_sb["tool:docker"]["status"], "ok")
        self.assertEqual(checks_sb["live:plane-docker"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
