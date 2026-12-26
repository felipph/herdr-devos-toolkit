"""Unit tests for scripts/tracker_adapter.py and scripts/docs_adapter.py."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import docs_adapter  # noqa: E402
import tracker_adapter  # noqa: E402


@dataclass
class _DummyCtx:
    devos_home: Path
    repo_root: Path | None = None
    devos_dir: Path | None = None
    config: dict[str, Any] = field(default_factory=dict)
    tracker_project: str = ""
    plane_tokens_base_dir: Path | None = None


class TrackerAdapterTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.fake_home = self.tmp / "home"
        self.fake_home.mkdir()
        self.tokens_dir = self.tmp / "secrets" / "plane-tokens"
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.fake_home),
                "XDG_STATE_HOME": str(self.tmp / "state"),
                "XDG_CONFIG_HOME": str(self.tmp / "config"),
                "XDG_DATA_HOME": str(self.tmp / "data"),
                "DEVOS_TRACKER_BASE_URL": "",
                "DEVOS_TRACKER_WORKSPACE": "",
                "DEVOS_PLANE_BASE_URL": "",
                "DEVOS_PLANE_WORKSPACE": "",
                "PLANE_BASE_URL": "",
                "PLANE_WORKSPACE": "",
                "PLANE_API_KEY": "",
            },
            clear=False,
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self._tmp.cleanup()

    def _ctx(self, base_url: str = "https://api.plane.so", workspace: str = "org-alpha", project: str = "HRD") -> _DummyCtx:
        return _DummyCtx(
            devos_home=self.tmp / "devos_home",
            repo_root=self.tmp / "repo",
            devos_dir=self.tmp / "repo" / ".devos",
            config={"tracker": {"provider": "plane", "base_url": base_url, "workspace": workspace, "project": project}},
            tracker_project=project,
            plane_tokens_base_dir=self.tokens_dir,
        )

    def test_resolve_env_strict_instance_isolation_and_precedence(self) -> None:
        ctx_a = self._ctx("https://api.plane.so", "org-a", "PA")
        ctx_b = self._ctx("https://plane.example.com", "org-b", "PB")

        # Legacy unscoped files must NEVER be read
        legacy_by_email = self.tokens_dir / "by-email"
        legacy_by_email.mkdir(parents=True)
        (legacy_by_email / "dev_devos.local.token").write_text("legacy-email-tok\n", encoding="utf-8")
        (self.tokens_dir / "dev.token").write_text("legacy-agent-tok\n", encoding="utf-8")
        (self.tokens_dir / "_default.token").write_text("legacy-default-tok\n", encoding="utf-8")

        # Mismatched ~/.plane_api (pointing to localhost:8080 / other-ws) must NOT leak
        (self.fake_home / ".plane_api").write_text(
            'base_url = "http://localhost:8080"\nworkspace = "other-ws"\napi_key = "rc-other-tok"\n',
            encoding="utf-8",
        )

        ad_a = tracker_adapter.PlaneTrackerAdapter(
            ctx_a,
            infer_email_fn=lambda _ag, base: (base or "dev", "dev@devos.local"),
        )
        ad_b = tracker_adapter.PlaneTrackerAdapter(
            ctx_b,
            infer_email_fn=lambda _ag, base: (base or "dev", "dev@devos.local"),
        )

        # 1. No scoped token -> missing (no legacy, no mismatched ~/.plane_api)
        res_miss = ad_a.resolve_env(agent_name="dev")
        self.assertEqual(res_miss["token_source"], "missing")
        self.assertEqual(res_miss["PLANE_API_KEY"], "")
        self.assertEqual(res_miss["instance_key"], "api.plane.so__org-a")

        # 2. Instance _default.token applies to org-a, NOT org-b
        inst_a = self.tokens_dir / "instances" / "api.plane.so__org-a"
        inst_a.mkdir(parents=True)
        (inst_a / "_default.token").write_text("tok-a-default\n", encoding="utf-8")

        res_a_def = ad_a.resolve_env(agent_name="dev")
        self.assertEqual(res_a_def["token_source"], "scoped:default")
        self.assertEqual(res_a_def["PLANE_API_KEY"], "tok-a-default")
        self.assertEqual(ad_b.resolve_env(agent_name="dev")["token_source"], "missing")

        # 3. <agent>.token beats _default.token
        (inst_a / "dev.token").write_text("tok-a-agent\n", encoding="utf-8")
        res_a_ag = ad_a.resolve_env(agent_name="dev")
        self.assertEqual(res_a_ag["token_source"], "scoped:agent")
        self.assertEqual(res_a_ag["PLANE_API_KEY"], "tok-a-agent")

        # 4. by-email/<email>.token beats <agent>.token
        (inst_a / "by-email").mkdir(parents=True)
        email_key = tracker_adapter.sanitize_email_key("dev@devos.local")
        (inst_a / "by-email" / f"{email_key}.token").write_text("tok-a-email\n", encoding="utf-8")
        res_a_em = ad_a.resolve_env(agent_name="dev")
        self.assertEqual(res_a_em["token_source"], "scoped:email")
        self.assertEqual(res_a_em["PLANE_API_KEY"], "tok-a-email")

        # 5. ~/.plane_api IS accepted only when base_url + workspace match
        (self.fake_home / ".plane_api").write_text(
            'base_url = "https://plane.example.com/"\nworkspace = "org-b"\napi_key = "rc-matched"\n',
            encoding="utf-8",
        )
        res_b_rc = ad_b.resolve_env(agent_name="dev")
        self.assertEqual(res_b_rc["token_source"], "plane_api")
        self.assertEqual(res_b_rc["PLANE_API_KEY"], "rc-matched")

    def test_set_token_and_remove_token_permissions_and_cleanup(self) -> None:
        ctx = self._ctx("https://api.plane.so", "org-perms", "PRM")
        ad = tracker_adapter.PlaneTrackerAdapter(
            ctx,
            infer_email_fn=lambda _ag, base: (base, f"{base}@devos.local" if base == "po" else ""),
        )

        # set_token with inferred email -> by-email + 0o600/0o700
        tok_po, inst_key = ad.set_token(token="secret-po", agent="po")
        self.assertEqual(inst_key, "api.plane.so__org-perms")
        self.assertTrue(tok_po.is_file())
        self.assertEqual(tok_po.read_text(encoding="utf-8").strip(), "secret-po")
        self.assertEqual(stat.S_IMODE(tok_po.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(tok_po.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(tok_po.parent.parent.stat().st_mode), 0o700)

        # set_token without email -> <agent>.token
        tok_custom, _ = ad.set_token(token="secret-custom", agent="custom")
        self.assertEqual(tok_custom.name, "custom.token")
        self.assertEqual(stat.S_IMODE(tok_custom.stat().st_mode), 0o600)

        # set_token --default -> _default.token
        tok_def, _ = ad.set_token(token="secret-default", is_default=True)
        self.assertEqual(tok_def.name, "_default.token")
        self.assertEqual(stat.S_IMODE(tok_def.stat().st_mode), 0o600)

        # remove_token removes created tokens
        removed_po, _ = ad.remove_token(agent="po")
        self.assertEqual(removed_po, [tok_po])
        self.assertFalse(tok_po.exists())

        removed_custom, _ = ad.remove_token(agent="custom")
        self.assertEqual(removed_custom, [tok_custom])
        self.assertFalse(tok_custom.exists())

        removed_def, _ = ad.remove_token(is_default=True)
        self.assertEqual(removed_def, [tok_def])
        self.assertFalse(tok_def.exists())

    def test_resolve_state_by_group_prefers_done_and_preferred_name(self) -> None:
        ad = tracker_adapter.PlaneTrackerAdapter(self._ctx())
        states = [
            {"name": "Shipped", "group": "completed"},
            {"name": "Done", "group": "completed"},
            {"name": "In Progress", "group": "started"},
            {"name": "QA / Review", "group": "started"},
        ]
        # completed prefers "Done" over earlier states in the same group
        self.assertEqual(ad.resolve_state_by_group("completed", live_states=states), "Done")
        # preferred_name wins when present
        self.assertEqual(
            ad.resolve_state_by_group("started", live_states=states, preferred_name="QA / Review"),
            "QA / Review",
        )
        # falls back to first in group when no preferred match
        self.assertEqual(ad.resolve_state_by_group("started", live_states=states), "In Progress")
        # returns None when group has no states
        self.assertIsNone(ad.resolve_state_by_group("triage", live_states=states))

    def test_get_issue_resolves_state_uuid_and_returns_issue(self) -> None:
        ad = tracker_adapter.PlaneTrackerAdapter(self._ctx(project="HRD"))
        state_uuid = "12345678-1234-5678-1234-567812345678"
        calls: list[list[str]] = []

        def fake_run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls.append(list(args))
            if args[:3] == ["--no-cache", "wi", "show"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "id": "wi-uuid",
                            "name": "Implement adapter tests",
                            "state": state_uuid,
                            "labels": ["chore", "tests"],
                            "project": "HRD",
                            "url": "https://api.plane.so/org-alpha/projects/HRD/issues/wi-uuid",
                            "description_stripped": "Cover all methods",
                        }
                    ),
                    "",
                )
            if args[:3] == ["--no-cache", "state", "ls"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps([{"id": state_uuid, "name": "In Progress", "group": "started"}]),
                    "",
                )
            raise AssertionError(f"Unexpected _run args: {args}")

        with mock.patch.object(ad, "_run", side_effect=fake_run):
            issue = ad.get_issue("HRD-10")

        self.assertIsNotNone(issue)
        assert issue is not None
        self.assertIsInstance(issue, tracker_adapter.Issue)
        self.assertEqual(issue.id, "HRD-10")
        self.assertEqual(issue.title, "Implement adapter tests")
        self.assertEqual(issue.state, "In Progress")
        self.assertEqual(issue.state_group, "started")
        self.assertEqual(issue.labels, ["chore", "tests"])
        self.assertEqual(issue.project, "HRD")
        self.assertEqual(len(calls), 2)

    def test_list_issues_with_state_filter(self) -> None:
        ad = tracker_adapter.PlaneTrackerAdapter(self._ctx(project="HRD"))
        captured_args: list[list[str]] = []

        def fake_run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            captured_args.append(list(args))
            return subprocess.CompletedProcess(
                args,
                0,
                json.dumps(
                    {
                        "results": [
                            {
                                "identifier": "HRD-1",
                                "name": "First issue",
                                "state_detail": {"name": "In Progress", "group": "started"},
                                "label_details": [{"name": "feature"}],
                            },
                            {
                                "sequence_id_display": "HRD-2",
                                "name": "Second issue",
                                "state_detail": {"name": "In Progress", "group": "started"},
                            },
                        ]
                    }
                ),
                "",
            )

        with mock.patch.object(ad, "_run", side_effect=fake_run):
            issues = ad.list_issues(state="In Progress")

        self.assertEqual(
            captured_args,
            [["--no-cache", "wi", "ls", "-p", "HRD", "--state", "In Progress", "--json"]],
        )
        self.assertEqual([i.id for i in issues], ["HRD-1", "HRD-2"])
        self.assertEqual(issues[0].state, "In Progress")
        self.assertEqual(issues[0].labels, ["feature"])

    def test_fetch_live_structure_is_api_first_without_docker(self) -> None:
        ad = tracker_adapter.PlaneTrackerAdapter(self._ctx(project="HRD"))
        calls: list[list[str]] = []

        def fake_run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls.append(list(args))
            if args[:3] == ["--no-cache", "project", "show"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "id": "proj-1",
                            "name": "HRD",
                            "identifier": "HRD",
                            "cycle_view": True,
                            "module_view": False,
                            "estimate": True,
                        }
                    ),
                    "",
                )
            if args[:3] == ["--no-cache", "state", "ls"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        [
                            {"id": "s2", "name": "Done", "group": "completed", "color": "22c55e", "sequence": 2},
                            {"id": "s1", "name": "Backlog", "group": "backlog", "color": "#94a3b8", "sequence": 1},
                        ]
                    ),
                    "",
                )
            if args[:3] == ["--no-cache", "label", "ls"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps([{"id": "l1", "name": "bug", "color": "#ef4444", "description": "Bug"}]),
                    "",
                )
            if args[:3] == ["--no-cache", "module", "ls"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps([{"id": "m1", "name": "Core", "description": "Core mod"}]),
                    "",
                )
            raise AssertionError(f"Unexpected _run args: {args}")

        with (
            mock.patch.object(tracker_adapter.shutil, "which", side_effect=lambda b: "/usr/bin/planecli" if b == "planecli" else None),
            mock.patch.object(ad, "_run", side_effect=fake_run),
            mock.patch.object(tracker_adapter.subprocess, "run", side_effect=AssertionError("docker/subprocess must not run directly")),
        ):
            live = ad.fetch_live_structure()

        self.assertIsNotNone(live)
        assert live is not None
        self.assertEqual(live["project"], "HRD")
        self.assertEqual([s["name"] for s in live["states"]], ["Backlog", "Done"])
        self.assertEqual(live["states"][1]["color"], "#22C55E")
        self.assertEqual(live["labels"][0]["name"], "bug")
        self.assertEqual(live["modules"][0]["name"], "Core")
        self.assertEqual(live["features"], {"cycles": True, "modules": False, "estimates": {"enabled": True}})
        self.assertEqual(len(calls), 4)

    def test_capabilities_and_protocol_hints(self) -> None:
        ad = tracker_adapter.PlaneTrackerAdapter(self._ctx())
        caps = ad.capabilities()
        self.assertIsInstance(caps, tracker_adapter.TrackerCapabilities)
        self.assertTrue(caps.states_crud)
        self.assertTrue(caps.labels_crud)
        self.assertTrue(caps.modules_crud)
        self.assertTrue(caps.cycles)
        self.assertFalse(caps.project_features_write)

        hints = ad.protocol_hints()
        self.assertIn("planecli --no-cache wi show", hints)
        self.assertIn("planecli wi update", hints)

    def test_get_tracker_adapter_factory(self) -> None:
        ctx = self._ctx()
        self.assertIsInstance(tracker_adapter.get_tracker_adapter(ctx), tracker_adapter.PlaneTrackerAdapter)

        for planned in ("github", "jira"):
            with self.assertRaises(NotImplementedError):
                tracker_adapter.get_tracker_adapter(ctx, provider_override=planned)

        with self.assertRaises(ValueError):
            tracker_adapter.get_tracker_adapter(ctx, provider_override="linear")


class DocsAdapterTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _ctx(self, docs_cfg: dict[str, Any] | None = None, tracker_cfg: dict[str, Any] | None = None) -> _DummyCtx:
        return _DummyCtx(
            devos_home=self.tmp / "devos_home",
            repo_root=self.repo,
            devos_dir=self.repo / ".devos",
            config={
                "tracker": tracker_cfg or {"provider": "plane", "base_url": "https://api.plane.so", "workspace": "ws", "project": "DOC"},
                "docs": docs_cfg or {"provider": "repo-markdown", "dir": "docs"},
            },
            tracker_project="DOC",
            plane_tokens_base_dir=self.tmp / "secrets" / "plane-tokens",
        )

    def test_repo_markdown_publish_read_and_list_docs(self) -> None:
        ctx = self._ctx(docs_cfg={"provider": "repo-markdown", "dir": "engineering-docs"})
        ad = docs_adapter.get_docs_adapter(ctx)
        self.assertIsInstance(ad, docs_adapter.RepoMarkdownDocsAdapter)

        rfc = ad.publish(
            title="Modular Architecture",
            content="# Modular Architecture\n\nDetails here.",
            kind="rfc",
            issue_id="HRD-42",
        )
        adr = ad.publish(
            title="Use YAML Schemas",
            content="# ADR\n\nUse Draft-07.",
            kind="adr",
        )

        self.assertEqual(rfc.kind, "rfc")
        self.assertEqual(rfc.issue_id, "HRD-42")
        self.assertTrue(rfc.id.startswith("hrd-42-"))
        self.assertEqual(rfc.path_or_url, f"engineering-docs/rfcs/{rfc.id}.md")
        rfc_file = self.repo / rfc.path_or_url
        self.assertTrue(rfc_file.is_file())
        raw_rfc = rfc_file.read_text(encoding="utf-8")
        self.assertTrue(raw_rfc.startswith("---\n"))
        self.assertIn('"HRD-42"', raw_rfc)
        self.assertIn('"rfc"', raw_rfc)

        # Read by slug id and by relative path
        self.assertEqual(ad.read(rfc.id), raw_rfc)
        self.assertEqual(ad.read(rfc.path_or_url), raw_rfc)
        self.assertIsNone(ad.read("nonexistent-doc"))

        all_docs = ad.list_docs()
        self.assertEqual(len(all_docs), 2)
        rfcs_only = ad.list_docs(kind="rfc")
        self.assertEqual([d.id for d in rfcs_only], [rfc.id])
        adrs_only = ad.list_docs(kind="adr")
        self.assertEqual([d.id for d in adrs_only], [adr.id])

    def test_plane_pages_publish_success_fallback_and_strict_error(self) -> None:
        # 1. Success via mocked planecli
        ctx_ok = self._ctx(docs_cfg={"provider": "plane-pages", "dir": "docs", "fallback_to_markdown": True})
        ad_ok = docs_adapter.get_docs_adapter(ctx_ok)
        self.assertIsInstance(ad_ok, docs_adapter.PlanePagesDocsAdapter)

        with (
            mock.patch.object(docs_adapter.shutil, "which", return_value="/usr/bin/planecli"),
            mock.patch.object(
                docs_adapter.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    ["planecli"],
                    0,
                    json.dumps({"id": "pg-99", "url": "https://api.plane.so/ws/pages/pg-99", "updated_at": "2026-12-26T10:00:00Z"}),
                    "",
                ),
            ),
        ):
            rec = ad_ok.publish(title="Sprint 1 Spec", content="Spec body", kind="spec", issue_id="DOC-7")

        self.assertEqual(rec.provider, "plane-pages")
        self.assertEqual(rec.id, "pg-99")
        self.assertEqual(rec.path_or_url, "https://api.plane.so/ws/pages/pg-99")
        self.assertEqual(rec.kind, "spec")

        # 2. Failure with fallback_to_markdown=True -> falls back to repo-markdown
        with (
            mock.patch.object(docs_adapter.shutil, "which", return_value="/usr/bin/planecli"),
            mock.patch.object(
                docs_adapter.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(["planecli"], 1, "", "API unavailable"),
            ),
        ):
            rec_fb = ad_ok.publish(title="Fallback RFC", content="Fallback body", kind="rfc", issue_id="DOC-8")

        self.assertEqual(rec_fb.provider, "repo-markdown")
        self.assertTrue((self.repo / rec_fb.path_or_url).is_file())

        # 3. Failure with fallback_to_markdown=False -> raises RuntimeError
        ctx_strict = self._ctx(docs_cfg={"provider": "plane-pages", "dir": "docs", "fallback_to_markdown": False})
        ad_strict = docs_adapter.get_docs_adapter(ctx_strict)
        with (
            mock.patch.object(docs_adapter.shutil, "which", return_value="/usr/bin/planecli"),
            mock.patch.object(
                docs_adapter.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(["planecli"], 1, "", "API unavailable"),
            ),
            self.assertRaises(RuntimeError),
        ):
            ad_strict.publish(title="Strict RFC", content="Should fail", kind="rfc")

    def test_get_docs_adapter_factory(self) -> None:
        ctx = self._ctx()
        with self.assertRaises(NotImplementedError):
            docs_adapter.get_docs_adapter(ctx, provider_override="confluence")
        with self.assertRaises(ValueError):
            docs_adapter.get_docs_adapter(ctx, provider_override="notion")


if __name__ == "__main__":
    unittest.main()
