#!/usr/bin/env bash
set -euo pipefail

# UTILITÁRIO EXCLUSIVO DO SANDBOX / E2E LOCAL (`plane/` via Docker).
# Para instâncias remotas do Plane (Cloud ou self-hosted), use:
#   devos plane auth set / devos plane auth check
#
# Provisiona de forma idempotente 1 usuário + APIToken no container local do Plane
# para cada agente do projeto atual (.devos/agents/*.yaml) ou padrão global (--global).
# Reaproveita usuários pelo email definido no YAML e aplica features de .devos/plane.yaml.

SOURCE="${BASH_SOURCE[0]}"
while [[ -L "$SOURCE" ]]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DEVOS_HOME="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"
TOKENS_DIR="${DEVOS_HOME}/secrets/plane-tokens"
CONTAINER="${PLANE_API_CONTAINER:-plane-api-1}"
WORKSPACE_SLUG=""
REPO_DIR="$(pwd)"
TARGET_PROJECT=""
GLOBAL_MODE=0
ALL_PROJECTS=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -w|--workspace) WORKSPACE_SLUG="$2"; shift 2 ;;
    -c|--container) CONTAINER="$2"; shift 2 ;;
    -p|--project)   TARGET_PROJECT="$2"; shift 2 ;;
    --repo)         REPO_DIR="$(cd "$2" && pwd)"; shift 2 ;;
    --global)       GLOBAL_MODE=1; shift ;;
    --all-projects) ALL_PROJECTS=1; shift ;;
    -h|--help)
      cat <<EOF
Uso: devos plane sandbox provision-agents [opções]   (alias legado: devos plane sync-agents)

ATENÇÃO: Utilitário exclusivo do sandbox/E2E local (plane/ via Docker).
Para instâncias remotas do Plane (Cloud ou self-hosted), use:
  devos plane auth set <agente>   (ou --default)
  devos plane auth check

Provisiona usuários + tokens dos agentes no container Docker local do Plane (reaproveitando por email).
Dentro de um projeto com .devos/, usa os agentes de .devos/agents/ e vincula ao projeto do repo.
Fora de um projeto ou com --global, usa os agentes padrão do toolkit em todos os projetos.

Opções:
  -p, --project <NOME>      Projeto específico no Plane
  --repo <PATH>             Repositório alvo (padrão: diretório atual)
  --global                  Usa agentes padrão do toolkit e sincroniza em todos os projetos
  --all-projects            Vincula os agentes em todos os projetos do workspace
  -w, --workspace <SLUG>    Slug do workspace no Plane (padrão: ~/.plane_api)
  -c, --container <NOME>    Nome do container da API do Plane (padrão: plane-api-1)
EOF
      exit 0
      ;;
    *)
      echo "Opção desconhecida: $1" >&2
      exit 1
      ;;
  esac
done

# Se não foi passado --workspace, lê do ~/.plane_api (se existir)
if [[ -z "${WORKSPACE_SLUG}" && -f "${HOME}/.plane_api" ]]; then
  WORKSPACE_SLUG="$(grep -E '^workspace=' "${HOME}/.plane_api" | head -n1 | cut -d= -f2- | tr -d ' \r\n')"
fi

mkdir -p "${TOKENS_DIR}/by-email"
chmod 700 "${DEVOS_HOME}/secrets" "${TOKENS_DIR}" "${TOKENS_DIR}/by-email"

LIB_ARGS=(python3 "${DEVOS_HOME}/scripts/devos_lib.py" --devos-home "${DEVOS_HOME}" --repo "${REPO_DIR}")
[[ "${GLOBAL_MODE}" -eq 1 ]] && LIB_ARGS+=(--global)

if [[ -z "${TARGET_PROJECT}" && "${GLOBAL_MODE}" -eq 0 && "${ALL_PROJECTS}" -eq 0 ]]; then
  TARGET_PROJECT="$("${LIB_ARGS[@]}" context --key plane_project 2>/dev/null || true)"
fi

PLANE_YAML_PATH="$("${LIB_ARGS[@]}" context --key plane_yaml_path 2>/dev/null || echo "${DEVOS_HOME}/defaults/plane.yaml")"
AGENTS_DIR_RESOLVED="$("${LIB_ARGS[@]}" context --key agents_dir 2>/dev/null || echo "${DEVOS_HOME}/agents")"
AGENTS_JSON="$("${LIB_ARGS[@]}" agents-json)"

FEATURES_JSON="$(python3 - "${PLANE_YAML_PATH}" <<'PY'
import json, os, sys, yaml
p = sys.argv[1]
feats = {}
if os.path.isfile(p):
    data = yaml.safe_load(open(p, "r", encoding="utf-8")) or {}
    if isinstance(data, dict) and isinstance(data.get("features"), dict):
        feats = data["features"]
print(json.dumps(feats))
PY
)"

echo "==> Sincronizando usuários dos agentes no Plane"
echo "    agentes=${AGENTS_DIR_RESOLVED} | projeto=${TARGET_PROJECT:-todos} | container=${CONTAINER} | workspace=${WORKSPACE_SLUG:-auto}"

RESULT_JSON="$(docker exec -i \
  -e "AGENTS_JSON=${AGENTS_JSON}" \
  -e "TARGET_WORKSPACE=${WORKSPACE_SLUG}" \
  -e "TARGET_PROJECT=${TARGET_PROJECT}" \
  -e "FEATURES_JSON=${FEATURES_JSON}" \
  "${CONTAINER}" python manage.py shell -v 0 <<'PY'
import json, os, re, sys
from plane.db.models import User, Workspace, WorkspaceMember, Project, ProjectMember, APIToken, Estimate, EstimatePoint

agents = json.loads(os.environ["AGENTS_JSON"])
target_slug = os.environ.get("TARGET_WORKSPACE", "").strip()
target_project = os.environ.get("TARGET_PROJECT", "").strip()
features = json.loads(os.environ.get("FEATURES_JSON") or "{}")

if target_slug:
    ws = Workspace.objects.filter(slug=target_slug).first()
else:
    ws = Workspace.objects.order_by("created_at").first()

if not ws:
    sys.stderr.write(f"ERRO: Workspace '{target_slug or 'default'}' não encontrado no Plane.\n")
    sys.exit(1)

if target_project:
    proj_match = (
        Project.objects.filter(workspace=ws, identifier__iexact=target_project).first()
        or Project.objects.filter(workspace=ws, name__iexact=target_project).first()
    )
    if not proj_match:
        sys.stderr.write(f"ERRO: Projeto '{target_project}' não encontrado no workspace '{ws.slug}'.\n")
        sys.exit(1)
    projects = [proj_match]
else:
    projects = list(Project.objects.filter(workspace=ws))

for proj in projects:
    changed_fields = []
    cycles_enabled = bool(features.get("cycles", True))
    if proj.cycle_view != cycles_enabled:
        proj.cycle_view = cycles_enabled
        changed_fields.append("cycle_view")
    if "modules" in features:
        mods_enabled = bool(features.get("modules", False))
        if proj.module_view != mods_enabled:
            proj.module_view = mods_enabled
            changed_fields.append("module_view")

    est_cfg = features.get("estimates") if isinstance(features.get("estimates"), dict) else {}
    est_enabled = bool(est_cfg.get("enabled", True))
    if est_enabled and not proj.estimate_id:
        est_name = str(est_cfg.get("name") or "Fibonacci")
        est_desc = str(est_cfg.get("description") or "Story points")
        est_type = str(est_cfg.get("type") or "points")
        est_vals = [str(v) for v in (est_cfg.get("values") or ["1", "2", "3", "5", "8", "13"])]
        est = Estimate.objects.create(
            project=proj,
            workspace=ws,
            name=est_name,
            description=est_desc,
            type=est_type,
        )
        for idx, val in enumerate(est_vals):
            EstimatePoint.objects.create(estimate=est, project=proj, workspace=ws, key=idx, value=val)
        proj.estimate = est
        changed_fields.append("estimate")
    if changed_fields:
        proj.save(update_fields=changed_fields)

output = {"workspace": ws.slug, "projects": [p.identifier for p in projects], "agents": []}

for spec in agents:
    name = spec["name"]
    email = spec["email"]
    email_slug = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0].lower()).strip("-") or name
    username = f"agent-{email_slug}"

    user = User.objects.filter(email=email).first()
    created = False
    if not user:
        # Evita colisão de username caso outro email tenha o mesmo prefixo
        cand_username = username
        suffix = 2
        while User.objects.filter(username=cand_username).exists():
            cand_username = f"{username}-{suffix}"
            suffix += 1
        user = User.objects.create(
            email=email,
            username=cand_username,
            display_name=spec["display_name"],
            first_name=spec["first_name"],
            last_name=spec["last_name"],
            is_active=True,
            is_email_verified=True,
            is_email_valid=True,
        )
        user.set_unusable_password()
        user.save()
        created = True
    else:
        changed = False
        for field in ("display_name", "first_name", "last_name"):
            if getattr(user, field) != spec[field]:
                setattr(user, field, spec[field])
                changed = True
        if not user.is_active or not user.is_email_verified:
            user.is_active = True
            user.is_email_verified = True
            changed = True
        if changed:
            user.save()

    wm, _ = WorkspaceMember.objects.get_or_create(
        workspace=ws,
        member=user,
        defaults={"role": spec["role"], "is_active": True},
    )
    if wm.role != spec["role"] or not wm.is_active:
        wm.role = spec["role"]
        wm.is_active = True
        wm.save()

    for proj in projects:
        pm, _ = ProjectMember.objects.get_or_create(
            project=proj,
            workspace=ws,
            member=user,
            defaults={"role": spec["role"], "is_active": True},
        )
        if pm.role != spec["role"] or not pm.is_active:
            pm.role = spec["role"]
            pm.is_active = True
            pm.save()

    tok = APIToken.objects.filter(user=user, label="herdr-dev-os", is_active=True).first()
    if not tok:
        tok = APIToken.objects.create(
            user=user,
            label="herdr-dev-os",
            description=f"Token automático para o agente {name} (herdr-dev-os)",
            is_active=True,
        )

    output["agents"].append({
        "name": name,
        "email": email,
        "display_name": user.display_name,
        "role": spec["role"],
        "status": "criado" if created else "ok",
        "token": tok.token,
    })

print("__DEVOS_JSON_START__")
print(json.dumps(output))
print("__DEVOS_JSON_END__")
PY
)"

LOCAL_BASE_URL="${PLANE_BASE_URL:-http://localhost:8080}"

RESULT_JSON="${RESULT_JSON}" python3 - "${DEVOS_HOME}" "${TOKENS_DIR}" "${LOCAL_BASE_URL}" <<'PY'
import json, os, re, stat, sys
from urllib.parse import urlparse

devos_home = sys.argv[1]
tokens_dir = sys.argv[2]
local_base_url = sys.argv[3]
by_email_dir = os.path.join(tokens_dir, "by-email")
os.makedirs(by_email_dir, exist_ok=True)
raw = os.environ["RESULT_JSON"]
start = raw.find("__DEVOS_JSON_START__")
end = raw.find("__DEVOS_JSON_END__")
if start == -1 or end == -1:
    print("Erro ao ler saída do Plane:", raw, file=sys.stderr)
    sys.exit(1)

data = json.loads(raw[start + len("__DEVOS_JSON_START__"):end].strip())

def _compute_instance_key(base_url: str, ws: str) -> str:
    sys.path.insert(0, os.path.join(devos_home, "scripts"))
    try:
        import devos_lib
        fn = getattr(devos_lib, "compute_plane_instance_key", None)
        if callable(fn):
            return str(fn(base_url, ws))
    except Exception:
        pass
    parsed = urlparse(base_url or "http://localhost:8080")
    host = (parsed.netloc or parsed.path or "localhost:8080").strip().lower()
    host_part = re.sub(r"[^a-z0-9._-]+", "-", host).strip("-") or "default"
    ws_part = re.sub(r"[^a-z0-9._-]+", "-", (ws or "default").strip().lower()).strip("-") or "default"
    return f"{host_part}__{ws_part}"

instance_key = _compute_instance_key(local_base_url, data["workspace"])
inst_by_email_dir = os.path.join(tokens_dir, "instances", instance_key, "by-email")
os.makedirs(inst_by_email_dir, exist_ok=True)
os.chmod(os.path.join(tokens_dir, "instances"), stat.S_IRWXU)
os.chmod(os.path.join(tokens_dir, "instances", instance_key), stat.S_IRWXU)
os.chmod(inst_by_email_dir, stat.S_IRWXU)

print(f"Workspace: {data['workspace']} (instância: {instance_key}) | Projetos sincronizados: {', '.join(data['projects']) or '(nenhum)'}")
print("")
print(f"{'AGENTE':<14} {'STATUS':<8} {'ROLE':<7} {'DISPLAY NAME':<20} {'EMAIL'}")
print("-" * 78)

for a in data["agents"]:
    email_key = re.sub(r"[^a-z0-9._-]+", "_", a["email"].strip().lower()).strip("_") or a["name"]
    for target_dir in (by_email_dir, inst_by_email_dir):
        email_tok_path = os.path.join(target_dir, f"{email_key}.token")
        with open(email_tok_path, "w", encoding="utf-8") as f:
            f.write(a["token"] + "\n")
        os.chmod(email_tok_path, stat.S_IRUSR | stat.S_IWUSR)

    # Mantém compatibilidade com <agent>.token quando o email segue o padrão do agente ou não existe ainda
    legacy_tok_path = os.path.join(tokens_dir, f"{a['name']}.token")
    if a["email"].lower() == f"{a['name']}@devos.local" or not os.path.exists(legacy_tok_path):
        with open(legacy_tok_path, "w", encoding="utf-8") as f:
            f.write(a["token"] + "\n")
        os.chmod(legacy_tok_path, stat.S_IRUSR | stat.S_IWUSR)

    role_str = "Admin" if a["role"] >= 20 else "Member"
    print(f"{a['name']:<14} {a['status']:<8} {role_str:<7} {a['display_name']:<20} {a['email']}")

print("")
print(f"Tokens salvos com permissão 600 em: {tokens_dir} e {inst_by_email_dir}")
PY
