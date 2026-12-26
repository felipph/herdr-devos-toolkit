#!/usr/bin/env python3
"""Unified runtime abstraction for Herdr TUI (`herdr`) and Herdr Core/GUI (`hc` + `herdr-app`)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Allow importing devos_lib from the same scripts/ directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
import devos_lib  # noqa: E402


ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
HERDR_SETTLED_STATUSES = ("idle", "done", "blocked", "error")
HERDR_WAIT_SLICE_SECONDS = 15.0
# CLI executable -> `herdr agent start --kind` value
HERDR_NATIVE_KINDS: dict[str, str] = {
    "agy": "agy",
    "cursor-agent": "cursor",
    "cursor": "cursor",
    "claude": "claude",
    "codex": "codex",
    "gemini": "gemini",
    "opencode": "opencode",
    "kiro-cli": "kiro",
    "kiro": "kiro",
    "grok": "grok",
    "pi": "pi",
    "cline": "cline",
    "droid": "droid",
    "amp": "amp",
    "hermes": "hermes",
    "kilo": "kilo",
    "qwen": "qwen",
}
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")
BUSY_TOKENS = ("ctrl+c to stop", "Thinking", "Running", "Generating", "Waiting", "Retrying in")
READY_PROMPTS = (
    "Add a follow-up",
    "Plan, search, build anything",
    "Type a message",
    "Type your message",
    "Ask anything",
    "Send a message",
)
CODE_LINE_RE = re.compile(
    r"^\s*([+\-]{1,3}\s|//|/\*|\*|#\s|def\s+test_|it\(|test\(|assert\b|expect\(|@Test\b)"
)
CREDIT_PATTERNS = [
    (
        re.compile(
            r"\b(out of credits|no credits( left| remaining)?|insufficient[_\s-]credits?|credit balance (is )?(too low|exhausted|empty|zero)|credits? exhausted|ran out of credits|sem cr[eé]ditos|cr[eé]ditos esgotados)\b",
            re.I,
        ),
        "out_of_credits",
    ),
    (
        re.compile(
            r"\b(usage limit( reached| exceeded)?|hit (your |the )?(usage |plan |monthly |spending |credit )?limit|reached (your |the )?(usage |plan |monthly |spending |credit )?limit|monthly (usage |spend )?limit|spend(ing)? limit( reached| exceeded)?|plan limit( reached| exceeded)?|free tier limit|fast requests? limit|limite de uso)\b",
            re.I,
        ),
        "usage_limit",
    ),
    (
        re.compile(
            r"\b(insufficient_quota|quota[_\s-]exceeded|exceeded (your )?(current )?quota|resource_exhausted|out of quota|cota excedida)\b",
            re.I,
        ),
        "quota_exceeded",
    ),
    (
        re.compile(
            r"\b(payment required|billing (hard )?limit|402 payment required|http\s*402|status[:\s]+402|upgrade your plan|enable usage[- ]based pricing|switch to usage[- ]based)\b",
            re.I,
        ),
        "billing_limit",
    ),
    (
        re.compile(
            r"\b(rate[_\s-]limit[_\s-](exceeded|reached|error)|too many requests|http\s*429|status[:\s]+429|error[:\s]+429)\b",
            re.I,
        ),
        "rate_limit",
    ),
]


def detect_herdr_agent_kind(command: str) -> tuple[str | None, list[str]]:
    """Map a CLI command to Herdr's native `--kind`; returns (kind, extra_args) or (None, []) for custom CLIs."""
    try:
        tokens = shlex.split(command or "")
    except ValueError:
        return None, []
    if not tokens:
        return None, []
    kind = HERDR_NATIVE_KINDS.get(Path(tokens[0]).name)
    if not kind:
        return None, []
    # `herdr agent start --kind kiro` already invokes the canonical binary; keep args after it (e.g. `chat`)
    return kind, tokens[1:]


def _herdr_cmd(*args: str) -> list[str]:
    cmd = ["herdr"]
    session = os.environ.get("DEVOS_HERDR_SESSION", "").strip()
    if session:
        cmd += ["--session", session]
    cmd.extend(args)
    return cmd


def _run_json(cmd: list[str]) -> dict[str, Any] | list[Any] | None:
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def _herdr_server_running() -> bool:
    if not shutil.which("herdr"):
        return False
    r = subprocess.run(_herdr_cmd("status"), capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return False
    return "status: running" in (r.stdout or "")


def _herdr_app_running() -> bool:
    if not shutil.which("herdr-app"):
        return False
    r = subprocess.run(["herdr-app", "status"], capture_output=True, text=True, check=False)
    return r.returncode == 0


def detect_runtime(preferred: str = "") -> str:
    pref = (preferred or os.environ.get("DEVOS_RUNTIME") or "auto").strip().lower()
    if pref in ("herdr", "tui", "herdr-tui"):
        return "herdr"
    if pref in ("hc", "gui", "herdr-core", "herdr-app"):
        return "hc"

    # Auto-detection: honor the caller's actual terminal environment first!
    if os.environ.get("HERDR_ENV") == "1" and shutil.which("herdr"):
        return "herdr"
    if (os.environ.get("HC_TERMINAL_ID") or os.environ.get("HC_TERMINAL_SOCKET")) and shutil.which("hc"):
        return "hc"
    if _herdr_app_running() and shutil.which("hc"):
        return "hc"
    if _herdr_server_running():
        return "herdr"
    if shutil.which("hc"):
        return "hc"
    if shutil.which("herdr"):
        return "herdr"
    return "hc"


def _registry_path() -> Path:
    session = os.environ.get("DEVOS_HERDR_SESSION", "").strip()
    suffix = f"-{devos_lib.sanitize_slug(session)}" if session else ""
    return devos_lib.state_dir() / f"herdr-sessions{suffix}.json"


def _load_registry() -> dict[str, dict[str, Any]]:
    p = _registry_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_registry(reg: dict[str, dict[str, Any]]) -> None:
    p = _registry_path()
    p.write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _herdr_live_panes() -> dict[str, dict[str, Any]]:
    data = _run_json(_herdr_cmd("pane", "list"))
    if not isinstance(data, dict):
        return {}
    panes = (data.get("result") or {}).get("panes") or []
    return {str(p.get("pane_id")): p for p in panes if isinstance(p, dict) and p.get("pane_id")}


def _herdr_live_agents() -> dict[str, dict[str, Any]]:
    data = _run_json(_herdr_cmd("agent", "list"))
    if not isinstance(data, dict):
        return {}
    agents = (data.get("result") or {}).get("agents") or []
    by_pane: dict[str, dict[str, Any]] = {}
    for a in agents:
        if isinstance(a, dict) and a.get("pane_id"):
            by_pane[str(a["pane_id"])] = a
    return by_pane


def _herdr_workspaces() -> list[dict[str, Any]]:
    data = _run_json(_herdr_cmd("workspace", "list"))
    if not isinstance(data, dict):
        return []
    return list((data.get("result") or {}).get("workspaces") or [])


def _prune_registry() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    live_panes = _herdr_live_panes()
    reg = _load_registry()
    cleaned = {k: v for k, v in reg.items() if str(v.get("pane_id") or "") in live_panes}
    if len(cleaned) != len(reg):
        _save_registry(cleaned)
    return cleaned, live_panes


def _resolve_herdr_target(target: str) -> tuple[str | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Returns (pane_id, registry_entry, live_pane_info)."""
    reg, live_panes = _prune_registry()
    if target in reg:
        entry = reg[target]
        pid = str(entry.get("pane_id") or "")
        if pid in live_panes:
            return pid, entry, live_panes[pid]
    if target in live_panes:
        for name, entry in reg.items():
            if entry.get("pane_id") == target:
                return target, entry, live_panes[target]
        return target, None, live_panes[target]
    # Also check herdr agent list by agent name
    agents = _herdr_live_agents()
    for pid, ag in agents.items():
        if str(ag.get("name") or "") == target and pid in live_panes:
            entry = next((e for e in reg.values() if e.get("pane_id") == pid), None)
            return pid, entry, live_panes[pid]
    return None, None, None


def _sanitize_herdr_agent_name(raw: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", raw.strip().lower()).strip("-_")
    if not s:
        return "agent"
    if not s[0].isalpha():
        s = "a-" + s
    return s[:32]


def _pick_herdr_workspace(repo_dir: str) -> str:
    env_ws = os.environ.get("HERDR_WORKSPACE_ID", "").strip()
    if env_ws:
        return env_ws
    workspaces = _herdr_workspaces()
    repo_base = Path(repo_dir).name.lower() if repo_dir else ""
    for ws in workspaces:
        if ws.get("focused"):
            return str(ws["workspace_id"])
    for ws in workspaces:
        if str(ws.get("label") or "").lower() == repo_base:
            return str(ws["workspace_id"])
    if workspaces:
        return str(workspaces[0]["workspace_id"])
    # Create a workspace if none exist
    created = _run_json(_herdr_cmd("workspace", "create", "--cwd", repo_dir or os.getcwd()))
    if isinstance(created, dict):
        return str(((created.get("result") or {}).get("workspace") or {}).get("workspace_id") or "")
    return ""


def _read_template_parts(template_path: Path) -> tuple[dict[str, Any], str]:
    meta_path = template_path.with_suffix(".meta.json")
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    raw = template_path.read_text(encoding="utf-8") if template_path.is_file() else ""
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            body = parts[2].strip()
            if not meta.get("full_command"):
                for ln in parts[1].splitlines():
                    if ln.startswith("command:"):
                        meta["full_command"] = ln.split(":", 1)[1].strip()
    return meta, body


def _find_credit_error(raw_screen: str) -> tuple[str, str]:
    clean = ANSI_RE.sub("", raw_screen or "")
    lines = [ln for ln in clean.splitlines() if ln.strip()]
    for ln in reversed(lines[-35:]):
        if CODE_LINE_RE.match(ln):
            continue
        for pat, reason in CREDIT_PATTERNS:
            if pat.search(ln):
                return reason, ln.strip()[:200]
    return "", ""


def _wait_shell_ready(pane_id: str, timeout: float = 4.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = _run_json(_herdr_cmd("pane", "process-info", "--pane", pane_id))
        if isinstance(info, dict):
            res = info.get("result") or {}
            # Once shell process is up, wait a brief moment for prompt init
            if res.get("foreground_pid") or res.get("shell_pid") or res.get("process"):
                time.sleep(0.35)
                return
        time.sleep(0.2)


def _wait_generic_boot(pane_id: str, timeout: float = 12.0) -> None:
    """Simple boot wait for CLIs Herdr cannot start natively: screen shows output that stays stable for 2s."""
    deadline = time.time() + timeout
    last_clean = ""
    stable_since: float | None = None
    while time.time() < deadline:
        rd = subprocess.run(
            _herdr_cmd("pane", "read", pane_id, "--source", "recent-unwrapped", "--lines", "30"),
            capture_output=True,
            text=True,
            check=False,
        )
        clean = ANSI_RE.sub("", rd.stdout or "").strip()
        started = bool(clean) and "devos-agent-exec" not in clean.splitlines()[-1]
        if started and clean == last_clean:
            if stable_since is None:
                stable_since = time.time()
            elif (time.time() - stable_since) >= 2.0:
                return
        else:
            last_clean = clean
            stable_since = None
        time.sleep(0.5)


def _herdr_agent_target(entry: dict[str, Any] | None, pane_id: str) -> str:
    """Prefer the native agent name registered by `herdr agent start`, else the pane id."""
    if entry and entry.get("native_agent") and entry.get("agent_name"):
        return str(entry["agent_name"])
    return pane_id


def _agent_status(data: Any) -> str:
    """Extract the lifecycle status from a `herdr agent get|wait` JSON payload."""
    if not isinstance(data, dict):
        return ""
    res = data.get("result") or {}
    if not isinstance(res, dict):
        return ""
    ag = res.get("agent") if isinstance(res.get("agent"), dict) else res
    return str(ag.get("agent_status") or ag.get("status") or "").lower()


def _herdr_read_recent(pane_id: str, agent_target: str = "", lines: int = 45) -> tuple[int, str, str]:
    """Read recent output: native `agent read` first, falling back to `pane read`. Returns (rc, stdout, stderr)."""
    last: subprocess.CompletedProcess[str] | None = None
    candidates = []
    if agent_target:
        candidates.append(_herdr_cmd("agent", "read", agent_target, "--source", "recent-unwrapped", "--lines", str(lines)))
    candidates.append(_herdr_cmd("pane", "read", pane_id, "--source", "recent-unwrapped", "--lines", str(lines)))
    for cmd in candidates:
        last = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if last.returncode == 0:
            break
    assert last is not None
    return last.returncode, last.stdout or "", last.stderr or ""


def _deliver_prompt_herdr(
    pane_id: str,
    prompt_text: str,
    template_path: Path | None = None,
    task_prompt: str = "",
    agent_target: str = "",
) -> None:
    # Native `herdr agent prompt` (atomic bracketed paste) handles large prompts too
    r = subprocess.run(
        _herdr_cmd("agent", "prompt", agent_target or pane_id, prompt_text),
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode == 0:
        return

    # Fallback via pane send-text (raw TTY): a single line so newlines don't trigger multiple submits
    text_to_send = prompt_text
    if template_path and template_path.is_file() and task_prompt and ("\n" in prompt_text or len(prompt_text) > 1200):
        text_to_send = (
            f"Leia integralmente suas instruções de papel, protocolos, estrutura do Plane e skills em "
            f"'{template_path}' antes de agir. Tarefa: {task_prompt}"
        )
    text_to_send = " ".join(text_to_send.splitlines()).strip()

    subprocess.run(_herdr_cmd("pane", "send-text", pane_id, text_to_send), capture_output=True, text=True, check=False)
    time.sleep(0.2)
    subprocess.run(_herdr_cmd("pane", "send-keys", pane_id, "enter"), capture_output=True, text=True, check=False)


def _project_context(repo_dir: str) -> Any:
    devos_home = Path(os.environ.get("DEVOS_HOME") or Path(__file__).resolve().parent.parent)
    return devos_lib.resolve_project_context(devos_home, repo_dir or os.getcwd())


def _load_tracker_adapter() -> Any | None:
    try:
        import tracker_adapter  # type: ignore[import-not-found]  # noqa: PLC0415
    except ImportError:
        return None
    return tracker_adapter


def _resolve_tracker_env(ctx: Any, agent_name: str, role: str, email: str) -> dict[str, str]:
    """Tracker env vars (PLANE_*, ...) resolved via TrackerAdapter / devos_lib.resolve_tracker_env."""
    raw: dict[str, Any] = {}
    adapter_mod = _load_tracker_adapter()
    if adapter_mod is not None:
        try:
            raw = dict(
                adapter_mod.get_tracker_adapter(ctx).resolve_env(
                    agent_name=agent_name, base_agent=role, email=email
                )
                or {}
            )
        except Exception as exc:  # noqa: BLE001
            print(f"Aviso: tracker_adapter.resolve_env falhou ({exc}).", file=sys.stderr)
            raw = {}
    if not raw and hasattr(devos_lib, "resolve_tracker_env"):
        try:
            raw = dict(devos_lib.resolve_tracker_env(ctx, agent_name=agent_name, base_agent=role, email=email) or {})
        except Exception:  # noqa: BLE001
            raw = {}
    env_map = raw.get("env") if isinstance(raw.get("env"), dict) else raw
    return {k: str(v) for k, v in env_map.items() if ENV_KEY_RE.match(str(k)) and str(v).strip()}


def _resolve_agent_model(ctx: Any, agent_name: str, base_agent: str, is_fallback: bool, default_model: str) -> str:
    """DEVOS_MODEL > .devos/config.toml ([models]/[fallback_models]) > template default."""
    env_model = os.environ.get("DEVOS_MODEL", "").strip()
    if env_model:
        return env_model
    cfg = getattr(ctx, "config", None) or {}
    models = cfg.get("models") or {}
    fb_models = cfg.get("fallback_models") or {}
    if is_fallback:
        val = fb_models.get(agent_name) or fb_models.get(base_agent) or models.get(agent_name) or ""
    else:
        val = models.get(agent_name) or models.get(base_agent) or ""
    return str(val).strip() or default_model.strip()


def _guard_worktree_branch(cwd: str, agent_name: str) -> None:
    """Deterministic guardrail (mirrors devos-agent-exec): worktree agents never run on main/master."""
    r = subprocess.run(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=False)
    branch = (r.stdout or "").strip() if r.returncode == 0 else ""
    if branch in ("main", "master"):
        print(f"ERRO [herdr_runtime]: agente '{agent_name}' (workspace=worktree) bloqueado na branch '{branch}'.", file=sys.stderr)
        print("Use 'devos run <ID>' ou 'devos-worktree create' para isolar o trabalho.", file=sys.stderr)
        sys.exit(12)


def herdr_start_agent(
    term_name: str,
    role: str,
    template_path: Path,
    template_name: str,
    cwd: str,
    repo_dir: str,
    task_prompt: str,
    issue_id: str = "",
    is_fallback: bool = False,
    mode: str = "worker",  # "manager" | "worker"
    open_pane: bool = True,
    attach: bool = False,
) -> dict[str, Any]:
    if not _herdr_server_running():
        print("Erro: servidor Herdr TUI não está em execução. Inicie o Herdr ('herdr') antes de rodar comandos.", file=sys.stderr)
        sys.exit(1)

    meta, body = _read_template_parts(template_path)
    full_command = str(meta.get("full_command") or "").strip()
    if not full_command:
        print(f"Erro: template '{template_path}' sem comando definido. Rode: devos agents reload", file=sys.stderr)
        sys.exit(1)

    # Check if already live
    existing_pid, existing_entry, _ = _resolve_herdr_target(term_name)
    if existing_pid:
        if mode == "manager" or attach:
            tab_id = (existing_entry or {}).get("tab_id")
            if tab_id:
                subprocess.run(_herdr_cmd("tab", "focus", str(tab_id)), capture_output=True, check=False)
            subprocess.run(_herdr_cmd("agent", "focus", existing_pid), capture_output=True, check=False)
        return {"reused": True, "pane_id": existing_pid, "term_name": term_name}

    # Agent identity (same naming convention as devos-agent-exec)
    fallback_flag = is_fallback or bool(meta.get("is_fallback"))
    if fallback_flag:
        agent_name = f"{role}-fallback"
    elif meta.get("is_strong"):
        agent_name = f"{role}-strong"
    else:
        agent_name = role

    # Native boot bypasses devos-agent-exec, so enforce its guarantees here
    ws_mode = str(meta.get("ws_mode") or "repo")
    if ws_mode == "worktree":
        _guard_worktree_branch(cwd, agent_name)

    ctx = _project_context(repo_dir or cwd)
    resolved_model = _resolve_agent_model(ctx, agent_name, role, fallback_flag, str(meta.get("model") or ""))
    model_flag = str(meta.get("model_flag") or "--model").strip() or "--model"
    tracker_email = str(meta.get("tracker_email") or meta.get("plane_email") or "")
    tracker_env = _resolve_tracker_env(ctx, agent_name, role, tracker_email)

    kind, extra_args = detect_herdr_agent_kind(str(meta.get("command") or ""))
    resolved_args = list(extra_args)
    if kind and resolved_model and model_flag not in resolved_args:
        resolved_args += [model_flag, resolved_model]

    ws_id = _pick_herdr_workspace(repo_dir)
    parent_pane = os.environ.get("HERDR_PANE_ID", "").strip()
    env_vars: dict[str, str] = {
        "DEVOS_ROLE": role,
        "DEVOS_BASE_AGENT": role,
        "DEVOS_AGENT_NAME": agent_name,
        "DEVOS_FALLBACK": "1" if fallback_flag else "0",
        "DEVOS_IS_FALLBACK": "1" if fallback_flag else "0",
        "DEVOS_REPO": repo_dir,
        "DEVOS_TERM_NAME": term_name,
        "DEVOS_RUNTIME": "herdr",
    }
    if resolved_model:
        env_vars["DEVOS_AGENT_MODEL"] = resolved_model
    if issue_id:
        env_vars["DEVOS_ISSUE"] = issue_id
    if parent_pane:
        env_vars["DEVOS_PARENT_PANE"] = parent_pane
    env_vars.update(tracker_env)
    env_args: list[str] = []
    for key, val in env_vars.items():
        env_args += ["--env", f"{key}={val}"]

    reg, live_panes = _prune_registry()
    pane_id = ""
    tab_id = ""

    if mode == "manager" or not open_pane:
        cmd = _herdr_cmd("tab", "create", "--cwd", cwd, "--label", term_name)
        if ws_id:
            cmd += ["--workspace", ws_id]
        cmd += ["--focus" if (mode == "manager" or attach) else "--no-focus"]
        cmd += env_args
        created = _run_json(cmd)
        if not isinstance(created, dict) or not created.get("result"):
            print(f"Erro ao criar aba no Herdr TUI para '{term_name}'.", file=sys.stderr)
            sys.exit(1)
        res = created["result"]
        pane_id = str((res.get("root_pane") or {}).get("pane_id") or "")
        tab_id = str((res.get("tab") or {}).get("tab_id") or "")
    else:
        # Worker pane: split beside the manager pane in the same workspace if present, else caller/focused pane
        manager_entry = next(
            (
                e
                for e in reg.values()
                if e.get("role") == "manager"
                and e.get("pane_id") in live_panes
                and (not ws_id or e.get("workspace_id") == ws_id)
            ),
            None,
        )
        anchor = ""
        direction = "right"
        if manager_entry:
            mgr_tab = manager_entry.get("tab_id")
            same_tab_panes = [pid for pid, p in live_panes.items() if p.get("tab_id") == mgr_tab]
            if len(same_tab_panes) <= 1:
                anchor = str(manager_entry["pane_id"])
                direction = "right"
            else:
                anchor = same_tab_panes[-1]
                direction = "down"
        elif parent_pane and parent_pane in live_panes:
            anchor = parent_pane
            direction = "right"
        else:
            ws_panes = [p for p in live_panes.values() if not ws_id or p.get("workspace_id") == ws_id]
            focused = next((p for p in ws_panes if p.get("focused")), ws_panes[0] if ws_panes else None)
            if focused:
                anchor = str(focused["pane_id"])

        if anchor:
            cmd = _herdr_cmd("pane", "split", anchor, "--direction", direction, "--cwd", cwd)
            cmd += ["--focus" if attach else "--no-focus"]
            cmd += env_args
            created = _run_json(cmd)
            if isinstance(created, dict) and created.get("result"):
                pinfo = (created["result"].get("pane") or {})
                pane_id = str(pinfo.get("pane_id") or "")
                tab_id = str(pinfo.get("tab_id") or "")
        if not pane_id:
            # Fallback to creating a tab if split failed
            cmd = _herdr_cmd("tab", "create", "--cwd", cwd, "--label", term_name, "--focus" if attach else "--no-focus")
            if ws_id:
                cmd += ["--workspace", ws_id]
            cmd += env_args
            created = _run_json(cmd)
            if not isinstance(created, dict) or not created.get("result"):
                print(f"Erro ao abrir pane/aba no Herdr TUI para '{term_name}'.", file=sys.stderr)
                sys.exit(1)
            res = created["result"]
            pane_id = str((res.get("root_pane") or {}).get("pane_id") or "")
            tab_id = str((res.get("tab") or {}).get("tab_id") or "")

    safe_agent_name = _sanitize_herdr_agent_name(term_name)

    # Save to registry immediately
    entry: dict[str, Any] = {
        "name": term_name,
        "pane_id": pane_id,
        "tab_id": tab_id,
        "workspace_id": ws_id,
        "role": role,
        "issue": issue_id,
        "fallback": fallback_flag,
        "repo": repo_dir,
        "cwd": cwd,
        "template_name": template_name,
        "template_path": str(template_path.resolve()),
        "parent_pane_id": parent_pane,
        "created_at": int(time.time()),
        "native_agent": False,
    }
    reg[term_name] = entry
    _save_registry(reg)

    # Label the pane nicely and wait for the interactive shell
    subprocess.run(_herdr_cmd("pane", "rename", pane_id, term_name), capture_output=True, check=False)
    _wait_shell_ready(pane_id)

    native = False
    if kind:
        start_cmd = _herdr_cmd(
            "agent", "start", safe_agent_name,
            "--kind", kind,
            "--pane", pane_id,
            "--timeout", "60000",
        )
        if resolved_args:
            start_cmd += ["--", *resolved_args]
        start_res = subprocess.run(start_cmd, capture_output=True, text=True, check=False)
        native = start_res.returncode == 0
        if not native:
            print(
                f"Aviso: 'herdr agent start' falhou para '{term_name}' ({(start_res.stderr or '').strip()}); usando pane run.",
                file=sys.stderr,
            )

    if native:
        entry.update({"agent_name": safe_agent_name, "agent_kind": kind, "native_agent": True})
    else:
        run_res = subprocess.run(_herdr_cmd("pane", "run", pane_id, full_command), capture_output=True, text=True, check=False)
        if run_res.returncode != 0:
            print(f"Aviso: falha ao executar comando no pane {pane_id}: {run_res.stderr.strip()}", file=sys.stderr)
        _wait_generic_boot(pane_id)
        subprocess.run(_herdr_cmd("agent", "rename", pane_id, safe_agent_name), capture_output=True, check=False)
    _save_registry(reg)

    full_prompt = f"{body}\n\n---\n\n{task_prompt}".strip() if body else task_prompt
    if full_prompt:
        _deliver_prompt_herdr(
            pane_id,
            full_prompt,
            template_path=template_path,
            task_prompt=task_prompt,
            agent_target=safe_agent_name if native else pane_id,
        )

    return {"reused": False, "pane_id": pane_id, "tab_id": tab_id, "term_name": term_name, "native_agent": native}


def cmd_check_credits(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    target = args.target
    as_json = args.json_out

    if rt == "herdr":
        pid, entry, pane_info = _resolve_herdr_target(target)
        if not pid:
            msg = f"Terminal/pane '{target}' não encontrado no Herdr TUI."
            if as_json:
                print(json.dumps({"terminal": target, "found": False, "credit_exhausted": False, "error": msg}))
            else:
                print(msg, file=sys.stderr)
            return 1
        is_fallback = bool((entry or {}).get("fallback", False))
        agent_target = _herdr_agent_target(entry, pid)
        ag = _run_json(_herdr_cmd("agent", "get", agent_target))
        ag_status = (_agent_status(ag) or str((pane_info or {}).get("agent_status") or "unknown")).lower()
        _, raw_out, _ = _herdr_read_recent(pid, agent_target, lines=45)
        raw_text = ANSI_RE.sub("", raw_out or "")
        lines = [ln for ln in raw_text.splitlines() if ln.strip()]
        tail_busy = "\n".join(lines[-12:])
        busy = (ag_status == "working") or (
            ag_status not in ("blocked", "error") and any(tok in tail_busy for tok in BUSY_TOKENS)
        )
        matched_reason, matched_line = ("", "") if busy else _find_credit_error(raw_text)
        exhausted = bool(matched_reason)
        payload = {
            "terminal": target,
            "pane_id": pid,
            "runtime": "herdr",
            "found": True,
            "state": "live",
            "status": ag_status,
            "busy": busy,
            "is_fallback": is_fallback,
            "credit_exhausted": exhausted,
            "reason": matched_reason,
            "matched_line": matched_line,
        }
    else:
        info_res = subprocess.run(["hc", "get", target, "--json"], capture_output=True, text=True, check=False)
        if info_res.returncode != 0:
            msg = f"Terminal '{target}' não encontrado."
            if as_json:
                print(json.dumps({"terminal": target, "found": False, "credit_exhausted": False, "error": msg}))
            else:
                print(msg, file=sys.stderr)
            return 1
        info = json.loads(info_res.stdout)
        state = info.get("state", "")
        status = info.get("status")
        labels = info.get("labels") or {}
        is_fallback = str(labels.get("devos_fallback") or "0") == "1"
        scr = subprocess.run(["hc", "read", target, "--lines", "40"], capture_output=True, text=True, check=False).stdout
        raw_text = ANSI_RE.sub("", scr or "")
        lines = [ln for ln in raw_text.splitlines() if ln.strip()]
        tail_busy = "\n".join(lines[-12:])
        busy = (state == "live") and (status not in ("error", "blocked")) and any(tok in tail_busy for tok in BUSY_TOKENS)
        matched_reason, matched_line = ("", "") if busy else _find_credit_error(raw_text)
        exhausted = bool(matched_reason)
        payload = {
            "terminal": target,
            "runtime": "hc",
            "found": True,
            "state": state,
            "status": status,
            "busy": busy,
            "is_fallback": is_fallback,
            "credit_exhausted": exhausted,
            "reason": matched_reason,
            "matched_line": matched_line,
        }

    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        if payload["credit_exhausted"]:
            fb_note = " (JÁ em fallback)" if payload["is_fallback"] else f" (use: devos fallback {target})"
            print(f"{target}: credit_exhausted reason={payload['reason']}{fb_note}")
            print(f"  evidência: {payload['matched_line']}")
        else:
            print(
                f"{target}: ok (runtime={payload['runtime']}, state={payload['state']}, status={payload['status']}, fallback={'sim' if payload['is_fallback'] else 'não'})"
            )
    return 42 if payload["credit_exhausted"] else 0


def _get_issue_state(issue_id: str, repo_dir: str = "") -> str:
    if not issue_id:
        return ""
    ctx = _project_context(repo_dir)
    adapter_mod = _load_tracker_adapter()
    if adapter_mod is None:
        return ""
    try:
        issue = adapter_mod.get_tracker_adapter(ctx).get_issue(issue_id)
    except Exception:  # noqa: BLE001
        return ""
    return str(getattr(issue, "state", "") or "") if issue else ""


def _try_auto_fallback(target: str, devos_bin: str, watch_issue: str, auto_fallback: bool, is_fb: bool, reason: str) -> bool:
    if not auto_fallback or is_fb:
        return False
    cmd = [devos_bin, "fallback", target]
    if watch_issue:
        cmd += ["--issue", watch_issue]
    print(f"{target}: créditos esgotados ({reason}) — reativando automaticamente em fallback...", flush=True)
    return subprocess.run(cmd, text=True, check=False).returncode == 0


def _wait_herdr(target: str, timeout: int, watch_issue: str, auto_fallback: bool, devos_bin: str) -> int:
    """Native Herdr lifecycle wait (`herdr agent wait`), sliced so the tracker issue can be watched in between."""
    deadline = time.time() + timeout
    repo_dir = os.getcwd()
    initial_state = ""
    if watch_issue:
        _, entry0, pane0 = _resolve_herdr_target(target)
        repo_dir = _herdr_repo_dir(entry0, pane0, repo_dir)
        initial_state = _get_issue_state(watch_issue, repo_dir=repo_dir)

    last_output: str | None = None
    quiet_polls = 0
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        pid, entry, pane_info = _resolve_herdr_target(target)
        if not pid:
            print(f"{target}: pane encerrado no Herdr TUI")
            return 0
        is_fb = bool((entry or {}).get("fallback", False))
        repo_dir = _herdr_repo_dir(entry, pane_info, repo_dir)
        agent_target = _herdr_agent_target(entry, pid)

        chunk_s = min(remaining, HERDR_WAIT_SLICE_SECONDS) if watch_issue else remaining
        slice_started = time.time()
        status = _agent_status(
            _run_json(_herdr_cmd("agent", "wait", agent_target, "--timeout", str(max(int(chunk_s * 1000), 1000))))
        )
        if status not in HERDR_SETTLED_STATUSES:
            status = _agent_status(_run_json(_herdr_cmd("agent", "get", agent_target))) or str(
                (pane_info or {}).get("agent_status") or ""
            ).lower()

        if watch_issue and initial_state:
            cur_state = _get_issue_state(watch_issue, repo_dir=repo_dir)
            if cur_state and cur_state != initial_state:
                print(f"{target}: card {watch_issue} mudou de estado no tracker")
                return 0

        scr = ""
        settled = status in HERDR_SETTLED_STATUSES
        if not settled and not status:
            # Pane not recognized as a native agent: fall back to output quiescence
            _, scr, _ = _herdr_read_recent(pid, agent_target)
            quiet_polls = quiet_polls + 1 if scr == last_output else 0
            last_output = scr
            settled = quiet_polls >= 2
            status = "idle" if settled else status

        if settled:
            if not scr:
                _, scr, _ = _herdr_read_recent(pid, agent_target)
            reason, matched = _find_credit_error(scr)
            if reason:
                if _try_auto_fallback(target, devos_bin, watch_issue, auto_fallback, is_fb, reason):
                    quiet_polls = 0
                    last_output = None
                    time.sleep(3)
                    continue
                print(f"{target}: credit_exhausted ({reason}): {matched}")
                return 42
            print(f"{target}: state=live status={status}")
            return 0

        if time.time() - slice_started < 1.0:
            time.sleep(3 if not status else 1)

    print(f"{target}: timeout após {timeout}s", file=sys.stderr)
    return 124


def _herdr_repo_dir(entry: dict[str, Any] | None, pane_info: dict[str, Any] | None, default: str) -> str:
    return str(
        (entry or {}).get("repo")
        or (pane_info or {}).get("foreground_cwd")
        or (pane_info or {}).get("cwd")
        or (entry or {}).get("cwd")
        or default
    )


def cmd_wait(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    target = args.target
    timeout = args.timeout
    watch_issue = (args.issue or "").strip()
    auto_fallback = args.auto_fallback
    devos_bin = args.devos_bin

    if rt == "herdr":
        return _wait_herdr(target, timeout, watch_issue, auto_fallback, devos_bin)

    deadline = time.time() + timeout
    idle_hits = 0
    credit_hits = 0
    repo_dir = os.getcwd()
    initial_state = _get_issue_state(watch_issue, repo_dir=repo_dir) if watch_issue else ""
    last_plane_check = time.time()

    def try_auto_fallback(is_fb: bool, reason: str) -> bool:
        return _try_auto_fallback(target, devos_bin, watch_issue, auto_fallback, is_fb, reason)

    while time.time() < deadline:
        res = subprocess.run(["hc", "get", target, "--json"], capture_output=True, text=True, check=False)
        if res.returncode != 0:
            print(f"Terminal '{target}' não encontrado.", file=sys.stderr)
            return 1
        info = json.loads(res.stdout)
        state = info.get("state", "")
        status = str(info.get("status") or "").lower()
        labels = info.get("labels") or {}
        is_fb = str(labels.get("devos_fallback") or "0") == "1"
        repo_dir = str(
            labels.get("devos_repo")
            or (info.get("foreground") or {}).get("cwd")
            or info.get("cwd")
            or repo_dir
        )
        scr = subprocess.run(["hc", "read", target, "--lines", "40"], capture_output=True, text=True, check=False).stdout

        clean_scr = ANSI_RE.sub("", scr or "")
        tail = "\n".join(clean_scr.splitlines()[-12:])

        if watch_issue and initial_state and (time.time() - last_plane_check) >= 15:
            last_plane_check = time.time()
            cur_state = _get_issue_state(watch_issue, repo_dir=repo_dir)
            if cur_state and cur_state != initial_state:
                print(f"{target}: card {watch_issue} mudou de estado no tracker")
                return 0

        if state == "finished" or status in ("done", "blocked", "error"):
            reason, matched = _find_credit_error(scr)
            if reason:
                if try_auto_fallback(is_fb, reason):
                    idle_hits = 0
                    credit_hits = 0
                    time.sleep(3)
                    continue
                print(f"{target}: credit_exhausted ({reason}): {matched}")
                return 42
            print(f"{target}: state={state} status={status}")
            return 0

        busy = (status == "working") or any(tok in tail for tok in BUSY_TOKENS)
        ready_prompt = (status == "idle") or any(tok in tail for tok in READY_PROMPTS)

        if not busy:
            reason, matched = _find_credit_error(scr)
            if reason:
                credit_hits += 1
                if credit_hits >= 2:
                    if try_auto_fallback(is_fb, reason):
                        idle_hits = 0
                        credit_hits = 0
                        time.sleep(3)
                        continue
                    print(f"{target}: credit_exhausted ({reason}): {matched}")
                    return 42
            else:
                credit_hits = 0
        else:
            credit_hits = 0

        if ready_prompt and not busy:
            idle_hits += 1
            if idle_hits >= 2:
                if watch_issue and initial_state:
                    cur_state = _get_issue_state(watch_issue, repo_dir=repo_dir)
                    if cur_state and cur_state != initial_state:
                        print(f"{target}: card {watch_issue} mudou de estado no tracker")
                        return 0
                reason, matched = _find_credit_error(scr)
                if reason:
                    if try_auto_fallback(is_fb, reason):
                        idle_hits = 0
                        credit_hits = 0
                        time.sleep(3)
                        continue
                    print(f"{target}: credit_exhausted ({reason}): {matched}")
                    return 42
                print(f"{target}: idle (turno concluído)")
                return 0
        else:
            idle_hits = 0

        time.sleep(3)

    print(f"{target}: timeout após {timeout}s", file=sys.stderr)
    return 124


def cmd_send(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    target = args.target
    message = args.message

    if rt == "herdr":
        pid, entry, _ = _resolve_herdr_target(target)
        if not pid:
            print(f"Erro: terminal/pane '{target}' não encontrado no Herdr TUI.", file=sys.stderr)
            return 1
        _deliver_prompt_herdr(pid, message, agent_target=_herdr_agent_target(entry, pid))
        return 0
    else:
        return subprocess.run(["hc", "send", target, message], check=False).returncode


def cmd_read(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    target = args.target
    lines = int(args.lines)
    if rt == "herdr":
        pid, entry, _ = _resolve_herdr_target(target)
        if not pid:
            print(f"Erro: terminal/pane '{target}' não encontrado no Herdr TUI.", file=sys.stderr)
            return 1
        agent_target = ""
        if (entry or {}).get("native_agent"):
            agent_target = _herdr_agent_target(entry, pid)
        elif pid in _herdr_live_agents():
            agent_target = pid
        rc, out, err = _herdr_read_recent(pid, agent_target, lines=lines)
        if rc != 0:
            print(err.strip() or f"Erro ao ler pane {pid}.", file=sys.stderr)
            return rc
        sys.stdout.write(out)
        sys.stdout.flush()
        return 0
    else:
        return subprocess.run(["hc", "read", target, "--lines", str(lines)], check=False).returncode


def cmd_kill(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    target = args.target
    if rt == "herdr":
        pid, entry, _ = _resolve_herdr_target(target)
        if not pid:
            print(f"Terminal/pane '{target}' não encontrado no Herdr TUI.", file=sys.stderr)
            return 1
        r = subprocess.run(_herdr_cmd("pane", "close", pid), capture_output=True, text=True, check=False)
        reg = _load_registry()
        for k in list(reg.keys()):
            if k == target or reg[k].get("pane_id") == pid:
                reg.pop(k, None)
        _save_registry(reg)
        if r.returncode != 0:
            print(f"Erro ao encerrar pane {pid}: {r.stderr.strip()}", file=sys.stderr)
            return r.returncode
        print(f"==> Pane '{target}' ({pid}) encerrado no Herdr TUI.")
        return 0
    else:
        subprocess.run(["hc", "kill", target], capture_output=True, check=False)
        subprocess.run(["hc", "rm", target], capture_output=True, check=False)
        print(f"==> Terminal '{target}' encerrado no hc.")
        return 0


def cmd_ps(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    as_json = bool(getattr(args, "json_out", False))
    if rt == "herdr":
        reg, live_panes = _prune_registry()
        agents = _herdr_live_agents()
        rows: list[dict[str, Any]] = []
        for name, e in sorted(reg.items()):
            pid = str(e.get("pane_id") or "")
            pinfo = live_panes.get(pid) or {}
            ag = agents.get(pid) or {}
            rows.append(
                {
                    "name": name,
                    "pane_id": pid,
                    "tab_id": str(e.get("tab_id") or ""),
                    "role": str(e.get("role") or ""),
                    "issue": str(e.get("issue") or ""),
                    "is_fallback": bool(e.get("fallback")),
                    "native_agent": bool(e.get("native_agent")),
                    "agent_kind": str(e.get("agent_kind") or ""),
                    "status": str(ag.get("agent_status") or ag.get("status") or pinfo.get("agent_status") or "live"),
                    "cwd": str(pinfo.get("foreground_cwd") or e.get("cwd") or ""),
                }
            )
        if as_json:
            print(
                json.dumps(
                    {"runtime": "herdr", "managed_count": len(rows), "total_panes": len(live_panes), "agents": rows},
                    ensure_ascii=False,
                )
            )
            return 0
        print(f"Runtime: herdr (TUI) | Panes gerenciados pelo devos: {len(rows)} | Total panes abertos: {len(live_panes)}")
        print(f"{'NOME':<26} {'PANE':<10} {'ROLE':<14} {'ISSUE':<12} {'FB':<4} {'STATUS':<10} {'CWD'}")
        print("-" * 110)
        for r in rows:
            fb = "sim" if r["is_fallback"] else "não"
            print(
                f"{r['name']:<26} {r['pane_id']:<10} {(r['role'] or '-'):<14} {(r['issue'] or '-'):<12} {fb:<4} {r['status']:<10} {r['cwd']}"
            )
        return 0

    if not as_json:
        return subprocess.run(["hc", "ls", "--table"], check=False).returncode
    ls = _run_json(["hc", "ls", "--json"])
    terms = (ls.get("terminals") if isinstance(ls, dict) else ls) or []
    rows = []
    for x in terms:
        if not isinstance(x, dict):
            continue
        labels = x.get("labels") or {}
        rows.append(
            {
                "name": str(x.get("name") or x.get("address") or ""),
                "pane_id": str(x.get("address") or ""),
                "role": str(labels.get("devos_role") or ""),
                "issue": str(labels.get("devos_issue") or ""),
                "is_fallback": str(labels.get("devos_fallback") or "0") == "1",
                "state": str(x.get("state") or ""),
                "status": str(x.get("status") or ""),
                "cwd": str((x.get("foreground") or {}).get("cwd") or x.get("cwd") or ""),
            }
        )
    managed = [r for r in rows if r["role"]]
    print(json.dumps({"runtime": "hc", "managed_count": len(managed), "agents": rows}, ensure_ascii=False))
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    as_json = bool(getattr(args, "json_out", False))

    def fail(msg: str) -> int:
        if as_json:
            print(json.dumps({"runtime": rt, "ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(msg, file=sys.stderr)
        return 1

    if rt == "herdr":
        if not _herdr_server_running():
            return fail("Erro: Herdr TUI não está rodando nesta sessão.")
        reg, live_panes = _prune_registry()
        agents = [
            {
                "name": name,
                "pane_id": str(e.get("pane_id") or ""),
                "tab_id": str(e.get("tab_id") or ""),
                "role": str(e.get("role") or ""),
            }
            for name, e in sorted(reg.items())
            if e.get("pane_id") in live_panes
        ]
        if as_json:
            print(json.dumps({"runtime": "herdr", "ok": True, "managed_count": len(agents), "agents": agents}, ensure_ascii=False))
            return 0
        if not reg:
            print("==> Herdr TUI ativo. Nenhum agente devos em execução no momento.")
            return 0
        print(f"==> Herdr TUI ativo: {len(reg)} agente(s) já estão abertos diretamente em panes/abas do Herdr:")
        for a in agents:
            print(f"  - {a['name']} (pane={a['pane_id']}, tab={a['tab_id']}, role={a['role']})")
        return 0

    if not _herdr_app_running():
        return fail("Herdr GUI (herdr-app) não está aberto nesta sessão (e HERDR_ENV não está ativo).")
    # Delegate to hc/herdr-app layout sync
    ls = _run_json(["hc", "ls", "--json"]) or {}
    terms = ls.get("terminals") or []
    synced: list[str] = []
    for x in terms:
        if x.get("state") == "live" and (x.get("name") or "").startswith("manager-"):
            hc_attach_pane(x["address"], "tab")
            synced.append(str(x["address"]))
    prefixes = ("po-", "architect-", "sm-", "dev-", "qa-", "security-", "devops-")
    for x in terms:
        labels = x.get("labels") or {}
        name = x.get("name") or ""
        if x.get("state") == "live" and (
            (labels.get("devos_role") and labels.get("devos_role") != "manager") or name.startswith(prefixes)
        ):
            hc_attach_pane(x["address"], "auto")
            synced.append(str(x["address"]))
    if as_json:
        print(json.dumps({"runtime": "hc", "ok": True, "managed_count": len(synced), "agents": synced}, ensure_ascii=False))
    else:
        print("==> Panes sincronizados no Herdr GUI.")
    return 0


def hc_rename_tab(term_id: str, name: str) -> bool:
    """Best-effort rename of the herdr-app tab holding `term_id`; never raises."""
    if not term_id or not name or not _herdr_app_running():
        return False
    try:
        r = subprocess.run(
            ["herdr-app", "do", "tab.rename", "--terminal", term_id, "--name", name],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False
    return r.returncode == 0


def hc_attach_pane(target_name: str, mode: str = "auto") -> None:
    if not _herdr_app_running():
        return
    info = _run_json(["hc", "get", target_name, "--json"])
    if not isinstance(info, dict) or info.get("state") != "live":
        return
    term_id = info.get("address") or target_name
    layout = _run_json(["herdr-app", "ls"])
    if not isinstance(layout, dict):
        return

    pane_terms: set[str] = set()
    manager_tab_terms: list[str] = []
    for sp in layout.get("spaces") or []:
        for tab in sp.get("tabs") or []:
            tlist = tab.get("terminals") or []
            names = [(t.get("terminal"), t.get("name") or "") for t in tlist]
            for tid, _ in names:
                if tid:
                    pane_terms.add(tid)
            if any(n.startswith("manager-") for _, n in names):
                manager_tab_terms = [tid for tid, _ in names if tid]

    if term_id in pane_terms:
        if mode == "tab":
            subprocess.run(["herdr-app", "do", "agent.focus", "--terminal", term_id], capture_output=True, check=False)
        return

    if mode == "tab":
        subprocess.run(["herdr-app", "do", "terminal.keep", "--terminal", term_id, "--place", "tab"], capture_output=True, check=False)
        subprocess.run(["herdr-app", "do", "agent.focus", "--terminal", term_id], capture_output=True, check=False)
        hc_rename_tab(str(term_id), str(info.get("name") or target_name))
        return

    if manager_tab_terms:
        if len(manager_tab_terms) == 1:
            anchor = manager_tab_terms[0]
            place = "right" if mode == "auto" else mode
        else:
            anchor = manager_tab_terms[-1]
            place = "down" if mode == "auto" else mode
        subprocess.run(["herdr-app", "do", "agent.focus", "--terminal", anchor], capture_output=True, check=False)
        subprocess.run(["herdr-app", "do", "terminal.keep", "--terminal", term_id, "--place", place], capture_output=True, check=False)
        subprocess.run(["herdr-app", "do", "agent.focus", "--terminal", manager_tab_terms[0]], capture_output=True, check=False)
    else:
        place = "right" if mode == "auto" else mode
        subprocess.run(["herdr-app", "do", "terminal.keep", "--terminal", term_id, "--place", place], capture_output=True, check=False)


def cmd_get_info(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    target = args.target
    if rt == "herdr":
        pid, entry, pane_info = _resolve_herdr_target(target)
        if not pid:
            return 1
        cwd = str((pane_info or {}).get("foreground_cwd") or (pane_info or {}).get("cwd") or (entry or {}).get("cwd") or "")
        out = {
            "runtime": "herdr",
            "name": str((entry or {}).get("name") or target),
            "pane_id": pid,
            "cwd": cwd,
            "role": str((entry or {}).get("role") or ""),
            "issue": str((entry or {}).get("issue") or ""),
            "is_fallback": bool((entry or {}).get("fallback", False)),
            "repo": str((entry or {}).get("repo") or ""),
            "parent": str((entry or {}).get("parent_pane_id") or ""),
        }
        print(json.dumps(out, ensure_ascii=False))
        return 0
    else:
        r = subprocess.run(["hc", "get", target, "--json"], capture_output=True, text=True, check=False)
        if r.returncode != 0:
            return 1
        info = json.loads(r.stdout)
        labels = info.get("labels") or {}
        out = {
            "runtime": "hc",
            "name": str(info.get("name") or info.get("address") or target),
            "pane_id": str(info.get("address") or target),
            "cwd": str((info.get("foreground") or {}).get("cwd") or info.get("cwd") or ""),
            "role": str(labels.get("devos_role") or ""),
            "issue": str(labels.get("devos_issue") or ""),
            "is_fallback": str(labels.get("devos_fallback") or "0") == "1",
            "repo": str(labels.get("devos_repo") or ""),
            "parent": str(info.get("parent") or ""),
        }
        print(json.dumps(out, ensure_ascii=False))
        return 0


def cmd_start(args: argparse.Namespace) -> int:
    rt = detect_runtime(args.runtime)
    if rt != "herdr":
        print("start subcommand is for herdr runtime", file=sys.stderr)
        return 1
    res = herdr_start_agent(
        term_name=args.name,
        role=args.role,
        template_path=Path(args.template_path),
        template_name=args.template_name,
        cwd=args.cwd,
        repo_dir=args.repo,
        task_prompt=args.prompt,
        issue_id=args.issue or "",
        is_fallback=args.fallback,
        mode=args.mode,
        open_pane=not args.no_pane,
        attach=args.attach,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="herdr_runtime.py")
    parser.add_argument("--runtime", default="auto")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_det = sub.add_parser("detect")
    p_det.set_defaults(func=lambda a: (print(detect_runtime(a.runtime)), 0)[1])

    p_start = sub.add_parser("start")
    p_start.add_argument("--name", required=True)
    p_start.add_argument("--role", required=True)
    p_start.add_argument("--template-path", required=True)
    p_start.add_argument("--template-name", required=True)
    p_start.add_argument("--cwd", required=True)
    p_start.add_argument("--repo", required=True)
    p_start.add_argument("--prompt", default="")
    p_start.add_argument("--issue", default="")
    p_start.add_argument("--mode", choices=["manager", "worker"], default="worker")
    p_start.add_argument("--fallback", action="store_true")
    p_start.add_argument("--no-pane", action="store_true")
    p_start.add_argument("--attach", action="store_true")
    p_start.set_defaults(func=cmd_start)

    p_cc = sub.add_parser("check-credits")
    p_cc.add_argument("target")
    p_cc.add_argument("--json", dest="json_out", action="store_true")
    p_cc.set_defaults(func=cmd_check_credits)

    p_w = sub.add_parser("wait")
    p_w.add_argument("target")
    p_w.add_argument("--issue", default="")
    p_w.add_argument("--timeout", type=int, default=300)
    p_w.add_argument("--auto-fallback", action="store_true")
    p_w.add_argument("--devos-bin", required=True)
    p_w.set_defaults(func=cmd_wait)

    p_send = sub.add_parser("send")
    p_send.add_argument("target")
    p_send.add_argument("message")
    p_send.set_defaults(func=cmd_send)

    p_read = sub.add_parser("read")
    p_read.add_argument("target")
    p_read.add_argument("--lines", type=int, default=60)
    p_read.set_defaults(func=cmd_read)

    p_kill = sub.add_parser("kill")
    p_kill.add_argument("target")
    p_kill.set_defaults(func=cmd_kill)

    p_ps = sub.add_parser("ps")
    p_ps.add_argument("--json", dest="json_out", action="store_true")
    p_ps.set_defaults(func=cmd_ps)

    p_watch = sub.add_parser("watch")
    p_watch.add_argument("--json", dest="json_out", action="store_true")
    p_watch.set_defaults(func=cmd_watch)

    p_info = sub.add_parser("get-info")
    p_info.add_argument("target")
    p_info.set_defaults(func=cmd_get_info)

    p_att = sub.add_parser("hc-attach-pane")
    p_att.add_argument("target")
    p_att.add_argument("--mode", default="auto")
    p_att.set_defaults(func=lambda a: (hc_attach_pane(a.target, a.mode), 0)[1])

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
