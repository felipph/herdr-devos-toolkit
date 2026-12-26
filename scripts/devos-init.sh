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
BASE_BRANCH=""
PLANE_BASE_URL_ARG=""
PLANE_WORKSPACE_ARG=""
TEST_CMD=""
LINT_CMD=""
BUILD_CMD=""
HAS_TEST_CMD=0
HAS_LINT_CMD=0
HAS_BUILD_CMD=0
SYNC_PLANE=0
USE_DEFAULT_PLANE=0
AUTO_YES=0
FORCE=0
PLAYBOOKS=()
REPO_DIR="$(pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--project) PROJECT="$2"; shift 2 ;;
    --repo) REPO_DIR="$(cd "$2" && pwd)"; shift 2 ;;
    --base-branch) BASE_BRANCH="$2"; shift 2 ;;
    --base-url) PLANE_BASE_URL_ARG="$2"; shift 2 ;;
    --workspace) PLANE_WORKSPACE_ARG="$2"; shift 2 ;;
    --test-cmd) TEST_CMD="$2"; HAS_TEST_CMD=1; shift 2 ;;
    --lint-cmd) LINT_CMD="$2"; HAS_LINT_CMD=1; shift 2 ;;
    --build-cmd) BUILD_CMD="$2"; HAS_BUILD_CMD=1; shift 2 ;;
    --playbook) PLAYBOOKS+=("$2"); shift 2 ;;
    --setup-plane-states|--sync-plane) SYNC_PLANE=1; shift ;;
    --use-default-plane) USE_DEFAULT_PLANE=1; shift ;;
    -y|--yes) AUTO_YES=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help)
      cat <<EOF
Uso: devos-init [-p "<PLANE_PROJECT>"] [opções]

Inicializa ou migra o projeto atual para a estrutura .devos/:
  - .devos/config.toml    Configuração do projeto (migra .devos.toml automaticamente)
  - .devos/agents/        Agentes YAML exclusivos deste projeto (copiados do padrão)
  - .devos/plane.yaml     Se o projeto já existir no Plane, importa o fluxo atual como está;
                          caso contrário, usa o padrão do toolkit
  - .devos/skills.yaml    Skills habilitadas para os agentes do projeto (e pasta .devos/skills/)
  - .devos/playbooks/     Playbooks de stack/arquitetura exclusivos deste projeto
  - .agents/skills/       Symlinks sincronizados para descoberta nativa pelos CLIs

Opções:
  -p, --project <NOME>     Nome/ID do projeto no Plane (opcional se já existir .devos.toml ou .devos/config.toml)
  --repo <PATH>            Caminho do repositório alvo (padrão: diretório atual)
  --base-branch <BRANCH>   Branch base para worktrees (padrão: detectado do git ou main)
  --base-url <URL>         URL base da instância do Plane (ex: https://api.plane.so)
  --workspace <SLUG>       Slug do workspace no Plane para este projeto
  --test-cmd <CMD>         Comando de testes do projeto
  --lint-cmd <CMD>         Comando de lint/typecheck do projeto
  --build-cmd <CMD>        Comando de build do projeto
  --playbook <NOME>        Copia playbook do catálogo do toolkit para .devos/playbooks/ (repetível)
  --use-default-plane      Ignora o estado atual do Plane e gera .devos/plane.yaml a partir do padrão do toolkit
  --setup-plane-states     (ou --sync-plane) Executa 'devos plane apply' ao final (com diff e confirmação explícita)
  -y, --yes                Confirma automaticamente o apply quando combinado com --sync-plane
  --force                  Sobrescreve arquivos padrão (.devos/agents, plane.yaml, skills.yaml)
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
[[ -n "${BASE_BRANCH}" ]] && INIT_ARGS+=(--base-branch "${BASE_BRANCH}")
[[ -n "${PLANE_BASE_URL_ARG}" ]] && INIT_ARGS+=(--base-url "${PLANE_BASE_URL_ARG}")
[[ -n "${PLANE_WORKSPACE_ARG}" ]] && INIT_ARGS+=(--workspace "${PLANE_WORKSPACE_ARG}")
[[ "${HAS_TEST_CMD}" -eq 1 ]] && INIT_ARGS+=(--test-cmd "${TEST_CMD}")
[[ "${HAS_LINT_CMD}" -eq 1 ]] && INIT_ARGS+=(--lint-cmd "${LINT_CMD}")
[[ "${HAS_BUILD_CMD}" -eq 1 ]] && INIT_ARGS+=(--build-cmd "${BUILD_CMD}")
for pb in ${PLAYBOOKS[@]+"${PLAYBOOKS[@]}"}; do
  INIT_ARGS+=(--playbook "${pb}")
done
[[ "${USE_DEFAULT_PLANE}" -eq 1 ]] && INIT_ARGS+=(--use-default-plane)
[[ "${FORCE}" -eq 1 ]] && INIT_ARGS+=(--force)

"${INIT_ARGS[@]}"

if [[ "${SYNC_PLANE}" -eq 1 ]]; then
  APPLY_ARGS=(
    python3 "${DEVOS_HOME}/scripts/devos_lib.py"
    --devos-home "${DEVOS_HOME}"
    --repo "${REPO_DIR}"
    plane-apply
  )
  [[ -n "${PROJECT}" ]] && APPLY_ARGS+=(-p "${PROJECT}")
  [[ "${AUTO_YES}" -eq 1 ]] && APPLY_ARGS+=(--yes)
  "${APPLY_ARGS[@]}"
fi
