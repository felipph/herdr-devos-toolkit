# Roadmap — `herdr-dev-os`

> **Visão de Produto:** Transformar repositórios comuns em ambientes de engenharia multi-agente **orientados por projeto**, **auditáveis** e **Human-in-the-Loop**, unindo **Herdr** (execução TUI/GUI), **Plane** (fonte de verdade do trabalho), **Git Worktrees** (isolamento de código) e **ai-memory** (memória técnica persistente).

---

## Princípios de Produto

1. **Projeto primeiro (`.devos/`), padrão global só como ponto de partida:** cada repositório define seus próprios agentes, fluxo no Plane, skills, modelos, comandos e playbooks. Nada é forçado globalmente sobre projetos existentes.
2. **Plane como Source of Truth:** estado, decisões, critérios de aceite, RFCs e evidências de teste/QA vivem nos cards — nunca presos no histórico efêmero de um terminal.
3. **Human-in-the-Loop nos pontos de alavancagem:** autonomia alta na execução (implementação, testes, revisão), com gates explícitos para o humano aprovar escopo, arquitetura e merge.
4. **Guarda-corpos determinísticos > instruções em prompt:** sempre que uma regra for crítica (não tocar em `main`, não rodar card em `Done`, exigir confirmação antes de alterar o Plane), o CLI deve garantir em código, não depender apenas da obediência do modelo.
5. **Agnóstico de harness e de modelo:** roteamento por papel/projeto com escalonamento (`-strong`) e fallback automático por falta de créditos/cota, trocando de CLI ou modelo sem reescrever o processo.

---

## Onde Estamos (Entregue)

### v0.1 — Núcleo Multi-Agente Scrum (Base)
- Elenco de 10 agentes YAML independentes (`manager`, `po`, `architect`, `sm`, `dev`, `dev-frontend`, `dev-backend`, `qa`, `security`, `devops`) com identidade e token próprios no Plane.
- Stack Plane Community self-hosted via Docker Compose + integração com `planecli`.
- Isolamento de código por issue com `devos-worktree` (`../.worktrees/<repo>/<ID>`) e bloqueio determinístico de agentes `worktree` em `main`/`master`.
- Memória persistente compartilhada (`ai-memory`) com protocolo cirúrgico por papel.
- Validado em campo em 3 Sprints completas de uma aplicação fullstack real (`pokedex`: Java/Spring + Angular + Playwright).

### v0.2 — Arquitetura por Projeto, Runtime Unificado e Resiliência (Estado Atual · `74a9564`)
- **Fluxo por projeto consolidado em `.devos/`:**
  - `.devos/config.toml` (migração automática de `.devos.toml`), `.devos/agents/`, `.devos/plane.yaml`, `.devos/skills.yaml`, `.devos/skills/`, `.devos/protocols/` e `.devos/templates/` (templates compilados com namespace `<projeto>--<agente>`).
  - Registro e atualização automática de projetos no `./scripts/install.sh`.
- **Plane declarativo e seguro por projeto:**
  - `devos-init` inspeciona projetos já existentes no Plane e adota o fluxo atual em `.devos/plane.yaml` sem sobrescrever.
  - Fluxo `devos plane pull` → `devos plane show` → `devos plane diff` → `devos plane apply` com confirmação explícita (exigindo digitar `aplicar` quando há remoções).
  - `devos plane sync-agents` contextualizado para `.devos/agents/` do projeto atual e tokens indexados por email (`secrets/plane-tokens/by-email/`).
- **Skills por projeto:**
  - Allowlist, `optional_skills`, skills locais em `.devos/skills/` e overrides por agente (`add`/`remove`/`only`), com sync automático para `.agents/skills/` (incluindo worktrees).
- **Driver unificado de runtime (`scripts/herdr_runtime.py`):**
  - Suporte nativo ao **Herdr TUI (`herdr`)** e ao **Herdr Core/GUI (`hc` / `herdr-app`)** com autodetecção (`devos runtime`) e comandos unificados (`ps`, `send`, `read`, `kill`, `wait`, `watch`).
- **Roteamento de modelos, escalonamento e fallback de créditos:**
  - Precedência `DEVOS_MODEL` > `.devos/config.toml` (`[models]` / `[fallback_models]`) > YAML default.
  - Geração automática de variantes `-strong` e `-fallback`, detecção de erro de cota/créditos (`devos check-credits`), reativação preservando worktree (`devos fallback`) e `devos wait --auto-fallback`.

---

## Para Onde Vamos

### Fase 1 — Consolidação da Arquitetura por Projeto (`v0.3` · Concluída)
*Objetivo: fechar as pontas soltas da migração `.devos/`, blindar o motor em Python com testes e alinhar toda a documentação.*

- [x] **Suíte de testes automatizados + CI para o toolkit:**
  - Testes unitários e de integração (`unittest` em `tests/` + `.github/workflows/ci.yml`) cobrindo `scripts/devos_lib.py` (resolução de contexto, worktrees, migração `.devos.toml` → `.devos/`, compilação de templates, resolução de skills/playbooks, `compute_plane_diff`, `run_doctor`), `scripts/herdr_runtime.py` (detecção de runtime, detecção de créditos, `wait`) e scripts críticos (`run-agent.sh`, `worktree.sh`, `devos`).
- [x] **Atualização completa dos tutoriais (`docs/01..03`):**
  - Referências legadas a `.devos.toml`, `--setup-plane-states` e comandos diretos de `hc` substituídas pelo fluxo `.devos/`, `devos plane pull/diff/apply`, `devos skills`, `devos playbooks`, `devos doctor` e Herdr TUI + GUI.
- [x] **Playbooks por projeto (`.devos/playbooks/`) e prompts neutros de stack:**
  - Resolução automática de `.devos/playbooks/*.md` + `[playbooks] enabled` em `.devos/config.toml` + `devos init --playbook <nome>` + `devos playbooks ls`, com prompts base de `architect`, `dev-backend`, `dev-frontend` e `qa` desacoplados de Java/Spring e Angular fixos.
- [x] **Comando `devos doctor`:**
  - Diagnóstico único de saúde do ambiente e do projeto atual (`--no-live`, `--json`): ferramentas, runtime, estrutura `.devos/`, triggers vs `plane.yaml`, templates, tokens, skills/symlinks, playbooks e `.ai-memory.toml`.
- [x] **Governança do próprio repositório (`herdr-dev-os`):**
  - `.ai-memory.toml` adicionado na raiz apontando para `felipph-herdr-devos-toolkit` + `ROADMAP.md` versionado no repositório.

---

### Fase 2 — Gates Determinísticos & Qualidade de Processo (`v0.4` · Próximo Ciclo)
*Objetivo: transformar em código as lições recorrentes observadas nas retrospectivas das Sprints 2 e 3.*

- [x] **Guarda de despacho em `devos run` (inclusive com `--role`):**
  - Consulta o estado e as labels do card mesmo quando `--role` é especificado, bloqueando despacho acidental (`exit 2`) em estados `completed`/`cancelled` (`Done`), gates humanos (`Blocked`, `Ready to Merge`) ou cards marcados como documento/retrospectiva (`retro`/`doc`), com flag explícita `--force` quando intencional.
- [ ] **Gates de entrada configuráveis em `.devos/plane.yaml`:**
  - Permitir regras por estado/label — ex.: bloquear entrada em `In Progress` se um card com impacto de contrato/API não tiver Story pai (`parent`) ou comentário `[ARCHITECT]` (RFC) vinculado.
- [ ] **Comando `devos verify` (gate padronizado antes de `QA / Review`):**
  - Executar os comandos configurados em `.devos/config.toml` (`commands.lint`, `commands.test`, `commands.build`), validar `git status` limpo (incluindo arquivos untracked que travam rebase) e checar se a worktree está atualizada em relação à `base_branch`, gerando resumo pronto para o comentário de handoff.
- [ ] **Regra de evidência mínima para `Done`:**
  - Verificação assistida garantindo que nenhum card de entrega seja encerrado sem comentário `[QA]` com evidências de checks; contorno padronizado para retros/docs enquanto a API de Pages do Plane self-hosted retornar 404.
- [ ] **Assistente do Gate Humano #3 (`devos merge <ISSUE-ID>`):**
  - Mostra diff resumido + evidências do QA, pede confirmação explícita do humano, realiza merge (ou cria PR), limpa worktree + branch e move o card para `Done`.
- [ ] **Isolamento de ambiente em worktrees paralelas:**
  - Convenção/variáveis automáticas por worktree (ex.: `DEVOS_PORT_OFFSET` / `PLAYWRIGHT_PORT`) para evitar colisão de portas quando 2 agentes rodam testes E2E ou dev servers simultaneamente.

---

### Fase 3 — Multi-Workspace, Plane Remoto & Onboarding (`v0.5` · Médio Prazo)
*Objetivo: fazer o `herdr-dev-os` funcionar com a mesma fluidez em múltiplos projetos simultâneos, times diferentes e instâncias remotas do Plane.*

- [ ] **Suporte a Plane remoto e múltiplos workspaces por projeto:**
  - Configurar `plane.base_url` e `plane.workspace` opcionais em `.devos/config.toml` e isolar tokens por `(workspace, email)` em vez de assumir uma única instância local.
  - Reduzir acoplamento ao `docker exec plane-api-1 python manage.py shell` em `plane-provision-agents.sh` e `devos_lib.py`, usando API REST sempre que possível (mantendo o fallback Docker apenas para operações que a API pública do Plane ainda não expõe).
- [ ] **Wizard de onboarding (`devos init --interactive`):**
  - Detecta automaticamente stack do repositório, sugere `test`/`lint`/`build`, permite escolher quais agentes ativar, quais playbooks copiar e se adota ou cria o fluxo do Plane.
- [ ] **Upgrade não-destrutivo de `.devos/` (`devos upgrade`):**
  - Compara `.devos/agents/`, `.devos/protocols/` e `.devos/plane.yaml` com a versão atual do toolkit e mostra diff interativo para incorporar melhorias sem sobrescrever customizações do projeto.
- [ ] **Catálogo ampliado de playbooks e perfis de equipe:**
  - Novos playbooks de referência (ex.: Python/FastAPI, TypeScript/Node, React/Next.js, Go) e perfis enxutos de projeto (ex.: `minimal` com PO + Dev + QA vs `full-scrum` com os 10 papéis).

---

### Fase 4 — Observabilidade, Custos & Orquestração Inteligente (`v1.0` · Longo Prazo)
*Objetivo: fechar o ciclo de melhoria contínua com dados reais de engenharia e orquestração mais inteligente.*

- [ ] **Telemetria de Sprint e Retrospectiva Assistida (`devos metrics` / `devos retro`):**
  - Consolidar automaticamente a partir do Plane e do `ai-memory`: lead time por etapa, taxa de reprovação no QA, frequência de uso de `-strong` e `-fallback` por papel/modelo, e rascunho estruturado de retrospectiva.
- [ ] **Despacho consciente de dependências e conflitos de arquivo:**
  - Ler `Depende de:` e a seção `Arquivos (criar/alterar)` das sub-tasks para montar ondas de execução paralela seguras (avisando o SM/Manager antes de disparar duas tasks que tocam os mesmos arquivos).
- [ ] **Modo de orquestração assistida contínua (`devos autopilot` / fila controlada):**
  - Loop opcional (com limite de concorrência e parada obrigatória nos `human_gate: true`) que monitora cards elegíveis no Plane e coordena ondas Dev → QA sem intervenção manual a cada transição.
- [ ] **Empacotamento e versionamento semântico:**
  - Distribuição limpa do CLI (ex.: `pyproject.toml` / `pipx` / `uv tool`), releases versionadas e `CHANGELOG.md`.

---

## Anti-Escopo (O que o `herdr-dev-os` NÃO quer ser)

- **Não é um novo CLI de agente de IA:** orquestra harnesses existentes (`cursor-agent`, `agy`, `opencode`, `claude`, `codex`, `kiro-cli`, etc.) via Herdr.
- **Não substitui o Plane como interface de gestão:** o Plane continua sendo o quadro visual e o registro oficial do trabalho.
- **Não é automação cega sem supervisão:** Human-in-the-Loop nos gates de negócio, arquitetura e merge é uma característica central, não uma limitação temporária.
- **Não exige infraestrutura pesada:** deve continuar rodando confortavelmente na máquina local de desenvolvimento.

---

## Manutenção deste Roadmap

- Cada fase concluída gera uma tag/marco e atualiza a seção **Onde Estamos**.
- Aprendizados recorrentes de retrospectivas reais (salvos no `ai-memory`) alimentam diretamente a priorização das próximas fases.
