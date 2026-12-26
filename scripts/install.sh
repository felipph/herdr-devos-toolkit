#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEVOS_HOME="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOCAL_BIN_DIR="${HOME}/.local/bin"
MIGRATE_PROJECTS=1
EXTRA_PROJECT_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project-dir) EXTRA_PROJECT_DIR="$(cd "$2" && pwd)"; shift 2 ;;
    --no-migrate-projects) MIGRATE_PROJECTS=0; shift ;;
    -h|--help)
      cat <<EOF
Uso: ./scripts/install.sh [opções]

Prepara a instalação padrão do herdr-dev-os (templates globais, CLIs e skills) e
atualiza/migra projetos já configurados (.devos.toml -> .devos/) preservando customizações.

Opções:
  --project-dir <PATH>     Também migra/atualiza o projeto informado para o formato .devos/
  --no-migrate-projects    Não atualiza projetos registrados automaticamente
EOF
      exit 0
      ;;
    *)
      echo "Opção desconhecida: $1" >&2
      exit 1
      ;;
  esac
done

mkdir -p "${LOCAL_BIN_DIR}"

echo "==> Instalando comandos em ${LOCAL_BIN_DIR}"
chmod +x \
  "${DEVOS_HOME}/scripts/devos" \
  "${DEVOS_HOME}/scripts/devos-init.sh" \
  "${DEVOS_HOME}/scripts/worktree.sh" \
  "${DEVOS_HOME}/scripts/install.sh" \
  "${DEVOS_HOME}/scripts/run-agent.sh" \
  "${DEVOS_HOME}/scripts/plane-provision-agents.sh" \
  "${DEVOS_HOME}/scripts/devos_lib.py" \
  "${DEVOS_HOME}/scripts/tracker_adapter.py" \
  "${DEVOS_HOME}/scripts/docs_adapter.py" \
  "${DEVOS_HOME}/scripts/herdr_runtime.py"

ln -sfn "${DEVOS_HOME}/scripts/devos"                     "${LOCAL_BIN_DIR}/devos"
ln -sfn "${DEVOS_HOME}/scripts/devos-init.sh"             "${LOCAL_BIN_DIR}/devos-init"
ln -sfn "${DEVOS_HOME}/scripts/worktree.sh"               "${LOCAL_BIN_DIR}/devos-worktree"
ln -sfn "${DEVOS_HOME}/scripts/run-agent.sh"              "${LOCAL_BIN_DIR}/devos-agent-exec"
ln -sfn "${DEVOS_HOME}/scripts/plane-provision-agents.sh" "${LOCAL_BIN_DIR}/devos-plane-sync"
echo "  [bin] devos, devos-init, devos-worktree, devos-agent-exec, devos-plane-sync"

if [[ -d "${DEVOS_HOME}/tools/plane-cli/skills" ]]; then
  mkdir -p "${HOME}/.agents/skills"
  ln -sfn "${DEVOS_HOME}/tools/plane-cli/skills" "${HOME}/.agents/skills/plane-cli"
  echo "  [skill] plane-cli -> ~/.agents/skills/plane-cli"
fi

# Compila os agentes padrão globais (mantém o padrão que já existia)
python3 "${DEVOS_HOME}/scripts/devos_lib.py" \
  --devos-home "${DEVOS_HOME}" \
  --global \
  compile

# Se o usuário rodou o instalador dentro de um projeto existente ou passou --project-dir,
# ou há projetos registrados no devos, atualiza/migra .devos.toml -> .devos/ preservando customizações.
if [[ "${MIGRATE_PROJECTS}" -eq 1 ]]; then
  if [[ -z "${EXTRA_PROJECT_DIR}" && "$(pwd)" != "${DEVOS_HOME}" ]]; then
    if [[ -f "$(pwd)/.devos.toml" || -d "$(pwd)/.devos" ]]; then
      EXTRA_PROJECT_DIR="$(pwd)"
    fi
  fi
  UPG_ARGS=(
    python3 "${DEVOS_HOME}/scripts/devos_lib.py"
    --devos-home "${DEVOS_HOME}"
    upgrade-registered
  )
  [[ -n "${EXTRA_PROJECT_DIR}" ]] && UPG_ARGS+=(--extra-repo "${EXTRA_PROJECT_DIR}")
  "${UPG_ARGS[@]}"
fi

echo "==> Verificando ferramentas:"
for tool in herdr hc herdr-app docker planecli ai-memory; do
  if command -v "$tool" >/dev/null 2>&1; then
    echo "  [ok] $tool ($(command -v "$tool"))"
  else
    echo "  [faltando] $tool"
  fi
done

echo ""
echo "Instalação concluída!"
echo "  - Padrão global pronto: rode 'devos agents ls --global'"
echo "  - Em qualquer projeto:  rode 'devos init -p \"<PROJETO>\" --sync-tracker' para criar/migrar .devos/"
echo "  - Credenciais tracker:  rode 'devos tracker auth set --default --token-stdin --check'"
