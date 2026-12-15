#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEVOS_HOME="$(cd "${SCRIPT_DIR}/.." && pwd)"
AGENTS_DIR="${DEVOS_HOME}/agents"
TEMPLATES_DIR="${DEVOS_HOME}/templates"
HERDR_TEMPLATES_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/herdr-core/templates"
LOCAL_BIN_DIR="${HOME}/.local/bin"

mkdir -p "${TEMPLATES_DIR}" "${HERDR_TEMPLATES_DIR}" "${LOCAL_BIN_DIR}"

echo "==> Compilando agentes YAML (${AGENTS_DIR}/*.yaml) -> Herdr (${HERDR_TEMPLATES_DIR})"

python3 - "${DEVOS_HOME}" "${AGENTS_DIR}" "${TEMPLATES_DIR}" "${HERDR_TEMPLATES_DIR}" <<'PY'
import glob
import os
import sys
import yaml

devos_home, agents_dir, templates_dir, herdr_dir = sys.argv[1:5]

# Limpa symlinks antigos no Herdr que apontavam para templates gerados por este devos
for entry in os.listdir(herdr_dir):
    full = os.path.join(herdr_dir, entry)
    if os.path.islink(full):
        target = os.readlink(full)
        if target.startswith(templates_dir + os.sep):
            os.unlink(full)

# Limpa templates antigos gerados
for old in glob.glob(os.path.join(templates_dir, "*.md")):
    os.unlink(old)

yaml_files = sorted(
    glob.glob(os.path.join(agents_dir, "*.yaml"))
    + glob.glob(os.path.join(agents_dir, "*.yml"))
)

def emit_template(tpl_name, command, model, model_flag, ws_mode, description, ready, submit, stop, body):
    exec_parts = ["devos-agent-exec", tpl_name, "--ws-mode", ws_mode]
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
    dst = os.path.join(templates_dir, f"{tpl_name}.md")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(rendered)

    link_path = os.path.join(herdr_dir, f"{tpl_name}.md")
    if os.path.lexists(link_path):
        os.unlink(link_path)
    os.symlink(dst, link_path)

for path in yaml_files:
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    if not isinstance(cfg, dict):
        continue

    name = str(cfg.get("name") or os.path.splitext(os.path.basename(path))[0]).strip()
    enabled = cfg.get("enabled", True)
    if not enabled:
        print(f"  [desativado] {name}")
        continue

    runner = cfg.get("runner") or {}
    command = str(runner.get("command") or "").strip()
    if not command:
        print(f"  [erro] {path}: runner.command é obrigatório", file=sys.stderr)
        sys.exit(1)

    ws_mode = str((cfg.get("workspace") or {}).get("mode", "repo")).strip()
    if ws_mode not in ("repo", "worktree"):
        print(f"  [erro] {path}: workspace.mode deve ser 'repo' ou 'worktree' (recebido: {ws_mode})", file=sys.stderr)
        sys.exit(1)

    model = str(runner.get("model") or "").strip()
    model_flag = str(runner.get("model_flag") or "--model").strip()
    escalation_model = str(runner.get("escalation_model") or "").strip()
    description = str(cfg.get("description") or f"Agente {name}").replace("\n", " ").strip()
    ready = str(runner.get("ready") or "").strip()
    submit = str(runner.get("submit") or "").strip()
    stop = str(runner.get("stop") or "").strip()

    # Inline protocolos diretamente no template compilado (economiza 3-4 tool calls por sessão)
    protocols = cfg.get("protocols") or []
    proto_sections = []
    for p in protocols:
        p_path = os.path.join(devos_home, "protocols", p)
        if os.path.isfile(p_path):
            with open(p_path, "r", encoding="utf-8") as pf:
                proto_sections.append(pf.read().strip())
        else:
            print(f"  [aviso] {path}: protocolo não encontrado: {p_path}", file=sys.stderr)

    prompt = str(cfg.get("prompt") or "").replace("{{DEVOS_HOME}}", devos_home).strip()
    body = prompt
    if proto_sections:
        body += "\n\n---\n## Protocolos Aplicáveis (embutidos)\n\n" + "\n\n---\n\n".join(proto_sections)

    emit_template(name, command, model, model_flag, ws_mode, description, ready, submit, stop, body)

    triggers = (cfg.get("plane") or {}).get("triggers") or []
    trig_str = ", ".join(triggers) if triggers else "(manual/gerente)"
    model_str = model or "(default)"
    print(f"  [ativo] {name:<18} model={model_str:<22} ws={ws_mode:<8} triggers={trig_str}")

    if escalation_model:
        strong_name = f"{name}-strong"
        emit_template(
            strong_name, command, escalation_model, model_flag, ws_mode,
            f"[Escalonado] {description}", ready, submit, stop, body
        )
        print(f"  [ativo] {strong_name:<18} model={escalation_model:<22} ws={ws_mode:<8} triggers=(escalonamento)")

    fallback = runner.get("fallback")
    if fallback is not None:
        if not isinstance(fallback, dict):
            print(f"  [erro] {path}: runner.fallback deve ser um objeto com 'command' e/ou 'model'", file=sys.stderr)
            sys.exit(1)
        fb_command_raw = str(fallback.get("command") or "").strip()
        fb_model = str(fallback.get("model") or "").strip()
        if not fb_command_raw and not fb_model:
            print(f"  [erro] {path}: runner.fallback precisa definir ao menos 'command' ou 'model'", file=sys.stderr)
            sys.exit(1)

        fb_command = fb_command_raw or command
        if fb_model:
            fb_model_final = fb_model
        elif not fb_command_raw or fb_command_raw == command:
            fb_model_final = model
        else:
            fb_model_final = ""
        fb_model_flag_raw = str(fallback.get("model_flag") or "").strip()
        if fb_model_flag_raw:
            fb_model_flag = fb_model_flag_raw
        elif not fb_command_raw or fb_command_raw == command:
            fb_model_flag = model_flag
        else:
            fb_model_flag = "--model"

        fb_ready = str(fallback.get("ready") or ready).strip()
        fb_submit = str(fallback.get("submit") or submit).strip()
        fb_stop = str(fallback.get("stop") or stop).strip()
        fb_name = f"{name}-fallback"

        emit_template(
            fb_name, fb_command, fb_model_final, fb_model_flag, ws_mode,
            f"[Fallback] {description}", fb_ready, fb_submit, fb_stop, body
        )
        fb_cli = fb_command.split()[0]
        fb_model_str = fb_model_final or "(default)"
        print(f"  [ativo] {fb_name:<18} model={fb_model_str:<22} ws={ws_mode:<8} triggers=(fallback: {fb_cli})")
PY

echo "==> Instalando comandos em ${LOCAL_BIN_DIR}"
chmod +x "${DEVOS_HOME}/scripts/devos" "${DEVOS_HOME}/scripts/devos-init.sh" "${DEVOS_HOME}/scripts/worktree.sh" "${DEVOS_HOME}/scripts/install.sh" "${DEVOS_HOME}/scripts/run-agent.sh" "${DEVOS_HOME}/scripts/plane-provision-agents.sh"
ln -sfn "${DEVOS_HOME}/scripts/devos"                    "${LOCAL_BIN_DIR}/devos"
ln -sfn "${DEVOS_HOME}/scripts/devos-init.sh"            "${LOCAL_BIN_DIR}/devos-init"
ln -sfn "${DEVOS_HOME}/scripts/worktree.sh"              "${LOCAL_BIN_DIR}/devos-worktree"
ln -sfn "${DEVOS_HOME}/scripts/run-agent.sh"             "${LOCAL_BIN_DIR}/devos-agent-exec"
ln -sfn "${DEVOS_HOME}/scripts/plane-provision-agents.sh" "${LOCAL_BIN_DIR}/devos-plane-sync"
echo "  [bin] devos, devos-init, devos-worktree, devos-agent-exec, devos-plane-sync"

if [[ -d "${DEVOS_HOME}/tools/plane-cli/skills" ]]; then
  mkdir -p "${HOME}/.agents/skills"
  ln -sfn "${DEVOS_HOME}/tools/plane-cli/skills" "${HOME}/.agents/skills/plane-cli"
  echo "  [skill] plane-cli -> ~/.agents/skills/plane-cli"
fi

echo "==> Verificando ferramentas:"
for tool in hc docker planecli ai-memory; do
  if command -v "$tool" >/dev/null 2>&1; then
    echo "  [ok] $tool ($(command -v "$tool"))"
  else
    echo "  [faltando] $tool"
  fi
done

echo ""
echo "Instalação concluída! Rode 'devos agents ls' ou 'hc templates' para conferir."
