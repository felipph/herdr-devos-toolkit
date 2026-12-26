#!/usr/bin/env bash
set -euo pipefail

SOURCE="${BASH_SOURCE[0]}"
while [[ -L "$SOURCE" ]]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DEVOS_HOME="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"

PROJECT=""
PROVIDER=""
BASE_BRANCH=""
TRACKER_BASE_URL_ARG=""
TRACKER_WORKSPACE_ARG=""
DOCS_PROVIDER=""
DOCS_DIR=""
TEST_CMD=""
LINT_CMD=""
BUILD_CMD=""
HAS_TEST_CMD=0
HAS_LINT_CMD=0
HAS_BUILD_CMD=0
SYNC_TRACKER=0
USE_DEFAULT_TRACKER=0
AUTO_YES=0
FORCE=0
QUIET=0
JSON_OUT=0
PLAYBOOKS=()
REPO_DIR="$(pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--project)        PROJECT="$2"; shift 2 ;;
    --repo)              REPO_DIR="$(cd "$2" && pwd)"; shift 2 ;;
    --provider)          PROVIDER="$2"; shift 2 ;;
    --base-branch)       BASE_BRANCH="$2"; shift 2 ;;
    --base-url)          TRACKER_BASE_URL_ARG="$2"; shift 2 ;;
    --workspace)         TRACKER_WORKSPACE_ARG="$2"; shift 2 ;;
    --docs-provider)     DOCS_PROVIDER="$2"; shift 2 ;;
    --docs-dir)          DOCS_DIR="$2"; shift 2 ;;
    --test-cmd)          TEST_CMD="$2"; HAS_TEST_CMD=1; shift 2 ;;
    --lint-cmd)          LINT_CMD="$2"; HAS_LINT_CMD=1; shift 2 ;;
    --build-cmd)         BUILD_CMD="$2"; HAS_BUILD_CMD=1; shift 2 ;;
    --playbook)          PLAYBOOKS+=("$2"); shift 2 ;;
    --sync-tracker)      SYNC_TRACKER=1; shift ;;
    --use-default-tracker) USE_DEFAULT_TRACKER=1; shift ;;
    -y|--yes)            AUTO_YES=1; shift ;;
    --force)             FORCE=1; shift ;;
    --quiet)             QUIET=1; shift ;;
    --json)              JSON_OUT=1; shift ;;
    -h|--help)
      cat <<EOF
Uso: devos init [-p "<PROJECT>"] [opções]

Inicializa ou migra o projeto atual para a estrutura .devos/:
  - .devos/config.toml    Configuração do projeto (tracker, docs, git, commands, models, runtime)
  - .devos/agents/        Agentes YAML exclusivos deste projeto (copiados do padrão)
  - .devos/tracker.yaml   Se o projeto já existir no tracker, importa o fluxo atual como está;
                          caso contrário, usa defaults/tracker.yaml
  - .devos/skills.yaml    Skills habilitadas para os agentes do projeto (e pasta .devos/skills/)
  - .devos/playbooks/     Playbooks de stack/arquitetura exclusivos deste projeto
  - .agents/skills/       Symlinks sincronizados para descoberta nativa pelos CLIs

Opções:
  -p, --project <NOME>        Nome/ID do projeto no tracker (opcional se já existir .devos/config.toml)
  --repo <PATH>               Caminho do repositório alvo (padrão: diretório atual)
  --provider <NOME>           Provedor do issue tracker (plane | github | jira)
  --base-url <URL>            URL base da instância do tracker (ex: https://api.plane.so)
  --workspace <SLUG>          Slug do workspace/org no tracker para este projeto
  --docs-provider <NOME>      Provedor de docs (repo-markdown | plane-pages | confluence)
  --docs-dir <DIR>            Diretório base para docs quando usar repo-markdown (padrão: docs)
  --base-branch <BRANCH>      Branch base para worktrees (padrão: detectado do git ou main)
  --test-cmd <CMD>            Comando de testes do projeto
  --lint-cmd <CMD>            Comando de lint/typecheck do projeto
  --build-cmd <CMD>           Comando de build do projeto
  --playbook <NOME>           Copia playbook do catálogo do toolkit para .devos/playbooks/ (repetível)
  --use-default-tracker       Ignora o estado atual no tracker e gera .devos/tracker.yaml a partir do padrão
  --sync-tracker              Executa 'devos tracker apply' ao final (com diff e confirmação explícita)
  -y, --yes                   Confirma automaticamente o apply quando combinado com --sync-tracker
  --force                     Sobrescreve arquivos padrão (.devos/agents, tracker.yaml, skills.yaml)
  --quiet                     Reduz saída informativa
  --json                      Emite resultado do init em JSON
EOF
      exit 0
      ;;
    *)
      echo "Opção desconhecida: $1" >&2
      exit 1
      ;;
  esac
done

INIT_ARGS=(
  python3 "${DEVOS_HOME}/scripts/devos_lib.py"
  --devos-home "${DEVOS_HOME}"
  --repo "${REPO_DIR}"
  init
)

[[ -n "${PROJECT}" ]] && INIT_ARGS+=(-p "${PROJECT}")
[[ -n "${PROVIDER}" ]] && INIT_ARGS+=(--provider "${PROVIDER}")
[[ -n "${BASE_BRANCH}" ]] && INIT_ARGS+=(--base-branch "${BASE_BRANCH}")
[[ -n "${TRACKER_BASE_URL_ARG}" ]] && INIT_ARGS+=(--base-url "${TRACKER_BASE_URL_ARG}")
[[ -n "${TRACKER_WORKSPACE_ARG}" ]] && INIT_ARGS+=(--workspace "${TRACKER_WORKSPACE_ARG}")
[[ -n "${DOCS_PROVIDER}" ]] && INIT_ARGS+=(--docs-provider "${DOCS_PROVIDER}")
[[ -n "${DOCS_DIR}" ]] && INIT_ARGS+=(--docs-dir "${DOCS_DIR}")
[[ "${HAS_TEST_CMD}" -eq 1 ]] && INIT_ARGS+=(--test-cmd "${TEST_CMD}")
[[ "${HAS_LINT_CMD}" -eq 1 ]] && INIT_ARGS+=(--lint-cmd "${LINT_CMD}")
[[ "${HAS_BUILD_CMD}" -eq 1 ]] && INIT_ARGS+=(--build-cmd "${BUILD_CMD}")
for pb in ${PLAYBOOKS[@]+"${PLAYBOOKS[@]}"}; do
  INIT_ARGS+=(--playbook "${pb}")
done
[[ "${USE_DEFAULT_TRACKER}" -eq 1 ]] && INIT_ARGS+=(--use-default-tracker)
[[ "${FORCE}" -eq 1 ]] && INIT_ARGS+=(--force)
[[ "${QUIET}" -eq 1 ]] && INIT_ARGS+=(--quiet)
[[ "${JSON_OUT}" -eq 1 ]] && INIT_ARGS+=(--json)

"${INIT_ARGS[@]}"

if [[ "${SYNC_TRACKER}" -eq 1 ]]; then
  APPLY_ARGS=(
    python3 "${DEVOS_HOME}/scripts/devos_lib.py"
    --devos-home "${DEVOS_HOME}"
    --repo "${REPO_DIR}"
    tracker-apply
  )
  [[ -n "${PROJECT}" ]] && APPLY_ARGS+=(-p "${PROJECT}")
  [[ "${AUTO_YES}" -eq 1 ]] && APPLY_ARGS+=(--yes)
  "${APPLY_ARGS[@]}"
fi
