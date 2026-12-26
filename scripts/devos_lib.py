#!/usr/bin/env python3
"""Core library for herdr-dev-os: per-project config, migration, agents, Plane structure, and skills."""

from __future__ import annotations

import argparse
import getpass
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def sanitize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    return slug or "project"


def sanitize_email_key(email: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "_", email.strip().lower()).strip("_") or "agent"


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


def compute_plane_instance_key(base_url: str, workspace: str) -> str:
    """Compute a filesystem-safe instance key from Plane base_url and workspace."""
    raw_url = str(base_url or "").strip().lower()
    raw_url = re.sub(r"^https?://", "", raw_url).rstrip("/")
    host_slug = re.sub(r"[^a-z0-9._-]+", "-", raw_url).strip("-") if raw_url else ""
    ws_raw = str(workspace or "").strip()
    ws_slug = sanitize_slug(ws_raw) if ws_raw else ""
    if host_slug and ws_slug:
        return f"{host_slug}__{ws_slug}"
    return host_slug or ws_slug or "default"


def state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    d = base / "devos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def herdr_core_templates_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    d = base / "herdr-core" / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def projects_registry_file() -> Path:
    return state_dir() / "projects.json"


def register_project(repo_root: Path) -> None:
    reg_file = projects_registry_file()
    projects: list[str] = []
    if reg_file.is_file():
        try:
            data = json.loads(reg_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                projects = [str(p) for p in data if isinstance(p, str)]
        except Exception:
            projects = []
    resolved = str(repo_root.resolve())
    if resolved not in projects:
        projects.append(resolved)
    reg_file.write_text(json.dumps(sorted(set(projects)), indent=2) + "\n", encoding="utf-8")


def list_registered_projects() -> list[Path]:
    reg_file = projects_registry_file()
    if not reg_file.is_file():
        return []
    try:
        data = json.loads(reg_file.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[Path] = []
    for item in data if isinstance(data, list) else []:
        p = Path(str(item))
        if p.is_dir() and ((p / ".devos").is_dir() or (p / ".devos.toml").is_file()):
            out.append(p)
    return out


def _git_common_repo_root(start_dir: Path) -> Path | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(start_dir), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode != 0:
            return None
        common = Path(r.stdout.strip())
        if not common.is_absolute():
            common = (start_dir / common).resolve()
        else:
            common = common.resolve()
        if common.name == ".git":
            return common.parent
    except Exception:
        return None
    return None


def find_repo_root(start_dir: Path, devos_home: Path) -> Path | None:
    cur = start_dir.resolve()
    devos_home_res = devos_home.resolve()

    # 1. Walk up looking for .devos/ or .devos.toml
    for candidate in [cur, *cur.parents]:
        if candidate == devos_home_res:
            # Toolkit repo itself only counts as a project if it explicitly has .devos/
            if (candidate / ".devos").is_dir():
                return candidate
            return None
        if (candidate / ".devos").is_dir() or (candidate / ".devos.toml").is_file():
            return candidate

    # 2. If inside a git worktree whose .devos isn't committed yet, check main checkout
    main_root = _git_common_repo_root(cur)
    if main_root and main_root != devos_home_res:
        if (main_root / ".devos").is_dir() or (main_root / ".devos.toml").is_file():
            return main_root

    return None


@dataclass
class ProjectContext:
    devos_home: Path
    repo_root: Path | None
    is_project: bool
    has_devos_dir: bool
    project_slug: str
    devos_dir: Path | None
    config_path: Path | None
    agents_dir: Path
    plane_yaml_path: Path
    skills_yaml_path: Path
    local_skills_dir: Path
    templates_dir: Path
    template_prefix: str
    protocol_dirs: list[Path] = field(default_factory=list)
    playbooks_dirs: list[Path] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)

    @property
    def plane_project(self) -> str:
        val = str((self.config.get("plane") or {}).get("project") or "").strip()
        if val:
            return val
        if self.plane_yaml_path.is_file():
            try:
                data = yaml.safe_load(self.plane_yaml_path.read_text(encoding="utf-8")) or {}
                if isinstance(data, dict):
                    return str(data.get("project") or "").strip()
            except Exception:
                pass
        return ""

    @property
    def plane_base_url(self) -> str:
        return str((self.config.get("plane") or {}).get("base_url") or "").strip().rstrip("/")

    @property
    def plane_workspace(self) -> str:
        return str((self.config.get("plane") or {}).get("workspace") or "").strip()

    @property
    def effective_plane_base_url(self) -> str:
        for candidate in (
            os.environ.get("DEVOS_PLANE_BASE_URL", ""),
            self.plane_base_url,
            os.environ.get("PLANE_BASE_URL", ""),
            read_plane_api_rc().get("base_url", ""),
        ):
            val = str(candidate or "").strip().rstrip("/")
            if val:
                return val
        return ""

    @property
    def effective_plane_workspace(self) -> str:
        for candidate in (
            os.environ.get("DEVOS_PLANE_WORKSPACE", ""),
            self.plane_workspace,
            os.environ.get("PLANE_WORKSPACE", ""),
            read_plane_api_rc().get("workspace", ""),
        ):
            val = str(candidate or "").strip()
            if val:
                return val
        return ""

    @property
    def plane_instance_key(self) -> str:
        return compute_plane_instance_key(self.effective_plane_base_url, self.effective_plane_workspace)

    @property
    def base_branch(self) -> str:
        return str((self.config.get("git") or {}).get("base_branch") or "").strip()

    def template_name(self, role: str, suffix: str = "") -> str:
        base = f"{role}{suffix}"
        return f"{self.template_prefix}{base}" if self.template_prefix else base

    def to_dict(self) -> dict[str, Any]:
        return {
            "devos_home": str(self.devos_home),
            "repo_root": str(self.repo_root) if self.repo_root else "",
            "is_project": self.is_project,
            "has_devos_dir": self.has_devos_dir,
            "project_slug": self.project_slug,
            "devos_dir": str(self.devos_dir) if self.devos_dir else "",
            "config_path": str(self.config_path) if self.config_path else "",
            "agents_dir": str(self.agents_dir),
            "plane_yaml_path": str(self.plane_yaml_path),
            "skills_yaml_path": str(self.skills_yaml_path),
            "local_skills_dir": str(self.local_skills_dir),
            "playbooks_dir": str(self.playbooks_dirs[0]) if self.playbooks_dirs else "",
            "templates_dir": str(self.templates_dir),
            "template_prefix": self.template_prefix,
            "plane_project": self.plane_project,
            "plane_base_url": self.plane_base_url,
            "plane_workspace": self.plane_workspace,
            "effective_plane_base_url": self.effective_plane_base_url,
            "effective_plane_workspace": self.effective_plane_workspace,
            "plane_instance_key": self.plane_instance_key,
            "base_branch": self.base_branch,
        }


def load_toml_file(path: Path | None) -> dict[str, Any]:
    if not path or not path.is_file():
        return {}
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def resolve_project_context(
    devos_home: str | Path,
    start_dir: str | Path | None = None,
    force_global: bool = False,
) -> ProjectContext:
    home = Path(devos_home).resolve()
    start = Path(start_dir or os.getcwd()).resolve()

    repo_root = None if force_global else find_repo_root(start, home)
    is_project = repo_root is not None
    devos_dir = (repo_root / ".devos") if repo_root else None
    has_devos_dir = bool(devos_dir and devos_dir.is_dir())

    config_path: Path | None = None
    if repo_root:
        if has_devos_dir and (devos_dir / "config.toml").is_file():
            config_path = devos_dir / "config.toml"
        elif (repo_root / ".devos.toml").is_file():
            config_path = repo_root / ".devos.toml"

    config = load_toml_file(config_path)
    project_slug = sanitize_slug(repo_root.name) if repo_root else "global"

    if has_devos_dir and devos_dir:
        proj_agents = devos_dir / "agents"
        agents_dir = proj_agents if proj_agents.is_dir() else (home / "agents")
        proj_plane = devos_dir / "plane.yaml"
        plane_yaml_path = proj_plane if proj_plane.is_file() else (home / "defaults" / "plane.yaml")
        proj_skills_yaml = devos_dir / "skills.yaml"
        skills_yaml_path = proj_skills_yaml if proj_skills_yaml.is_file() else (home / "defaults" / "skills.yaml")
        local_skills_dir = devos_dir / "skills"
        templates_dir = devos_dir / "templates"
        template_prefix = f"{project_slug}--"
        protocol_dirs = [devos_dir / "protocols", home / "protocols"]
        playbooks_dirs = [devos_dir / "playbooks", home / "playbooks"]
    else:
        agents_dir = home / "agents"
        plane_yaml_path = home / "defaults" / "plane.yaml"
        skills_yaml_path = home / "defaults" / "skills.yaml"
        local_skills_dir = home / "skills"
        templates_dir = home / "templates"
        template_prefix = ""
        protocol_dirs = [home / "protocols"]
        playbooks_dirs = [home / "playbooks"]

    return ProjectContext(
        devos_home=home,
        repo_root=repo_root,
        is_project=is_project,
        has_devos_dir=has_devos_dir,
        project_slug=project_slug,
        devos_dir=devos_dir if has_devos_dir else None,
        config_path=config_path,
        agents_dir=agents_dir,
        plane_yaml_path=plane_yaml_path,
        skills_yaml_path=skills_yaml_path,
        local_skills_dir=local_skills_dir,
        templates_dir=templates_dir,
        template_prefix=template_prefix,
        protocol_dirs=protocol_dirs,
        playbooks_dirs=playbooks_dirs,
        config=config,
    )


def _toml_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def dump_toml(data: dict[str, Any]) -> str:
    lines: list[str] = ["# Configuração do projeto para o herdr-dev-os (.devos/config.toml)"]

    def emit_table(section: str, tbl: dict[str, Any]) -> None:
        lines.append("")
        lines.append(f"[{section}]")
        for k, v in tbl.items():
            if isinstance(v, dict):
                continue
            key_str = k if re.match(r"^[A-Za-z0-9_-]+$", k) else f'"{_toml_escape(k)}"'
            if isinstance(v, bool):
                lines.append(f"{key_str} = {'true' if v else 'false'}")
            elif isinstance(v, (int, float)):
                lines.append(f"{key_str} = {v}")
            elif isinstance(v, list):
                items = ", ".join(f'"{_toml_escape(str(x))}"' for x in v)
                lines.append(f"{key_str} = [{items}]")
            else:
                lines.append(f'{key_str} = "{_toml_escape(str(v))}"')

    # Preferred section ordering first
    ordered_keys = ["plane", "git", "commands", "runtime", "models", "fallback_models"]
    seen: set[str] = set()
    for sec in ordered_keys:
        if isinstance(data.get(sec), dict):
            emit_table(sec, data[sec])
            seen.add(sec)
    for sec, val in data.items():
        if sec not in seen and isinstance(val, dict):
            emit_table(sec, val)
            seen.add(sec)

    return "\n".join(lines).lstrip("\n") + "\n"


def load_plane_spec(ctx: ProjectContext) -> dict[str, Any]:
    path = ctx.plane_yaml_path
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


NON_CODE_LABELS = {"retro", "retrospective", "retrospectiva", "doc", "docs", "documentation"}
TERMINAL_STATE_NAMES = {"done", "completed", "cancelled", "canceled"}


def check_plane_gate(
    ctx: ProjectContext,
    state_name: str,
    labels: list[str] | None = None,
) -> tuple[bool, str]:
    for lbl in labels or []:
        clean = str(lbl or "").strip()
        if clean.lower() in NON_CODE_LABELS:
            return (
                True,
                f"Card possui label '{clean}' (documento/retrospectiva); despacho automático bloqueado.",
            )

    spec = load_plane_spec(ctx)
    target = state_name.strip().lower()
    for st in spec.get("states") or []:
        if not isinstance(st, dict):
            continue
        name = str(st.get("name") or "").strip()
        if name.lower() == target:
            group = str(st.get("group") or "").strip().lower()
            if group in ("completed", "cancelled"):
                msg = str(
                    st.get("gate_message")
                    or f"Card está em estado final '{name}' (group={group})."
                ).strip()
                return True, msg
            if st.get("human_gate"):
                msg = str(
                    st.get("gate_message")
                    or f"Card está em '{name}' (Gate Humano configurado em .devos/plane.yaml)."
                ).strip()
                return True, msg
            return False, ""

    if target in TERMINAL_STATE_NAMES:
        return True, f"Card está em estado final '{state_name.strip()}'."
    return False, ""


def _parse_frontmatter(md_path: Path) -> tuple[str, str]:
    name = md_path.parent.name
    desc = ""
    try:
        text = md_path.read_text(encoding="utf-8")
    except Exception:
        return name, desc
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            try:
                fm = yaml.safe_load(parts[1]) or {}
                if isinstance(fm, dict):
                    if fm.get("name"):
                        name = str(fm["name"]).strip()
                    if fm.get("description"):
                        desc = " ".join(str(fm["description"]).split())
            except Exception:
                pass
    return name, desc


def _discover_local_skill_names(local_skills_dir: Path) -> list[str]:
    if not local_skills_dir.is_dir():
        return []
    found: list[str] = []
    for entry in sorted(local_skills_dir.iterdir()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir() and ((entry / "SKILL.md").is_file() or any(entry.glob("*.md"))):
            found.append(entry.name)
    return found


def resolve_skill_entry(ctx: ProjectContext, raw_name: str) -> dict[str, Any] | None:
    key = raw_name.strip()
    if not key:
        return None

    candidates: list[tuple[str, Path]] = []
    if "/" in key or key.startswith("~"):
        p = Path(os.path.expanduser(key))
        if not p.is_absolute() and ctx.repo_root:
            p = (ctx.repo_root / p).resolve()
        candidates.append(("custom", p))
    else:
        candidates.append(("project", ctx.local_skills_dir / key))
        candidates.append(("toolkit", ctx.devos_home / "skills" / key))
        if key == "plane-cli":
            candidates.append(("toolkit", ctx.devos_home / "tools" / "plane-cli" / "skills"))
        candidates.append(("global", Path.home() / ".agents" / "skills" / key))

    for source, path in candidates:
        if path.is_dir():
            skill_md = path / "SKILL.md"
            if not skill_md.is_file():
                mds = sorted(path.glob("*.md"))
                skill_md = mds[0] if mds else skill_md
            if skill_md.is_file():
                fm_name, desc = _parse_frontmatter(skill_md)
                slug = path.name if ("/" in key or key.startswith("~")) else key
                return {
                    "id": slug,
                    "name": fm_name or slug,
                    "description": desc,
                    "source": source,
                    "dir": str(path.resolve()),
                    "skill_file": str(skill_md.resolve()),
                }
        elif path.is_file() and path.suffix.lower() == ".md":
            fm_name, desc = _parse_frontmatter(path)
            return {
                "id": path.stem,
                "name": fm_name or path.stem,
                "description": desc,
                "source": source,
                "dir": str(path.parent.resolve()),
                "skill_file": str(path.resolve()),
            }
    return None


def load_skills_spec(ctx: ProjectContext) -> dict[str, Any]:
    if not ctx.skills_yaml_path.is_file():
        return {"sync_to_repo": True, "inherit_all_local": True, "skills": ["plane-cli"], "agents": {}}
    data = yaml.safe_load(ctx.skills_yaml_path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _apply_skill_modifiers(base_list: list[str], mod: Any) -> list[str]:
    if mod is None:
        return list(base_list)
    if isinstance(mod, list):
        return [str(x).strip() for x in mod if str(x).strip()]
    if isinstance(mod, dict):
        if "only" in mod and mod["only"] is not None:
            result = [str(x).strip() for x in (mod.get("only") or []) if str(x).strip()]
        else:
            result = list(base_list)
        for item in mod.get("add") or []:
            s = str(item).strip()
            if s and s not in result:
                result.append(s)
        remove_set = {str(x).strip() for x in (mod.get("remove") or []) if str(x).strip()}
        result = [x for x in result if x not in remove_set]
        return result
    return list(base_list)


def resolve_project_skill_names(ctx: ProjectContext) -> list[str]:
    spec = load_skills_spec(ctx)
    names: list[str] = [str(x).strip() for x in (spec.get("skills") or []) if str(x).strip()]
    for opt in spec.get("optional_skills") or []:
        s = str(opt).strip()
        if s and s not in names and resolve_skill_entry(ctx, s) is not None:
            names.append(s)
    if spec.get("inherit_all_local", True):
        for local_name in _discover_local_skill_names(ctx.local_skills_dir):
            if local_name not in names:
                names.append(local_name)
    return names


def resolve_agent_skills(
    ctx: ProjectContext,
    agent_name: str,
    agent_cfg: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    spec = load_skills_spec(ctx)
    names = resolve_project_skill_names(ctx)
    per_agent = (spec.get("agents") or {}).get(agent_name)
    names = _apply_skill_modifiers(names, per_agent)
    if agent_cfg and "skills" in agent_cfg and agent_cfg["skills"] is not None:
        names = _apply_skill_modifiers(names, agent_cfg["skills"])

    resolved: list[dict[str, Any]] = []
    missing: list[str] = []
    seen_ids: set[str] = set()
    for n in names:
        entry = resolve_skill_entry(ctx, n)
        if entry:
            if entry["id"] not in seen_ids:
                resolved.append(entry)
                seen_ids.add(entry["id"])
        else:
            missing.append(n)
    return resolved, missing


def sync_repo_skills(ctx: ProjectContext, target_repo_dir: Path | None = None) -> dict[str, Any]:
    spec = load_skills_spec(ctx)
    if not spec.get("sync_to_repo", True):
        return {"synced": [], "missing": [], "skipped": True}

    repo = target_repo_dir or ctx.repo_root
    if not repo:
        return {"synced": [], "missing": [], "skipped": True}

    # Union of project skills + all enabled agent-specific skills
    all_names = resolve_project_skill_names(ctx)
    for agent_name, mod in (spec.get("agents") or {}).items():
        for n in _apply_skill_modifiers(all_names, mod):
            if n not in all_names:
                all_names.append(n)
    for ag in load_agents(ctx, include_disabled=False):
        ag_skills = ag["raw"].get("skills")
        if ag_skills is not None:
            for n in _apply_skill_modifiers(all_names, ag_skills):
                if n not in all_names:
                    all_names.append(n)

    dest_dir = repo / ".agents" / "skills"
    dest_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = dest_dir / ".devos-managed.json"
    prev_managed: list[str] = []
    if manifest_file.is_file():
        try:
            prev_managed = json.loads(manifest_file.read_text(encoding="utf-8"))
        except Exception:
            prev_managed = []

    resolved_map: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    for name in all_names:
        entry = resolve_skill_entry(ctx, name)
        if entry:
            resolved_map[entry["id"]] = entry
        else:
            missing.append(name)

    # Remove stale devos-managed symlinks
    for old_id in prev_managed:
        if old_id not in resolved_map:
            old_link = dest_dir / old_id
            if old_link.is_symlink():
                old_link.unlink()

    synced: list[str] = []
    for skill_id, entry in resolved_map.items():
        src_dir = Path(entry["dir"])
        link_path = dest_dir / skill_id
        # Avoid linking a directory onto itself
        if link_path.exists() and not link_path.is_symlink():
            if link_path.resolve() == src_dir.resolve():
                synced.append(skill_id)
                continue
            # Do not overwrite user-owned real directory
            continue
        if link_path.is_symlink():
            link_path.unlink()
        os.symlink(src_dir, link_path)
        synced.append(skill_id)

    manifest_file.write_text(json.dumps(sorted(synced), indent=2) + "\n", encoding="utf-8")

    # Exclude devos-managed .agents/skills/ from git status/worktree dirtiness locally via .git/info/exclude
    try:
        r_exc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--git-path", "info/exclude"],
            capture_output=True,
            text=True,
            check=False,
        )
        if r_exc.returncode == 0 and r_exc.stdout.strip():
            exc_path = Path(r_exc.stdout.strip())
            if not exc_path.is_absolute():
                exc_path = (repo / exc_path).resolve()
            exc_path.parent.mkdir(parents=True, exist_ok=True)
            existing = exc_path.read_text(encoding="utf-8") if exc_path.is_file() else ""
            if ".agents/skills/" not in existing.splitlines():
                sep = "" if (not existing or existing.endswith("\n")) else "\n"
                exc_path.write_text(existing + sep + ".agents/skills/\n", encoding="utf-8")
    except Exception:
        pass

    return {"synced": sorted(synced), "missing": missing, "dest": str(dest_dir), "skipped": False}


def render_plane_protocol_section(ctx: ProjectContext) -> str:
    spec = load_plane_spec(ctx)
    if not spec:
        return ""
    proj_name = ctx.plane_project or str(spec.get("project") or "<PROJECT>").strip() or "<PROJECT>"
    states = spec.get("states") or []
    labels = spec.get("labels") or []
    modules = spec.get("modules") or []
    features = spec.get("features") or {}
    fields = spec.get("fields") or {}

    lines: list[str] = [
        f"## Estrutura do Plane para este Projeto (`{proj_name}`)",
        "",
    ]

    if states:
        lines.append("### Estados (Colunas do Board)")
        lines.append("")
        lines.append("| Estado | Grupo | Dono / Atuação | Gate Humano? | Descrição |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for st in states:
            if not isinstance(st, dict):
                continue
            name = str(st.get("name") or "").strip()
            grp = str(st.get("group") or "").strip()
            owner = str(st.get("owner") or "-").strip()
            gate_note = str(st.get("gate_note") or ("Sim" if st.get("human_gate") else "Não")).strip()
            desc = str(st.get("description") or "").strip()
            lines.append(f"| `{name}` | `{grp}` | {owner} | {gate_note} | {desc} |")
        lines.append("")

    feat_bits: list[str] = []
    feat_bits.append(f"Cycles/Sprints: `{'habilitado' if features.get('cycles', True) else 'desabilitado'}`")
    feat_bits.append(f"Modules: `{'habilitado' if features.get('modules', False) else 'desabilitado'}`")
    est = features.get("estimates") or {}
    if isinstance(est, dict) and est.get("enabled", True):
        vals = ", ".join(str(v) for v in (est.get("values") or []))
        feat_bits.append(f"Estimativas ({est.get('name', 'Points')}): `{vals}`")
    else:
        feat_bits.append("Estimativas: `desabilitado`")
    lines.append("### Recursos Habilitados")
    lines.append("- " + " | ".join(feat_bits))
    lines.append("")

    if labels:
        lbl_str = ", ".join(f"`{l.get('name')}`" for l in labels if isinstance(l, dict) and l.get("name"))
        if lbl_str:
            lines.append(f"### Labels do Projeto")
            lines.append(f"- {lbl_str}")
            lines.append("")

    if modules:
        mod_str = ", ".join(
            f"`{m.get('name') if isinstance(m, dict) else m}`"
            for m in modules
            if (isinstance(m, dict) and m.get("name")) or isinstance(m, str)
        )
        if mod_str:
            lines.append("### Módulos do Projeto")
            lines.append(f"- {mod_str}")
            lines.append("")

    if fields:
        lines.append("### Campos e Convenções dos Cards")
        if fields.get("priorities"):
            prios = ", ".join(f"`{p}`" for p in fields["priorities"])
            lines.append(f"- **Prioridades:** {prios} (padrão: `{fields.get('priority_default', 'medium')}`)")
        if fields.get("required_for_story"):
            req_s = ", ".join(f"`{x}`" for x in fields["required_for_story"])
            lines.append(f"- **Obrigatórios em Story:** {req_s}")
        if fields.get("required_for_subtask"):
            req_t = ", ".join(f"`{x}`" for x in fields["required_for_subtask"])
            lines.append(f"- **Obrigatórios em Sub-task:** {req_t}")
        custom_fields = fields.get("custom_fields") or []
        if custom_fields:
            lines.append("- **Campos customizados do projeto:**")
            for cf in custom_fields:
                if not isinstance(cf, dict) or not cf.get("name"):
                    continue
                cf_name = cf["name"]
                cf_type = cf.get("type", "text")
                cf_req = "obrigatório" if cf.get("required") else "opcional"
                cf_vals = f" ({', '.join(str(v) for v in cf['values'])})" if cf.get("values") else ""
                cf_desc = f" — {cf['description']}" if cf.get("description") else ""
                lines.append(f"  - `{cf_name}` [`{cf_type}`{cf_vals}, {cf_req}]{cf_desc}")
        templates = fields.get("card_templates") or {}
        if isinstance(templates, dict):
            for kind, sections in templates.items():
                if isinstance(sections, list) and sections:
                    sec_str = " | ".join(str(s) for s in sections)
                    lines.append(f"- **Seções de `{kind}`:** {sec_str}")
        comment_fmt = str(fields.get("comment_format") or "").strip()
        if comment_fmt:
            lines.append("")
            lines.append("Formato de comentário de handoff:")
            lines.append("```text")
            lines.append(comment_fmt)
            lines.append("```")
        lines.append("")

    return "\n".join(lines).strip()


def render_skills_section(skills: list[dict[str, Any]]) -> str:
    if not skills:
        return ""
    lines = [
        "## Skills Disponíveis neste Projeto",
        "",
        "Use somente as skills configuradas para este projeto/papel abaixo (leia o `SKILL.md` antes de aplicar):",
        "",
    ]
    for sk in skills:
        desc = f": {sk['description']}" if sk.get("description") else ""
        lines.append(f"- **`{sk['id']}`** ({sk['source']}) — `{sk['skill_file']}`{desc}")
    return "\n".join(lines).strip()


def _parse_markdown_title(md_path: Path) -> str:
    try:
        for line in md_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                return stripped[2:].strip()
    except Exception:
        pass
    return md_path.stem


def _discover_local_playbook_names(playbooks_dir: Path) -> list[str]:
    if not playbooks_dir.is_dir():
        return []
    found: list[str] = []
    for entry in sorted(playbooks_dir.glob("*.md")):
        if not entry.name.startswith("."):
            found.append(entry.stem)
    return found


def resolve_playbook_entry(ctx: ProjectContext, raw_name: str) -> dict[str, Any] | None:
    key = raw_name.strip()
    if not key:
        return None
    filename = key if key.endswith(".md") else f"{key}.md"
    stem = Path(filename).stem

    candidates: list[tuple[str, Path]] = []
    if "/" in key:
        p = Path(key).expanduser()
        if not p.is_absolute() and ctx.repo_root:
            p = (ctx.repo_root / p).resolve()
        candidates.append(("path", p))
    else:
        for idx, d in enumerate(ctx.playbooks_dirs):
            src = "project" if (idx == 0 and ctx.has_devos_dir) else "toolkit"
            candidates.append((src, d / filename))

    for source, path in candidates:
        if path.is_file():
            return {
                "id": stem,
                "title": _parse_markdown_title(path),
                "path": str(path.resolve()),
                "source": source,
            }
    return None


def resolve_project_playbooks(
    ctx: ProjectContext,
    agent_cfg: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    pb_cfg = ctx.config.get("playbooks") if isinstance(ctx.config.get("playbooks"), dict) else {}
    inherit_local = bool(pb_cfg.get("inherit_all_local", True))

    names: list[str] = []
    if inherit_local and ctx.has_devos_dir and ctx.devos_dir:
        names.extend(_discover_local_playbook_names(ctx.devos_dir / "playbooks"))

    for item in pb_cfg.get("enabled") or []:
        s = str(item).strip()
        if s and s not in names:
            names.append(s)

    if agent_cfg and "playbooks" in agent_cfg:
        ag_pb = agent_cfg.get("playbooks")
        if isinstance(ag_pb, list):
            for item in ag_pb:
                s = str(item).strip()
                if s and s not in names:
                    names.append(s)
        elif isinstance(ag_pb, dict):
            names = _apply_skill_modifiers(names, ag_pb)

    resolved: list[dict[str, Any]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for raw in names:
        entry = resolve_playbook_entry(ctx, raw)
        if entry:
            if entry["id"] not in seen:
                seen.add(entry["id"])
                resolved.append(entry)
        else:
            missing.append(raw)
    return resolved, missing


def render_playbooks_section(playbooks: list[dict[str, Any]]) -> str:
    if not playbooks:
        return ""
    lines = [
        "## Playbooks de Stack e Arquitetura (Projeto)",
        "",
        "Leia e aplique os playbooks configurados para este projeto antes de desenhar, implementar ou revisar código:",
        "",
    ]
    for pb in playbooks:
        title = f" — {pb['title']}" if pb.get("title") and pb["title"] != pb["id"] else ""
        lines.append(f"- **`{pb['id']}`** ({pb['source']}) — `{pb['path']}`{title}")
    return "\n".join(lines).strip()


def load_agents(ctx: ProjectContext, include_disabled: bool = False) -> list[dict[str, Any]]:
    yaml_files = sorted(
        glob.glob(str(ctx.agents_dir / "*.yaml")) + glob.glob(str(ctx.agents_dir / "*.yml"))
    )
    agents: list[dict[str, Any]] = []
    for path_str in yaml_files:
        path = Path(path_str)
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            continue
        enabled = bool(cfg.get("enabled", True))
        if not include_disabled and not enabled:
            continue
        name = str(cfg.get("name") or path.stem).strip()
        ws_mode = str((cfg.get("workspace") or {}).get("mode", "repo")).strip()
        runner = cfg.get("runner") or {}
        primary_cmd = str(runner.get("command") or "").strip()
        primary_model = str(runner.get("model") or "").strip()
        model_flag = str(runner.get("model_flag") or "--model").strip()
        escalation_model = str(runner.get("escalation_model") or "").strip()

        fb = runner.get("fallback")
        has_fb = isinstance(fb, dict) and bool(
            str(fb.get("command") or "").strip() or str(fb.get("model") or "").strip()
        )
        fb_cmd = ""
        fb_model = ""
        fb_model_flag = model_flag
        fb_ready = str(runner.get("ready") or "").strip()
        fb_submit = str(runner.get("submit") or "").strip()
        fb_stop = str(runner.get("stop") or "").strip()
        if has_fb:
            fb_cmd_raw = str(fb.get("command") or "").strip()
            fb_cmd = fb_cmd_raw or primary_cmd
            fb_model_raw = str(fb.get("model") or "").strip()
            if fb_model_raw:
                fb_model = fb_model_raw
            elif not fb_cmd_raw or fb_cmd_raw == primary_cmd:
                fb_model = primary_model
            else:
                fb_model = ""
            fb_mf_raw = str(fb.get("model_flag") or "").strip()
            if fb_mf_raw:
                fb_model_flag = fb_mf_raw
            elif not fb_cmd_raw or fb_cmd_raw == primary_cmd:
                fb_model_flag = model_flag
            else:
                fb_model_flag = "--model"
            fb_ready = str(fb.get("ready") or fb_ready).strip()
            fb_submit = str(fb.get("submit") or fb_submit).strip()
            fb_stop = str(fb.get("stop") or fb_stop).strip()

        puser = (cfg.get("plane") or {}).get("user") or {}
        email = str(puser.get("email") or f"{name}@devos.local").strip()
        triggers = [str(t).strip() for t in ((cfg.get("plane") or {}).get("triggers") or []) if str(t).strip()]

        agents.append(
            {
                "name": name,
                "path": str(path),
                "enabled": enabled,
                "description": str(cfg.get("description") or f"Agente {name}").replace("\n", " ").strip(),
                "ws_mode": ws_mode,
                "command": primary_cmd,
                "model": primary_model,
                "model_flag": model_flag,
                "escalation_model": escalation_model,
                "ready": str(runner.get("ready") or "").strip(),
                "submit": str(runner.get("submit") or "").strip(),
                "stop": str(runner.get("stop") or "").strip(),
                "has_fallback": has_fb,
                "fallback_command": fb_cmd,
                "fallback_model": fb_model,
                "fallback_model_flag": fb_model_flag,
                "fallback_ready": fb_ready,
                "fallback_submit": fb_submit,
                "fallback_stop": fb_stop,
                "plane_user": {
                    "email": email,
                    "display_name": str(puser.get("display_name") or f"{name.upper()} Agent").strip(),
                    "first_name": str(puser.get("first_name") or name.capitalize()).strip(),
                    "last_name": str(puser.get("last_name") or "Agent").strip(),
                    "role": int(puser.get("role") or 15),
                },
                "triggers": triggers,
                "raw": cfg,
            }
        )
    return agents


def resolve_agent(ctx: ProjectContext, mode: str, query: str) -> dict[str, Any] | None:
    q = query.strip().lower()
    for ag in load_agents(ctx, include_disabled=False):
        if mode == "by-name" and ag["name"].lower() == q:
            return ag
        if mode == "by-state":
            for trig in ag["triggers"]:
                if trig.lower() == q:
                    return ag
    return None


def _read_protocol(ctx: ProjectContext, filename: str) -> str | None:
    for d in ctx.protocol_dirs:
        p = d / filename
        if p.is_file():
            return p.read_text(encoding="utf-8").strip()
    return None


def compile_templates(ctx: ProjectContext, verbose: bool = True) -> dict[str, Any]:
    templates_dir = ctx.templates_dir
    herdr_dir = herdr_core_templates_dir()
    templates_dir.mkdir(parents=True, exist_ok=True)
    herdr_dir.mkdir(parents=True, exist_ok=True)

    # Clean only symlinks in herdr_dir that point to THIS templates_dir
    tpl_prefix_path = str(templates_dir.resolve()) + os.sep
    for entry in herdr_dir.iterdir():
        if entry.is_symlink():
            try:
                target = os.readlink(entry)
                if not os.path.isabs(target):
                    target = str((entry.parent / target).resolve())
                if target.startswith(tpl_prefix_path):
                    entry.unlink()
            except OSError:
                pass

    # Clean old generated templates & metadata in THIS templates_dir
    for old in list(templates_dir.glob("*.md")) + list(templates_dir.glob("*.meta.json")):
        old.unlink()

    plane_section = render_plane_protocol_section(ctx)
    agents = load_agents(ctx, include_disabled=True)

    compiled: list[str] = []
    warned_missing_skills: set[str] = set()

    def emit(
        tpl_name: str,
        role: str,
        command: str,
        model: str,
        model_flag: str,
        ws_mode: str,
        plane_email: str,
        description: str,
        ready: str,
        submit: str,
        stop: str,
        body: str,
        is_fallback: bool = False,
        is_strong: bool = False,
    ) -> None:
        exec_parts = ["devos-agent-exec", role]
        if is_fallback:
            exec_parts = ["devos-agent-exec", f"{role}-fallback"]
        elif is_strong:
            exec_parts = ["devos-agent-exec", f"{role}-strong"]
        exec_parts += ["--ws-mode", ws_mode, "--plane-email", plane_email]
        if model:
            exec_parts += ["--default-model", model, "--model-flag", model_flag]
        exec_parts += ["--", command]
        full_cmd = " ".join(exec_parts)

        header_lines = [
            "---",
            f"command: {full_cmd}",
            f"description: {description}",
        ]
        if ready and ready != "auto":
            header_lines.append(f"ready: {ready}")
        if submit:
            header_lines.append(f"submit: {submit}")
        if stop:
            header_lines.append(f"stop: {stop}")
        header_lines.append("---")

        rendered = "\n".join(header_lines) + "\n\n" + body + "\n"
        dst = templates_dir / f"{tpl_name}.md"
        dst.write_text(rendered, encoding="utf-8")

        meta = {
            "template_name": tpl_name,
            "role": role,
            "full_command": full_cmd,
            "command": command,
            "model": model,
            "model_flag": model_flag,
            "ws_mode": ws_mode,
            "plane_email": plane_email,
            "ready": ready or "quiet",
            "submit": submit,
            "stop": stop,
            "is_fallback": is_fallback,
            "is_strong": is_strong,
            "template_path": str(dst.resolve()),
        }
        (templates_dir / f"{tpl_name}.meta.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

        link_path = herdr_dir / f"{tpl_name}.md"
        if link_path.is_symlink() or link_path.exists():
            link_path.unlink()
        os.symlink(dst.resolve(), link_path)
        compiled.append(tpl_name)

    for ag in agents:
        name = ag["name"]
        if not ag["enabled"]:
            if verbose:
                print(f"  [desativado] {name}")
            continue
        if not ag["command"]:
            print(f"  [erro] {ag['path']}: runner.command é obrigatório", file=sys.stderr)
            sys.exit(1)
        if ag["ws_mode"] not in ("repo", "worktree"):
            print(
                f"  [erro] {ag['path']}: workspace.mode deve ser 'repo' ou 'worktree' (recebido: {ag['ws_mode']})",
                file=sys.stderr,
            )
            sys.exit(1)

        cfg = ag["raw"]
        protocols = cfg.get("protocols") or []
        proto_sections: list[str] = []
        has_plane_proto = False
        for p in protocols:
            content = _read_protocol(ctx, str(p))
            if content is None:
                print(f"  [aviso] {ag['path']}: protocolo não encontrado: {p}", file=sys.stderr)
                continue
            if str(p) == "plane-protocol.md":
                has_plane_proto = True
                if "{{PLANE_STRUCTURE}}" in content:
                    content = content.replace("{{PLANE_STRUCTURE}}", plane_section)
                elif plane_section:
                    content = content + "\n\n" + plane_section
            proto_sections.append(content)

        if not has_plane_proto and plane_section:
            proto_sections.append(plane_section)

        resolved_skills, missing_skills = resolve_agent_skills(ctx, name, cfg)
        for ms in missing_skills:
            if verbose and ms not in warned_missing_skills:
                warned_missing_skills.add(ms)
                print(f"  [aviso] skill '{ms}' configurada não encontrada", file=sys.stderr)
        skills_section = render_skills_section(resolved_skills)

        resolved_playbooks, missing_playbooks = resolve_project_playbooks(ctx, cfg)
        for mp in missing_playbooks:
            if verbose:
                print(f"  [aviso] playbook '{mp}' configurado não encontrado", file=sys.stderr)
        playbooks_section = render_playbooks_section(resolved_playbooks)

        prompt = str(cfg.get("prompt") or "")
        playbooks_dir_str = str(ctx.playbooks_dirs[0]) if ctx.playbooks_dirs else str(ctx.devos_home / "playbooks")
        replacements = {
            "{{DEVOS_HOME}}": str(ctx.devos_home),
            "{{REPO_ROOT}}": str(ctx.repo_root or ctx.devos_home),
            "{{DEVOS_DIR}}": str(ctx.devos_dir or ctx.devos_home),
            "{{AGENTS_DIR}}": str(ctx.agents_dir),
            "{{PLAYBOOKS_DIR}}": playbooks_dir_str,
            "{{PLANE_PROJECT}}": ctx.plane_project or "<PROJECT>",
        }
        for k, v in replacements.items():
            prompt = prompt.replace(k, v)
        prompt = prompt.strip()

        body_parts = [prompt]
        if playbooks_section:
            body_parts.append(playbooks_section)
        if skills_section:
            body_parts.append(skills_section)
        if proto_sections:
            body_parts.append("## Protocolos Aplicáveis (embutidos)\n\n" + "\n\n---\n\n".join(proto_sections))
        body = "\n\n---\n\n".join(p for p in body_parts if p)

        tpl_main = ctx.template_name(name)
        email = ag["plane_user"]["email"]
        emit(
            tpl_main,
            name,
            ag["command"],
            ag["model"],
            ag["model_flag"],
            ag["ws_mode"],
            email,
            ag["description"],
            ag["ready"],
            ag["submit"],
            ag["stop"],
            body,
        )

        if verbose:
            trig_str = ", ".join(ag["triggers"]) if ag["triggers"] else "(manual/gerente)"
            model_str = ag["model"] or "(default)"
            sk_names = ", ".join(s["id"] for s in resolved_skills) or "-"
            print(
                f"  [ativo] {tpl_main:<26} model={model_str:<22} ws={ag['ws_mode']:<8} skills=[{sk_names}] triggers={trig_str}"
            )

        if ag["escalation_model"]:
            tpl_strong = ctx.template_name(name, "-strong")
            emit(
                tpl_strong,
                name,
                ag["command"],
                ag["escalation_model"],
                ag["model_flag"],
                ag["ws_mode"],
                email,
                f"[Escalonado] {ag['description']}",
                ag["ready"],
                ag["submit"],
                ag["stop"],
                body,
                is_strong=True,
            )
            if verbose:
                print(
                    f"  [ativo] {tpl_strong:<26} model={ag['escalation_model']:<22} ws={ag['ws_mode']:<8} triggers=(escalonamento)"
                )

        if ag["has_fallback"]:
            tpl_fb = ctx.template_name(name, "-fallback")
            emit(
                tpl_fb,
                name,
                ag["fallback_command"],
                ag["fallback_model"],
                ag["fallback_model_flag"],
                ag["ws_mode"],
                email,
                f"[Fallback] {ag['description']}",
                ag["fallback_ready"],
                ag["fallback_submit"],
                ag["fallback_stop"],
                body,
                is_fallback=True,
            )
            if verbose:
                fb_cli = ag["fallback_command"].split()[0]
                fb_model_str = ag["fallback_model"] or "(default)"
                print(
                    f"  [ativo] {tpl_fb:<26} model={fb_model_str:<22} ws={ag['ws_mode']:<8} triggers=(fallback: {fb_cli})"
                )

    sync_res = sync_repo_skills(ctx) if ctx.is_project else {"synced": [], "skipped": True}
    return {"compiled": compiled, "skills_sync": sync_res}


GROUP_ORDER = {
    "triage": 0,
    "backlog": 1,
    "unstarted": 2,
    "started": 3,
    "completed": 4,
    "cancelled": 5,
}


def _norm_color(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if not s.startswith("#") and re.match(r"^[0-9a-fA-F]{6}$", s):
        s = "#" + s
    return s.upper()


def _plane_tokens_base_dir(ctx: ProjectContext) -> Path:
    return ctx.devos_home / "secrets" / "plane-tokens"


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


def _infer_agent_email(
    ctx: ProjectContext,
    agent_name: str = "",
    base_agent: str = "",
) -> tuple[str, str]:
    """Return (resolved_base_agent, inferred_email) from agent YAML definitions."""
    candidates = [c.strip() for c in (base_agent, agent_name) if c and c.strip()]
    if not candidates:
        return "", ""
    agents = load_agents(ctx, include_disabled=True)
    by_name = {ag["name"].lower(): ag for ag in agents}
    for cand in candidates:
        ag = by_name.get(cand.lower())
        if ag:
            return ag["name"], ag["plane_user"]["email"]
        stripped = cand
        if ctx.template_prefix and stripped.startswith(ctx.template_prefix):
            stripped = stripped[len(ctx.template_prefix) :]
        for sfx in ("-fallback", "-strong"):
            if stripped.endswith(sfx):
                stripped = stripped[: -len(sfx)]
                break
        ag = by_name.get(stripped.lower())
        if ag:
            return ag["name"], ag["plane_user"]["email"]
    return (base_agent or agent_name).strip(), ""


def resolve_plane_env(
    ctx: ProjectContext,
    agent_name: str = "",
    base_agent: str = "",
    plane_email: str = "",
    base_url_override: str = "",
    workspace_override: str = "",
) -> dict[str, Any]:
    """Resolve effective Plane base_url, workspace, instance_key and API token."""
    base_url = (
        base_url_override.strip().rstrip("/")
        if base_url_override.strip()
        else ctx.effective_plane_base_url
    )
    workspace = (
        workspace_override.strip()
        if workspace_override.strip()
        else ctx.effective_plane_workspace
    )
    instance_key = compute_plane_instance_key(base_url, workspace)

    resolved_agent = (base_agent or agent_name).strip()
    email = plane_email.strip()
    if (agent_name.strip() or base_agent.strip()) and not email:
        inferred_agent, inferred_email = _infer_agent_email(
            ctx, agent_name=agent_name, base_agent=base_agent
        )
        if inferred_agent:
            resolved_agent = inferred_agent
        email = inferred_email

    tokens_dir = _plane_tokens_base_dir(ctx)
    instance_dir = tokens_dir / "instances" / instance_key
    email_key = sanitize_email_key(email) if email else ""
    has_agent_scope = bool(resolved_agent or email_key)
    explicit_scope = bool(
        base_url_override.strip()
        or workspace_override.strip()
        or ctx.plane_base_url
        or ctx.plane_workspace
    )
    allow_legacy_fallback = (not explicit_scope) or (instance_key == "default")

    candidates: list[tuple[Path, str]] = []
    if has_agent_scope:
        if email_key:
            candidates.append((instance_dir / "by-email" / f"{email_key}.token", "scoped:email"))
        if resolved_agent:
            candidates.append((instance_dir / f"{resolved_agent}.token", "scoped:agent"))
        candidates.append((instance_dir / "_default.token", "scoped:default"))
        if allow_legacy_fallback:
            if email_key:
                candidates.append((tokens_dir / "by-email" / f"{email_key}.token", "legacy:email"))
            if resolved_agent:
                candidates.append((tokens_dir / f"{resolved_agent}.token", "legacy:agent"))
            candidates.append((tokens_dir / "_default.token", "legacy:default"))
    else:
        candidates.append((instance_dir / "_default.token", "scoped:default"))
        if allow_legacy_fallback:
            candidates.append((tokens_dir / "_default.token", "legacy:default"))

    api_key = ""
    token_source = "missing"
    token_file = ""
    for path, src in candidates:
        tok = _read_token_file(path)
        if tok:
            api_key = tok
            token_source = src
            token_file = str(path)
            break

    if not api_key:
        env_key = str(os.environ.get("PLANE_API_KEY") or "").strip()
        if env_key:
            api_key = env_key
            token_source = "env"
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

    return {
        "PLANE_BASE_URL": base_url,
        "PLANE_WORKSPACE": workspace,
        "PLANE_API_KEY": api_key,
        "instance_key": instance_key,
        "token_source": token_source,
        "token_file": token_file,
    }


def build_planecli_env(
    ctx: ProjectContext,
    api_key: str = "",
    base_url_override: str = "",
    workspace_override: str = "",
    agent_name: str = "",
    base_agent: str = "",
    plane_email: str = "",
) -> dict[str, str]:
    """Build process environment with resolved Plane base URL, workspace and API key."""
    env = os.environ.copy()
    resolved = resolve_plane_env(
        ctx,
        agent_name=agent_name,
        base_agent=base_agent,
        plane_email=plane_email,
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


def _docker_plane_running(container: str) -> bool:
    if not shutil.which("docker"):
        return False
    chk = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", container],
        capture_output=True,
        text=True,
        check=False,
    )
    return chk.returncode == 0 and chk.stdout.strip() == "true"


def fetch_live_plane_state(
    project: str,
    env: dict[str, str] | None = None,
    ctx: ProjectContext | None = None,
    container: str = "plane-api-1",
) -> dict[str, Any] | None:
    """Inspect an existing Plane project 100% via planecli. Returns None if not found."""
    _ = container  # kept for backwards compatibility with callers; Docker is not used
    if not project.strip() or not shutil.which("planecli"):
        return None

    run_env = env if isinstance(env, dict) else (build_planecli_env(ctx) if ctx is not None else None)

    r_proj = subprocess.run(
        ["planecli", "--no-cache", "project", "show", project, "--json"],
        capture_output=True,
        text=True,
        check=False,
        env=run_env,
    )
    if r_proj.returncode != 0:
        return None
    try:
        proj_info = json.loads(r_proj.stdout)
        if not isinstance(proj_info, dict) or not (proj_info.get("id") or proj_info.get("name")):
            return None
    except Exception:
        return None

    def _ls_json(resource: str) -> list[dict[str, Any]]:
        r = subprocess.run(
            ["planecli", "--no-cache", resource, "ls", "-p", project, "--json"],
            capture_output=True,
            text=True,
            check=False,
            env=run_env,
        )
        if r.returncode != 0:
            return []
        try:
            data = json.loads(r.stdout)
            if isinstance(data, dict) and isinstance(data.get("results"), list):
                return [x for x in data["results"] if isinstance(x, dict)]
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
        except Exception:
            pass
        return []

    raw_states = _ls_json("state")
    raw_labels = _ls_json("label")
    raw_modules = _ls_json("module")

    states = []
    for st in raw_states:
        name = str(st.get("name") or "").strip()
        if not name:
            continue
        states.append(
            {
                "id": str(st.get("id") or ""),
                "name": name,
                "group": str(st.get("group") or "unstarted").strip().lower(),
                "color": _norm_color(st.get("color") or "#64748B"),
                "description": str(st.get("description") or "").strip(),
                "default": bool(st.get("default", False)),
                "sequence": float(st.get("sequence") or 0),
            }
        )
    states.sort(key=lambda s: (GROUP_ORDER.get(s["group"], 99), s["sequence"], s["name"].lower()))

    labels = []
    for lbl in raw_labels:
        name = str(lbl.get("name") or "").strip()
        if not name:
            continue
        labels.append(
            {
                "id": str(lbl.get("id") or ""),
                "name": name,
                "color": _norm_color(lbl.get("color") or ""),
                "description": str(lbl.get("description") or "").strip(),
            }
        )
    labels.sort(key=lambda l: l["name"].lower())

    modules = []
    for mod in raw_modules:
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
    modules.sort(key=lambda m: m["name"].lower())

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


def build_plane_spec_from_live(
    live: dict[str, Any],
    default_spec: dict[str, Any],
    existing_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert live Plane metadata into a clean .devos/plane.yaml dict, preserving local annotations."""
    base_meta_by_state: dict[str, dict[str, Any]] = {}
    for src in (default_spec, existing_spec or {}):
        for st in src.get("states") or []:
            if isinstance(st, dict) and st.get("name"):
                base_meta_by_state[str(st["name"]).strip().lower()] = st

    states_out: list[dict[str, Any]] = []
    for st in live.get("states") or []:
        key = st["name"].lower()
        prev = base_meta_by_state.get(key) or {}
        group = st["group"]
        inferred_gate = group in ("completed", "cancelled") or key in ("blocked", "ready to merge", "done")
        human_gate = bool(prev["human_gate"]) if "human_gate" in prev else inferred_gate
        entry: dict[str, Any] = {
            "name": st["name"],
            "group": group,
            "color": st["color"] or "#64748B",
            "owner": str(prev.get("owner") or ("Humano" if human_gate else "-")),
            "human_gate": human_gate,
        }
        if prev.get("gate_note"):
            entry["gate_note"] = str(prev["gate_note"])
        if prev.get("gate_message"):
            entry["gate_message"] = str(prev["gate_message"])
        elif human_gate:
            entry["gate_message"] = f"Card está em '{st['name']}' (Gate Humano)."
        if st.get("description"):
            entry["description"] = st["description"]
        elif prev.get("description"):
            entry["description"] = str(prev["description"])
        if st.get("default"):
            entry["default"] = True
        states_out.append(entry)

    labels_out: list[dict[str, Any]] = []
    for lbl in live.get("labels") or []:
        l_entry: dict[str, Any] = {"name": lbl["name"]}
        if lbl.get("color"):
            l_entry["color"] = lbl["color"]
        if lbl.get("description"):
            l_entry["description"] = lbl["description"]
        labels_out.append(l_entry)

    modules_out: list[dict[str, Any]] = []
    for mod in live.get("modules") or []:
        m_entry: dict[str, Any] = {"name": mod["name"]}
        if mod.get("description"):
            m_entry["description"] = mod["description"]
        modules_out.append(m_entry)

    # Merge features: live values override defaults/existing
    def_feats = dict(default_spec.get("features") or {})
    ex_feats = dict((existing_spec or {}).get("features") or {})
    live_feats = dict(live.get("features") or {})
    features_out: dict[str, Any] = {
        "cycles": live_feats.get("cycles", ex_feats.get("cycles", def_feats.get("cycles", True))),
        "modules": live_feats.get("modules", ex_feats.get("modules", def_feats.get("modules", False))),
    }
    live_est = live_feats.get("estimates")
    if isinstance(live_est, dict):
        if live_est.get("enabled") and not live_est.get("values"):
            # Planecli only told us estimates are enabled; preserve existing/default definition
            fallback_est = ex_feats.get("estimates") or def_feats.get("estimates") or {"enabled": True}
            merged_est = dict(fallback_est) if isinstance(fallback_est, dict) else {"enabled": True}
            merged_est["enabled"] = True
            features_out["estimates"] = merged_est
        else:
            features_out["estimates"] = live_est
    else:
        features_out["estimates"] = ex_feats.get("estimates", def_feats.get("estimates", {"enabled": False}))

    fields_out = dict((existing_spec or {}).get("fields") or default_spec.get("fields") or {})
    if live.get("custom_fields"):
        fields_out["custom_fields"] = [
            {k: v for k, v in cf.items() if k != "id" and v != ""}
            for cf in live["custom_fields"]
        ]

    return {
        "project": live.get("project") or "",
        "features": features_out,
        "states": states_out,
        "labels": labels_out,
        "modules": modules_out,
        "fields": fields_out,
    }


def _dump_plane_yaml(spec: dict[str, Any], header_comment: str) -> str:
    body = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, default_flow_style=False)
    schema_line = "# yaml-language-server: $schema=./schemas/plane.schema.json"
    hdr = header_comment.rstrip()
    if "$schema=" not in hdr:
        hdr = f"{schema_line}\n{hdr}" if hdr else schema_line
    return hdr + "\n" + body


def _warn_unmatched_agent_triggers(ctx: ProjectContext, quiet: bool = False) -> None:
    if quiet:
        return
    spec = load_plane_spec(ctx)
    valid_states = {
        str(s.get("name") or "").strip().lower()
        for s in (spec.get("states") or [])
        if isinstance(s, dict) and s.get("name")
    }
    if not valid_states:
        return
    mismatches: list[str] = []
    for ag in load_agents(ctx, include_disabled=False):
        bad = [t for t in ag["triggers"] if t.lower() not in valid_states]
        if bad:
            mismatches.append(f"{ag['name']} ({', '.join(bad)})")
    if mismatches:
        print("  [aviso] Alguns agentes têm triggers que não existem nos estados importados do Plane:")
        for m in mismatches:
            print(f"    - {m}")
        print("    Ajuste plane.triggers em .devos/agents/*.yaml conforme o fluxo deste projeto.")


def init_or_migrate_project(
    devos_home: Path,
    repo_dir: Path,
    project_name: str = "",
    base_branch: str = "",
    test_cmd: str | None = None,
    lint_cmd: str | None = None,
    build_cmd: str | None = None,
    playbooks: list[str] | None = None,
    force_overwrite: bool = False,
    use_default_plane: bool = False,
    container: str = "plane-api-1",
    quiet: bool = False,
    plane_base_url: str | None = None,
    plane_workspace: str | None = None,
) -> dict[str, Any]:
    repo_dir = repo_dir.resolve()
    devos_dir = repo_dir / ".devos"
    legacy_toml = repo_dir / ".devos.toml"
    new_toml = devos_dir / "config.toml"

    existing_cfg: dict[str, Any] = {}
    migrated_legacy = False
    if new_toml.is_file():
        existing_cfg = load_toml_file(new_toml)
    if legacy_toml.is_file():
        legacy_cfg = load_toml_file(legacy_toml)
        # Merge legacy into existing (new_toml takes precedence if both exist)
        for sec, val in legacy_cfg.items():
            if isinstance(val, dict):
                merged = dict(val)
                if isinstance(existing_cfg.get(sec), dict):
                    merged.update(existing_cfg[sec])
                existing_cfg[sec] = merged
            elif sec not in existing_cfg:
                existing_cfg[sec] = val
        migrated_legacy = True

    plane_sec = dict(existing_cfg.get("plane") or {})
    git_sec = dict(existing_cfg.get("git") or {})
    cmd_sec = dict(existing_cfg.get("commands") or {})

    resolved_project = project_name.strip() or str(plane_sec.get("project") or "").strip()
    if not resolved_project and (devos_dir / "plane.yaml").is_file():
        try:
            py = yaml.safe_load((devos_dir / "plane.yaml").read_text(encoding="utf-8")) or {}
            if isinstance(py, dict):
                resolved_project = str(py.get("project") or "").strip()
        except Exception:
            pass

    if not resolved_project:
        raise ValueError("Projeto no Plane não informado. Passe -p \"<NOME>\" (ou já tenha .devos.toml / .devos/config.toml).")

    if not base_branch:
        base_branch = str(git_sec.get("base_branch") or "").strip()
    if not base_branch:
        r = subprocess.run(
            ["git", "-C", str(repo_dir), "symbolic-ref", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        base_branch = r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "main"

    if plane_base_url is not None and plane_base_url.strip():
        plane_sec["base_url"] = plane_base_url.strip().rstrip("/")
    elif "base_url" in plane_sec and str(plane_sec["base_url"]).strip():
        plane_sec["base_url"] = str(plane_sec["base_url"]).strip().rstrip("/")

    if plane_workspace is not None and plane_workspace.strip():
        plane_sec["workspace"] = plane_workspace.strip()
    elif "workspace" in plane_sec and str(plane_sec["workspace"]).strip():
        plane_sec["workspace"] = str(plane_sec["workspace"]).strip()

    plane_sec["project"] = resolved_project
    ordered_plane: dict[str, Any] = {}
    for k in ("base_url", "workspace", "project"):
        if k in plane_sec and str(plane_sec[k]).strip():
            ordered_plane[k] = str(plane_sec[k]).strip()
    for k, v in plane_sec.items():
        if k not in ordered_plane:
            ordered_plane[k] = v
    plane_sec = ordered_plane

    git_sec["base_branch"] = base_branch
    if test_cmd is not None:
        cmd_sec["test"] = test_cmd
    else:
        cmd_sec.setdefault("test", "")
    if lint_cmd is not None:
        cmd_sec["lint"] = lint_cmd
    else:
        cmd_sec.setdefault("lint", "")
    if build_cmd is not None:
        cmd_sec["build"] = build_cmd
    else:
        cmd_sec.setdefault("build", "")

    existing_cfg["plane"] = plane_sec
    existing_cfg["git"] = git_sec
    existing_cfg["commands"] = cmd_sec

    # Create .devos/ structure
    (devos_dir / "agents").mkdir(parents=True, exist_ok=True)
    (devos_dir / "skills").mkdir(parents=True, exist_ok=True)
    (devos_dir / "playbooks").mkdir(parents=True, exist_ok=True)
    (devos_dir / "schemas").mkdir(parents=True, exist_ok=True)
    (devos_dir / "templates").mkdir(parents=True, exist_ok=True)

    # Sync JSON Schemas from toolkit into .devos/schemas/ for IDE validation & autocomplete
    src_schemas_dir = devos_home / "schemas"
    if src_schemas_dir.is_dir():
        for src_schema in sorted(src_schemas_dir.glob("*.schema.json")):
            shutil.copy2(src_schema, devos_dir / "schemas" / src_schema.name)

    # Copy requested playbooks from toolkit into .devos/playbooks/
    copied_playbooks: list[str] = []
    for pb_name in playbooks or []:
        clean_pb = str(pb_name).strip()
        if not clean_pb:
            continue
        pb_file = clean_pb if clean_pb.endswith(".md") else f"{clean_pb}.md"
        src_pb = devos_home / "playbooks" / pb_file
        dst_pb = devos_dir / "playbooks" / pb_file
        if src_pb.is_file():
            if force_overwrite or not dst_pb.is_file():
                shutil.copy2(src_pb, dst_pb)
                copied_playbooks.append(src_pb.stem)
        elif not quiet:
            print(f"  [aviso] Playbook '{clean_pb}' não encontrado em {devos_home / 'playbooks'}", file=sys.stderr)
    if copied_playbooks and not quiet:
        print(f"==> Copiados playbooks para .devos/playbooks/: {', '.join(copied_playbooks)}")

    gitignore = devos_dir / ".gitignore"
    if not gitignore.is_file() or force_overwrite:
        gitignore.write_text("# Templates compilados localmente pelo devos\ntemplates/\n", encoding="utf-8")

    new_toml.write_text(dump_toml(existing_cfg), encoding="utf-8")

    if migrated_legacy and legacy_toml.is_file():
        legacy_toml.unlink()
        if not quiet:
            print("==> Migrado .devos.toml -> .devos/config.toml (configurações anteriores preservadas)")
    elif not quiet:
        print(f"==> Atualizado .devos/config.toml (project={resolved_project}, base_branch={base_branch})")

    # Plane structure: if .devos/plane.yaml doesn't exist yet (or --force), inspect Plane first!
    dst_plane = devos_dir / "plane.yaml"
    src_plane = devos_home / "defaults" / "plane.yaml"
    default_plane_spec = yaml.safe_load(src_plane.read_text(encoding="utf-8")) if src_plane.is_file() else {}
    imported_from_plane = False

    if not dst_plane.is_file() or force_overwrite:
        init_ctx = resolve_project_context(devos_home, repo_dir)
        init_plane_env = build_planecli_env(init_ctx)
        live = (
            None
            if use_default_plane
            else fetch_live_plane_state(
                resolved_project,
                env=init_plane_env,
                ctx=init_ctx,
                container=container,
            )
        )
        if live and (live.get("states") or live.get("labels") or live.get("modules")):
            existing_spec = None
            if dst_plane.is_file() and not force_overwrite:
                try:
                    existing_spec = yaml.safe_load(dst_plane.read_text(encoding="utf-8")) or {}
                except Exception:
                    existing_spec = None
            spec = build_plane_spec_from_live(live, default_plane_spec, existing_spec=existing_spec)
            header = (
                f"# Estrutura do Plane importada do projeto existente '{live['project']}'\n"
                "# Edite este arquivo e rode 'devos plane apply' para aplicar alterações (com confirmação explícita).\n"
            )
            dst_plane.write_text(_dump_plane_yaml(spec, header), encoding="utf-8")
            imported_from_plane = True
            if not quiet:
                st_names = ", ".join(s["name"] for s in spec.get("states") or [])
                print(
                    f"==> Projeto '{live['project']}' encontrado no Plane: estrutura atual adotada em .devos/plane.yaml "
                    f"({len(spec.get('states') or [])} estados, {len(spec.get('labels') or [])} labels, "
                    f"{len(spec.get('modules') or [])} módulos)"
                )
                if st_names:
                    print(f"    Estados importados: {st_names}")
        elif src_plane.is_file():
            content = src_plane.read_text(encoding="utf-8")
            content = content.replace("$schema=../schemas/", "$schema=./schemas/")
            content = re.sub(r'^project:\s*""', f'project: "{resolved_project}"', content, count=1, flags=re.M)
            dst_plane.write_text(content, encoding="utf-8")
            if not quiet:
                reason = "(--use-default-plane)" if use_default_plane else "(projeto novo ou Plane não acessível)"
                print(f"==> Criado .devos/plane.yaml a partir do padrão do toolkit {reason}")
    else:
        raw_text = dst_plane.read_text(encoding="utf-8")
        if re.search(r'^project:\s*""\s*$', raw_text, flags=re.M):
            dst_plane.write_text(
                re.sub(r'^project:\s*""\s*$', f'project: "{resolved_project}"', raw_text, count=1, flags=re.M),
                encoding="utf-8",
            )
        if not quiet:
            print("==> Mantido .devos/plane.yaml já existente (use 'devos plane pull' para reimportar do Plane)")

    # Copy default skills.yaml if missing
    dst_skills = devos_dir / "skills.yaml"
    src_skills = devos_home / "defaults" / "skills.yaml"
    if (not dst_skills.is_file() or force_overwrite) and src_skills.is_file():
        sk_content = src_skills.read_text(encoding="utf-8").replace("$schema=../schemas/", "$schema=./schemas/")
        dst_skills.write_text(sk_content, encoding="utf-8")
        if not quiet:
            print("==> Criado .devos/skills.yaml a partir do padrão do toolkit")

    # Copy default agents/*.yaml (only missing ones unless --force)
    dst_agents = devos_dir / "agents"
    src_agents = devos_home / "agents"
    copied_agents: list[str] = []
    existing_agent_files = list(dst_agents.glob("*.yaml")) + list(dst_agents.glob("*.yml"))
    if force_overwrite or not existing_agent_files:
        for src in sorted(list(src_agents.glob("*.yaml")) + list(src_agents.glob("*.yml"))):
            dst = dst_agents / src.name
            if force_overwrite or not dst.is_file():
                shutil.copy2(src, dst)
                copied_agents.append(src.stem)
        if copied_agents and not quiet:
            print(f"==> Copiados {len(copied_agents)} agentes padrão para .devos/agents/: {', '.join(copied_agents)}")
    elif not quiet:
        print(f"==> Mantidos {len(existing_agent_files)} agentes já configurados em .devos/agents/")

    # Ensure .ai-memory.toml exists
    ai_mem = repo_dir / ".ai-memory.toml"
    if not ai_mem.is_file():
        repo_slug = sanitize_slug(repo_dir.name)
        ai_mem.write_text(f'project = "{repo_slug}"\n', encoding="utf-8")
        if not quiet:
            print(f"==> Criado .ai-memory.toml (project={repo_slug})")

    register_project(repo_dir)

    ctx = resolve_project_context(devos_home, repo_dir)
    if imported_from_plane:
        _warn_unmatched_agent_triggers(ctx, quiet=quiet)

    if not quiet:
        print(f"==> Compilando templates e sincronizando skills do projeto '{ctx.project_slug}'...")
    compile_res = compile_templates(ctx, verbose=not quiet)

    return {
        "repo_root": str(repo_dir),
        "project": resolved_project,
        "plane_base_url": ctx.effective_plane_base_url,
        "plane_workspace": ctx.effective_plane_workspace,
        "plane_instance_key": ctx.plane_instance_key,
        "base_branch": base_branch,
        "migrated_legacy": migrated_legacy,
        "imported_from_plane": imported_from_plane,
        "compiled": compile_res["compiled"],
        "skills_sync": compile_res["skills_sync"],
    }


def compute_plane_diff(live: dict[str, Any], desired: dict[str, Any]) -> dict[str, Any]:
    """Compute a complete create/update/delete plan between live Plane and desired .devos/plane.yaml."""
    # 1. States
    live_states = {s["name"].lower(): s for s in (live.get("states") or [])}
    desired_states: dict[str, dict[str, Any]] = {}
    for st in desired.get("states") or []:
        if isinstance(st, dict) and st.get("name"):
            name = str(st["name"]).strip()
            desired_states[name.lower()] = {
                "name": name,
                "group": str(st.get("group") or "unstarted").strip().lower(),
                "color": _norm_color(st.get("color") or "#64748B"),
                "description": str(st.get("description") or "").strip(),
            }

    state_create, state_update, state_delete = [], [], []
    for key, d in desired_states.items():
        if key not in live_states:
            state_create.append(d)
        else:
            lv = live_states[key]
            changes: dict[str, tuple[str, str]] = {}
            if d["group"] != lv["group"]:
                changes["group"] = (lv["group"], d["group"])
            if d["color"] and lv["color"] and d["color"] != lv["color"]:
                changes["color"] = (lv["color"], d["color"])
            if d["description"] != lv["description"] and (d["description"] or lv["description"]):
                # Only update description if desired explicitly changed it (avoid wiping live desc when YAML omitted it)
                if "description" in next(
                    (x for x in (desired.get("states") or []) if isinstance(x, dict) and str(x.get("name") or "").strip().lower() == key),
                    {},
                ):
                    changes["description"] = (lv["description"], d["description"])
            if changes:
                state_update.append({"live": lv, "desired": d, "changes": changes})
    for key, lv in live_states.items():
        if key not in desired_states:
            state_delete.append(lv)

    # 2. Labels
    live_labels = {l["name"].lower(): l for l in (live.get("labels") or [])}
    desired_labels: dict[str, dict[str, Any]] = {}
    raw_label_keys: dict[str, set[str]] = {}
    for lbl in desired.get("labels") or []:
        if isinstance(lbl, dict) and lbl.get("name"):
            name = str(lbl["name"]).strip()
            desired_labels[name.lower()] = {
                "name": name,
                "color": _norm_color(lbl.get("color") or ""),
                "description": str(lbl.get("description") or "").strip(),
            }
            raw_label_keys[name.lower()] = set(lbl.keys())

    label_create, label_update, label_delete = [], [], []
    for key, d in desired_labels.items():
        if key not in live_labels:
            label_create.append(d)
        else:
            lv = live_labels[key]
            changes = {}
            if d["color"] and lv["color"] and d["color"] != lv["color"]:
                changes["color"] = (lv["color"], d["color"])
            if "description" in raw_label_keys.get(key, set()) and d["description"] != lv["description"]:
                changes["description"] = (lv["description"], d["description"])
            if changes:
                label_update.append({"live": lv, "desired": d, "changes": changes})
    for key, lv in live_labels.items():
        if key not in desired_labels:
            label_delete.append(lv)

    # 3. Modules
    live_mods = {m["name"].lower(): m for m in (live.get("modules") or [])}
    desired_mods: dict[str, dict[str, Any]] = {}
    raw_mod_keys: dict[str, set[str]] = {}
    for mod in desired.get("modules") or []:
        if isinstance(mod, dict) and mod.get("name"):
            name = str(mod["name"]).strip()
            desired_mods[name.lower()] = {"name": name, "description": str(mod.get("description") or "").strip()}
            raw_mod_keys[name.lower()] = set(mod.keys())
        elif isinstance(mod, str) and mod.strip():
            name = mod.strip()
            desired_mods[name.lower()] = {"name": name, "description": ""}
            raw_mod_keys[name.lower()] = set()

    mod_create, mod_update, mod_delete = [], [], []
    for key, d in desired_mods.items():
        if key not in live_mods:
            mod_create.append(d)
        else:
            lv = live_mods[key]
            changes = {}
            if "description" in raw_mod_keys.get(key, set()) and d["description"] != lv["description"]:
                changes["description"] = (lv["description"], d["description"])
            if changes:
                mod_update.append({"live": lv, "desired": d, "changes": changes})
    for key, lv in live_mods.items():
        if key not in desired_mods:
            mod_delete.append(lv)

    # 4. Features (cycles, modules, estimates)
    live_feats = live.get("features") or {}
    des_feats = desired.get("features") or {}
    feat_changes: list[dict[str, Any]] = []
    for fkey in ("cycles", "modules"):
        if fkey in des_feats and fkey in live_feats:
            old_v = bool(live_feats[fkey])
            new_v = bool(des_feats[fkey])
            if old_v != new_v:
                feat_changes.append(
                    {
                        "field": fkey,
                        "old": old_v,
                        "new": new_v,
                        "destructive": (old_v is True and new_v is False),
                    }
                )
    des_est = des_feats.get("estimates")
    live_est = live_feats.get("estimates")
    if isinstance(des_est, dict) and isinstance(live_est, dict):
        old_en = bool(live_est.get("enabled", False))
        new_en = bool(des_est.get("enabled", True))
        if old_en != new_en:
            feat_changes.append(
                {
                    "field": "estimates",
                    "old": live_est,
                    "new": des_est,
                    "destructive": (old_en is True and new_en is False),
                }
            )
        elif old_en and new_en and live_est.get("values") is not None:
            old_sig = (str(live_est.get("name") or ""), [str(v) for v in (live_est.get("values") or [])])
            new_sig = (str(des_est.get("name") or "Fibonacci"), [str(v) for v in (des_est.get("values") or [])])
            if old_sig != new_sig:
                feat_changes.append(
                    {
                        "field": "estimates",
                        "old": live_est,
                        "new": des_est,
                        "destructive": False,
                    }
                )

    # 5. Custom fields (when exposed by Plane or defined in YAML)
    live_cfs = {c["name"].lower(): c for c in (live.get("custom_fields") or []) if c.get("name")}
    des_cfs = {
        str(c["name"]).strip().lower(): c
        for c in ((desired.get("fields") or {}).get("custom_fields") or [])
        if isinstance(c, dict) and c.get("name")
    }
    cf_create = [c for k, c in des_cfs.items() if k not in live_cfs]
    cf_delete = [c for k, c in live_cfs.items() if k not in des_cfs]

    api_create = len(state_create) + len(label_create) + len(mod_create)
    api_update = len(state_update) + len(label_update) + len(mod_update)
    api_delete = len(state_delete) + len(label_delete) + len(mod_delete)

    creates = api_create
    updates = api_update + len(feat_changes)
    deletes = api_delete
    destructive_feats = sum(1 for f in feat_changes if f.get("destructive"))

    return {
        "states": {"create": state_create, "update": state_update, "delete": state_delete},
        "labels": {"create": label_create, "update": label_update, "delete": label_delete},
        "modules": {"create": mod_create, "update": mod_update, "delete": mod_delete},
        "features": feat_changes,
        "custom_fields": {"create": cf_create, "delete": cf_delete},
        "summary": {
            "create": creates,
            "update": updates,
            "delete": deletes,
            "total": creates + updates + deletes,
            "destructive": deletes + destructive_feats,
            "api_total": api_create + api_update + api_delete,
            "api_destructive": api_delete,
            "manual_features": len(feat_changes),
        },
    }


def format_plane_plan(project: str, diff: dict[str, Any]) -> str:
    lines: list[str] = [f"Plano de alterações no Plane para o projeto '{project}':", ""]

    def _fmt_changes(ch: dict[str, tuple[str, str]]) -> str:
        return ", ".join(f"{k}: {old or '(vazio)'} -> {new or '(vazio)'}" for k, (old, new) in ch.items())

    # States
    st = diff["states"]
    if st["create"] or st["update"] or st["delete"]:
        lines.append("Estados (States):")
        for s in st["create"]:
            lines.append(f"  [+ CRIAR]     {s['name']} (group={s['group']}, color={s['color']})")
        for u in st["update"]:
            lines.append(f"  [~ ATUALIZAR] {u['live']['name']}: {_fmt_changes(u['changes'])}")
        for d in st["delete"]:
            extra = " [ESTADO PADRÃO!]" if d.get("default") else ""
            lines.append(
                f"  [- REMOVER]   {d['name']} (group={d['group']}){extra}  <-- ATENÇÃO: remoção definitiva no Plane!"
            )
        lines.append("")

    # Labels
    lb = diff["labels"]
    if lb["create"] or lb["update"] or lb["delete"]:
        lines.append("Labels:")
        for l in lb["create"]:
            col = f" ({l['color']})" if l.get("color") else ""
            lines.append(f"  [+ CRIAR]     {l['name']}{col}")
        for u in lb["update"]:
            lines.append(f"  [~ ATUALIZAR] {u['live']['name']}: {_fmt_changes(u['changes'])}")
        for d in lb["delete"]:
            lines.append(f"  [- REMOVER]   {d['name']}  <-- remoção definitiva no Plane")
        lines.append("")

    # Modules
    md = diff["modules"]
    if md["create"] or md["update"] or md["delete"]:
        lines.append("Módulos:")
        for m in md["create"]:
            lines.append(f"  [+ CRIAR]     {m['name']}")
        for u in md["update"]:
            lines.append(f"  [~ ATUALIZAR] {u['live']['name']}: {_fmt_changes(u['changes'])}")
        for d in md["delete"]:
            lines.append(f"  [- REMOVER]   {d['name']}  <-- remoção definitiva no Plane")
        lines.append("")

    # Features
    if diff["features"]:
        lines.append("Recursos / Campos do Projeto (Features):")
        for f in diff["features"]:
            tag = "[- DESATIVAR]" if f.get("destructive") else "[~ ATUALIZAR]"
            if f["field"] == "estimates":
                old_e = f["old"]
                new_e = f["new"]
                old_s = f"{old_e.get('name', 'on')} {old_e.get('values', '')}" if old_e.get("enabled") else "desabilitado"
                new_s = f"{new_e.get('name', 'Fibonacci')} {new_e.get('values', '')}" if new_e.get("enabled") else "desabilitado"
                lines.append(f"  {tag} estimates: {old_s} -> {new_s}")
            else:
                lines.append(f"  {tag} {f['field']}: {f['old']} -> {f['new']}")
        lines.append(
            "  (nota: a API pública do Plane / planecli não expõe atualização de features do projeto; "
            "ajuste cycles/modules/estimates na UI do Plane se necessário)"
        )
        lines.append("")

    # Declarative custom fields notice
    cf = diff["custom_fields"]
    if cf["create"] or cf["delete"]:
        lines.append("Campos Customizados (.devos/plane.yaml -> templates dos agentes):")
        for c in cf["create"]:
            lines.append(f"  [i CAMPO]     +{c['name']} ({c.get('type', 'text')}) — aplicado nos templates dos agentes")
        for c in cf["delete"]:
            lines.append(f"  [i CAMPO]     -{c['name']} (presente no Plane, ausente em .devos/plane.yaml)")
        lines.append("")

    s = diff["summary"]
    manual_features = s.get("manual_features", len(diff.get("features") or []))
    api_total = s.get("api_total", s["total"] - manual_features)
    api_destructive = s.get("api_destructive", s["delete"])
    if manual_features > 0:
        lines.append(
            f"Resumo: {s['create']} criar, {s['update']} atualizar, {s['delete']} remover "
            f"(aplicáveis via API: {api_total}, destrutivas via API: {api_destructive}; "
            f"{manual_features} em features exigem ajuste manual na UI do Plane)."
        )
    else:
        lines.append(
            f"Resumo: {s['create']} criar, {s['update']} atualizar, {s['delete']} remover "
            f"(total: {s['total']} alterações no Plane; {s['destructive']} destrutiva(s))."
        )
    return "\n".join(lines)


def _ask_explicit_confirmation(prompt_msg: str, require_word: str = "") -> bool:
    if not sys.stdin.isatty():
        print(
            "Erro: confirmação interativa obrigatória antes de alterar o Plane.\n"
            "Revise com 'devos plane diff' (ou '--dry-run') e rode em terminal interativo ou passe '--yes'.",
            file=sys.stderr,
        )
        return False
    try:
        answer = input(prompt_msg).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("")
        return False
    if require_word:
        return answer == require_word.lower()
    return answer in ("s", "sim", "y", "yes")


def apply_plane_structure(
    ctx: ProjectContext,
    project_override: str = "",
    container: str = "plane-api-1",
    dry_run: bool = False,
    auto_yes: bool = False,
) -> int:
    desired = load_plane_spec(ctx)
    project = project_override.strip() or ctx.plane_project
    if not project:
        print("Erro: projeto Plane não definido (.devos/config.toml ou -p).", file=sys.stderr)
        return 1

    if not shutil.which("planecli"):
        print("Erro: planecli não encontrado no PATH.", file=sys.stderr)
        return 1

    plane_env = build_planecli_env(ctx)

    print(f"==> Verificando estado atual do projeto '{project}' no Plane...")
    live = fetch_live_plane_state(project, env=plane_env, ctx=ctx, container=container)
    if live is None:
        print(
            f"Erro: projeto '{project}' não encontrado no Plane (ou planecli sem conexão).\n"
            f"Crie o projeto primeiro com: planecli project create \"{project}\" -i \"<ID>\"",
            file=sys.stderr,
        )
        return 1

    diff = compute_plane_diff(live, desired)
    print("")
    print(format_plane_plan(live["project"] or project, diff))
    print("")

    api_total = diff["summary"]["api_total"]
    api_destructive = diff["summary"]["api_destructive"]

    if api_total == 0:
        if diff["features"]:
            print(
                "  [aviso] Diferenças detectadas apenas em features (cycles/modules/estimates): "
                "a API pública do Plane / planecli não expõe atualização de features do projeto; "
                "ajuste cycles/modules/estimates na UI do Plane se necessário."
            )
        else:
            print("==> Nenhuma alteração pendente no Plane (já está sincronizado com .devos/plane.yaml).")
        if ctx.has_devos_dir and not dry_run:
            compile_templates(ctx, verbose=False)
            print("==> Templates locais dos agentes verificados/recompilados.")
        return 0

    if dry_run:
        print("==> Modo dry-run: nenhuma alteração foi aplicada no Plane.")
        return 0

    if not auto_yes:
        if api_destructive > 0:
            ok = _ask_explicit_confirmation(
                f"ATENÇÃO: este plano inclui {api_destructive} operação(ões) destrutiva(s) (remoção).\n"
                "Digite 'aplicar' para confirmar todas as alterações acima [cancelar]: ",
                require_word="aplicar",
            )
        else:
            ok = _ask_explicit_confirmation(
                f"Deseja aplicar essas {api_total} alteração(ões) no Plane? [s/N]: "
            )
        if not ok:
            print("==> Operação cancelada. Nenhuma alteração foi feita no Plane.")
            return 1

    print(f"==> Aplicando alterações no Plane ({live['project'] or project})...")
    errors = 0

    # 1. States: create -> update -> delete (always create before delete for safety)
    for s in diff["states"]["create"]:
        cmd = ["planecli", "state", "create", s["name"], "-p", project, "--group", s["group"], "--color", s["color"]]
        if s.get("description"):
            cmd += ["-d", s["description"]]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, env=plane_env)
        if r.returncode == 0:
            print(f"  [+] state criado: {s['name']} ({s['group']})")
        else:
            errors += 1
            print(f"  [!] falha ao criar state '{s['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    for u in diff["states"]["update"]:
        lv = u["live"]
        target_ref = lv["id"] or lv["name"]
        cmd = ["planecli", "state", "update", target_ref, "-p", project]
        if "group" in u["changes"]:
            cmd += ["--group", u["desired"]["group"]]
        if "color" in u["changes"]:
            cmd += ["--color", u["desired"]["color"]]
        if "description" in u["changes"]:
            cmd += ["-d", u["desired"]["description"]]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, env=plane_env)
        if r.returncode == 0:
            print(f"  [~] state atualizado: {lv['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao atualizar state '{lv['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    for d in diff["states"]["delete"]:
        target_ref = d["id"] or d["name"]
        r = subprocess.run(
            ["planecli", "state", "delete", target_ref, "-p", project],
            capture_output=True,
            text=True,
            check=False,
            env=plane_env,
        )
        if r.returncode == 0:
            print(f"  [-] state removido: {d['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao remover state '{d['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    # 2. Labels: create -> update -> delete
    for l in diff["labels"]["create"]:
        cmd = ["planecli", "label", "create", l["name"], "-p", project]
        if l.get("color"):
            cmd += ["--color", l["color"]]
        if l.get("description"):
            cmd += ["-d", l["description"]]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, env=plane_env)
        if r.returncode == 0:
            print(f"  [+] label criada: {l['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao criar label '{l['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    for u in diff["labels"]["update"]:
        lv = u["live"]
        target_ref = lv["id"] or lv["name"]
        cmd = ["planecli", "label", "update", target_ref, "-p", project]
        if "color" in u["changes"]:
            cmd += ["--color", u["desired"]["color"]]
        if "description" in u["changes"]:
            cmd += ["-d", u["desired"]["description"]]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, env=plane_env)
        if r.returncode == 0:
            print(f"  [~] label atualizada: {lv['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao atualizar label '{lv['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    for d in diff["labels"]["delete"]:
        target_ref = d["id"] or d["name"]
        r = subprocess.run(
            ["planecli", "label", "delete", target_ref, "-p", project],
            capture_output=True,
            text=True,
            check=False,
            env=plane_env,
        )
        if r.returncode == 0:
            print(f"  [-] label removida: {d['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao remover label '{d['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    # 3. Modules: create -> update -> delete
    for m in diff["modules"]["create"]:
        cmd = ["planecli", "module", "create", m["name"], "-p", project]
        if m.get("description"):
            cmd += ["-d", m["description"]]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, env=plane_env)
        if r.returncode == 0:
            print(f"  [+] módulo criado: {m['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao criar módulo '{m['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    for u in diff["modules"]["update"]:
        lv = u["live"]
        target_ref = lv["id"] or lv["name"]
        cmd = ["planecli", "module", "update", target_ref, "-p", project, "-d", u["desired"]["description"]]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, env=plane_env)
        if r.returncode == 0:
            print(f"  [~] módulo atualizado: {lv['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao atualizar módulo '{lv['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    for d in diff["modules"]["delete"]:
        target_ref = d["id"] or d["name"]
        r = subprocess.run(
            ["planecli", "module", "delete", target_ref, "-p", project],
            capture_output=True,
            text=True,
            check=False,
            env=plane_env,
        )
        if r.returncode == 0:
            print(f"  [-] módulo removido: {d['name']}")
        else:
            errors += 1
            print(f"  [!] falha ao remover módulo '{d['name']}': {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)

    # 4. Features (cycles, modules, estimates): API-first informational notice (no Docker)
    if diff["features"]:
        print(
            "  [aviso] Diferenças detectadas em features (cycles/modules/estimates): "
            "a API pública do Plane / planecli não expõe atualização de features do projeto; "
            "ajuste cycles/modules/estimates na UI do Plane se necessário."
        )

    if ctx.has_devos_dir:
        print("==> Recompilando templates dos agentes com a estrutura atualizada...")
        compile_templates(ctx, verbose=False)

    if errors:
        print(f"==> Concluído com {errors} erro(s).", file=sys.stderr)
        return 1
    print("==> Alterações aplicadas no Plane com sucesso!")
    return 0


def pull_plane_structure(
    ctx: ProjectContext,
    project_override: str = "",
    container: str = "plane-api-1",
    auto_yes: bool = False,
) -> int:
    if not ctx.has_devos_dir or not ctx.devos_dir:
        print("Erro: este diretório ainda não possui .devos/. Rode 'devos init -p \"<PROJETO>\"' primeiro.", file=sys.stderr)
        return 1

    project = project_override.strip() or ctx.plane_project
    if not project:
        print("Erro: projeto Plane não definido (.devos/config.toml ou -p).", file=sys.stderr)
        return 1

    plane_env = build_planecli_env(ctx)
    live = fetch_live_plane_state(project, env=plane_env, ctx=ctx, container=container)
    if live is None:
        print(f"Erro: projeto '{project}' não encontrado no Plane (ou planecli indisponível).", file=sys.stderr)
        return 1

    src_default = ctx.devos_home / "defaults" / "plane.yaml"
    default_spec = yaml.safe_load(src_default.read_text(encoding="utf-8")) if src_default.is_file() else {}
    dst_plane = ctx.devos_dir / "plane.yaml"
    existing_spec = yaml.safe_load(dst_plane.read_text(encoding="utf-8")) if dst_plane.is_file() else None
    new_spec = build_plane_spec_from_live(live, default_spec, existing_spec=existing_spec)

    print(f"==> Estado atual no Plane ('{live['project']}'):")
    print(f"    Estados ({len(new_spec['states'])}): {', '.join(s['name'] for s in new_spec['states']) or '(nenhum)'}")
    print(f"    Labels  ({len(new_spec['labels'])}): {', '.join(l['name'] for l in new_spec['labels']) or '(nenhuma)'}")
    print(f"    Módulos ({len(new_spec['modules'])}): {', '.join(m['name'] for m in new_spec['modules']) or '(nenhum)'}")

    if dst_plane.is_file() and not auto_yes:
        if not _ask_explicit_confirmation(
            f"Deseja atualizar '{dst_plane}' com a estrutura atual do Plane (preservando gates/campos locais)? [s/N]: "
        ):
            print("==> Operação cancelada.")
            return 1

    header = (
        f"# Estrutura do Plane importada do projeto '{live['project']}' via 'devos plane pull'\n"
        "# Edite este arquivo e rode 'devos plane apply' para aplicar alterações no Plane (com confirmação explícita).\n"
    )
    dst_plane.write_text(_dump_plane_yaml(new_spec, header), encoding="utf-8")
    print(f"==> Atualizado {dst_plane}")
    _warn_unmatched_agent_triggers(ctx, quiet=False)
    compile_templates(ctx, verbose=False)
    print("==> Templates dos agentes recompilados.")
    return 0


def _cmd_context(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    if args.key:
        data = ctx.to_dict()
        if args.key in data:
            print(data[args.key])
            return 0
        # Traverse config TOML
        cur: Any = ctx.config
        for part in args.key.split("."):
            cur = cur.get(part, "") if isinstance(cur, dict) else ""
        print(cur if isinstance(cur, (str, int, float)) else ("true" if cur is True else ("false" if cur is False else "")))
        return 0
    print(json.dumps(ctx.to_dict(), indent=2, ensure_ascii=False))
    return 0


def _cmd_compile(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    scope = f"projeto '{ctx.project_slug}' ({ctx.agents_dir})" if ctx.has_devos_dir else f"padrão global ({ctx.agents_dir})"
    print(f"==> Compilando agentes YAML [{scope}] -> {ctx.templates_dir}")
    compile_templates(ctx, verbose=True)
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    try:
        res = init_or_migrate_project(
            devos_home=Path(args.devos_home),
            repo_dir=Path(args.repo),
            project_name=args.project or "",
            base_branch=args.base_branch or "",
            test_cmd=args.test_cmd,
            lint_cmd=args.lint_cmd,
            build_cmd=args.build_cmd,
            playbooks=args.playbooks,
            force_overwrite=args.force,
            use_default_plane=args.use_default_plane,
            container=args.container,
            quiet=args.quiet,
            plane_base_url=args.base_url,
            plane_workspace=args.workspace,
        )
    except ValueError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    if args.json_out:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def _cmd_upgrade_registered(args: argparse.Namespace) -> int:
    projects = list_registered_projects()
    if args.extra_repo:
        p = Path(args.extra_repo).resolve()
        if p.is_dir() and ((p / ".devos").is_dir() or (p / ".devos.toml").is_file()):
            if p not in projects:
                projects.append(p)
    if not projects:
        return 0
    print(f"==> Verificando/atualizando {len(projects)} projeto(s) registrado(s)...")
    for repo in projects:
        try:
            print(f"  [projeto] {repo}")
            init_or_migrate_project(
                devos_home=Path(args.devos_home),
                repo_dir=repo,
                force_overwrite=False,
                quiet=False,
            )
        except Exception as exc:
            print(f"  [aviso] não foi possível atualizar {repo}: {exc}", file=sys.stderr)
    return 0


def _cmd_resolve_agent(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    ag = resolve_agent(ctx, args.mode, args.query)
    if not ag:
        return 1
    if args.json_out:
        out = dict(ag)
        out.pop("raw", None)
        out["template_name"] = ctx.template_name(ag["name"])
        out["fallback_template_name"] = ctx.template_name(ag["name"], "-fallback") if ag["has_fallback"] else ""
        out["template_path"] = str((ctx.templates_dir / f"{out['template_name']}.md").resolve())
        out["fallback_template_path"] = (
            str((ctx.templates_dir / f"{out['fallback_template_name']}.md").resolve())
            if ag["has_fallback"]
            else ""
        )
        print(json.dumps(out, ensure_ascii=False))
        return 0
    print(
        "\t".join(
            [
                ag["name"],
                ag["ws_mode"],
                "1" if ag["has_fallback"] else "0",
                ag["fallback_command"],
                ag["fallback_model"] or "(default)",
                ctx.template_name(ag["name"]),
                ctx.template_name(ag["name"], "-fallback") if ag["has_fallback"] else "",
                str(ctx.templates_dir),
            ]
        )
    )
    return 0


def _cmd_agents_ls(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    scope = f"PROJETO '{ctx.project_slug}' ({ctx.agents_dir})" if ctx.has_devos_dir else f"GLOBAL ({ctx.agents_dir})"
    print(f"Escopo: {scope} | Plane: {ctx.plane_project or '(não definido)'} | Instância: {ctx.plane_instance_key}")
    print(
        f"{'AGENTE':<14} {'ATIVO':<6} {'PRIMARY':<32} {'FALLBACK':<26} {'WS':<9} {'SKILLS':<18} {'PLANE USER':<26} {'GATILHOS PLANE'}"
    )
    print("-" * 160)
    for ag in load_agents(ctx, include_disabled=True):
        cmd_cli = (ag["command"].split() or ["?"])[0]
        primary_col = f"{cmd_cli}/{ag['model'] or '(default)'}"
        if ag["has_fallback"]:
            fb_cli = (ag["fallback_command"].split() or ["?"])[0]
            fb_col = f"{fb_cli}/{ag['fallback_model'] or '(default)'}"
        else:
            fb_col = "-"
        email = ag["plane_user"]["email"]
        tok_info = resolve_plane_env(ctx, base_agent=ag["name"], plane_email=email)
        has_tok = bool(tok_info["PLANE_API_KEY"])
        user_col = f"{email} {'[ok]' if has_tok else '[--]'}"
        skills, _ = resolve_agent_skills(ctx, ag["name"], ag["raw"])
        sk_col = ",".join(s["id"] for s in skills[:3]) + ("..." if len(skills) > 3 else "")
        sk_col = sk_col or "-"
        trig_str = ", ".join(ag["triggers"]) if ag["triggers"] else "(manual / gerente)"
        enabled = "sim" if ag["enabled"] else "não"
        print(
            f"{ag['name']:<14} {enabled:<6} {primary_col:<32} {fb_col:<26} {ag['ws_mode']:<9} {sk_col:<18} {user_col:<26} {trig_str}"
        )
    return 0


def _cmd_agents_json(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    items = []
    for ag in load_agents(ctx, include_disabled=False):
        items.append(
            {
                "name": ag["name"],
                **ag["plane_user"],
            }
        )
    print(json.dumps(items, ensure_ascii=False))
    return 0


def _cmd_check_gate(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    labels = [x.strip() for x in (args.labels or "").split(",") if x.strip()]
    is_gate, msg = check_plane_gate(ctx, args.state, labels=labels)
    if is_gate:
        print(msg)
        return 0
    return 1


def _cmd_playbooks_ls(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    scope = f"PROJETO '{ctx.project_slug}'" if ctx.has_devos_dir else "GLOBAL"
    active, missing = resolve_project_playbooks(ctx)
    catalog_dir = ctx.devos_home / "playbooks"
    catalog = _discover_local_playbook_names(catalog_dir)

    print(f"Escopo: {scope} | Diretório local: {ctx.playbooks_dirs[0] if ctx.playbooks_dirs else '-'}")
    print("")
    print("Playbooks ativos neste projeto:")
    if active:
        for pb in active:
            print(f"  - {pb['id']:<20} ({pb['source']}) — {pb['path']}")
    else:
        print("  (nenhum ativo — copie ou crie arquivos .md em .devos/playbooks/ ou configure [playbooks] enabled em .devos/config.toml)")
    if missing:
        print(f"  [aviso] Faltando: {', '.join(missing)}")
    print("")
    print(f"Catálogo do toolkit ({catalog_dir}):")
    for name in catalog:
        print(f"  - {name}")
    if not catalog:
        print("  (vazio)")
    return 0


def run_doctor(
    ctx: ProjectContext,
    container: str = "plane-api-1",
    live_checks: bool = True,
    check_sandbox: bool = False,
) -> dict[str, Any]:
    checks: list[dict[str, str]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"check": name, "status": status, "detail": detail})

    # 1. Core tools
    core_tools: list[tuple[str, bool]] = [
        ("python3", True),
        ("git", True),
        ("planecli", False),
        ("ai-memory", False),
    ]
    if check_sandbox:
        core_tools.append(("docker", False))

    for tool, required in core_tools:
        found = shutil.which(tool)
        if found:
            add(f"tool:{tool}", "ok", found)
        else:
            add(f"tool:{tool}", "error" if required else "warn", "não encontrado no PATH")

    has_herdr = bool(shutil.which("herdr"))
    has_hc = bool(shutil.which("hc"))
    if has_herdr or has_hc:
        avail = [t for t, ok in (("herdr", has_herdr), ("hc", has_hc)) if ok]
        add("tool:herdr-runtime", "ok", ", ".join(avail))
    else:
        add("tool:herdr-runtime", "warn", "nem 'herdr' nem 'hc' encontrados no PATH")

    # 2. Project context & structure
    if ctx.has_devos_dir and ctx.devos_dir:
        add("project:structure", "ok", f".devos/ detectado em {ctx.repo_root} (slug={ctx.project_slug})")
        if ctx.repo_root and (ctx.repo_root / ".devos.toml").is_file():
            add("project:legacy-toml", "warn", ".devos.toml legado ainda presente; rode 'devos init' para consolidar")
    elif ctx.is_project and ctx.repo_root:
        add("project:structure", "warn", f"usando .devos.toml legado em {ctx.repo_root}; rode 'devos init' para migrar para .devos/")
    else:
        add("project:structure", "ok", "modo GLOBAL (fora de um repositório configurado com .devos/)")

    # 3. Config & commands
    if ctx.is_project:
        if ctx.plane_project:
            add("config:plane-project", "ok", ctx.plane_project)
        else:
            add("config:plane-project", "warn", "plane.project não definido em .devos/config.toml")
        cmds = ctx.config.get("commands") if isinstance(ctx.config.get("commands"), dict) else {}
        filled = [k for k in ("test", "lint", "build") if str(cmds.get(k) or "").strip()]
        if filled:
            add("config:commands", "ok", ", ".join(filled))
        else:
            add("config:commands", "warn", "commands.test/lint/build vazios em .devos/config.toml")

        ai_mem = ctx.repo_root / ".ai-memory.toml" if ctx.repo_root else None
        if ai_mem and ai_mem.is_file():
            add("memory:marker", "ok", str(ai_mem))
        else:
            add("memory:marker", "warn", ".ai-memory.toml ausente na raiz (recomendado para worktrees não fragmentarem a memória)")

    # Plane effective connection
    base_url_disp = ctx.effective_plane_base_url or "(padrão)"
    ws_disp = ctx.effective_plane_workspace or "(padrão)"
    proj_disp = ctx.plane_project or "(não definido)"
    add(
        "plane:connection",
        "ok",
        f"base_url={base_url_disp} | workspace={ws_disp} | project={proj_disp} | instance={ctx.plane_instance_key}",
    )

    # 4. Plane YAML
    plane_spec = load_plane_spec(ctx)
    states = [s for s in (plane_spec.get("states") or []) if isinstance(s, dict) and s.get("name")]
    if states:
        add("plane:spec", "ok", f"{len(states)} estados em {ctx.plane_yaml_path}")
    else:
        add("plane:spec", "error", f"nenhum estado válido em {ctx.plane_yaml_path}")

    state_names_lower = {str(s["name"]).strip().lower() for s in states}

    # 5. Agents, triggers, templates & tokens
    agents = load_agents(ctx, include_disabled=False)
    if not agents:
        add("agents:active", "error", f"nenhum agente ativo encontrado em {ctx.agents_dir}")
    else:
        invalid_agents: list[str] = []
        unmatched_triggers: list[str] = []
        missing_templates: list[str] = []
        missing_tokens: list[str] = []
        token_sources: set[str] = set()

        for ag in agents:
            if not ag["command"] or ag["ws_mode"] not in ("repo", "worktree"):
                invalid_agents.append(ag["name"])
            for trig in ag["triggers"]:
                if state_names_lower and trig.strip().lower() not in state_names_lower:
                    unmatched_triggers.append(f"{ag['name']}:{trig}")
            tpl_file = ctx.templates_dir / f"{ctx.template_name(ag['name'])}.md"
            if not tpl_file.is_file():
                missing_templates.append(ag["name"])
            tok_res = resolve_plane_env(
                ctx,
                base_agent=ag["name"],
                plane_email=ag["plane_user"]["email"],
            )
            if not tok_res["PLANE_API_KEY"] or tok_res["token_source"] == "missing":
                missing_tokens.append(ag["name"])
            else:
                token_sources.add(tok_res["token_source"])

        if invalid_agents:
            add("agents:active", "error", f"agentes inválidos: {', '.join(invalid_agents)}")
        else:
            add("agents:active", "ok", f"{len(agents)} agentes ativos em {ctx.agents_dir}")

        if unmatched_triggers:
            add("agents:triggers", "warn", f"triggers sem estado correspondente em plane.yaml: {', '.join(unmatched_triggers)}")
        else:
            add("agents:triggers", "ok", "todos os triggers batem com plane.yaml")

        if missing_templates:
            add("agents:templates", "warn", f"templates não compilados para: {', '.join(missing_templates)} (rode 'devos agents reload')")
        else:
            add("agents:templates", "ok", f"templates compilados em {ctx.templates_dir}")

        if missing_tokens:
            add(
                "plane:agent-tokens",
                "warn",
                f"tokens ausentes para: {', '.join(missing_tokens)} "
                "(rode 'devos plane auth set <agente>' ou 'devos plane auth set --default')",
            )
        elif token_sources <= {"scoped:default", "legacy:default"}:
            add("plane:agent-tokens", "ok", "usando token compartilhado (_default)")
        elif token_sources <= {"env", "plane_api"}:
            add("plane:agent-tokens", "ok", f"usando token via {', '.join(sorted(token_sources))}")
        else:
            add("plane:agent-tokens", "ok", "todos os agentes ativos possuem token no Plane")

    # 6. Skills & broken symlinks
    missing_skills: set[str] = set()
    for ag in agents:
        _, miss = resolve_agent_skills(ctx, ag["name"], ag["raw"])
        missing_skills.update(miss)
    if missing_skills:
        add("skills:resolved", "warn", f"skills configuradas mas ausentes: {', '.join(sorted(missing_skills))}")
    else:
        add("skills:resolved", "ok", f"skills resolvidas via {ctx.skills_yaml_path}")

    if ctx.is_project and ctx.repo_root:
        repo_skills_dir = ctx.repo_root / ".agents" / "skills"
        broken = [e.name for e in repo_skills_dir.iterdir() if e.is_symlink() and not e.exists()] if repo_skills_dir.is_dir() else []
        if broken:
            add("skills:symlinks", "warn", f"symlinks quebrados em .agents/skills/: {', '.join(broken)} (rode 'devos skills sync')")
        else:
            add("skills:symlinks", "ok", "sem symlinks quebrados em .agents/skills/")

    # 7. Playbooks
    active_pbs, missing_pbs = resolve_project_playbooks(ctx)
    if missing_pbs:
        add("playbooks", "warn", f"playbooks ausentes: {', '.join(missing_pbs)}")
    elif active_pbs:
        add("playbooks", "ok", ", ".join(p["id"] for p in active_pbs))
    else:
        add("playbooks", "ok", "nenhum playbook específico configurado (opcional em .devos/playbooks/)")

    # 8. Optional live checks
    if live_checks:
        plane_env = build_planecli_env(ctx)
        if shutil.which("planecli"):
            try:
                r = subprocess.run(
                    ["planecli", "--no-cache", "whoami"],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=8,
                    env=plane_env,
                )
                if r.returncode == 0:
                    who = (r.stdout.strip().splitlines() or ["autenticado"])[0]
                    add("live:plane-api", "ok", f"{who} (base_url={base_url_disp}, workspace={ws_disp})")
                else:
                    add(
                        "live:plane-api",
                        "warn",
                        f"planecli não autenticado ou Plane inacessível (base_url={base_url_disp}, workspace={ws_disp})",
                    )
            except Exception:
                add("live:plane-api", "warn", "timeout ou erro ao consultar planecli whoami")

            if ctx.plane_project:
                try:
                    rp = subprocess.run(
                        ["planecli", "--no-cache", "project", "show", ctx.plane_project, "--json"],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=8,
                        env=plane_env,
                    )
                    if rp.returncode == 0:
                        add(
                            "live:plane-project",
                            "ok",
                            f"projeto '{ctx.plane_project}' acessível (base_url={base_url_disp}, workspace={ws_disp})",
                        )
                    else:
                        add(
                            "live:plane-project",
                            "warn",
                            f"projeto '{ctx.plane_project}' não encontrado ou inacessível na instância Plane",
                        )
                except Exception:
                    add("live:plane-project", "warn", "timeout ou erro ao consultar projeto no Plane")

        if check_sandbox and shutil.which("docker"):
            if _docker_plane_running(container):
                add("live:plane-docker", "ok", f"container '{container}' rodando")
            else:
                add("live:plane-docker", "warn", f"container '{container}' não está rodando (ou inacessível)")

    summary = {
        "ok": sum(1 for c in checks if c["status"] == "ok"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "error": sum(1 for c in checks if c["status"] == "error"),
    }
    return {"context": ctx.to_dict(), "summary": summary, "checks": checks}


def _cmd_doctor(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    report = run_doctor(
        ctx,
        container=args.container,
        live_checks=not args.no_live,
        check_sandbox=args.check_sandbox,
    )
    if args.json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        scope = f"PROJETO '{ctx.project_slug}' ({ctx.repo_root})" if ctx.has_devos_dir else (
            f"LEGADO '{ctx.project_slug}' ({ctx.repo_root})" if ctx.is_project else "GLOBAL"
        )
        print(f"devos doctor — Escopo: {scope}")
        print("-" * 78)
        for item in report["checks"]:
            tag = {"ok": "  [OK]  ", "warn": " [AVISO]", "error": " [ERRO] "}.get(item["status"], "  [??]  ")
            print(f"{tag} {item['check']:<24} {item['detail']}")
        print("-" * 78)
        s = report["summary"]
        print(f"Resumo: {s['ok']} ok | {s['warn']} avisos | {s['error']} erros")
    return 1 if report["summary"]["error"] > 0 else 0


def _cmd_plane_show(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    print(f"Arquivo: {ctx.plane_yaml_path}")
    print("")
    print(render_plane_protocol_section(ctx))
    return 0


def _cmd_plane_apply(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    return apply_plane_structure(
        ctx,
        project_override=args.project or "",
        container=args.container,
        dry_run=args.dry_run,
        auto_yes=args.yes,
    )


def _cmd_plane_pull(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    return pull_plane_structure(
        ctx,
        project_override=args.project or "",
        container=args.container,
        auto_yes=args.yes,
    )


def _cmd_plane_env(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    resolved = resolve_plane_env(
        ctx,
        agent_name=args.agent,
        base_agent=args.base_agent,
        plane_email=args.plane_email,
        base_url_override=args.base_url,
        workspace_override=args.workspace,
    )
    if args.shell:
        for key in ("PLANE_BASE_URL", "PLANE_WORKSPACE"):
            if resolved[key]:
                print(f"export {key}={shlex.quote(resolved[key])}")
        if resolved["PLANE_API_KEY"] and resolved["token_source"] != "env":
            print(f"export PLANE_API_KEY={shlex.quote(resolved['PLANE_API_KEY'])}")
        return 0
    print(json.dumps(resolved, indent=2, ensure_ascii=False))
    return 0


def _cmd_plane_auth_set(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    raw_agent = (args.agent or "").strip()
    is_default = bool(args.is_default or raw_agent.lower() == "default")
    agent = "" if raw_agent.lower() == "default" else raw_agent

    if args.is_default and agent:
        print("Erro: não informe nome de agente junto com --default.", file=sys.stderr)
        return 1
    if not is_default and not agent:
        print("Erro: informe o nome do agente ou use --default.", file=sys.stderr)
        return 1

    resolved_meta = resolve_plane_env(
        ctx,
        base_url_override=args.base_url,
        workspace_override=args.workspace,
    )
    instance_key = resolved_meta["instance_key"]

    if args.token is not None:
        token = args.token.strip()
    elif args.token_stdin:
        token = sys.stdin.read().strip()
    elif sys.stdin.isatty():
        label = "_default" if is_default else agent
        try:
            token = getpass.getpass(f"Token da API do Plane para '{label}' ({instance_key}): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("")
            return 1
    else:
        print(
            "Erro: token não informado. Use --token, --token-stdin ou execute em terminal interativo.",
            file=sys.stderr,
        )
        return 1

    if not token:
        print("Erro: token vazio não pode ser salvo.", file=sys.stderr)
        return 1

    secrets_dir = ctx.devos_home / "secrets"
    tokens_dir = _plane_tokens_base_dir(ctx)
    instances_dir = tokens_dir / "instances"
    instance_dir = instances_dir / instance_key
    for d in (secrets_dir, tokens_dir, instances_dir, instance_dir):
        _ensure_private_dir(d)

    if is_default:
        target_file = instance_dir / "_default.token"
    else:
        email = (args.email or "").strip()
        if not email:
            _, email = _infer_agent_email(ctx, base_agent=agent)
        if email:
            by_email_dir = instance_dir / "by-email"
            _ensure_private_dir(by_email_dir)
            target_file = by_email_dir / f"{sanitize_email_key(email)}.token"
        else:
            target_file = instance_dir / f"{agent}.token"

    target_file.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(target_file, 0o600)
    except OSError:
        pass

    print(f"==> Token salvo em {target_file} (instância={instance_key})")

    if args.check:
        if not shutil.which("planecli"):
            print("Erro: planecli não encontrado no PATH para validar token.", file=sys.stderr)
            return 1
        env = build_planecli_env(
            ctx,
            api_key=token,
            base_url_override=args.base_url,
            workspace_override=args.workspace,
        )
        try:
            r = subprocess.run(
                ["planecli", "--no-cache", "whoami"],
                capture_output=True,
                text=True,
                check=False,
                timeout=8,
                env=env,
            )
        except Exception as exc:
            print(f"  [check erro] falha ao executar planecli whoami: {exc}", file=sys.stderr)
            return 1
        if r.returncode == 0:
            who = (r.stdout.strip().splitlines() or ["autenticado"])[0]
            print(f"  [check ok] {who}")
        else:
            err_msg = (r.stderr or r.stdout).strip()[:200] or "falha na autenticação"
            print(f"  [check erro] {err_msg}", file=sys.stderr)
            return 1

    return 0


def _cmd_plane_auth_status(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    default_res = resolve_plane_env(
        ctx,
        base_url_override=args.base_url,
        workspace_override=args.workspace,
    )
    base_url = default_res["PLANE_BASE_URL"]
    workspace = default_res["PLANE_WORKSPACE"]
    instance_key = default_res["instance_key"]

    tokens_dir = _plane_tokens_base_dir(ctx)
    scoped_default_file = tokens_dir / "instances" / instance_key / "_default.token"
    legacy_default_file = tokens_dir / "_default.token"

    agents = load_agents(ctx, include_disabled=False)
    agent_rows: list[dict[str, Any]] = []
    for ag in agents:
        email = ag["plane_user"]["email"]
        res = resolve_plane_env(
            ctx,
            base_agent=ag["name"],
            plane_email=email,
            base_url_override=args.base_url,
            workspace_override=args.workspace,
        )
        agent_rows.append(
            {
                "agent": ag["name"],
                "email": email,
                "token_source": res["token_source"],
                "token_file": res["token_file"],
                "has_token": bool(res["PLANE_API_KEY"]),
                "_api_key": res["PLANE_API_KEY"],
            }
        )

    check_errors = False
    any_resolved = bool(default_res["PLANE_API_KEY"]) or any(r["has_token"] for r in agent_rows)

    if args.check:
        whoami_cache: dict[str, tuple[str, str]] = {}

        def _validate_tok(tok: str) -> tuple[str, str]:
            if not tok:
                return "sem token", "-"
            if tok in whoami_cache:
                return whoami_cache[tok]
            if not shutil.which("planecli"):
                res_pair = ("erro", "planecli não encontrado no PATH")
                whoami_cache[tok] = res_pair
                return res_pair
            env = build_planecli_env(
                ctx,
                api_key=tok,
                base_url_override=args.base_url,
                workspace_override=args.workspace,
            )
            try:
                r = subprocess.run(
                    ["planecli", "--no-cache", "whoami"],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=8,
                    env=env,
                )
                if r.returncode == 0:
                    who = (r.stdout.strip().splitlines() or ["autenticado"])[0]
                    res_pair = ("ok", who)
                else:
                    msg = (r.stderr or r.stdout).strip().splitlines()
                    res_pair = ("erro", (msg[0] if msg else "falha na autenticação")[:120])
            except Exception as exc:
                res_pair = ("erro", str(exc)[:120])
            whoami_cache[tok] = res_pair
            return res_pair

        def_status, def_detail = _validate_tok(default_res["PLANE_API_KEY"])
        if def_status == "erro":
            check_errors = True

        for row in agent_rows:
            st, det = _validate_tok(row["_api_key"])
            row["check_status"] = st
            row["check_detail"] = det
            if st == "erro":
                check_errors = True
    else:
        def_status, def_detail = ("", "")

    clean_rows = [{k: v for k, v in r.items() if k != "_api_key"} for r in agent_rows]
    payload: dict[str, Any] = {
        "base_url": base_url,
        "workspace": workspace,
        "instance_key": instance_key,
        "default_token": {
            "scoped_exists": scoped_default_file.is_file(),
            "scoped_path": str(scoped_default_file),
            "legacy_exists": legacy_default_file.is_file(),
            "token_source": default_res["token_source"],
            "token_file": default_res["token_file"],
        },
        "agents": clean_rows,
    }
    if args.check:
        payload["default_token"]["check_status"] = def_status
        payload["default_token"]["check_detail"] = def_detail

    if args.json_out:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(
            f"Instância Plane: base_url={base_url or '(padrão)'} | "
            f"workspace={workspace or '(padrão)'} | instance_key={instance_key}"
        )
        def_state = (
            f"presente ({scoped_default_file})"
            if scoped_default_file.is_file()
            else f"ausente (fallback atual: {default_res['token_source']})"
        )
        if args.check and def_status:
            def_state += f" -> {def_status} ({def_detail})"
        print(f"Token _default (instância): {def_state}")
        print("")
        if args.check:
            print(f"{'AGENTE':<16} {'EMAIL':<30} {'FONTE':<16} {'CHECK':<10} {'DETALHE'}")
            print("-" * 100)
            for r in clean_rows:
                print(
                    f"{r['agent']:<16} {r['email']:<30} {r['token_source']:<16} "
                    f"{r.get('check_status', ''):<10} {r.get('check_detail', '')}"
                )
        else:
            print(f"{'AGENTE':<16} {'EMAIL':<30} {'FONTE':<16} {'ARQUIVO'}")
            print("-" * 100)
            for r in clean_rows:
                print(f"{r['agent']:<16} {r['email']:<30} {r['token_source']:<16} {r['token_file'] or '-'}")

    if args.check and (check_errors or not any_resolved):
        return 1
    return 0


def _cmd_plane_auth_remove(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    raw_agent = (args.agent or "").strip()
    is_default = bool(args.is_default or raw_agent.lower() == "default")
    agent = "" if raw_agent.lower() == "default" else raw_agent

    if args.is_default and agent:
        print("Erro: não informe nome de agente junto com --default.", file=sys.stderr)
        return 1
    if not is_default and not agent:
        print("Erro: informe o nome do agente ou use --default.", file=sys.stderr)
        return 1

    instance_key = resolve_plane_env(
        ctx,
        base_url_override=args.base_url,
        workspace_override=args.workspace,
    )["instance_key"]
    instance_dir = _plane_tokens_base_dir(ctx) / "instances" / instance_key

    candidates: list[Path] = []
    if is_default:
        candidates.append(instance_dir / "_default.token")
    else:
        explicit_email = (args.email or "").strip()
        if explicit_email:
            candidates.append(instance_dir / "by-email" / f"{sanitize_email_key(explicit_email)}.token")
        else:
            _, inferred_email = _infer_agent_email(ctx, base_agent=agent)
            if inferred_email:
                candidates.append(instance_dir / "by-email" / f"{sanitize_email_key(inferred_email)}.token")
            candidates.append(instance_dir / f"{agent}.token")

    removed: list[Path] = []
    for cand in candidates:
        if cand.is_file():
            cand.unlink()
            removed.append(cand)

    if removed:
        for p in removed:
            print(f"==> Token removido: {p}")
    else:
        print(f"==> Nenhum token encontrado para remover na instância '{instance_key}'.")
    return 0


def _cmd_skills_ls(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    spec = load_skills_spec(ctx)
    scope = f"PROJETO '{ctx.project_slug}'" if ctx.has_devos_dir else "GLOBAL"
    print(f"Escopo: {scope} | Config: {ctx.skills_yaml_path} | sync_to_repo={spec.get('sync_to_repo', True)}")
    print("")
    base_names = resolve_project_skill_names(ctx)
    print(f"{'SKILL':<24} {'ORIGEM':<10} {'CAMINHO'}")
    print("-" * 90)
    for n in base_names:
        entry = resolve_skill_entry(ctx, n)
        if entry:
            print(f"{entry['id']:<24} {entry['source']:<10} {entry['skill_file']}")
        else:
            print(f"{n:<24} {'FALTANDO':<10} -")
    print("")
    print("Por agente:")
    for ag in load_agents(ctx, include_disabled=False):
        sks, miss = resolve_agent_skills(ctx, ag["name"], ag["raw"])
        ok_str = ", ".join(s["id"] for s in sks) or "(nenhuma)"
        miss_str = f" [faltando: {', '.join(miss)}]" if miss else ""
        print(f"  - {ag['name']:<14}: {ok_str}{miss_str}")
    return 0


def _cmd_skills_sync(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=args.global_mode)
    target = Path(args.target).resolve() if args.target else None
    res = sync_repo_skills(ctx, target_repo_dir=target)
    if res.get("skipped"):
        print("==> Sincronização de skills ignorada (sync_to_repo=false ou fora de um projeto).")
        return 0
    print(f"==> Skills sincronizadas em {res['dest']}: {', '.join(res['synced']) or '(nenhuma)'}")
    if res.get("missing"):
        print(f"  [aviso] Skills não encontradas: {', '.join(res['missing'])}", file=sys.stderr)
    return 0


def _cmd_resolve_model(args: argparse.Namespace) -> int:
    ctx = resolve_project_context(args.devos_home, args.repo, force_global=False)
    models = ctx.config.get("models") or {}
    fb_models = ctx.config.get("fallback_models") or {}
    if args.is_fallback:
        val = fb_models.get(args.agent_name) or fb_models.get(args.base_agent) or models.get(args.agent_name) or ""
    else:
        val = models.get(args.agent_name) or models.get(args.base_agent) or ""
    print(str(val).strip())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="devos_lib.py")
    parser.add_argument("--devos-home", required=True)
    parser.add_argument("--repo", default=os.getcwd())
    parser.add_argument("--global", dest="global_mode", action="store_true")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ctx = sub.add_parser("context")
    p_ctx.add_argument("--key", default="")
    p_ctx.set_defaults(func=_cmd_context)

    p_comp = sub.add_parser("compile")
    p_comp.set_defaults(func=_cmd_compile)

    p_init = sub.add_parser("init")
    p_init.add_argument("-p", "--project", default="")
    p_init.add_argument("--base-url", default=None)
    p_init.add_argument("--workspace", default=None)
    p_init.add_argument("--base-branch", default="")
    p_init.add_argument("--test-cmd", default=None)
    p_init.add_argument("--lint-cmd", default=None)
    p_init.add_argument("--build-cmd", default=None)
    p_init.add_argument("--playbook", dest="playbooks", action="append", default=[])
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--use-default-plane", action="store_true")
    p_init.add_argument("-c", "--container", default=os.environ.get("PLANE_API_CONTAINER", "plane-api-1"))
    p_init.add_argument("--quiet", action="store_true")
    p_init.add_argument("--json", dest="json_out", action="store_true")
    p_init.set_defaults(func=_cmd_init)

    p_upg = sub.add_parser("upgrade-registered")
    p_upg.add_argument("--extra-repo", default="")
    p_upg.set_defaults(func=_cmd_upgrade_registered)

    p_res = sub.add_parser("resolve-agent")
    p_res.add_argument("mode", choices=["by-name", "by-state"])
    p_res.add_argument("query")
    p_res.add_argument("--json", dest="json_out", action="store_true")
    p_res.set_defaults(func=_cmd_resolve_agent)

    p_als = sub.add_parser("agents-ls")
    p_als.set_defaults(func=_cmd_agents_ls)

    p_aj = sub.add_parser("agents-json")
    p_aj.set_defaults(func=_cmd_agents_json)

    p_gate = sub.add_parser("check-gate")
    p_gate.add_argument("state")
    p_gate.add_argument("--labels", default="")
    p_gate.set_defaults(func=_cmd_check_gate)

    p_pls = sub.add_parser("playbooks-ls")
    p_pls.set_defaults(func=_cmd_playbooks_ls)

    p_doc = sub.add_parser("doctor")
    p_doc.add_argument("-c", "--container", default=os.environ.get("PLANE_API_CONTAINER", "plane-api-1"))
    p_doc.add_argument("--no-live", action="store_true")
    p_doc.add_argument("--sandbox", "--check-docker", dest="check_sandbox", action="store_true")
    p_doc.add_argument("--json", dest="json_out", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    p_penv = sub.add_parser("plane-env")
    p_penv.add_argument("--agent", default="")
    p_penv.add_argument("--base-agent", default="")
    p_penv.add_argument("--plane-email", default="")
    p_penv.add_argument("--base-url", default="")
    p_penv.add_argument("--workspace", default="")
    p_penv.add_argument("--shell", action="store_true")
    p_penv.add_argument("--json", dest="json_out", action="store_true")
    p_penv.set_defaults(func=_cmd_plane_env)

    p_paset = sub.add_parser("plane-auth-set")
    p_paset.add_argument("agent", nargs="?", default="")
    p_paset.add_argument("--default", dest="is_default", action="store_true")
    p_paset.add_argument("--email", default="")
    p_paset.add_argument("--token", default=None)
    p_paset.add_argument("--token-stdin", action="store_true")
    p_paset.add_argument("--base-url", default="")
    p_paset.add_argument("--workspace", default="")
    p_paset.add_argument("--check", action="store_true")
    p_paset.set_defaults(func=_cmd_plane_auth_set)

    p_past = sub.add_parser("plane-auth-status")
    p_past.add_argument("--check", action="store_true")
    p_past.add_argument("--base-url", default="")
    p_past.add_argument("--workspace", default="")
    p_past.add_argument("--json", dest="json_out", action="store_true")
    p_past.set_defaults(func=_cmd_plane_auth_status)

    p_parm = sub.add_parser("plane-auth-remove")
    p_parm.add_argument("agent", nargs="?", default="")
    p_parm.add_argument("--default", dest="is_default", action="store_true")
    p_parm.add_argument("--email", default="")
    p_parm.add_argument("--base-url", default="")
    p_parm.add_argument("--workspace", default="")
    p_parm.set_defaults(func=_cmd_plane_auth_remove)

    p_pshow = sub.add_parser("plane-show")
    p_pshow.set_defaults(func=_cmd_plane_show)

    p_papply = sub.add_parser("plane-apply")
    p_papply.add_argument("-p", "--project", default="")
    p_papply.add_argument("-c", "--container", default=os.environ.get("PLANE_API_CONTAINER", "plane-api-1"))
    p_papply.add_argument("--dry-run", "--plan", dest="dry_run", action="store_true")
    p_papply.add_argument("--yes", "-y", action="store_true")
    p_papply.set_defaults(func=_cmd_plane_apply)

    p_psync = sub.add_parser("plane-sync-structure")
    p_psync.add_argument("-p", "--project", default="")
    p_psync.add_argument("-c", "--container", default=os.environ.get("PLANE_API_CONTAINER", "plane-api-1"))
    p_psync.add_argument("--dry-run", "--plan", dest="dry_run", action="store_true")
    p_psync.add_argument("--yes", "-y", action="store_true")
    p_psync.set_defaults(func=_cmd_plane_apply)

    p_ppull = sub.add_parser("plane-pull")
    p_ppull.add_argument("-p", "--project", default="")
    p_ppull.add_argument("-c", "--container", default=os.environ.get("PLANE_API_CONTAINER", "plane-api-1"))
    p_ppull.add_argument("--yes", "-y", action="store_true")
    p_ppull.set_defaults(func=_cmd_plane_pull)

    p_sls = sub.add_parser("skills-ls")
    p_sls.set_defaults(func=_cmd_skills_ls)

    p_ssync = sub.add_parser("skills-sync")
    p_ssync.add_argument("--target", default="")
    p_ssync.set_defaults(func=_cmd_skills_sync)

    p_rmod = sub.add_parser("resolve-model")
    p_rmod.add_argument("agent_name")
    p_rmod.add_argument("base_agent")
    p_rmod.add_argument("--fallback", dest="is_fallback", action="store_true")
    p_rmod.set_defaults(func=_cmd_resolve_model)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
