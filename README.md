# herdr-dev-os

Equipe completa de desenvolvimento de software em **Scrum** rodando sobre o **Herdr** (protocolo nativo no **Herdr TUI (`herdr`)** + suporte limpo ao **Herdr GUI (`hc` / `herdr-app`)**), com **3 portas desacopladas** (**Tracker**, **Docs** e **Memory**) e **git worktrees** para isolamento de código.

A instalação do toolkit prepara os padrões globais (`agents/`, `defaults/tracker.yaml`, `defaults/skills.yaml`), enquanto cada projeto alvo mantém sua própria configuração consolidada em **`.devos/`** (agentes, estrutura do issue tracker, docs, skills e config) — e o workflow sempre obedece à configuração do projeto atual.

### Arquitetura das 3 Portas

| Porta | Papel | Provedores |
| :--- | :--- | :--- |
| **Tracker** (`scripts/tracker_adapter.py`) | Cards, estados (resolvidos por categoria/grupo), labels, comentários e ciclos (`devos tracker ...`) | `plane` (ativo via `planecli`), `github` e `jira` (planejados) |
| **Docs** (`scripts/docs_adapter.py`) | RFCs, ADRs, retrospectivas e especificações formais (`devos docs ...`) | `repo-markdown` (padrão), `plane-pages` (com fallback Markdown), `confluence` (planejado) |
| **Memory** (`ai-memory`) | Memória técnica persistente compartilhada entre sessões e harnesses (`devos memory ...`) | `ai-memory` (MCP + wiki Markdown local) |

## Tutoriais Práticos (Passo a Passo)

Se quiser reproduzir exatamente o fluxo completo de múltiplas Sprints:
1. **[01 — Primeiros Passos](docs/01-primeiros-passos.md):** instalação, Plane, `planecli`, `ai-memory` e como conectar qualquer repositório.
2. **[02 — Operando uma Sprint Completa](docs/02-operando-uma-sprint.md):** do Brainstorm ao Done (PO → Architect → Cycle + Devs em paralelo → QA Opus 5.5 → Merge → Retrospectiva).
3. **[03 — Modelos, Agentes, Playbooks e Dicas de Campo](docs/03-modelos-agentes-e-troubleshoot.md):** roteamento de modelos (Opus 5.5 vs Grok 4.7), escalonamento `-strong`, novos agentes e troubleshooting real.
4. **[ROADMAP](ROADMAP.md):** visão de produto, entregas concluídas e próximas fases planejadas.
5. **[CHANGELOG](CHANGELOG.md):** histórico de versões e entregas do projeto.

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
├── defaults/               # Padrões copiados para .devos/ de novos projetos (devos init)
│   ├── tracker.yaml        # Estrutura padrão do issue tracker (estados, labels, módulos, estimativas, campos)
│   └── skills.yaml         # Allowlist padrão de skills por projeto
├── schemas/                # JSON Schemas oficiais para validação/autocomplete na IDE (agent, tracker, skills)
├── protocols/              # Regras compartilhadas injetadas nos agentes (sobrescrevíveis em .devos/protocols/)
│   ├── tracker-protocol.md # Renderiza dinamicamente a estrutura de .devos/tracker.yaml e comandos do provedor
│   ├── git-worktree.md     # Convenção de branches e worktrees
│   ├── handoff.md          # Comunicação curta via devos send (Herdr TUI e hc) e escalonamento
│   └── memory-protocol.md  # Uso da memória persistente compartilhada (ai-memory)
├── plane/                  # (Opcional) Sandbox Plane Community via Docker para testes E2E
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
│   ├── devos_lib.py               # Motor de contexto por projeto, migração para .devos/, CLI tracker-*/docs-* e skills
│   ├── tracker_adapter.py         # Porta TrackerAdapter (abstração agnóstica + PlaneTrackerAdapter)
│   ├── docs_adapter.py            # Porta DocsAdapter (RepoMarkdownDocsAdapter + PlanePagesDocsAdapter)
│   ├── herdr_runtime.py           # Driver unificado: Herdr TUI nativo ('herdr agent ...') + Herdr Core/GUI ('hc'/'herdr-app')
│   ├── install.sh                 # Instala padrões globais + CLIs e migra projetos registrados (v0.1.0 -> v0.2.0)
│   ├── devos                      # CLI principal (init, manager, run, tracker, docs, agents, skills, doctor, ps, send, read, kill)
│   ├── devos-init.sh              # Inicializa/migra .devos/ no repositório alvo e sincroniza estrutura do tracker
│   ├── worktree.sh                # Helper devos-worktree (create, path, ls, remove) + sync de skills na worktree
│   ├── run-agent.sh               # Wrapper devos-agent-exec (injeta tracker-env e resolve modelo)
│   └── plane-provision-agents.sh  # Utilitário exclusivo do sandbox Docker local (tokens com escopo de instância)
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

tracker:
  user:                   # identidade própria do agente no tracker (sem segredos no YAML)
    email: dev@devos.local
    display_name: Dev Agent
    first_name: Dev
    last_name: Agent
    role: 15              # 20 = Admin, 15 = Member
  triggers:               # estados do tracker que roteiam para este agente no `devos run`
    - In Progress

protocols:
  - tracker-protocol.md
  - git-worktree.md
  - handoff.md
  - memory-protocol.md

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

> **Pré-requisitos:** `hc` (`herdr-core`) e/ou `herdr` (TUI), `python3` (com `PyYAML`) e `planecli`. `docker` é **opcional** (necessário apenas se você quiser usar o sandbox E2E local em `plane/`).

### 3.2. Instalar `planecli` e conectar ao Plane remoto (Cloud ou self-hosted, API-first)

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

Configure a autenticação padrão em `~/.plane_api` (`chmod 600`) apontando para o seu Plane remoto (**Plane Cloud** `https://api.plane.so` ou sua instância **self-hosted remota**) — preferível a depender apenas do `.bashrc` porque funciona também em terminais não-interativos abertos pelo Herdr:

```bash
planecli configure
# Base URL:  https://api.plane.so   (ou https://plane.sua-empresa.com)
# API Key:   <seu Personal Access Token do Plane>
# Workspace: <slug do workspace, ex: minha-org>

planecli whoami
planecli project ls
```

Em projetos que usam um workspace ou servidor diferente do `~/.plane_api`, configure `tracker.base_url` e `tracker.workspace` diretamente em `.devos/config.toml` (ou passe `--base-url` e `--workspace` no `devos init`). O `devos` e o `devos-agent-exec` propagam automaticamente `PLANE_BASE_URL`, `PLANE_WORKSPACE` e `PLANE_API_KEY` do projeto atual.

### 3.3. Configurar Credenciais dos Agentes por Instância/Workspace (`devos tracker auth`)

Cada instância/workspace do tracker mantém tokens isolados em `secrets/plane-tokens/instances/<instance_key>/by-email/` (`chmod 600`, gitignored). Você pode configurar **1 token padrão/serviço** para o workspace (fallback controlado) ou **tokens individuais por agente**:

```bash
# Opção A: Token padrão (usuário de serviço ou seu token) para todos os agentes do workspace
printf '%s\n' "$PLANE_SERVICE_TOKEN" | devos tracker auth set --default --token-stdin --check

# Opção B: Tokens individuais por agente (quando cada agente tem conta/PAT próprio no tracker)
printf '%s\n' "$PO_TOKEN"  | devos tracker auth set po  --email po@sua-org.com  --token-stdin --check
printf '%s\n' "$DEV_TOKEN" | devos tracker auth set dev --email dev@sua-org.com --token-stdin --check

# Validar status e conectividade ao vivo
devos tracker auth status
devos tracker auth check
devos-agent-exec po -- planecli --no-cache whoami
```

### 3.4. Memória Persistente Compartilhada (`ai-memory`)

O [`ai-memory`](https://github.com/akitaonrails/ai-memory) mantém uma wiki Markdown versionada em git + servidor local (`http://127.0.0.1:49374/web`) compartilhada entre **todos os agentes e harnesses** (`cursor-agent`, `kiro-cli`, `opencode`, `grok`, `antigravity-cli`, etc.) via MCP + hooks automáticos:

```bash
curl -fsSL https://github.com/akitaonrails/ai-memory/releases/latest/download/install.sh | sh
devos memory setup
devos memory status
```

### 3.5. (Opcional) Sandbox local via Docker para testes E2E

Se você quiser subir uma instância local isolada do Plane em `plane/` apenas para testes ponta a ponta (E2E) ou experimentos offline:

```bash
cd plane
cp .env.example .env
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^LIVE_SERVER_SECRET_KEY=.*|LIVE_SERVER_SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^AWS_ACCESS_KEY_ID=.*|AWS_ACCESS_KEY_ID=plane$(openssl rand -hex 8)|" .env
sed -i "s|^AWS_SECRET_ACCESS_KEY=.*|AWS_SECRET_ACCESS_KEY=$(openssl rand -hex 24)|" .env
cd ..

devos plane sandbox up        # http://localhost:8080
devos plane sandbox status
devos plane sandbox logs
```

> **Nota de primeiro boot:** na primeira subida, o container `plane-migrator-1` leva ~1–2 minutos aplicando as migrations iniciais do Django no Postgres (`docker wait plane-migrator-1`). Após criar o workspace em `http://localhost:8080`, provisione usuários de teste no container com `devos plane sandbox provision-agents` e cheque a saúde do sandbox com `devos doctor --sandbox`.

---

## 4. Conectando um Repositório Alvo (Configuração por Projeto em `.devos/`)

Dentro de qualquer repositório onde você queira usar o time:

```bash
cd /caminho/do/seu-projeto
devos init -p "NomeDoProjetoNoTracker" \
  --provider plane \
  --base-url "https://api.plane.so" \
  --workspace "meu-workspace" \
  --docs-provider repo-markdown \
  --docs-dir docs \
  --test-cmd "npm test" \
  --lint-cmd "npm run lint" \
  --sync-tracker
```

Isso cria (ou **migra automaticamente** a partir de versões anteriores como `.devos/plane.yaml` / `.devos.toml`, preservando customizações) a estrutura consolidada `.devos/`:

```text
seu-projeto/
├── .devos/
│   ├── config.toml     # Configuração do projeto (tracker, docs, git, commands, models, runtime)
│   ├── agents/         # Agentes YAML exclusivos deste projeto (customizáveis livremente)
│   ├── tracker.yaml    # Estados, gates humanos, labels, módulos, estimativas e campos do tracker
│   ├── skills.yaml     # Allowlist de skills do projeto (e overrides por agente)
│   ├── skills/         # Skills locais do projeto (<nome>/SKILL.md)
│   ├── playbooks/      # Playbooks de stack/arquitetura exclusivos deste projeto (*.md)
│   ├── schemas/        # JSON Schemas locais para validação/autocomplete na IDE
│   ├── protocols/      # (opcional) Sobrescritas de protocolos para este projeto
│   └── templates/      # Templates compilados (<projeto>--<agente>.md, gitignored)
└── .agents/skills/     # Symlinks gerenciados pelo devos para descoberta nativa pelos CLIs
```

- **Projetos já existentes no tracker:** ao rodar `devos init -p "<PROJETO>"`, o instalador verifica automaticamente como o projeto já está configurado no tracker e **adota o fluxo existente como está** em `.devos/tracker.yaml` (sem sobrescrever). Se o projeto for novo, usa `defaults/tracker.yaml`.
- **Aplicando alterações no tracker com segurança:** se você editar `.devos/tracker.yaml` (criar/remover status, mudar cores/grupos, labels, módulos ou estimativas), use `devos tracker diff` para inspecionar o plano e `devos tracker apply` para aplicar — o comando verifica o estado atual no tracker e exige **confirmação explícita** de tudo que será criado, atualizado ou removido (exigindo digitar `aplicar` quando houver remoções).
- **Documentação formal (`devos docs`):** publique e consulte RFCs, ADRs, retrospectivas e specs via `devos docs publish` / `devos docs ls` / `devos docs read`, respeitando `[docs]` em `.devos/config.toml` (`repo-markdown` em `docs/` por padrão, ou `plane-pages`).
- **Customizando agentes e skills:** edite `.devos/agents/*.yaml` ou `.devos/skills.yaml` e rode `devos agents reload` (e `devos tracker auth set` / `devos tracker auth check` para atualizar/validar tokens no tracker remoto, ou `devos plane sandbox provision-agents` no sandbox local).
- **Migração automática (`v0.1.0` → `v0.2.0`):** `./scripts/install.sh` (ou `devos init`) migra projetos registrados automaticamente: `.devos/plane.yaml` → `.devos/tracker.yaml`, seções `[plane]` → `[tracker]` + `[docs]` em `config.toml`, e `plane:` → `tracker:` nos YAMLs de agentes.
- **Herdr TUI nativo (`herdr`) vs Herdr GUI (`hc` / `herdr-app`):** no **Herdr TUI (`herdr`, primário)**, o driver usa o protocolo nativo de agentes (`herdr agent start --kind <agy|cursor|...>`, `herdr agent prompt --wait`, `herdr agent wait`, `herdr agent get/read` e estados nativos `idle`/`working`/`blocked`/`done`); no **Herdr GUI (`hc`/`herdr-app`)**, opera sob a mesma interface de runtime (`DEVOS_RUNTIME=herdr|hc` ou `--runtime`). Confira com `devos runtime`.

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
# Projeto e inicialização/migração
devos init -p "<PROJETO>" [--provider plane] [--base-url <URL>] [--workspace <SLUG>] [--docs-provider repo-markdown] [--playbook <nome>] [--sync-tracker]
devos doctor [--no-live] [--sandbox] [--json]                 # diagnóstico do ambiente, .devos/, tracker e docs
devos runtime                                                 # mostra runtime detectado (herdr TUI ou hc) e contexto do projeto

# Equipe, skills, playbooks e roteamento (respeitam .devos/ do projeto atual)
devos manager [--fallback] [--runtime herdr|hc]
devos run <ID> [--role <agente>] [--fallback] [--force] [--attach] [--no-pane]
devos fallback <terminal> [--attach]           # encerra terminal sem créditos e reativa no fallback preservando CWD/worktree
devos check-credits <terminal> [--json]        # detecta erro de créditos/cota no terminal (exit 42 se sem créditos)
devos wait <term> [--issue <ID>] [--auto-fallback]
devos ps | ls [--json]                         # lista agentes ativos (Herdr TUI ou hc)
devos send <target> "<mensagem>"               # envia mensagem para agente (Herdr TUI ou hc)
devos read <target> [--lines 60]               # lê saída recente (Herdr TUI ou hc)
devos kill <target>                            # encerra e limpa agente (Herdr TUI ou hc)
devos watch [--json]                           # sincroniza/lista panes ativos (Herdr TUI ou hc)
devos agents ls [--global] [--json]            # lista agentes YAML do projeto (ou globais)
devos agents reload [--global]                 # recompila templates + sincroniza .agents/skills/
devos skills ls [--global] [--json]            # lista skills configuradas para o projeto
devos skills sync [--global]                   # sincroniza symlinks em .agents/skills/
devos playbooks ls [--global] [--json]         # lista playbooks ativos (.devos/playbooks/) e catálogo do toolkit
devos board [PROJETO] [--state <S>] [--json]   # lista cards do tracker

# Issue Tracker agnóstico (API-first remoto + credenciais por workspace + estrutura por projeto)
devos tracker auth set [<agente>|--default] [--email <E>] [--token-stdin] [--base-url <U>] [--workspace <W>] [--check]
devos tracker auth status [--check] [--base-url <U>] [--workspace <W>] [--json]
devos tracker auth check [--base-url <U>] [--workspace <W>] [--json]
devos tracker auth remove [<agente>|--default] [--email <E>] [--base-url <U>] [--workspace <W>]
devos tracker show                             # exibe a estrutura ativa (.devos/tracker.yaml)
devos tracker pull                             # importa o estado atual do projeto no tracker para .devos/tracker.yaml
devos tracker diff                             # mostra diff entre .devos/tracker.yaml e o tracker remoto
devos tracker apply [--dry-run] [--yes]        # aplica alterações de .devos/tracker.yaml com confirmação explícita
devos tracker issue <ID> [--json]              # consulta um card via TrackerAdapter
devos tracker board [PROJETO] [--state <S>] [--json]

# Docs / Specs (RFCs, ADRs, Retrospectivas)
devos docs ls [--kind rfc|adr|retro|spec|doc] [--json]
devos docs publish --title "<T>" [--kind rfc] [--issue <ID>] [--file <P>|--content "<C>"|--stdin] [--json]
devos docs read <ref>

# Memória persistente (ai-memory)
devos memory status | search "<termo>" | setup

# Sandbox Plane local opcional para E2E (Docker em plane/)
devos plane sandbox <up|down|status|logs|provision-agents>

# Worktrees
devos-worktree ls .
devos-worktree create . <ID> [slug]
devos-worktree remove . <ID>
```
