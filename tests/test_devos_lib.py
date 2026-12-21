"""Unit and integration tests for scripts/devos_lib.py."""

from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main()
