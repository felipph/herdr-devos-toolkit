# herdr-dev-os

Equipe completa de desenvolvimento de software em **Scrum** rodando sobre o **Herdr (`hc`)**, com o **Plane** (`planecli`) como fonte de verdade (*Source of Truth*) e **git worktrees** para isolamento de código.

Cada agente é definido de forma independente em **YAML** na pasta `agents/` — sem variáveis de ambiente. Você pode acionar os agentes **pelo estado do card no Plane** (`devos run <ID>`) ou **conversar com o agente gerente** (`devos manager`) para refinar ideias e distribuir tarefas.

## Tutoriais Práticos (Passo a Passo)

Se quiser reproduzir exatamente o fluxo completo de múltiplas Sprints:
1. **[01 — Primeiros Passos](docs/01-primeiros-passos.md):** instalação, Plane, `planecli`, `ai-memory` e como conectar qualquer repositório.
2. **[02 — Operando uma Sprint Completa](docs/02-operando-uma-sprint.md):** do Brainstorm ao Done (PO → Architect → Cycle + Devs em paralelo → QA Opus 5.5 → Merge → Retrospectiva).
3. **[03 — Modelos, Agentes, Playbooks e Dicas de Campo](docs/03-modelos-agentes-e-troubleshoot.md):** roteamento de modelos (Opus 5.5 vs Grok 4.7), escalonamento `-strong`, novos agentes e troubleshooting real.

---

## 1. Estrutura do Repositório

```text
herdr-dev-os/
├── agents/                 # Definições YAML independentes de cada agente (fonte)
│   ├── manager.yaml        # Engineering Manager (ponto único de comando)
│   ├── po.yaml             # Product Owner / PM
│   ├── architect.yaml      # Arquiteto de Software
│   ├── sm.yaml             # Scrum Master (orquestrador)
│   ├── dev.yaml            # Desenvolvedor generalista
│   ├── dev-frontend.yaml   # Desenvolvedor Frontend especialista
│   ├── dev-backend.yaml    # Desenvolvedor Backend especialista
│   ├── qa.yaml             # QA / Code Reviewer
│   ├── security.yaml       # Security Reviewer (AppSec, read-only)
│   └── devops.yaml         # DevOps / SRE
├── protocols/              # Regras compartilhadas injetadas nos agentes
│   ├── plane-protocol.md   # Estados do board, comandos planecli e tags
│   ├── git-worktree.md     # Convenção de branches e worktrees
│   ├── handoff.md          # Comunicação curta via hc send e escalonamento
│   └── memory-protocol.md  # Uso da memória persistente compartilhada (ai-memory)
├── plane/                  # Plane Community self-hosted (Docker Compose)
│   ├── docker-compose.yml  # Volumes mapeados em subpastas locais ./data/*
│   ├── .env.example        # Modelo de variáveis (porta padrão 8080)
│   ├── .env                # Segredos locais (gitignored)
│   └── data/               # Dados persistentes (gitignored)
│       ├── pgdata/         # PostgreSQL
│       ├── redisdata/      # Valkey/Redis
│       ├── rabbitmq/       # RabbitMQ
│       ├── uploads/        # MinIO/Silo assets
│       ├── proxy/{config,data}/
│       └── logs/{api,worker,beat-worker,migrator}/
├── scripts/
│   ├── install.sh                 # Compila agents/*.yaml -> Herdr + instala CLIs e skill
│   ├── devos                      # CLI principal (manager, run, agents, board, plane)
│   ├── devos-init.sh              # Inicializa .devos.toml + cria 9 colunas no Plane
│   ├── worktree.sh                # Helper devos-worktree (create, path, ls, remove)
│   ├── run-agent.sh               # Wrapper devos-agent-exec (injeta PLANE_API_KEY do agente)
│   └── plane-provision-agents.sh  # Provisiona usuários + tokens dos agentes no Plane
├── secrets/                # Tokens individuais dos agentes (gitignored, chmod 600)
├── templates/              # Templates .md compilados pro Herdr (gitignored)
└── tools/                  # Ferramentas clonadas localmente, ex: plane-cli (gitignored)
```

---

## 2. Elenco de Agentes (`agents/*.yaml`)

| Agente | Workspace | Gatilhos automáticos no Plane (`devos run`) | Função |
| :--- | :--- | :--- | :--- |
| `manager` | `repo` | *(manual / `devos manager`)* | Ponto único de comando: conversa, refina e distribui tarefas |
| `po` | `repo` | `Brainstorm`, `Refinement (PO)`, `Backlog` | Analisa ideias, faz perguntas ou escreve User Story + Critérios de Aceite |
| `architect` | `repo` | `Architecture` | Lê a codebase, escreve RFC no Plane e quebra em sub-tasks técnicas |
| `sm` | `repo` | `Ready for Sprint`, `Todo` | Organiza Sprint/Cycle, cria worktrees, despacha e acompanha Devs/QA via `hc` |
| `dev` | `worktree` | `In Progress` | Implementa sub-task em worktree isolada, testa e envia para `QA / Review` |
| `dev-frontend` | `worktree` | *(manual / gerente / SM)* | Especialista em UI, componentes, estado, a11y e testes frontend |
| `dev-backend` | `worktree` | *(manual / gerente / SM)* | Especialista em APIs, banco/migrations, regras de negócio e testes backend |
| `qa` | `worktree` | `QA / Review`, `In Review`, `QA` | Valida critérios de aceite, revisa diff, roda testes e aprova (`Ready to Merge`) ou reprova |
| `security` | `worktree` | *(manual / gerente / SM)* | Audita diff, autenticação, OWASP, segredos e dependências (read-only) |
| `devops` | `worktree` | *(manual / gerente / SM)* | Docker, CI/CD, infra-as-code, observabilidade e scripts de deploy |

### Como customizar CLI/modelo ou criar novos agentes

Cada arquivo em `agents/*.yaml` segue este formato:

```yaml
name: dev
description: Desenvolvedor — implementa 1 sub-task em git worktree isolada
enabled: true

runner:
  command: cursor-agent --trust --approve-mcps -f   # opções: cursor-agent, agy --dangerously-skip-permissions, opencode, kiro-cli chat, claude, codex --no-daemon
  model: claude-opus-5-5-high
  ready: quiet            # use "quiet" para CLIs que não emitem OSC 7501; "auto" para nativos
  fallback:               # opcional: gera "<agente>-fallback" para reativação automática ao ficar sem créditos
    command: agy --dangerously-skip-permissions   # opcional (herda runner.command se omitido)
    model: gemini-4-neon-high                     # ex: gemini-4-neon-high ou grok-4.7-high
    ready: quiet                                  # opcional (herda runner.ready se omitido)

workspace:
  mode: worktree          # "repo" (raiz do repositório) ou "worktree" (isolada por issue)

plane:
  user:                   # identidade própria do agente no Plane (sem segredos no YAML)
    email: dev@devos.local
    display_name: Dev Agent
    first_name: Dev
    last_name: Agent
    role: 15              # 20 = Admin, 15 = Member
  triggers:               # estados do Plane que roteiam para este agente no `devos run`
    - In Progress

protocols:
  - plane-protocol.md
  - git-worktree.md
  - handoff.md

prompt: |
  Instruções do papel...
```

Após editar, criar ou desativar (`enabled: false`) qualquer YAML, recarregue no Herdr:

```bash
devos agents reload
devos agents ls
hc templates
```

---

## 3. Instalação em um Novo Ambiente

### 3.1. Instalar templates no Herdr e CLIs (`devos`, `devos-init`, `devos-worktree`)

```bash
cd /home/felipph/Projects/herdr-dev-os
./scripts/install.sh
```

> **Pré-requisitos:** `hc` (herdr-core), `docker` (com plugin `compose`) e `python3` (com `PyYAML`).

### 3.2. Subir o Plane Local

Se for uma máquina nova sem `plane/.env`, gere o `.env` a partir do exemplo com chaves aleatórias:

```bash
cd plane
cp .env.example .env
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^LIVE_SERVER_SECRET_KEY=.*|LIVE_SERVER_SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^AWS_ACCESS_KEY_ID=.*|AWS_ACCESS_KEY_ID=plane$(openssl rand -hex 8)|" .env
sed -i "s|^AWS_SECRET_ACCESS_KEY=.*|AWS_SECRET_ACCESS_KEY=$(openssl rand -hex 24)|" .env
cd ..
```

Suba os containers:

```bash
devos plane up        # http://localhost:8080
devos plane status
devos plane logs
```

> **Nota de primeiro boot:** na primeira subida, o container `plane-migrator-1` leva ~1–2 minutos aplicando as migrations iniciais do Django no Postgres. A API responde assim que o migrator finaliza (`docker wait plane-migrator-1`).

### 3.3. Instalar `planecli` e a Skill do Plane

Com `python3 -m venv` (não exige `uv`):

```bash
mkdir -p tools
git clone https://github.com/cpatrickalves/plane-cli.git tools/plane-cli
cd tools/plane-cli
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e .
ln -sfn "$(pwd)/.venv/bin/planecli" ~/.local/bin/planecli
ln -sfn "$(pwd)/skills" ~/.agents/skills/plane-cli
```

Configure a autenticação em `~/.plane_api` (`chmod 600`) — preferível a depender apenas do `.bashrc` porque funciona também em terminais não-interativos abertos pelo Herdr:

```bash
planecli configure
# Base URL:  http://localhost:8080
# API Key:   <seu Personal Access Token do Plane>
# Workspace: <slug do workspace, ex: ia-factory>

planecli whoami
planecli project ls
```

### 3.4. Provisionar Usuários Próprios para cada Agente no Plane

Cria automaticamente 1 usuário + Personal Access Token para cada agente em `agents/*.yaml`, adiciona todos ao workspace e a todos os projetos existentes, e salva os tokens em `secrets/plane-tokens/<agente>.token` (`chmod 600`, gitignored). Cada template do Herdr roda via `devos-agent-exec <agente>`, injetando automaticamente o `PLANE_API_KEY` daquele agente:

```bash
devos plane sync-agents
devos agents ls
devos-agent-exec po planecli --no-cache whoami
```

> **Dica:** sempre que criar um **novo projeto** no Plane ou um **novo agente** em `agents/`, rode `devos plane sync-agents` novamente (é idempotente) para adicioná-los ao projeto.

### 3.5. Memória Persistente Compartilhada (`ai-memory`)

O [`ai-memory`](https://github.com/akitaonrails/ai-memory) mantém uma wiki Markdown versionada em git + servidor local (`http://127.0.0.1:49374/web`) compartilhada entre **todos os agentes e harnesses** (`cursor-agent`, `kiro-cli`, `opencode`, `grok`, `antigravity-cli`, etc.) via MCP + hooks automáticos:

```bash
curl -fsSL https://github.com/akitaonrails/ai-memory/releases/latest/download/install.sh | sh
devos memory setup
devos memory status
```

---

## 4. Conectando um Repositório Alvo

Dentro de qualquer repositório onde você queira usar o time Scrum:

```bash
cd /caminho/do/seu-projeto
devos-init -p "NomeDoProjetoNoPlane" \
  --test-cmd "npm test" \
  --lint-cmd "npm run lint" \
  --setup-plane-states
```

Isso cria `.devos.toml` no repositório e cadastra as 9 colunas oficiais no projeto do Plane:
`Brainstorm` → `Refinement (PO)` → `Architecture` → `Ready for Sprint` → `In Progress` → `QA / Review` → `Blocked` → `Ready to Merge` → `Done`.

---

## 5. Uso no Dia a Dia (Human-in-the-Loop)

### Modo A — Via Agente Gerente (`devos manager`)
```bash
devos manager
```
Abre (ou reconecta a) uma sessão persistente do `agents/manager.yaml` no Herdr. Ideal para discutir brainstorms, consultar o board, pedir refinamentos e mandar distribuir tarefas entre qualquer agente (`po`, `architect`, `sm`, `dev`, `dev-frontend`, `dev-backend`, `qa`, `security`, `devops`).

### Modo B — Pelo estado do card no Plane (`devos run`)
```bash
devos run AIF-1 --attach
```
Lê o estado atual do card no Plane e sobe automaticamente o agente configurado com aquele gatilho em `agents/*.yaml` (criando/reusando worktree em `../.worktrees/<repo>/<ID>` quando `workspace.mode: worktree`).

Para forçar um especialista específico:
```bash
devos run AIF-1 --role dev-backend --attach
devos run AIF-1 --role security --attach
```

### Fluxo com Gates Humanos
1. Crie um card em **`Brainstorm`** → `po` refina / pergunta → **Gate #1:** você valida e move para `Architecture`.
2. **`Architecture`** → `architect` escreve RFC + cria sub-tasks em `Ready for Sprint` → **Gate #2:** você aprova o plano técnico.
3. **`Ready for Sprint`** → `sm` (ou `manager`) organiza Cycle, cria worktrees e despacha `dev`/`dev-frontend`/`dev-backend` → `qa` (e `security` se desejado).
4. **`Ready to Merge`** → **Gate #3:** você revisa o diff/PR, faz o merge para a branch principal, move para `Done` e remove a worktree:
   ```bash
   devos-worktree remove . AIF-1
   ```

---

## 6. Referência Rápida de Comandos

```bash
# Equipe e roteamento
devos manager [--fallback]                     # abre/foca o Engineering Manager numa aba do Herdr (ou em modo fallback)
devos run <ID> [--fallback] [--attach] [--no-pane] # aciona agente pelo estado (ou direto no fallback) e abre pane no Herdr
devos run <ID> --role <agente> [--fallback]    # força um agente específico
devos fallback <terminal> [--attach]           # encerra terminal sem créditos e reativa no fallback preservando CWD/worktree
devos check-credits <terminal> [--json]        # detecta erro de créditos/cota no terminal (exit 42 se sem créditos)
devos watch                                    # abre em panes divididos todos os agentes ativos sem pane
devos agents ls                                # lista todos os agentes YAML, runners, fallbacks e gatilhos
devos agents reload                            # recompila agents/*.yaml -> Herdr
devos wait <term> [--issue <ID>] [--auto-fallback] # aguarda turno / mudança no Plane (e reativa fallback se sem créditos)
devos board [PROJETO]                          # lista cards do Plane

# Memória persistente (ai-memory)
devos memory status | search "<termo>" | setup

# Plane (Docker Compose + usuários dos agentes)
devos plane up | down | status | logs | sync-agents

# Worktrees
devos-worktree ls .
devos-worktree create . <ID> [slug]
devos-worktree remove . <ID>

# Herdr (hc)
hc ls --table                         # lista terminais/agentes ativos
hc attach <nome>                      # entra no terminal (Ctrl+\ sai)
hc read <nome> --lines 100            # lê histórico do terminal
hc kill <nome> && hc rm <nome>        # encerra e limpa terminal
```
