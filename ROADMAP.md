# Roadmap — `herdr-dev-os`

> **Visão de Produto:** Transformar repositórios comuns em ambientes de engenharia multi-agente **orientados por projeto**, **auditáveis** e **Human-in-the-Loop**, unindo **Herdr** (execução TUI/GUI), **Plane** (fonte de verdade do trabalho), **Git Worktrees** (isolamento de código) e **ai-memory** (memória técnica persistente).

---

## Princípios de Produto

1. **Projeto primeiro (`.devos/`), padrão global só como ponto de partida:** cada repositório define seus próprios agentes, fluxo no Plane, skills, modelos, comandos e playbooks. Nada é forçado globalmente sobre projetos existentes.
2. **Plane como Source of Truth — sempre tratado como remoto (API-first):** estado, decisões, critérios de aceite, RFCs e evidências de teste/QA vivem nos cards, e toda integração do `herdr-dev-os` fala com o Plane exclusivamente via API (`planecli` / REST). A instância Docker local em `plane/` serve **única e exclusivamente para testes ponta a ponta (E2E) / sandbox** — jamais como premissa de runtime.
3. **Human-in-the-Loop nos pontos de alavancagem:** autonomia alta na execução (implementação, testes, revisão), com gates explícitos para o humano aprovar escopo, arquitetura e merge.
4. **Guarda-corpos determinísticos > instruções em prompt:** sempre que uma regra for crítica (não tocar em `main`, não rodar card em `Done`, exigir confirmação antes de alterar o Plane), o CLI deve garantir em código, não depender apenas da obediência do modelo.
5. **Agnóstico de harness e de modelo:** roteamento por papel/projeto com escalonamento (`-strong`) e fallback automático por falta de créditos/cota, trocando de CLI ou modelo sem reescrever o processo.

---

## Onde Estamos (Entregue)

### `v0.0.1` — Base Multi-Agente, Arquitetura por Projeto (`.devos/`) e Consolidação (2026-12-20)
*Veja o detalhamento completo de mudanças em [CHANGELOG.md](CHANGELOG.md).*

- **Núcleo Multi-Agente Scrum:**
  - Elenco de 10 agentes YAML independentes (`manager`, `po`, `architect`, `sm`, `dev`, `dev-frontend`, `dev-backend`, `qa`, `security`, `devops`) com identidade e token próprios no Plane.
  - Ambiente Plane Community self-hosted via Docker Compose (`plane/`) dedicado a testes locais ponta a ponta (E2E) + integração com `planecli`.
  - Isolamento de código por issue com `devos-worktree` (`../.worktrees/<repo>/<ID>`) e bloqueio determinístico de agentes `worktree` em `main`/`master`.
  - Memória persistente compartilhada (`ai-memory`) com protocolo cirúrgico por papel e `.ai-memory.toml` na raiz.
  - Validado em campo em 3 Sprints completas de uma aplicação fullstack real (`pokedex`: Java/Spring + Angular + Playwright).
- **Fluxo por projeto consolidado em `.devos/`:**
  - `.devos/config.toml` (migração automática de `.devos.toml`), `.devos/agents/`, `.devos/plane.yaml`, `.devos/skills.yaml`, `.devos/skills/`, `.devos/playbooks/`, `.devos/schemas/`, `.devos/protocols/` e `.devos/templates/` (templates compilados com namespace `<projeto>--<agente>`).
  - Registro e atualização automática de projetos no `./scripts/install.sh`.
- **Plane declarativo e seguro por projeto:**
  - `devos init` inspeciona projetos já existentes no Plane e adota o fluxo atual em `.devos/plane.yaml` sem sobrescrever.
  - Fluxo `devos plane pull` → `devos plane show` → `devos plane diff` → `devos plane apply` com confirmação explícita (exigindo digitar `aplicar` quando há remoções).
  - `devos plane sync-agents` contextualizado para `.devos/agents/` do projeto atual e tokens indexados por email (`secrets/plane-tokens/by-email/`).
- **Skills e Playbooks por projeto:**
  - Allowlist de skills, `optional_skills`, skills locais em `.devos/skills/` e overrides por agente (`add`/`remove`/`only`), com sync automático para `.agents/skills/` (excluído via `.git/info/exclude` e limpo no `devos-worktree remove`).
  - Playbooks por projeto em `.devos/playbooks/*.md` (`devos init --playbook <nome>`, `devos playbooks ls`) e prompts base (`architect`, `dev-backend`, `dev-frontend`, `qa`) desacoplados de stack fixa.
- **Driver unificado de runtime (`scripts/herdr_runtime.py`) e resiliência:**
  - Suporte nativo ao **Herdr TUI (`herdr`)** e ao **Herdr Core/GUI (`hc` / `herdr-app`)** com autodetecção (`devos runtime`) e comandos unificados (`ps`, `send`, `read`, `kill`, `wait`, `watch`).
  - Precedência de modelos (`DEVOS_MODEL` > `.devos/config.toml` > YAML default), variantes `-strong` e `-fallback`, `devos check-credits`, `devos fallback` e `devos wait --auto-fallback`.
- **Qualidade, validação e governança:**
  - Guarda de despacho em `devos run` (inclusive com `--role`), bloqueando estados finais (`Done`/`Cancelled`), gates humanos (`Blocked`/`Ready to Merge`) e cards `retro`/`doc`, com escape explícito `--force`.
  - Comando `devos doctor [--no-live] [--json]` para diagnóstico completo do ambiente e de `.devos/`.
  - JSON Schemas oficiais em `schemas/` (`agent.schema.json`, `plane.schema.json`, `skills.schema.json`) vinculados via `# yaml-language-server: $schema=...` e propagados para `.devos/schemas/`.
  - Suíte de testes automatizados (`tests/` com 22 testes) + CI (`.github/workflows/ci.yml`) e tutoriais `docs/01..03` sincronizados.

---

## Para Onde Vamos

### Fase 1 — Plane 100% Remoto (API-first) & Multi-Workspace (`v0.1.0` · Prioridade Imediata)
*Objetivo: eliminar qualquer acoplamento ao container Docker local no fluxo normal — todo comando deve funcionar nativamente contra qualquer Plane remoto (Cloud ou self-hosted em outro servidor), mantendo `plane/` apenas como sandbox de testes E2E.*

- [ ] **Configuração de instância e workspace do Plane por projeto:**
  - Suportar `plane.base_url`, `plane.workspace` e `plane.project` em `.devos/config.toml`, propagando automaticamente `PLANE_BASE_URL` / `PLANE_WORKSPACE` / `PLANE_API_KEY` para `planecli` e para todos os agentes via `devos-agent-exec`.
- [ ] **Gestão de credenciais/tokens para Plane remoto (sem depender de `docker exec`):**
  - Isolar tokens por `(workspace/instância, agente)` e oferecer comando declarativo para configurar/validar tokens de agentes já existentes no Plane remoto (ou fallback controlado para 1 token de serviço/usuário quando o time não criar contas separadas por agente).
  - Isolar o provisionamento via `docker exec` exclusivamente como utilitário de sandbox/E2E local (`plane/`).
- [ ] **Remoção de acoplamento Docker em `devos_lib.py` e `devos doctor`:**
  - Garantir que `devos plane pull | diff | apply`, `devos init` e `devos doctor` operem 100% via API HTTP/`planecli`, relatando claramente quais campos (ex.: features/estimates) a API pública do Plane suporta sem exigir `plane-api-1` local.
  - Em `devos doctor`, checar saúde do Plane via API remota (e só checar Docker se o usuário pedir explicitamente para o ambiente E2E local).

---

### Fase 2 — Gates Determinísticos & Qualidade de Processo (`v0.2.0` · Próximo Ciclo)
*Objetivo: transformar em código as lições recorrentes observadas nas retrospectivas das Sprints 2 e 3.*

- [ ] **Gates de entrada configuráveis em `.devos/plane.yaml`:**
  - Permitir regras por estado/label — ex.: bloquear entrada em `In Progress` se um card com impacto de contrato/API não tiver Story pai (`parent`) ou comentário `[ARCHITECT]` (RFC) vinculado.
- [ ] **Comando `devos verify` (gate padronizado antes de `QA / Review`):**
  - Executar os comandos configurados em `.devos/config.toml` (`commands.lint`, `commands.test`, `commands.build`), validar `git status` limpo (incluindo arquivos untracked que travam rebase) e checar se a worktree está atualizada em relação à `base_branch`, gerando resumo pronto para o comentário de handoff.
- [ ] **Regra de evidência mínima para `Done`:**
  - Verificação assistida garantindo que nenhum card de entrega seja encerrado sem comentário `[QA]` com evidências de checks; fallback limpo para retros/docs quando a instância do Plane não expuser a API de Pages/Documents.
- [ ] **Assistente do Gate Humano #3 (`devos merge <ISSUE-ID>`):**
  - Mostra diff resumido + evidências do QA, pede confirmação explícita do humano, realiza merge (ou cria PR), limpa worktree + branch e move o card para `Done`.
- [ ] **Isolamento de ambiente em worktrees paralelas:**
  - Convenção/variáveis automáticas por worktree (ex.: `DEVOS_PORT_OFFSET` / `PLAYWRIGHT_PORT`) para evitar colisão de portas quando 2 agentes rodam testes E2E ou dev servers simultaneamente.

---

### Fase 3 — Onboarding, Upgrade & Catálogo de Stacks (`v0.3.0` · Médio Prazo)
*Objetivo: reduzir atrito para adotar e manter `.devos/` em múltiplos repositórios e stacks diferentes.*

- [ ] **Wizard de onboarding (`devos init --interactive`):**
  - Detecta automaticamente stack do repositório, sugere `test`/`lint`/`build`, permite escolher quais agentes ativar, quais playbooks copiar e conecta ao projeto/workspace no Plane remoto.
- [ ] **Upgrade não-destrutivo de `.devos/` (`devos upgrade`):**
  - Compara `.devos/agents/`, `.devos/protocols/`, `.devos/schemas/` e `.devos/plane.yaml` com a versão atual do toolkit e mostra diff interativo para incorporar melhorias sem sobrescrever customizações do projeto.
- [ ] **Catálogo ampliado de playbooks e perfis de equipe:**
  - Novos playbooks de referência (ex.: Python/FastAPI, TypeScript/Node, React/Next.js, Go) e perfis enxutos de projeto (ex.: `minimal` com PO + Dev + QA vs `full-scrum` com os 10 papéis).

---

### Fase 4 — Observabilidade, Custos & Orquestração Inteligente (`v1.0.0` · Longo Prazo)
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
