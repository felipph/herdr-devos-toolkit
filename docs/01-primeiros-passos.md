# Tutorial 01 — Do Zero ao Primeiro Projeto Conectado

Este guia mostra como preparar o ambiente uma única vez e conectar qualquer repositório seu ao **`herdr-dev-os`**.

---

## 1. Pré-requisitos da máquina

Você precisa ter instalados:
- **`hc`** (`herdr-core`) e/ou **`herdr`** (TUI)
- **`python3`** (com `PyYAML`)
- **`planecli`** (cliente CLI para o Plane remoto)
- Pelo menos um CLI de agente instalado (ex: `cursor-agent`, `opencode`, `kiro-cli`, `claude`, `codex`)
- **`docker`** *(opcional)*: necessário apenas se você quiser subir o sandbox Plane local (`plane/`) para testes E2E.

---

## 2. Instalar o `herdr-dev-os` (uma vez por máquina)

```bash
cd /home/felipph/Projects/herdr-dev-os
./scripts/install.sh
```

Confira se os agentes globais, runtime e ferramentas estão saudáveis:

```bash
devos doctor --global
devos agents ls --global
```

---

## 3. Conectar ao Plane remoto e configurar credenciais

O `herdr-dev-os` opera **100% API-first** contra qualquer instância do Plane — seja **Plane Cloud (`https://api.plane.so`)** ou uma instância **self-hosted remota** (ex.: `https://plane.sua-empresa.com`).

### 3.1. Gerar Personal Access Token e configurar o `planecli`
1. Acesse sua instância do Plane (Cloud ou self-hosted) e crie/abra seu workspace (ex.: `minha-org`).
2. Vá em **Profile Settings → Personal Access Tokens** e gere um token.
3. Salve a configuração padrão no `planecli`:

```bash
planecli configure
# Base URL:  https://api.plane.so   (ou URL do seu Plane self-hosted remoto)
# API Key:   <seu Personal Access Token>
# Workspace: <slug do workspace>

planecli whoami
planecli project ls
```

> **Por que `~/.plane_api` e não só `.bashrc`?**
> Terminais abertos em background pelo Herdr nem sempre carregam `.bashrc` interativo. Salvar em `~/.plane_api` (`chmod 600`) garante que `planecli` funcione em qualquer terminal.

### 3.2. Configurar credenciais dos agentes (`devos tracker auth`)

Os tokens ficam armazenados em `secrets/plane-tokens/instances/<instance_key>/by-email/` (`chmod 600`), isolados por URL e workspace:

```bash
# Opção A (mais rápida): 1 token padrão/serviço para todos os agentes deste workspace
printf '%s\n' "$PLANE_API_TOKEN" | devos tracker auth set --default --token-stdin --check

# Opção B (identidade individual): 1 token por agente (com usuário/PAT próprio no tracker)
printf '%s\n' "$PO_TOKEN"  | devos tracker auth set po  --email po@sua-org.com  --token-stdin --check
printf '%s\n' "$DEV_TOKEN" | devos tracker auth set dev --email dev@sua-org.com --token-stdin --check

# Conferir status e validar ao vivo na API
devos tracker auth status
devos tracker auth check
```

> Se um projeto usar outro servidor ou workspace diferente de `~/.plane_api`, basta informar `--base-url` e `--workspace` no `devos init` (ou no `devos tracker auth set`).

---

## 4. Ativar a Memória Persistente (`ai-memory`)

```bash
devos memory setup
devos memory status
```

- Web UI da memória: **`http://127.0.0.1:49374/web`**
- Login: qualquer usuário + senha igual ao conteúdo de `~/.local/share/ai-memory/auth-tokens/default`.

---

## 5. Conectar um Novo Projeto (Repositório Alvo em `.devos/`)

Sempre que começar ou conectar um projeto (ex: `meu-sistema`):

```bash
# 1. (Se o projeto ainda não existir no Plane) Crie o projeto
planecli project create "Meu Sistema" -i "SYS" -d "Descrição curta do projeto"

# 2. Dentro do repositório git do projeto, inicialize a estrutura .devos/
#    - Se o projeto já existir no tracker, o init importa o fluxo atual em .devos/tracker.yaml
#    - Projetos anteriores (.devos/plane.yaml ou .devos.toml) são migrados automaticamente
#    - Use --playbook (repetível) para copiar playbooks do catálogo para .devos/playbooks/
cd /caminho/do/meu-sistema
devos init -p "Meu Sistema" \
  --provider plane \
  --base-url "https://api.plane.so" \
  --workspace "minha-org" \
  --docs-provider repo-markdown \
  --docs-dir docs \
  --base-branch main \
  --test-cmd "npm test" \
  --lint-cmd "npm run lint" \
  --build-cmd "npm run build" \
  --sync-tracker

# 3. Configure/valide as credenciais dos agentes para este projeto/workspace
printf '%s\n' "$PLANE_API_TOKEN" | devos tracker auth set --default --token-stdin --check
devos tracker auth check

# 4. Inspecione o fluxo e teste os adapters (tracker + docs)
devos tracker show
devos docs ls

# 5. Valide toda a configuração do projeto (agentes, triggers, tokens, skills, tracker, docs, .ai-memory.toml)
devos doctor

# 6. Commite a configuração na main (note que .devos/templates/ já é gitignored)
git add .devos .ai-memory.toml
git commit -m "chore: configure herdr-dev-os (.devos/) and ai-memory"
```

> **Pronto!** O projeto agora possui sua configuração isolada em `.devos/` (`config.toml`, `agents/`, `tracker.yaml`, `skills.yaml`, `playbooks/`), `.ai-memory.toml` criado automaticamente para evitar fragmentação entre worktrees e integração multi-workspace pronta para o tracker e docs remotos.

**Próximo passo:** [Tutorial 02 — Operando uma Sprint Completa](02-operando-uma-sprint.md).

---

## Apêndice — Sandbox Plane local via Docker para testes E2E

Use esta seção **apenas se precisar rodar testes ponta a ponta (E2E) locais** sem tocar em um Plane remoto.

```bash
# 1. Gerar .env na primeira vez
cd /home/felipph/Projects/herdr-dev-os/plane
cp .env.example .env
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^LIVE_SERVER_SECRET_KEY=.*|LIVE_SERVER_SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^AWS_ACCESS_KEY_ID=.*|AWS_ACCESS_KEY_ID=plane$(openssl rand -hex 8)|" .env
sed -i "s|^AWS_SECRET_ACCESS_KEY=.*|AWS_SECRET_ACCESS_KEY=$(openssl rand -hex 24)|" .env

# 2. Subir containers e aguardar migrations iniciais (~1-2 min no primeiro boot)
devos plane sandbox up
devos plane sandbox status
docker wait plane-migrator-1

# 3. Crie admin + workspace em http://localhost:8080 e configure o planecli local:
planecli configure   # Base URL: http://localhost:8080

# 4. Provisionar usuários de teste dos agentes direto no container local
devos plane sandbox provision-agents

# 5. Validar também o estado do sandbox Docker no doctor
devos doctor --sandbox
```
