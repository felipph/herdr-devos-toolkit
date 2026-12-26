# Roadmap — `herdr-dev-os`

> **Visão de Produto:** Transformar repositórios comuns em ambientes de engenharia multi-agente **Scrum com fluxo, gates e atores flexíveis**, **orientados por projeto (`.devos/`)**, **auditáveis**, **agnósticos de issue tracker** e **Human-in-the-Loop** — unindo **Herdr** (TUI `herdr` como runtime primário + GUI `hc`/`herdr-app`), **3 portas desacopladas** (**Work Tracker**, **Docs/Specs** e **Agent Memory**) e **Git Worktrees** (isolamento de código).

---

## Princípios de Produto

1. **Projeto primeiro (`.devos/`), composição livre sobre perfis rígidos:** cada repositório compõe livremente seus atores/agentes, fluxo de trabalho, gates humanos, skills, modelos, comandos e playbooks. Padrões globais e *starters* no `init` são apenas pontos de partida — nunca travam o projeto em runtime.
2. **Source of Truth remota e agnóstica de tracker/docs (API-first):** estado, decisões, critérios de aceite, RFCs e evidências vivem fora do terminal em **3 portas independentes**:
   - **Work Tracker** (`plane` hoje; `github` e `jira` planejados) — cards, estados, transições, comentários e sprints/cycles;
   - **Docs / Specs** (`plane-pages`, `repo-markdown`, `confluence`) — RFCs, ADRs, retrospectivas e documentação formal;
   - **Agent Memory** (`ai-memory`) — memória técnica persistente compartilhada entre sessões e harnesses.
   A instância Docker local em `plane/` serve **única e exclusivamente como sandbox opcional para testes ponta a ponta (E2E)** — jamais como premissa de runtime.
3. **Human-in-the-Loop nos pontos de alavancagem:** autonomia alta na execução (implementação, testes, revisão), com revisão humana explícita nos gates entre atores (escopo, arquitetura, merge e quaisquer outros gates configurados pelo projeto).
4. **Guarda-corpos determinísticos > instruções em prompt:** sempre que uma regra for crítica (não tocar em `main`, não rodar card em `Done`, exigir confirmação antes de alterar o tracker), o CLI garante em código, não depende apenas da obediência do modelo.
5. **Agnóstico de harness e de modelo:** roteamento por papel/projeto (e evolução para faixas de complexidade) com escalonamento (`-strong`) e fallback automático por falta de créditos/cota, trocando de CLI ou modelo sem reescrever o processo.
6. **Contratos composáveis (JSON-first) e política zero legado:** comandos com saídas estruturadas (`--json`) e adaptadores limpos para facilitar reuso futuro; quando um contrato evolui, os scripts de instalação/atualização (`install.sh` / `devos upgrade`) migram os projetos registrados e o código legado é removido em vez de arrastar camadas de compatibilidade indefinidamente.

---

## Onde Estamos (Entregue)

### `v0.2.0` — Runtime Herdr Nativo & Abstração Tracker/Docs (2026-12-26)
*Veja o detalhamento completo de mudanças em [CHANGELOG.md](CHANGELOG.md).*

- **Runtime Herdr TUI nativo (`scripts/herdr_runtime.py`) + suporte GUI limpo:**
  - Backend **Herdr TUI (`herdr`, primário)** migrado para o protocolo nativo de agentes (`herdr agent start --kind <agy|cursor|...>`, `herdr agent prompt --wait`, `herdr agent wait`, `herdr agent get/read` e estados nativos `idle`/`working`/`blocked`/`done`), eliminando polling heurístico legado onde há suporte nativo.
  - Suporte limpo ao **Herdr GUI (`hc` / `herdr-app`)** sob a mesma interface e contratos `--json` (`devos ps --json`, `devos watch --json`).
- **Portas desacopladas `TrackerAdapter` e `DocsAdapter`:**
  - `scripts/tracker_adapter.py`: interface `TrackerAdapter` (cards, estados resolvidos por categoria/grupo como `completed`/`done`, labels, comentários, ciclos e resolução de credenciais) com **`PlaneTrackerAdapter`** como primeiro provedor 100% funcional.
  - `scripts/docs_adapter.py`: interface `DocsAdapter` para documentação formal (`rfc`, `adr`, `retro`, `spec`, `doc`) com **`RepoMarkdownDocsAdapter`** e **`PlanePagesDocsAdapter`**, separando `Docs` de `Tracker` e `ai-memory` (`Memory`).
  - Novos comandos canônicos `devos tracker <show|pull|diff|apply|auth|issue|board>` e `devos docs <ls|publish|read>`, além de `devos run` e `devos board` 100% desacoplados de chamadas diretas a `planecli` em `scripts/devos`.
- **Migração automática e política zero legado:**
  - `./scripts/install.sh` (`upgrade-registered`) e `devos init` migram projetos registrados de `v0.1.0` → `v0.2.0` (`.devos/plane.yaml` → `.devos/tracker.yaml`, `[plane]` → `[tracker]` + `[docs]`, `plane:` → `tracker:` nos agentes YAML).
  - Remoção dos aliases e caminhos legados: `devos plane` enxuto apenas para `devos plane sandbox <up|down|status|logs|provision-agents>`, `scripts/run-agent.sh` usando `--tracker-email` e `tracker-env`, e `scripts/plane-provision-agents.sh` gravando apenas em `secrets/plane-tokens/instances/<instance_key>/by-email/`.

---

### `v0.1.0` — Plane 100% Remoto (API-first) & Multi-Workspace (2026-12-26)
*Veja o detalhamento completo de mudanças em [CHANGELOG.md](CHANGELOG.md).*

- **Configuração de instância e workspace do Plane por projeto:**
  - Suporte nativo a `plane.base_url`, `plane.workspace` e `plane.project` em `.devos/config.toml` e via `devos init --base-url --workspace`.
  - Comando `devos_lib.py plane-env --shell` consumido automaticamente por `devos-agent-exec` (`scripts/run-agent.sh`), `devos run`, `devos board` e `herdr_runtime.py`, propagando `PLANE_BASE_URL`, `PLANE_WORKSPACE` e `PLANE_API_KEY` do projeto atual.
- **Gestão declarativa de credenciais para Plane remoto (`devos plane auth`):**
  - Subcomandos `devos plane auth <set|status|check|remove>` com isolamento estrito por instância/workspace (`secrets/plane-tokens/instances/<instance_key>/`), suporte a token padrão compartilhado (`--default`), leitura segura via `--token-stdin` e validação ao vivo (`--check`).
- **Remoção de acoplamento Docker e isolamento do sandbox E2E:**
  - `devos init`, `devos doctor` e `devos plane pull | diff | apply` operam 100% via API HTTP/`planecli` para qualquer Plane remoto (Cloud ou self-hosted).
  - Ambiente Docker local isolado em `devos plane sandbox <up|down|status|logs|provision-agents>` e checagem Docker opcional via `devos doctor --sandbox`.
- **Operação de subagentes no Herdr & testes:**
  - Guias operacionais de desenvolvimento do toolkit em `AGENTS.md` e `HERDR.md` (incluindo matriz experimental de roteamento por complexidade, revisão cruzada e higiene de contexto) e suíte ampliada para 29 testes automatizados (compatível com macOS Bash 3.2).

---

### `v0.0.1` — Base Multi-Agente, Arquitetura por Projeto (`.devos/`) e Consolidação (2026-12-20)
*Veja o detalhamento completo de mudanças em [CHANGELOG.md](CHANGELOG.md).*

- **Núcleo Multi-Agente Scrum:**
  - Elenco de 10 agentes YAML independentes (`manager`, `po`, `architect`, `sm`, `dev`, `dev-frontend`, `dev-backend`, `qa`, `security`, `devops`) com identidade e token próprios no Plane.
  - Ambiente Plane Community self-hosted via Docker Compose (`plane/`) dedicado a testes locais ponta a ponta (E2E) + integração com `planecli`.
  - Isolamento de código por issue com `devos-worktree` (`../.worktrees/<repo>/<ID>`) e bloqueio determinístico de agentes `worktree` em `main`/`master`.
  - Memória persistente compartilhada (`ai-memory`) com protocolo cirúrgico por papel e `.ai-memory.toml` na raiz.
  - Validado em campo em 3 Sprints completas de uma aplicação fullstack real (`pokedex`: Java/Spring + Angular + Playwright).
- **Fluxo por projeto consolidado em `.devos/`:**
  - `.devos/config.toml`, `.devos/agents/`, `.devos/plane.yaml`, `.devos/skills.yaml`, `.devos/skills/`, `.devos/playbooks/`, `.devos/schemas/`, `.devos/protocols/` e `.devos/templates/` (templates compilados com namespace `<projeto>--<agente>`).
  - Registro e atualização automática de projetos no `./scripts/install.sh`.
- **Plane declarativo e seguro por projeto:**
  - `devos init` inspeciona projetos já existentes no Plane e adota o fluxo atual em `.devos/plane.yaml` sem sobrescrever.
  - Fluxo `devos plane pull` → `devos plane show` → `devos plane diff` → `devos plane apply` com confirmação explícita (exigindo digitar `aplicar` quando há remoções).
- **Skills e Playbooks por projeto:**
  - Allowlist de skills, `optional_skills`, skills locais em `.devos/skills/` e overrides por agente (`add`/`remove`/`only`), com sync automático para `.agents/skills/` (excluído via `.git/info/exclude` e limpo no `devos-worktree remove`).
  - Playbooks por projeto em `.devos/playbooks/*.md` (`devos init --playbook <nome>`, `devos playbooks ls`) e prompts base desacoplados de stack fixa.
- **Driver unificado de runtime (`scripts/herdr_runtime.py`) e resiliência:**
  - Suporte ao **Herdr TUI (`herdr`)** e ao **Herdr Core/GUI (`hc` / `herdr-app`)** com autodetecção (`devos runtime`) e comandos unificados (`ps`, `send`, `read`, `kill`, `wait`, `watch`).
  - Precedência de modelos (`DEVOS_MODEL` > `.devos/config.toml` > YAML default), variantes `-strong` e `-fallback`, `devos check-credits`, `devos fallback` e `devos wait --auto-fallback`.
- **Qualidade, validação e governança:**
  - Guarda de despacho em `devos run` (inclusive com `--role`), bloqueando estados finais (`Done`/`Cancelled`), gates humanos (`Blocked`/`Ready to Merge`) e cards `retro`/`doc`, com escape explícito `--force`.
  - Comando `devos doctor`, JSON Schemas oficiais em `schemas/`, suíte de testes (`tests/`) + CI (`.github/workflows/ci.yml`) e tutoriais `docs/01..03`.

---

## Para Onde Vamos

### Fase 3 — Gates Determinísticos, Qualidade de Processo & Revisão Multi-Eixo (`v0.3.0` · Prioridade Imediata)
*Objetivo: transformar em código — já 100% agnósticos de tracker — as lições recorrentes de sprints reais e padrões validados de revisão e fechamento.*

- [ ] **Gates de entrada configuráveis & padrão de plano defensivo:**
  - Regras por estado/label no fluxo do tracker — ex.: bloquear entrada em `In Progress` sem Story pai (`parent`) ou RFC `[ARCHITECT]` vinculado.
  - **"Break the plan":** antes da aprovação humana de RFCs/planos que escrevem em sistemas externos ou envolvem decisão difícil de reverter, um subagente novo (contexto zerado) tenta quebrar o plano procurando como ele causaria dano.
  - **Seção `## Human tasks` & pendências estruturadas (`needs_user`):** separar tarefas exclusivamente humanas dos critérios automatizados e padronizar escalonamentos com *caso concreto + comportamento atual (SHA) + recomendação* (deduplicados por critério/achado).
- [ ] **Comando `devos verify` (gate padronizado antes de `QA / Review`):**
  - Executar os comandos configurados em `.devos/config.toml` (`commands.lint`, `commands.test`, `commands.build`), validar `git status` limpo (incluindo arquivos untracked que travam rebase) e checar se a worktree está atualizada em relação à `base_branch`, gerando resumo pronto (e `--json`) para o handoff.
- [ ] **Revisão multi-eixo com snapshot imutável e verificadores (`devos review` / evolução do `qa`):**
  - **Snapshot único imutável:** fixar `merge_base`/`head_sha`, salvar `diff.patch`, `issue.md` (com issues relacionadas), `plan.md`, estado da CI e `CODING_STANDARDS.md`, e montar 1 worktree detached só-leitura no `head_sha` compartilhado pelos revisores (sem re-rodar checks já aprovados na CI).
  - **Corte empírico por tamanho do diff:** `< 200` linhas de produção (excluindo testes/docs/lockfiles) → 2 eixos focados (*Bugs/Segurança/Regressões* + *Standards/Spec*); `>= 200` linhas (ou `--full`) → painel completo.
  - **Revisores vs. Verificadores:** segundo passo julga cada achado contra o código real (`procedente | improcedente | nao_verificavel`, categorias `falso_positivo | premissa_incorreta | overengineering | fora_do_escopo`) e isola defeitos antigos em **"Pré-existentes"** (fora da lista bloqueante).
- [ ] **Regra de evidência mínima para `Done` + publicação via `DocsAdapter`:**
  - Verificação assistida garantindo que nenhum card de entrega seja encerrado sem comentário `[QA]` com evidências de checks; publicação padronizada de RFCs e retrospectivas pelo `DocsAdapter` configurado do projeto.
- [ ] **Assistente do Gate Humano #3 (`devos merge <ISSUE-ID>`):**
  - Mostra diff resumido + evidências do QA + pendências humanas, pede confirmação explícita, realiza merge/PR e executa limpeza defensiva a partir da worktree principal: só remove branch com prova de merge (cobrindo merge/rebase via `merge-base --is-ancestor` e **squash merge** via `headRefOid`, protegendo commits locais pós-merge e branches protegidas), limpa worktree e move o card para a categoria `completed`/`done` no `TrackerAdapter`.
- [ ] **Isolamento de ambiente em worktrees paralelas:**
  - Convenção/variáveis automáticas por worktree (ex.: `DEVOS_PORT_OFFSET` / `PLAYWRIGHT_PORT`) para evitar colisão de portas quando 2 agentes rodam testes E2E ou dev servers simultaneamente.

---

### Fase 4 — Novos Conectores, Composição Livre, Skills & Upgrade (`v0.4.0` · Médio Prazo)
*Objetivo: provar a portabilidade da abstração em múltiplos trackers/wikis e dar total liberdade para compor times, padronizar skills (projeto vs. global) e manter `.devos/` atualizado.*

- [ ] **Conector `GitHub Issues` (`Tracker`) + `Repo Markdown` (`Docs`):**
  - Primeiro conector adicional validando a abstração em produção (inclusive utilizável neste próprio repositório).
- [ ] **Conector `Jira` (`Tracker`) + `Confluence` (`Docs`):**
  - Suporte corporativo completo a projetos que operam com issues/sprints no Jira e RFCs/ADRs/retros no Confluence.
- [ ] **Composição livre de atores e catálogo ampliado:**
  - Permitir compor a equipe livremente por projeto (`devos init --agents po,dev,qa`, `devos agents add/remove <ator>` a partir do catálogo), oferecendo *starters* (ex.: `--starter full-scrum`) apenas como atalho opcional na inicialização — sem perfis rígidos em runtime.
  - Ampliar o catálogo opcional de playbooks de stack (ex.: Python/FastAPI, TypeScript/Node, React/Next.js, Go).
- [ ] **Gestão padronizada de Skills (projeto vs. global) & catálogo externo:**
  - Permitir declarar e instalar skills curadas ou pacotes externos (`devos skills install <nome> --scope project|global`), respeitando a preferência do usuário: escopo **projeto** (`.devos/skills/`, versionado e reproduzível pelo time) ou escopo **global** (`~/.agents/skills/`), sempre sincronizados para `.agents/skills/` (e worktrees) de forma agnóstica de harness.
  - Rastreamento opcional de upstream para skills de terceiros copiadas (`metadata.source`, `metadata.last_synced`, `local-changes.md`) com atualização preservando adaptações locais.
- [ ] **Upgrade controlado de `.devos/` & guardrails de integridade (`devos upgrade` / `scripts/check.sh`):**
  - Comparar `.devos/agents/`, `.devos/protocols/`, `.devos/schemas/` e fluxo do tracker com a versão atual do toolkit, exibindo diff claro e aplicando migrações de contrato sem perder customizações do projeto.
  - Script único de verificação e pre-commit do toolkit (catálogos, schemas, bash, testes isolados limpando `git rev-parse --local-env-vars`).
- [ ] **Graduação de padrões experimentais (se validados em campo):**
  - Incorporar como capacidades nativas do `devos` o que provar valor na operação real deste repo — em especial **roteamento por faixas de complexidade** (`--tier trivial|medium|hard|complex`), **revisão cruzada** e **higiene de contexto com protocolo estruturado `handover`** (passagem de bastão para sessão zerada contendo *dead ends*, SHAs, comandos literais e primeira ação) + `devos reset`.

---

### Fase 5 — Observabilidade, Orquestração Inteligente & Empacotamento (`v1.0.0` · Longo Prazo)
*Objetivo: fechar o ciclo de melhoria contínua com dados reais de engenharia e orquestração mais inteligente.*

- [ ] **Telemetria, `review-evals` e Retrospectiva Acionável (`devos metrics` / `devos retro`):**
  - Consolidar automaticamente a partir do `TrackerAdapter` e do `ai-memory`: lead time por etapa, taxa de reprovação no QA, frequência de uso de `-strong`/`-fallback` por papel/modelo e **eficácia empírica dos revisores** (cruzando achados × vereditos para podar ruído).
  - Retrospectiva acionável que classifica cada problema da sessão em **check determinístico (linter/hook/CI)**, **regra em `CODING_STANDARDS.md`** ou **ponteiro de navegação em `AGENTS.md`** (publicável via `DocsAdapter`).
- [ ] **Despacho consciente de dependências e conflitos de arquivo:**
  - Ler `Depende de:` e a seção `Arquivos (criar/alterar)` das sub-tasks para montar ondas de execução paralela seguras (avisando o SM/Manager antes de disparar duas tasks que tocam os mesmos arquivos).
- [ ] **Modo de orquestração assistida contínua (`devos autopilot` — a avaliar no futuro):**
  - Loop opcional (com limite de concorrência e parada obrigatória nos `human_gate: true`) que monitora cards elegíveis no tracker e coordena ondas Dev → QA sem intervenção manual a cada transição.
- [ ] **Empacotamento e versionamento semântico:**
  - Distribuição limpa do CLI (`pyproject.toml` / `pipx` / `uv tool`), releases versionadas e `CHANGELOG.md`.

---

## Anti-Escopo (O que o `herdr-dev-os` NÃO quer ser)

- **Não é um novo CLI de agente de IA:** orquestra harnesses existentes (`agy`, `cursor`, `opencode`, `claude`, `codex`, `kiro-cli`, etc.) via Herdr.
- **Não substitui o issue tracker ou a wiki como interface de gestão:** Plane, Jira, Confluence ou GitHub continuam sendo o quadro visual e o registro oficial do trabalho.
- **Não é automação cega sem supervisão:** Human-in-the-Loop nos gates configurados de negócio, arquitetura e merge é uma característica central, não uma limitação temporária.
- **Não é a plataforma Enterprise standalone:** interface web própria para gestão multi-projeto, provisionamento/orquestração de microVMs dedicadas como sandbox de agentes, pool de assinaturas e governança corporativa de custos pertencem a um **projeto standalone futuro separado** — o `herdr-dev-os` fornece a base local, os contratos composáveis (`--json`/adapters) e o campo de prova dos fluxos sem misturar propósitos.
- **Não arrasta compatibilidade legada indefinidamente:** evoluções de contrato migram os projetos registrados via `install.sh` / `devos upgrade` e removem o código obsoleto.

---

## Manutenção deste Roadmap

- Cada fase concluída gera uma tag/marco e atualiza a seção **Onde Estamos**.
- **Laboratório contínuo:** no desenvolvimento deste próprio repositório, operamos de forma enxuta (piloto + subagentes no Herdr conforme `HERDR.md`), experimentando fluxos novos e graduando para o `herdr-dev-os` apenas o que comprovar valor prático.
- Aprendizados recorrentes de sprints reais (salvos no `ai-memory`) alimentam diretamente a priorização das próximas fases.
