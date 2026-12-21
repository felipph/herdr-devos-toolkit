# Tutorial 01 — Do Zero ao Primeiro Projeto Conectado

Este guia mostra como preparar o ambiente uma única vez e conectar qualquer repositório seu ao **`herdr-dev-os`**.

---

## 1. Pré-requisitos da máquina

Você precisa ter instalados:
- **`hc`** (`herdr-core`) e **`herdr`**
- **`docker`** (com `docker compose`)
- **`python3`** (com `PyYAML`)
- Pelo menos um CLI de agente instalado (ex: `cursor-agent`, `opencode`, `kiro-cli`, `claude`, `codex`)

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

## 3. Subir o Plane local e configurar o `planecli`

### 3.1. Gerar `.env` (apenas na primeira vez em uma máquina nova)
```bash
cd /home/felipph/Projects/herdr-dev-os/plane
cp .env.example .env
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^LIVE_SERVER_SECRET_KEY=.*|LIVE_SERVER_SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^AWS_ACCESS_KEY_ID=.*|AWS_ACCESS_KEY_ID=plane$(openssl rand -hex 8)|" .env
sed -i "s|^AWS_SECRET_ACCESS_KEY=.*|AWS_SECRET_ACCESS_KEY=$(openssl rand -hex 24)|" .env
```

### 3.2. Subir o Plane
```bash
devos plane up
devos plane status
```

> **Dica de primeiro boot:** na primeira subida, o container `plane-migrator-1` leva ~1–2 minutos aplicando as migrations iniciais do Django. Você pode acompanhar com `docker wait plane-migrator-1` antes de abrir `http://localhost:8080`.

### 3.3. Criar conta, workspace e token no Plane
1. Acesse **`http://localhost:8080`**.
2. Crie sua conta admin e um workspace (ex: `ia-factory`).
3. Vá em **Profile Settings → Personal Access Tokens** e gere um token.

### 3.4. Configurar o `planecli`
```bash
planecli configure
# Base URL:  http://localhost:8080
# API Key:   <seu Personal Access Token>
# Workspace: <slug do workspace>

planecli whoami
```

> **Por que `~/.plane_api` e não só `.bashrc`?**
> Terminais abertos em background pelo Herdr nem sempre carregam `.bashrc` interativo. Salvar em `~/.plane_api` (`chmod 600`) garante que `planecli` funcione em qualquer terminal.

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
#    - Se o projeto já existir no Plane, o init importa o fluxo atual em .devos/plane.yaml
#    - Se já existir .devos.toml legado, ele é migrado automaticamente para .devos/config.toml
#    - Use --playbook (repetível) para copiar playbooks do catálogo para .devos/playbooks/
cd /caminho/do/meu-sistema
devos init -p "Meu Sistema" \
  --base-branch main \
  --test-cmd "npm test" \
  --lint-cmd "npm run lint" \
  --build-cmd "npm run build" \
  --sync-plane

# 3. Provisione/sincronize os usuários dos agentes de .devos/agents/ neste projeto no Plane
devos plane sync-agents

# 4. Valide toda a configuração do projeto (agentes, triggers, tokens, skills, .ai-memory.toml)
devos doctor

# 5. Commite a configuração na main (note que .devos/templates/ já é gitignored)
git add .devos .ai-memory.toml
git commit -m "chore: configure herdr-dev-os (.devos/) and ai-memory"
```

> **Pronto!** O projeto agora possui sua configuração isolada em `.devos/` (`config.toml`, `agents/`, `plane.yaml`, `skills.yaml`, `playbooks/`), `.ai-memory.toml` criado automaticamente para evitar fragmentação entre worktrees e agentes provisionados com usuários próprios no Plane.

**Próximo passo:** [Tutorial 02 — Operando uma Sprint Completa](02-operando-uma-sprint.md).
