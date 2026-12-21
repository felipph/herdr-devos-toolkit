#!/usr/bin/env bash
set -euo pipefail

SOURCE="${BASH_SOURCE[0]}"
while [[ -L "$SOURCE" ]]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DEVOS_HOME="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"

usage() {
  cat <<EOF
Uso:
  devos-worktree create <REPO_PATH> <ISSUE_ID> [slug] [base_branch]
  devos-worktree path   <REPO_PATH> <ISSUE_ID>
  devos-worktree ls     <REPO_PATH>
  devos-worktree remove <REPO_PATH> <ISSUE_ID>
EOF
  exit 1
}

[[ $# -lt 2 ]] && usage

CMD="$1"
REPO_PATH="$(cd "$2" && pwd)"
REPO_NAME="$(basename "${REPO_PATH}")"
WORKTREE_ROOT="$(dirname "${REPO_PATH}")/.worktrees/${REPO_NAME}"

sync_worktree_skills() {
  local wt_dir="$1"
  if [[ -d "${REPO_PATH}/.devos" ]]; then
    python3 "${DEVOS_HOME}/scripts/devos_lib.py" \
      --devos-home "${DEVOS_HOME}" \
      --repo "${REPO_PATH}" \
      skills-sync --target "${wt_dir}" >/dev/null 2>&1 || true
  fi
}

case "${CMD}" in
  path)
    [[ $# -lt 3 ]] && usage
    ISSUE_ID="$3"
    echo "${WORKTREE_ROOT}/${ISSUE_ID}"
    ;;

  create)
    [[ $# -lt 3 ]] && usage
    ISSUE_ID="$3"
    RAW_SLUG="${4:-task}"
    SLUG="$(echo "${RAW_SLUG}" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9]+/-/g; s/^-+|-+$//g' | cut -c1-40)"
    BASE_BRANCH="${5:-$(git -C "${REPO_PATH}" symbolic-ref --short HEAD 2>/dev/null || echo main)}"
    BRANCH="feat/${ISSUE_ID}-${SLUG}"
    WT_DIR="${WORKTREE_ROOT}/${ISSUE_ID}"

    mkdir -p "${WORKTREE_ROOT}"

    if [[ -d "${WT_DIR}" ]]; then
      sync_worktree_skills "${WT_DIR}"
      echo "${WT_DIR}"
      exit 0
    fi

    if git -C "${REPO_PATH}" show-ref --verify --quiet "refs/heads/${BRANCH}"; then
      # Se a branch existente está vazia (0 commits à frente da base antiga), recria a partir da base atual
      AHEAD="$(git -C "${REPO_PATH}" rev-list --count "${BASE_BRANCH}..${BRANCH}" 2>/dev/null || echo 1)"
      if [[ "${AHEAD}" -eq 0 ]]; then
        git -C "${REPO_PATH}" branch -f "${BRANCH}" "${BASE_BRANCH}" >&2
      fi
      git -C "${REPO_PATH}" worktree add "${WT_DIR}" "${BRANCH}" >&2
    else
      git -C "${REPO_PATH}" worktree add -b "${BRANCH}" "${WT_DIR}" "${BASE_BRANCH}" >&2
    fi

    sync_worktree_skills "${WT_DIR}"
    echo "${WT_DIR}"
    ;;

  ls)
    git -C "${REPO_PATH}" worktree list
    ;;

  remove)
    [[ $# -lt 3 ]] && usage
    ISSUE_ID="$3"
    WT_DIR="${WORKTREE_ROOT}/${ISSUE_ID}"
    if [[ -d "${WT_DIR}" ]]; then
      # Remove devos-managed skill symlinks before git worktree remove so clean worktrees don't fail
      if [[ -f "${WT_DIR}/.agents/skills/.devos-managed.json" ]]; then
        python3 - "${WT_DIR}/.agents/skills" <<'PY' || true
import json, pathlib, sys
d = pathlib.Path(sys.argv[1])
mf = d / ".devos-managed.json"
try:
    names = json.loads(mf.read_text(encoding="utf-8"))
except Exception:
    names = []
for name in names:
    p = d / str(name)
    if p.is_symlink():
        p.unlink()
mf.unlink(missing_ok=True)
try:
    d.rmdir()
    d.parent.rmdir()
except OSError:
    pass
PY
      fi
      git -C "${REPO_PATH}" worktree remove "${WT_DIR}"
      echo "Worktree removida: ${WT_DIR}"
    else
      echo "Worktree não encontrada: ${WT_DIR}" >&2
      exit 1
    fi
    ;;

  *)
    usage
    ;;
esac
