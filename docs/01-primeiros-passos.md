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

Confira se os agentes, modelos e binários subiram corretamente:

```bash
devos agents ls
hc templates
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

## 5. Conectar um Novo Projeto (Repositório Alvo)

Sempre que começar um projeto novo (ex: `meu-sistema`):

```bash
# 1. Crie o projeto no Plane
planecli project create "Meu Sistema" -i "SYS" -d "Descrição curta do projeto"

# 2. Provisione/sincronize os 10 usuários dos agentes + Cycles + Story Points Fibonacci
devos plane sync-agents

# 3. Dentro do repositório git do projeto, inicialize o devos
cd /caminho/do/meu-sistema
devos-init -p "Meu Sistema" \
  --base-branch main \
  --test-cmd "npm test" \
  --setup-plane-states

# 4. Fixe a coordenada do projeto no ai-memory (essencial para worktrees!)
printf 'project = "meu-sistema"\n' > .ai-memory.toml

# 5. Commite a configuração na main
git add .devos.toml .ai-memory.toml
git commit -m "chore: configure herdr-dev-os and ai-memory"
```

> **Pronto!** O projeto já tem as 9 colunas Scrum, Cycles habilitadas, pontos Fibonacci, os 10 agentes com usuários próprios no Plane e memória compartilhada entre todas as worktrees.

**Próximo passo:** [Tutorial 02 — Operando uma Sprint Completa](02-operando-uma-sprint.md).
