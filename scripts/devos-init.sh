#!/usr/bin/env bash
set -euo pipefail

PROJECT=""
BASE_BRANCH=""
TEST_CMD=""
LINT_CMD=""
BUILD_CMD=""
SETUP_STATES=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--project) PROJECT="$2"; shift 2 ;;
    --base-branch) BASE_BRANCH="$2"; shift 2 ;;
    --test-cmd) TEST_CMD="$2"; shift 2 ;;
    --lint-cmd) LINT_CMD="$2"; shift 2 ;;
    --build-cmd) BUILD_CMD="$2"; shift 2 ;;
    --setup-plane-states) SETUP_STATES=1; shift ;;
    -h|--help)
      cat <<EOF
Uso: devos-init -p "<PLANE_PROJECT>" [opções]

Cria o arquivo .devos.toml no repositório atual para conectá-lo ao herdr-dev-os.

Opções:
  -p, --project <NOME>     Nome ou identificador do projeto no Plane (obrigatório)
  --base-branch <BRANCH>   Branch base para worktrees (padrão: detectado do git ou main)
  --test-cmd <CMD>         Comando de testes do projeto
  --lint-cmd <CMD>         Comando de lint/typecheck do projeto
  --build-cmd <CMD>        Comando de build do projeto
  --setup-plane-states     Cria automaticamente as 9 colunas Scrum no projeto do Plane
EOF
      exit 0
      ;;
    *)
      echo "Opção desconhecida: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "${PROJECT}" ]]; then
  echo "Erro: informe o projeto no Plane com -p \"<NOME>\"" >&2
  exit 1
fi

if [[ -z "${BASE_BRANCH}" ]]; then
  BASE_BRANCH="$(git symbolic-ref --short HEAD 2>/dev/null || echo main)"
fi

cat > .devos.toml <<EOF
# Configuração do projeto para o herdr-dev-os
[plane]
project = "${PROJECT}"

[git]
base_branch = "${BASE_BRANCH}"

[commands]
test = "${TEST_CMD}"
lint = "${LINT_CMD}"
build = "${BUILD_CMD}"
EOF

echo "==> Criado .devos.toml (project=${PROJECT}, base_branch=${BASE_BRANCH})"

if [[ ! -f .ai-memory.toml ]]; then
  REPO_SLUG="$(basename "$(pwd)" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9_-]+/-/g')"
  printf 'project = "%s"\n' "${REPO_SLUG}" > .ai-memory.toml
  echo "==> Criado .ai-memory.toml (project=${REPO_SLUG}) — evita projetos órfãos em worktrees"
fi

if [[ "${SETUP_STATES}" -eq 1 ]]; then
  if ! command -v planecli >/dev/null 2>&1; then
    echo "Erro: planecli não encontrado no PATH." >&2
    exit 1
  fi

  echo "==> Criando colunas Scrum no Plane para o projeto '${PROJECT}'..."
  create_state() {
    local name="$1" group="$2" color="$3"
    if planecli state create "$name" -p "${PROJECT}" --group "$group" --color "$color" >/dev/null 2>&1; then
      echo "  [+] ${name} (${group})"
    else
      echo "  [=] ${name} (já existe ou não pôde ser criado)"
    fi
  }

  create_state "Brainstorm"       "backlog"   "#94A3B8"
  create_state "Refinement (PO)"  "backlog"   "#A855F7"
  create_state "Architecture"     "unstarted" "#3B82F6"
  create_state "Ready for Sprint" "unstarted" "#06B6D4"
  create_state "In Progress"      "started"   "#F59E0B"
  create_state "QA / Review"      "started"   "#EC4899"
  create_state "Blocked"          "started"   "#EF4444"
  create_state "Ready to Merge"   "started"   "#10B981"
  create_state "Done"             "completed" "#22C55E"
fi
