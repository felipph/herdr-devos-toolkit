#!/usr/bin/env bash
set -euo pipefail

# Provisiona de forma idempotente 1 usuário + APIToken no Plane para cada agente
# em agents/*.yaml, adicionando-os ao workspace e a todos os projetos existentes.

SOURCE="${BASH_SOURCE[0]}"
while [[ -L "$SOURCE" ]]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DEVOS_HOME="$(cd -P "$(dirname "$SOURCE")/.." && pwd)"
AGENTS_DIR="${DEVOS_HOME}/agents"
TOKENS_DIR="${DEVOS_HOME}/secrets/plane-tokens"
CONTAINER="${PLANE_API_CONTAINER:-plane-api-1}"
WORKSPACE_SLUG=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -w|--workspace) WORKSPACE_SLUG="$2"; shift 2 ;;
    -c|--container) CONTAINER="$2"; shift 2 ;;
    -h|--help)
      echo "Uso: devos plane sync-agents [-w <workspace-slug>] [-c <plane-api-container>]"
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

mkdir -p "${TOKENS_DIR}"
chmod 700 "${DEVOS_HOME}/secrets" "${TOKENS_DIR}"

# Coleta especificações dos agentes YAML localmente como JSON
AGENTS_JSON="$(python3 - "${AGENTS_DIR}" <<'PY'
import glob, json, os, sys, yaml

agents_dir = sys.argv[1]
items = []
for path in sorted(glob.glob(os.path.join(agents_dir, "*.yaml")) + glob.glob(os.path.join(agents_dir, "*.yml"))):
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict) or not cfg.get("enabled", True):
        continue
    name = str(cfg.get("name") or os.path.splitext(os.path.basename(path))[0]).strip()
    puser = (cfg.get("plane") or {}).get("user") or {}
    email = str(puser.get("email") or f"{name}@devos.local").strip()
    display_name = str(puser.get("display_name") or f"{name.upper()} Agent").strip()
    first_name = str(puser.get("first_name") or name.capitalize()).strip()
    last_name = str(puser.get("last_name") or "Agent").strip()
    role = int(puser.get("role") or 15)
    items.append({
        "name": name,
        "email": email,
        "display_name": display_name,
        "first_name": first_name,
        "last_name": last_name,
        "role": role,
    })

print(json.dumps(items))
PY
)"

echo "==> Sincronizando usuários dos agentes no Plane (container=${CONTAINER}, workspace=${WORKSPACE_SLUG:-auto})..."

RESULT_JSON="$(docker exec -i -e "AGENTS_JSON=${AGENTS_JSON}" -e "TARGET_WORKSPACE=${WORKSPACE_SLUG}" "${CONTAINER}" python manage.py shell -v 0 <<'PY'
import json, os, sys
from plane.db.models import User, Workspace, WorkspaceMember, Project, ProjectMember, APIToken, Estimate, EstimatePoint

agents = json.loads(os.environ["AGENTS_JSON"])
target_slug = os.environ.get("TARGET_WORKSPACE", "").strip()

if target_slug:
    ws = Workspace.objects.filter(slug=target_slug).first()
else:
    ws = Workspace.objects.order_by("created_at").first()

if not ws:
    sys.stderr.write(f"ERRO: Workspace '{target_slug or 'default'}' não encontrado no Plane.\n")
    sys.exit(1)

projects = list(Project.objects.filter(workspace=ws))
for proj in projects:
    changed_fields = []
    if not proj.cycle_view:
        proj.cycle_view = True
        changed_fields.append("cycle_view")
    if not proj.estimate_id:
        est = Estimate.objects.create(
            project=proj,
            workspace=ws,
            name="Fibonacci",
            description="Story points",
            type="points",
        )
        for idx, val in enumerate(["1", "2", "3", "5", "8", "13"]):
            EstimatePoint.objects.create(estimate=est, project=proj, workspace=ws, key=idx, value=val)
        proj.estimate = est
        changed_fields.append("estimate")
    if changed_fields:
        proj.save(update_fields=changed_fields)
output = {"workspace": ws.slug, "projects": [p.identifier for p in projects], "agents": []}

for spec in agents:
    name = spec["name"]
    email = spec["email"]
    username = f"agent-{name}"

    user, created = User.objects.get_or_create(
        email=email,
        defaults={
            "username": username,
            "display_name": spec["display_name"],
            "first_name": spec["first_name"],
            "last_name": spec["last_name"],
            "is_active": True,
            "is_email_verified": True,
            "is_email_valid": True,
        },
    )
    if created:
        user.set_unusable_password()
        user.save()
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

# Extrai JSON e salva tokens localmente em secrets/plane-tokens/<agent>.token (chmod 600)
RESULT_JSON="${RESULT_JSON}" python3 - "${TOKENS_DIR}" <<'PY'
import json, os, stat, sys

tokens_dir = sys.argv[1]
raw = os.environ["RESULT_JSON"]
start = raw.find("__DEVOS_JSON_START__")
end = raw.find("__DEVOS_JSON_END__")
if start == -1 or end == -1:
    print("Erro ao ler saída do Plane:", raw, file=sys.stderr)
    sys.exit(1)

data = json.loads(raw[start + len("__DEVOS_JSON_START__"):end].strip())
print(f"Workspace: {data['workspace']} | Projetos sincronizados: {', '.join(data['projects']) or '(nenhum)'}")
print("")
print(f"{'AGENTE':<14} {'STATUS':<8} {'ROLE':<7} {'DISPLAY NAME':<20} {'EMAIL'}")
print("-" * 78)

for a in data["agents"]:
    tok_path = os.path.join(tokens_dir, f"{a['name']}.token")
    with open(tok_path, "w", encoding="utf-8") as f:
        f.write(a["token"] + "\n")
    os.chmod(tok_path, stat.S_IRUSR | stat.S_IWUSR)
    role_str = "Admin" if a["role"] >= 20 else "Member"
    print(f"{a['name']:<14} {a['status']:<8} {role_str:<7} {a['display_name']:<20} {a['email']}")

print("")
print(f"Tokens salvos com permissão 600 em: {tokens_dir}")
PY
