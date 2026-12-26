#!/usr/bin/env bash
set -euo pipefail

# Wrapper executado pelos templates do Herdr (TUI e hc) para:
# 1. Bloquear execução acidental de agentes worktree na branch principal
# 2. Injetar a identidade individual do agente no Plane (PLANE_API_KEY, por email ou nome)
# 3. Resolver o modelo de IA em runtime (DEVOS_MODEL > .devos/config.toml > YAML default)

SOURCE="${BASH_SOURCE[0]}"
while [[ -L "$SOURCE" ]]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DEVOS_HOME="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"

if [[ $# -lt 2 ]]; then
  echo "Uso: devos-agent-exec <agent-name> [--default-model <m>] [--model-flag <f>] [--ws-mode <repo|worktree>] [--plane-email <email>] -- <command...>" >&2
  exit 1
fi

AGENT_NAME="$1"
shift

DEFAULT_MODEL=""
MODEL_FLAG="--model"
WS_MODE="repo"
PLANE_EMAIL=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --default-model) DEFAULT_MODEL="$2"; shift 2 ;;
    --model-flag)    MODEL_FLAG="$2"; shift 2 ;;
    --ws-mode)       WS_MODE="$2"; shift 2 ;;
    --plane-email)   PLANE_EMAIL="$2"; shift 2 ;;
    --)              shift; break ;;
    *)               break ;;
  esac
done

# 1. Guarda determinística: agentes de código (worktree) nunca editam main/master diretamente
if [[ "${WS_MODE}" == "worktree" ]]; then
  CUR_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
  if [[ "${CUR_BRANCH}" == "main" || "${CUR_BRANCH}" == "master" ]]; then
    echo "ERRO [devos-agent-exec]: agente '${AGENT_NAME}' (workspace=worktree) bloqueado na branch '${CUR_BRANCH}'." >&2
    echo "Use 'devos run <ID>' ou 'devos-worktree create' para isolar o trabalho." >&2
    exit 12
  fi
fi

# 2. Identidade própria no Plane (base name sem sufixo -strong ou -fallback)
IS_FALLBACK=0
BASE_AGENT="${AGENT_NAME}"
if [[ "${AGENT_NAME}" == *-strong ]]; then
  BASE_AGENT="${AGENT_NAME%-strong}"
elif [[ "${AGENT_NAME}" == *-fallback ]]; then
  BASE_AGENT="${AGENT_NAME%-fallback}"
  IS_FALLBACK=1
fi

export DEVOS_AGENT_NAME="${AGENT_NAME}"
export DEVOS_BASE_AGENT="${BASE_AGENT}"
export DEVOS_IS_FALLBACK="${IS_FALLBACK}"
export DEVOS_AGENT_CLI="${1:+$(basename "$1")}"

if PLANE_ENV_SHELL="$(python3 "${DEVOS_HOME}/scripts/devos_lib.py" --devos-home "${DEVOS_HOME}" --repo "$(pwd)" plane-env --agent "${AGENT_NAME}" --base-agent "${BASE_AGENT}" --plane-email "${PLANE_EMAIL}" --shell 2>/dev/null)"; then
  eval "${PLANE_ENV_SHELL}"
else
  # Fallback resiliente caso devos_lib.py falhe: busca direta em secrets/plane-tokens/
  TOKENS_DIR="${DEVOS_HOME}/secrets/plane-tokens"
  TOKEN_FILE=""
  if [[ -n "${PLANE_EMAIL}" ]]; then
    EMAIL_KEY="$(printf '%s' "${PLANE_EMAIL}" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9._-]+/_/g; s/^_+|_+$//g')"
    if [[ -f "${TOKENS_DIR}/by-email/${EMAIL_KEY}.token" ]]; then
      TOKEN_FILE="${TOKENS_DIR}/by-email/${EMAIL_KEY}.token"
    fi
  fi
  if [[ -z "${TOKEN_FILE}" && -f "${TOKENS_DIR}/${BASE_AGENT}.token" ]]; then
    TOKEN_FILE="${TOKENS_DIR}/${BASE_AGENT}.token"
  fi
  if [[ -n "${TOKEN_FILE}" && -f "${TOKEN_FILE}" ]]; then
    PLANE_API_KEY="$(tr -d '\r\n' < "${TOKEN_FILE}")"
    export PLANE_API_KEY
  fi
fi

[[ -n "${PLANE_BASE_URL:-}" ]] && export PLANE_BASE_URL
[[ -n "${PLANE_WORKSPACE:-}" ]] && export PLANE_WORKSPACE
[[ -n "${PLANE_API_KEY:-}" ]] && export PLANE_API_KEY

# 3. Resolução de modelo em runtime: DEVOS_MODEL > .devos/config.toml (ou .devos.toml) > YAML default
RESOLVED_MODEL="${DEVOS_MODEL:-}"
if [[ -z "${RESOLVED_MODEL}" ]]; then
  RESOLVE_ARGS=(
    python3 "${DEVOS_HOME}/scripts/devos_lib.py"
    --devos-home "${DEVOS_HOME}"
    --repo "$(pwd)"
    resolve-model "${AGENT_NAME}" "${BASE_AGENT}"
  )
  [[ "${IS_FALLBACK}" -eq 1 ]] && RESOLVE_ARGS+=(--fallback)
  RESOLVED_MODEL="$("${RESOLVE_ARGS[@]}" 2>/dev/null || true)"
fi
if [[ -z "${RESOLVED_MODEL}" ]]; then
  RESOLVED_MODEL="${DEFAULT_MODEL}"
fi

if [[ -n "${RESOLVED_MODEL}" ]]; then
  export DEVOS_AGENT_MODEL="${RESOLVED_MODEL}"
  exec "$@" "${MODEL_FLAG}" "${RESOLVED_MODEL}"
else
  exec "$@"
fi
