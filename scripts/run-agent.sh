#!/usr/bin/env bash
set -euo pipefail

# Wrapper executado pelos templates do Herdr para:
# 1. Injetar a identidade individual do agente no Plane (PLANE_API_KEY)
# 2. Resolver o modelo de IA em runtime (DEVOS_MODEL > .devos.toml [models] > YAML default)
# 3. Bloquear execução acidental de agentes worktree em main/master

SOURCE="${BASH_SOURCE[0]}"
while [[ -L "$SOURCE" ]]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DEVOS_HOME="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"

if [[ $# -lt 2 ]]; then
  echo "Uso: devos-agent-exec <agent-name> [--default-model <m>] [--model-flag <f>] [--ws-mode <repo|worktree>] -- <command...>" >&2
  exit 1
fi

AGENT_NAME="$1"
shift

DEFAULT_MODEL=""
MODEL_FLAG="--model"
WS_MODE="repo"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --default-model) DEFAULT_MODEL="$2"; shift 2 ;;
    --model-flag)    MODEL_FLAG="$2"; shift 2 ;;
    --ws-mode)       WS_MODE="$2"; shift 2 ;;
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

TOKEN_FILE="${DEVOS_HOME}/secrets/plane-tokens/${BASE_AGENT}.token"
export DEVOS_AGENT_NAME="${AGENT_NAME}"
export DEVOS_BASE_AGENT="${BASE_AGENT}"
export DEVOS_IS_FALLBACK="${IS_FALLBACK}"
export DEVOS_AGENT_CLI="${1:+$(basename "$1")}"

if [[ -f "${TOKEN_FILE}" ]]; then
  PLANE_API_KEY="$(tr -d '\r\n' < "${TOKEN_FILE}")"
  export PLANE_API_KEY
fi

# 3. Resolução de modelo em runtime: DEVOS_MODEL > .devos.toml > YAML default
# Em modo fallback, NÃO herda [models][BASE_AGENT] (que é o modelo primário sem créditos);
# aceita [fallback_models][BASE_AGENT|AGENT_NAME] ou [models][AGENT_NAME] explícito.
RESOLVED_MODEL="${DEVOS_MODEL:-}"
if [[ -z "${RESOLVED_MODEL}" && -f ".devos.toml" ]]; then
  RESOLVED_MODEL="$(python3 - "${AGENT_NAME}" "${BASE_AGENT}" "${IS_FALLBACK}" <<'PY'
import sys, tomllib
try:
    with open(".devos.toml", "rb") as f:
        data = tomllib.load(f)
    agent_name, base_agent, is_fallback = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
    models = data.get("models") or {}
    if is_fallback:
        fb_models = data.get("fallback_models") or {}
        val = fb_models.get(agent_name) or fb_models.get(base_agent) or models.get(agent_name) or ""
    else:
        val = models.get(agent_name) or models.get(base_agent) or ""
    print(str(val).strip())
except Exception:
    pass
PY
)"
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
