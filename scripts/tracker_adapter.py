#!/usr/bin/env python3
"""Tracker adapter layer for herdr-dev-os (Phase 2).

Provider-agnostic interface (``TrackerAdapter``) plus the Plane implementation
(``PlaneTrackerAdapter``) that talks to the remote tracker 100% via ``planecli``
(no Docker). ``ctx`` is duck-typed (``ProjectContext`` from ``devos_lib.py``) to
avoid a circular import.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

GROUP_ORDER = {
    "triage": 0,
    "backlog": 1,
    "unstarted": 2,
    "started": 3,
    "completed": 4,
    "cancelled": 5,
}

_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def sanitize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")
    return slug or "project"


def sanitize_email_key(email: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "_", str(email or "").strip().lower()).strip("_") or "agent"


def norm_color(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if not s.startswith("#") and re.match(r"^[0-9a-fA-F]{6}$", s):
        s = "#" + s
    return s.upper()


def read_plane_api_rc() -> dict[str, str]:
    """Read ~/.plane_api key=value settings (base_url, workspace, api_key)."""
    rc_path = Path.home() / ".plane_api"
    if not rc_path.is_file():
        return {}
    out: dict[str, str] = {}
    try:
        for raw_line in rc_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            if key not in ("base_url", "workspace", "api_key"):
                continue
            val = v.strip()
            if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                val = val[1:-1].strip()
            if key == "base_url":
                val = val.rstrip("/")
            if val:
                out[key] = val
    except OSError:
        return {}
    return out


def compute_instance_key(base_url: str, workspace: str) -> str:
    """Filesystem-safe instance key: ``<host[:port]>__<workspace>`` or whichever is present."""
    raw_url = str(base_url or "").strip().lower()
    raw_url = re.sub(r"^https?://", "", raw_url).rstrip("/")
    host_slug = re.sub(r"[^a-z0-9._-]+", "-", raw_url).strip("-") if raw_url else ""
    ws_raw = str(workspace or "").strip()
    ws_slug = sanitize_slug(ws_raw) if ws_raw else ""
    if host_slug and ws_slug:
        return f"{host_slug}__{ws_slug}"
    return host_slug or ws_slug or "default"


def _plane_tokens_base_dir(ctx: Any) -> Path:
    """Base directory for Plane tokens (overridable per ctx attribute or by tests)."""
    for attr in ("plane_tokens_base_dir", "tokens_base_dir"):
        override = getattr(ctx, attr, None)
        if override:
            return Path(override)
    return Path(ctx.devos_home) / "secrets" / "plane-tokens"


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _read_token_file(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _ctx_config(ctx: Any) -> dict[str, Any]:
    cfg = getattr(ctx, "config", None)
    return cfg if isinstance(cfg, dict) else {}


def _tracker_config(ctx: Any) -> dict[str, Any]:
    cfg = _ctx_config(ctx)
    for key in ("tracker", "plane"):
        val = cfg.get(key)
        if isinstance(val, dict) and val:
            return val
    return {}


def _ctx_tracker_project(ctx: Any) -> str:
    """Tolerant project lookup: tracker_project > plane_project > config."""
    for attr in ("tracker_project", "plane_project"):
        try:
            val = str(getattr(ctx, attr, "") or "").strip()
        except Exception:
            val = ""
        if val:
            return val
    return str(_tracker_config(ctx).get("project") or "").strip()


def _first_nonempty(*candidates: Any, rstrip_slash: bool = False) -> str:
    for cand in candidates:
        val = str(cand or "").strip()
        if rstrip_slash:
            val = val.rstrip("/")
        if val:
            return val
    return ""


def _json_list(stdout: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(stdout)
    except Exception:
        return []
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        data = data["results"]
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


def _msg(proc: subprocess.CompletedProcess[str], limit: int = 200) -> str:
    return ((proc.stderr or "").strip() or (proc.stdout or "").strip())[:limit]


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class TrackerCapabilities:
    states_crud: bool = False
    labels_crud: bool = False
    modules_crud: bool = False
    cycles: bool = False
    project_features_write: bool = False
    native_pr_links: bool = False
    custom_fields: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Issue:
    id: str
    title: str
    state: str
    state_group: str = ""
    labels: list[str] = field(default_factory=list)
    project: str = ""
    url: str = ""
    description: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_raw: bool = False) -> dict[str, Any]:
        out = asdict(self)
        if not include_raw:
            out.pop("raw", None)
        return out


@dataclass
class AuthCheckResult:
    ok: bool
    status: str  # "ok" | "erro" | "sem token"
    detail: str
    identity: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Abstract interface
# ---------------------------------------------------------------------------


class TrackerAdapter(ABC):
    provider: str = ""

    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx

    @abstractmethod
    def capabilities(self) -> TrackerCapabilities: ...

    @abstractmethod
    def connection_info(self) -> dict[str, Any]: ...

    @abstractmethod
    def resolve_env(
        self,
        *,
        agent_name: str = "",
        base_agent: str = "",
        email: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
        infer_email_fn: Callable[[str, str], tuple[str, str]] | None = None,
    ) -> dict[str, Any]: ...

    @abstractmethod
    def build_cli_env(
        self,
        *,
        api_key: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
        agent_name: str = "",
        base_agent: str = "",
        email: str = "",
    ) -> dict[str, str]: ...

    @abstractmethod
    def check_auth(
        self,
        *,
        api_key: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
    ) -> AuthCheckResult: ...

    @abstractmethod
    def check_project(self, project_override: str = "") -> tuple[bool, str]: ...

    @abstractmethod
    def get_issue(self, issue_id: str) -> Issue | None: ...

    @abstractmethod
    def list_issues(self, *, project_override: str = "", state: str = "") -> list[Issue]: ...

    @abstractmethod
    def update_issue_state(
        self, issue_id: str, state_name: str, *, project_override: str = ""
    ) -> tuple[bool, str]: ...

    @abstractmethod
    def add_comment(self, issue_id: str, body: str) -> tuple[bool, str]: ...

    @abstractmethod
    def resolve_state_by_group(
        self,
        group: str,
        *,
        spec: dict[str, Any] | None = None,
        live_states: list[dict[str, Any]] | None = None,
        preferred_name: str = "",
    ) -> str | None: ...

    @abstractmethod
    def fetch_live_structure(self, project_override: str = "") -> dict[str, Any] | None: ...

    # Declarative structure sync ------------------------------------------------
    @abstractmethod
    def create_state(self, project: str, state: dict[str, Any]) -> tuple[bool, str]: ...

    @abstractmethod
    def update_state(
        self,
        project: str,
        live: dict[str, Any],
        desired: dict[str, Any],
        changes: dict[str, tuple[str, str]],
    ) -> tuple[bool, str]: ...

    @abstractmethod
    def delete_state(self, project: str, live: dict[str, Any]) -> tuple[bool, str]: ...

    @abstractmethod
    def create_label(self, project: str, label: dict[str, Any]) -> tuple[bool, str]: ...

    @abstractmethod
    def update_label(
        self,
        project: str,
        live: dict[str, Any],
        desired: dict[str, Any],
        changes: dict[str, tuple[str, str]],
    ) -> tuple[bool, str]: ...

    @abstractmethod
    def delete_label(self, project: str, live: dict[str, Any]) -> tuple[bool, str]: ...

    @abstractmethod
    def create_module(self, project: str, module: dict[str, Any]) -> tuple[bool, str]: ...

    @abstractmethod
    def update_module(
        self,
        project: str,
        live: dict[str, Any],
        desired: dict[str, Any],
        changes: dict[str, tuple[str, str]],
    ) -> tuple[bool, str]: ...

    @abstractmethod
    def delete_module(self, project: str, live: dict[str, Any]) -> tuple[bool, str]: ...

    # Remote token management ---------------------------------------------------
    @abstractmethod
    def set_token(
        self,
        *,
        token: str,
        is_default: bool = False,
        agent: str = "",
        email: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
    ) -> tuple[Path, str]: ...

    @abstractmethod
    def remove_token(
        self,
        *,
        is_default: bool = False,
        agent: str = "",
        email: str = "",
        inferred_email: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
    ) -> tuple[list[Path], str]: ...

    @abstractmethod
    def protocol_hints(self) -> str: ...


# ---------------------------------------------------------------------------
# Plane implementation
# ---------------------------------------------------------------------------


class PlaneTrackerAdapter(TrackerAdapter):
    provider = "plane"

    def __init__(
        self,
        ctx: Any,
        infer_email_fn: Callable[[str, str], tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(ctx)
        self.infer_email_fn = infer_email_fn

    # -- config ---------------------------------------------------------------
    @property
    def config(self) -> dict[str, Any]:
        return _tracker_config(self.ctx)

    @property
    def project(self) -> str:
        return _ctx_tracker_project(self.ctx)

    def tokens_base_dir(self) -> Path:
        return _plane_tokens_base_dir(self.ctx)

    def _explicit_base_url(self) -> str:
        return str(self.config.get("base_url") or "").strip().rstrip("/")

    def _explicit_workspace(self) -> str:
        return str(self.config.get("workspace") or "").strip()

    def effective_base_url(self, override: str = "") -> str:
        return _first_nonempty(
            override,
            os.environ.get("DEVOS_TRACKER_BASE_URL"),
            os.environ.get("DEVOS_PLANE_BASE_URL"),
            self.config.get("base_url"),
            os.environ.get("PLANE_BASE_URL"),
            read_plane_api_rc().get("base_url"),
            rstrip_slash=True,
        )

    def effective_workspace(self, override: str = "") -> str:
        return _first_nonempty(
            override,
            os.environ.get("DEVOS_TRACKER_WORKSPACE"),
            os.environ.get("DEVOS_PLANE_WORKSPACE"),
            self.config.get("workspace"),
            os.environ.get("PLANE_WORKSPACE"),
            read_plane_api_rc().get("workspace"),
        )

    def capabilities(self) -> TrackerCapabilities:
        return TrackerCapabilities(
            states_crud=True,
            labels_crud=True,
            modules_crud=True,
            cycles=True,
            project_features_write=False,
            native_pr_links=False,
            custom_fields=False,
        )

    def connection_info(self) -> dict[str, Any]:
        base_url = self.effective_base_url()
        workspace = self.effective_workspace()
        return {
            "provider": self.provider,
            "base_url": base_url,
            "workspace": workspace,
            "project": self.project,
            "instance_key": compute_instance_key(base_url, workspace),
        }

    # -- credentials ----------------------------------------------------------
    def _infer_email(
        self,
        agent_name: str,
        base_agent: str,
        infer_email_fn: Callable[[str, str], tuple[str, str]] | None,
    ) -> tuple[str, str]:
        fn = infer_email_fn or self.infer_email_fn
        if fn is None:
            return (base_agent or agent_name).strip(), ""
        try:
            resolved, email = fn(agent_name, base_agent)
        except Exception:
            return (base_agent or agent_name).strip(), ""
        return str(resolved or "").strip(), str(email or "").strip()

    def resolve_env(
        self,
        *,
        agent_name: str = "",
        base_agent: str = "",
        email: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
        infer_email_fn: Callable[[str, str], tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        base_url = self.effective_base_url(base_url_override)
        workspace = self.effective_workspace(workspace_override)
        instance_key = compute_instance_key(base_url, workspace)

        resolved_agent = (base_agent or agent_name).strip()
        email = (email or "").strip()
        if (agent_name.strip() or base_agent.strip()) and not email:
            inferred_agent, inferred_email = self._infer_email(agent_name, base_agent, infer_email_fn)
            if inferred_agent:
                resolved_agent = inferred_agent
            email = inferred_email

        # Zero legacy: only instance-scoped token files are ever consulted.
        instance_dir = self.tokens_base_dir() / "instances" / instance_key
        email_key = sanitize_email_key(email) if email else ""

        candidates: list[tuple[Path, str]] = []
        if email_key:
            candidates.append((instance_dir / "by-email" / f"{email_key}.token", "scoped:email"))
        if resolved_agent:
            candidates.append((instance_dir / f"{resolved_agent}.token", "scoped:agent"))
        candidates.append((instance_dir / "_default.token", "scoped:default"))

        api_key = ""
        token_source = "missing"
        token_file = ""
        for path, src in candidates:
            tok = _read_token_file(path)
            if tok:
                api_key, token_source, token_file = tok, src, str(path)
                break

        if not api_key:
            env_key = str(os.environ.get("PLANE_API_KEY") or "").strip()
            if env_key:
                api_key, token_source = env_key, "env"
            else:
                rc = read_plane_api_rc()
                rc_key = rc.get("api_key", "")
                if rc_key:
                    rc_url = rc.get("base_url", "").strip().rstrip("/")
                    rc_ws = rc.get("workspace", "").strip()
                    url_ok = (not base_url) or (not rc_url) or (rc_url.lower() == base_url.lower())
                    ws_ok = (not workspace) or (not rc_ws) or (rc_ws.lower() == workspace.lower())
                    if url_ok and ws_ok:
                        api_key = rc_key
                        token_source = "plane_api"
                        token_file = str(Path.home() / ".plane_api")

        env = {
            "PLANE_BASE_URL": base_url,
            "PLANE_WORKSPACE": workspace,
            "PLANE_API_KEY": api_key,
        }
        return {
            "provider": self.provider,
            "env": dict(env),
            "instance_key": instance_key,
            "token_source": token_source,
            "token_file": token_file,
            **env,
        }

    def build_cli_env(
        self,
        *,
        api_key: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
        agent_name: str = "",
        base_agent: str = "",
        email: str = "",
    ) -> dict[str, str]:
        env = os.environ.copy()
        resolved = self.resolve_env(
            agent_name=agent_name,
            base_agent=base_agent,
            email=email,
            base_url_override=base_url_override,
            workspace_override=workspace_override,
        )
        if resolved["PLANE_BASE_URL"]:
            env["PLANE_BASE_URL"] = resolved["PLANE_BASE_URL"]
        if resolved["PLANE_WORKSPACE"]:
            env["PLANE_WORKSPACE"] = resolved["PLANE_WORKSPACE"]
        effective_key = api_key.strip() or resolved["PLANE_API_KEY"]
        if effective_key:
            env["PLANE_API_KEY"] = effective_key
        return env

    # -- subprocess helpers ---------------------------------------------------
    def _run(
        self,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if not shutil.which("planecli"):
            return subprocess.CompletedProcess(args, 127, "", "planecli não encontrado no PATH")
        try:
            return subprocess.run(
                ["planecli", *args],
                capture_output=True,
                text=True,
                check=False,
                env=env if env is not None else self.build_cli_env(),
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 124, "", "timeout ao executar planecli")
        except OSError as exc:
            return subprocess.CompletedProcess(args, 126, "", str(exc))

    def _run_ok(self, args: list[str], env: dict[str, str] | None = None) -> tuple[bool, str]:
        r = self._run(args, env=env)
        if r.returncode == 0:
            return True, (r.stdout or "").strip()[:200]
        return False, _msg(r, 160) or f"planecli retornou {r.returncode}"

    # -- auth / project -------------------------------------------------------
    def check_auth(
        self,
        *,
        api_key: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
    ) -> AuthCheckResult:
        env = self.build_cli_env(
            api_key=api_key,
            base_url_override=base_url_override,
            workspace_override=workspace_override,
        )
        if not api_key.strip() and not env.get("PLANE_API_KEY"):
            return AuthCheckResult(False, "sem token", "-")
        if not shutil.which("planecli"):
            return AuthCheckResult(False, "erro", "planecli não encontrado no PATH")
        r = self._run(["--no-cache", "whoami"], env=env, timeout=8)
        if r.returncode == 0:
            who = ((r.stdout or "").strip().splitlines() or ["autenticado"])[0]
            return AuthCheckResult(True, "ok", who, identity=who)
        lines = _msg(r, 400).splitlines()
        return AuthCheckResult(False, "erro", (lines[0] if lines else "falha na autenticação")[:120])

    def check_project(self, project_override: str = "") -> tuple[bool, str]:
        project = (project_override or self.project).strip()
        if not project:
            return False, "projeto do tracker não configurado"
        r = self._run(["--no-cache", "project", "show", project, "--json"])
        if r.returncode != 0:
            return False, _msg(r, 160) or f"projeto '{project}' não encontrado"
        try:
            data = json.loads(r.stdout)
        except Exception:
            return False, "resposta inválida do planecli"
        if isinstance(data, dict) and (data.get("id") or data.get("name")):
            return True, str(data.get("name") or project)
        return False, f"projeto '{project}' não encontrado"

    # -- issues ---------------------------------------------------------------
    def _issue_from_data(
        self,
        issue_id: str,
        data: dict[str, Any],
        project: str,
        env: dict[str, str] | None,
        states_cache: dict[str, list[dict[str, Any]]],
    ) -> Issue:
        raw_state = (
            data.get("state_detail")
            or data.get("state_detail_name")
            or data.get("state_name")
            or data.get("state")
            or ""
        )
        state_group = ""
        if isinstance(raw_state, dict):
            state_group = str(raw_state.get("group") or "").strip().lower()
            raw_state = raw_state.get("name", "")
        state = str(raw_state or "").strip()
        proj_ref = str(data.get("project") or "").strip()
        if isinstance(data.get("project"), dict):
            proj_ref = str(data["project"].get("name") or data["project"].get("id") or "").strip()

        if _UUID_RE.match(state):
            state_project = project or proj_ref
            if state_project:
                if state_project not in states_cache:
                    r = self._run(["--no-cache", "state", "ls", "-p", state_project, "--json"], env=env)
                    states_cache[state_project] = _json_list(r.stdout) if r.returncode == 0 else []
                for st in states_cache[state_project]:
                    if str(st.get("id") or "") == state:
                        state = str(st.get("name") or state)
                        state_group = str(st.get("group") or state_group).strip().lower()
                        break

        raw_labels = data.get("label_details") or data.get("labels_detail") or data.get("labels") or []
        labels: list[str] = []
        if isinstance(raw_labels, list):
            for item in raw_labels:
                if isinstance(item, dict) and item.get("name"):
                    labels.append(str(item["name"]).strip())
                elif isinstance(item, str) and item.strip():
                    labels.append(item.strip())

        title = str(data.get("name") or data.get("title") or "").replace("\n", " ").strip()
        return Issue(
            id=issue_id,
            title=title or "task",
            state=state,
            state_group=state_group,
            labels=labels,
            project=proj_ref or project,
            url=str(data.get("url") or data.get("html_url") or "").strip(),
            description=str(
                data.get("description_stripped") or data.get("description") or ""
            ).strip(),
            raw=data,
        )

    def get_issue(self, issue_id: str) -> Issue | None:
        env = self.build_cli_env()
        r = self._run(["--no-cache", "wi", "show", issue_id, "--json"], env=env)
        if r.returncode != 0 or not (r.stdout or "").strip():
            return None
        try:
            data = json.loads(r.stdout)
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        return self._issue_from_data(issue_id, data, self.project, env, {})

    def list_issues(self, *, project_override: str = "", state: str = "") -> list[Issue]:
        project = (project_override or self.project).strip()
        args = ["--no-cache", "wi", "ls"]
        if project:
            args += ["-p", project]
        if state.strip():
            args += ["--state", state.strip()]
        args.append("--json")
        env = self.build_cli_env()
        r = self._run(args, env=env)
        if r.returncode != 0:
            return []
        cache: dict[str, list[dict[str, Any]]] = {}
        out: list[Issue] = []
        for item in _json_list(r.stdout):
            ident = str(
                item.get("identifier")
                or item.get("sequence_id_display")
                or item.get("key")
                or item.get("id")
                or ""
            ).strip()
            out.append(self._issue_from_data(ident, item, project, env, cache))
        return out

    def update_issue_state(
        self, issue_id: str, state_name: str, *, project_override: str = ""
    ) -> tuple[bool, str]:
        args = ["wi", "update", issue_id, "--state", state_name]
        project = project_override.strip()
        if project:
            args += ["-p", project]
        return self._run_ok(args)

    def add_comment(self, issue_id: str, body: str) -> tuple[bool, str]:
        return self._run_ok(["comment", "create", issue_id, "--body", body])

    # -- state resolution -----------------------------------------------------
    def _load_local_spec(self) -> dict[str, Any]:
        devos_dir = getattr(self.ctx, "devos_dir", None)
        paths: list[Path] = []
        if devos_dir:
            paths.append(Path(devos_dir) / "tracker.yaml")
        yaml_path = getattr(self.ctx, "plane_yaml_path", None)
        if yaml_path:
            paths.append(Path(yaml_path))
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError:
            return {}
        for p in paths:
            if p.is_file():
                try:
                    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                except Exception:
                    continue
                if isinstance(data, dict):
                    return data
        return {}

    def resolve_state_by_group(
        self,
        group: str,
        *,
        spec: dict[str, Any] | None = None,
        live_states: list[dict[str, Any]] | None = None,
        preferred_name: str = "",
    ) -> str | None:
        wanted = str(group or "").strip().lower()
        if live_states:
            states = live_states
        else:
            if spec is None:
                spec = self._load_local_spec()
            states = (spec or {}).get("states") or []
        names = [
            str(st.get("name") or "").strip()
            for st in states
            if isinstance(st, dict)
            and str(st.get("group") or "").strip().lower() == wanted
            and str(st.get("name") or "").strip()
        ]
        if not names:
            return None
        pref = preferred_name.strip().lower()
        if pref:
            for n in names:
                if n.lower() == pref:
                    return n
        if wanted == "completed":
            for n in names:
                if n.lower() == "done":
                    return n
        return names[0]

    # -- live structure -------------------------------------------------------
    def fetch_live_structure(self, project_override: str = "") -> dict[str, Any] | None:
        project = (project_override or self.project).strip()
        if not project or not shutil.which("planecli"):
            return None
        env = self.build_cli_env()
        r_proj = self._run(["--no-cache", "project", "show", project, "--json"], env=env)
        if r_proj.returncode != 0:
            return None
        try:
            proj_info = json.loads(r_proj.stdout)
        except Exception:
            return None
        if not isinstance(proj_info, dict) or not (proj_info.get("id") or proj_info.get("name")):
            return None

        def _ls(resource: str) -> list[dict[str, Any]]:
            r = self._run(["--no-cache", resource, "ls", "-p", project, "--json"], env=env)
            return _json_list(r.stdout) if r.returncode == 0 else []

        states: list[dict[str, Any]] = []
        for st in _ls("state"):
            name = str(st.get("name") or "").strip()
            if not name:
                continue
            try:
                seq = float(st.get("sequence") or 0)
            except (TypeError, ValueError):
                seq = 0.0
            states.append(
                {
                    "id": str(st.get("id") or ""),
                    "name": name,
                    "group": str(st.get("group") or "unstarted").strip().lower(),
                    "color": norm_color(st.get("color") or "#64748B"),
                    "description": str(st.get("description") or "").strip(),
                    "default": bool(st.get("default", False)),
                    "sequence": seq,
                }
            )
        states.sort(key=lambda s: (GROUP_ORDER.get(s["group"], 99), s["sequence"], s["name"].lower()))

        labels: list[dict[str, Any]] = []
        for lbl in _ls("label"):
            name = str(lbl.get("name") or "").strip()
            if not name:
                continue
            labels.append(
                {
                    "id": str(lbl.get("id") or ""),
                    "name": name,
                    "color": norm_color(lbl.get("color") or ""),
                    "description": str(lbl.get("description") or "").strip(),
                }
            )
        labels.sort(key=lambda x: x["name"].lower())

        modules: list[dict[str, Any]] = []
        for mod in _ls("module"):
            name = str(mod.get("name") or "").strip()
            if not name:
                continue
            modules.append(
                {
                    "id": str(mod.get("id") or ""),
                    "name": name,
                    "description": str(mod.get("description") or "").strip(),
                }
            )
        modules.sort(key=lambda x: x["name"].lower())

        features: dict[str, Any] = {}
        if "cycle_view" in proj_info:
            features["cycles"] = bool(proj_info.get("cycle_view"))
        if "module_view" in proj_info:
            features["modules"] = bool(proj_info.get("module_view"))
        if "estimate" in proj_info:
            features["estimates"] = {"enabled": bool(proj_info.get("estimate"))}

        return {
            "project": str(proj_info.get("name") or project).strip(),
            "identifier": str(proj_info.get("identifier") or "").strip(),
            "id": str(proj_info.get("id") or "").strip(),
            "states": states,
            "labels": labels,
            "modules": modules,
            "features": features,
            "custom_fields": [],
        }

    # -- declarative sync -----------------------------------------------------
    @staticmethod
    def _ref(live: dict[str, Any]) -> str:
        return str(live.get("id") or live.get("name") or "")

    def create_state(self, project: str, state: dict[str, Any]) -> tuple[bool, str]:
        cmd = [
            "state", "create", str(state["name"]), "-p", project,
            "--group", str(state["group"]), "--color", str(state.get("color") or "#64748B"),
        ]  # fmt: skip
        if state.get("description"):
            cmd += ["-d", str(state["description"])]
        return self._run_ok(cmd)

    def update_state(
        self,
        project: str,
        live: dict[str, Any],
        desired: dict[str, Any],
        changes: dict[str, tuple[str, str]],
    ) -> tuple[bool, str]:
        cmd = ["state", "update", self._ref(live), "-p", project]
        if "group" in changes:
            cmd += ["--group", str(desired["group"])]
        if "color" in changes:
            cmd += ["--color", str(desired["color"])]
        if "description" in changes:
            cmd += ["-d", str(desired.get("description") or "")]
        return self._run_ok(cmd)

    def delete_state(self, project: str, live: dict[str, Any]) -> tuple[bool, str]:
        return self._run_ok(["state", "delete", self._ref(live), "-p", project])

    def create_label(self, project: str, label: dict[str, Any]) -> tuple[bool, str]:
        cmd = ["label", "create", str(label["name"]), "-p", project]
        if label.get("color"):
            cmd += ["--color", str(label["color"])]
        if label.get("description"):
            cmd += ["-d", str(label["description"])]
        return self._run_ok(cmd)

    def update_label(
        self,
        project: str,
        live: dict[str, Any],
        desired: dict[str, Any],
        changes: dict[str, tuple[str, str]],
    ) -> tuple[bool, str]:
        cmd = ["label", "update", self._ref(live), "-p", project]
        if "color" in changes:
            cmd += ["--color", str(desired["color"])]
        if "description" in changes:
            cmd += ["-d", str(desired.get("description") or "")]
        return self._run_ok(cmd)

    def delete_label(self, project: str, live: dict[str, Any]) -> tuple[bool, str]:
        return self._run_ok(["label", "delete", self._ref(live), "-p", project])

    def create_module(self, project: str, module: dict[str, Any]) -> tuple[bool, str]:
        cmd = ["module", "create", str(module["name"]), "-p", project]
        if module.get("description"):
            cmd += ["-d", str(module["description"])]
        return self._run_ok(cmd)

    def update_module(
        self,
        project: str,
        live: dict[str, Any],
        desired: dict[str, Any],
        changes: dict[str, tuple[str, str]],
    ) -> tuple[bool, str]:
        cmd = ["module", "update", self._ref(live), "-p", project]
        if "description" in changes or not changes:
            cmd += ["-d", str(desired.get("description") or "")]
        return self._run_ok(cmd)

    def delete_module(self, project: str, live: dict[str, Any]) -> tuple[bool, str]:
        return self._run_ok(["module", "delete", self._ref(live), "-p", project])

    # -- token management -----------------------------------------------------
    def set_token(
        self,
        *,
        token: str,
        is_default: bool = False,
        agent: str = "",
        email: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
    ) -> tuple[Path, str]:
        token = (token or "").strip()
        agent = (agent or "").strip()
        if not token:
            raise ValueError("token vazio não pode ser salvo")
        if not is_default and not agent:
            raise ValueError("informe o nome do agente ou use is_default=True")
        if is_default and agent:
            raise ValueError("não informe agente junto com is_default=True")

        instance_key = compute_instance_key(
            self.effective_base_url(base_url_override),
            self.effective_workspace(workspace_override),
        )
        tokens_dir = self.tokens_base_dir()
        instance_dir = tokens_dir / "instances" / instance_key
        for d in (tokens_dir.parent, tokens_dir, tokens_dir / "instances", instance_dir):
            _ensure_private_dir(d)

        if is_default:
            target = instance_dir / "_default.token"
        else:
            email = (email or "").strip()
            if not email:
                _, email = self._infer_email("", agent, None)
            if email:
                by_email = instance_dir / "by-email"
                _ensure_private_dir(by_email)
                target = by_email / f"{sanitize_email_key(email)}.token"
            else:
                target = instance_dir / f"{agent}.token"

        target.write_text(token + "\n", encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return target, instance_key

    def remove_token(
        self,
        *,
        is_default: bool = False,
        agent: str = "",
        email: str = "",
        inferred_email: str = "",
        base_url_override: str = "",
        workspace_override: str = "",
    ) -> tuple[list[Path], str]:
        agent = (agent or "").strip()
        if not is_default and not agent:
            raise ValueError("informe o nome do agente ou use is_default=True")
        if is_default and agent:
            raise ValueError("não informe agente junto com is_default=True")

        instance_key = compute_instance_key(
            self.effective_base_url(base_url_override),
            self.effective_workspace(workspace_override),
        )
        instance_dir = self.tokens_base_dir() / "instances" / instance_key

        candidates: list[Path] = []
        if is_default:
            candidates.append(instance_dir / "_default.token")
        else:
            explicit_email = (email or "").strip()
            if explicit_email:
                candidates.append(instance_dir / "by-email" / f"{sanitize_email_key(explicit_email)}.token")
            else:
                guess = (inferred_email or "").strip()
                if not guess:
                    _, guess = self._infer_email("", agent, None)
                if guess:
                    candidates.append(instance_dir / "by-email" / f"{sanitize_email_key(guess)}.token")
                candidates.append(instance_dir / f"{agent}.token")

        removed: list[Path] = []
        for cand in candidates:
            if cand.is_file():
                cand.unlink()
                removed.append(cand)
        return removed, instance_key

    def protocol_hints(self) -> str:
        return "\n".join(
            [
                "planecli --no-cache wi show <ISSUE-ID> --json",
                'planecli --no-cache wi ls -p "<PROJECT>" --state "<ESTADO>"',
                'planecli wi update <ISSUE-ID> --state "<ESTADO>"',
                'planecli wi update <ISSUE-ID> -d "Nova descrição..."',
                'planecli wi create "Título" -p "<PROJECT>" --parent <PARENT-ID> --state "<ESTADO>" --priority medium -d "..."',
                'planecli comment create <ISSUE-ID> --body "[DEV] Resumo do que foi feito..."',
                'planecli cycle ls -p "<PROJECT>"',
                'planecli cycle add-item "<CYCLE>" <ISSUE-ID> -p "<PROJECT>"',
            ]
        )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def get_tracker_adapter(ctx: Any, provider_override: str = "") -> TrackerAdapter:
    config_tracker = _tracker_config(ctx)
    provider = str(provider_override or config_tracker.get("provider") or "plane").strip().lower()
    if provider == "plane":
        return PlaneTrackerAdapter(ctx)
    if provider in ("github", "jira"):
        raise NotImplementedError(
            f"Tracker provider '{provider}' está planejado para a Fase 4 (v0.4.0) do ROADMAP. "
            "Provedores ativos hoje: plane."
        )
    raise ValueError(f"Tracker provider desconhecido: '{provider}'. Provedores ativos hoje: plane.")


__all__ = [
    "GROUP_ORDER",
    "AuthCheckResult",
    "Issue",
    "PlaneTrackerAdapter",
    "TrackerAdapter",
    "TrackerCapabilities",
    "compute_instance_key",
    "get_tracker_adapter",
    "norm_color",
    "read_plane_api_rc",
    "sanitize_email_key",
    "sanitize_slug",
]

if __name__ == "__main__":  # pragma: no cover
    print("tracker_adapter is a library module", file=sys.stderr)
