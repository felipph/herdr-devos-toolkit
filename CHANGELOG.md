# Changelog

Todas as mudanças relevantes deste projeto serão documentadas neste arquivo.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e este projeto adota [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Unreleased]

- Próximas entregas planejadas no [ROADMAP.md](ROADMAP.md) (Fase 3 / `v0.3.0`: Gates Determinísticos, `devos verify`, Revisão Multi-Eixo, `devos merge` e isolamento de portas em worktrees).

---

## [0.2.0] - 2026-12-26

Fase 2 concluída: **Runtime Herdr Nativo & Abstração Tracker/Docs**, separando as 3 portas (`Tracker`, `Docs`, `Memory`), migrando o Herdr TUI para o protocolo nativo de agentes e removendo código legado via migração automática.

### Adicionado
- **Portas desacopladas `TrackerAdapter` e `DocsAdapter`:**
  - `scripts/tracker_adapter.py`: interface `TrackerAdapter` com resolução de estados por grupo (`triage`, `backlog`, `unstarted`, `started`, `completed`, `cancelled`), cards, board, labels, comentários, ciclos e credenciais, implementada inicialmente pelo `PlaneTrackerAdapter`.
  - `scripts/docs_adapter.py`: interface `DocsAdapter` para documentação formal (`rfc`, `adr`, `retro`, `spec`, `doc`) com `RepoMarkdownDocsAdapter` (padrão) e `PlanePagesDocsAdapter`.
  - `defaults/tracker.yaml`, `schemas/tracker.schema.json` e `protocols/tracker-protocol.md` substituindo os equivalentes acoplados ao Plane.
- **Novos comandos canônicos na CLI (`scripts/devos` e `scripts/devos_lib.py`):**
  - `devos tracker <show|pull|diff|apply|auth|issue|board>` e `devos docs <ls|publish|read>`.
  - Subcomandos `tracker-env`, `tracker-issue`, `tracker-board`, `docs-ls`, `docs-publish` e `docs-read` em `scripts/devos_lib.py`.
  - Flags `--provider`, `--docs-provider`, `--docs-dir`, `--use-default-tracker` e `--sync-tracker` no `devos init` (`scripts/devos-init.sh`).
- **Contratos `--json` consistentes:**
  - Suporte a `--json` em `devos ps`, `devos watch`, `devos agents ls`, `devos skills ls`, `devos playbooks ls`, `devos tracker issue`, `devos tracker board`, `devos docs ls` e `devos docs publish`.

### Alterado
- **Runtime Herdr TUI nativo (`scripts/herdr_runtime.py`):**
  - Execução primária no **Herdr TUI (`herdr`)** usando `herdr agent start --kind <agy|cursor|...>`, `herdr agent prompt --wait`, `herdr agent wait`, `herdr agent get/read` e estados nativos (`idle`/`working`/`blocked`/`done`), mantendo suporte limpo ao **Herdr GUI (`hc`/`herdr-app`)**.
- **Desacoplamento total de `planecli` no `scripts/devos`:**
  - `devos run`, `devos board`, `devos manager` e `devos fallback` operam exclusivamente via `devos_lib.py` (`tracker-env`, `tracker-issue`, `tracker-board`) e `context` (`tracker_project`).
- **`scripts/run-agent.sh` (`devos-agent-exec`):**
  - Substituído `--plane-email` por `--tracker-email` e integrada a resolução via `devos_lib.py tracker-env --shell`.
- **`scripts/install.sh` e migração automática (`v0.1.0` → `v0.2.0`):**
  - `scripts/tracker_adapter.py` e `scripts/docs_adapter.py` incluídos no `chmod +x`; `upgrade-registered` migra projetos registrados (`.devos/plane.yaml` → `.devos/tracker.yaml`, `[plane]` → `[tracker]` + `[docs]` em `config.toml`, `plane:` → `tracker:` nos agentes YAML).
- **`scripts/plane-provision-agents.sh`:**
  - Passa a ler `tracker_project` e `tracker_yaml_path` via `devos_lib.py context` e grava tokens exclusivamente no caminho com escopo de instância (`secrets/plane-tokens/instances/<instance_key>/by-email/`).
- **Documentação atualizada:** `README.md`, `docs/01-primeiros-passos.md`, `docs/02-operando-uma-sprint.md`, `docs/03-modelos-agentes-e-troubleshoot.md` e `ROADMAP.md` atualizados para a arquitetura de 3 portas e novos comandos da `v0.2.0`.

### Removido (Política Zero Legado)
- Removidos `defaults/plane.yaml`, `schemas/plane.schema.json` e `protocols/plane-protocol.md` (migrados para `tracker.*`).
- Removidos subcomandos e aliases legados de `devos plane` (`auth`, `pull`, `diff`, `apply`, `show`, `up`, `down`, `status`, `logs`, `sync-agents`): `devos plane` agora expõe exclusivamente `devos plane sandbox <up|down|status|logs|provision-agents>`.
- Removidas flags legadas `--setup-plane-states`, `--sync-plane`, `--use-default-plane` de `scripts/devos-init.sh`, `--plane-email` e fallback de tokens sem escopo de `scripts/run-agent.sh`, e gravação em caminhos legados sem escopo de `scripts/plane-provision-agents.sh`.

---

## [0.1.0] - 2026-12-26

Fase 1 concluída: **Plane 100% Remoto (API-first) & Multi-Workspace**, removendo o acoplamento ao container Docker local no fluxo padrão e isolando tokens/configurações por instância e workspace.

### Adicionado
- **Configuração multi-workspace/instância por projeto:**
  - Suporte a `plane.base_url` e `plane.workspace` em `.devos/config.toml` e flags `--base-url <URL>` e `--workspace <SLUG>` no `devos init` (`scripts/devos-init.sh`).
  - Subcomando `plane-env --shell` em `devos_lib.py` e helper `load_plane_env` em `scripts/devos`, propagando automaticamente `PLANE_BASE_URL`, `PLANE_WORKSPACE` e `PLANE_API_KEY` do projeto em `devos-agent-exec` (`scripts/run-agent.sh`), `devos board` e `devos run`.
- **Gestão declarativa de credenciais para Plane remoto (`devos plane auth`):**
  - Novos subcomandos `devos plane auth set`, `status`, `check` e `remove` (`rm`) com isolamento por instância/workspace em `secrets/plane-tokens/instances/<instance_key>/`.
  - Suporte a token padrão compartilhado (`--default`), leitura segura via `--token-stdin` e validação ao vivo contra a API (`--check`).
- **Isolamento do sandbox Docker E2E:**
  - Novo grupo `devos plane sandbox <up|down|status|logs|provision-agents>` para o ambiente local opcional em `plane/`.
  - Flag `--sandbox` (e alias `--check-docker`) em `devos doctor` para inspecionar o container Docker local apenas quando solicitado.

### Alterado
- **`devos doctor`, `devos init` e `devos plane` 100% API-first:** operação nativa contra Plane Cloud (`https://api.plane.so`) ou instâncias self-hosted remotas via API/`planecli`, sem depender do container Docker local.
- **Retrocompatibilidade do sandbox local:** `devos plane up | down | status | logs | sync-agents` mantidos como aliases retrocompatíveis (com aviso em `sync-agents` indicando `devos plane auth set/check` para Plane remoto); `scripts/plane-provision-agents.sh` agora grava tokens também no caminho com escopo de instância (`secrets/plane-tokens/instances/<instance_key>/by-email/`).
- **Documentação atualizada:** `README.md`, `docs/01-primeiros-passos.md`, `docs/03-modelos-agentes-e-troubleshoot.md` e `ROADMAP.md` atualizados para o fluxo API-first remoto como padrão e Docker local como apêndice/sandbox opcional de E2E.

### Corrigido
- **Compatibilidade com Bash 3.2 (macOS) + `set -u`:** substituídas expansões diretas de arrays potencialmente vazios (`"${ARR[@]}"`) por `${ARR[@]+"${ARR[@]}"}` em `scripts/devos` e `scripts/devos-init.sh`.

---

## [0.0.1] - 2026-12-20

Primeira versão estruturada do **`herdr-dev-os`** com arquitetura isolada por projeto (`.devos/`), runtime unificado para Herdr TUI e Herdr GUI, Plane declarativo, JSON Schemas e suíte de testes automatizados.

### Adicionado
- **Arquitetura por projeto em `.devos/` (`scripts/devos_lib.py`):**
  - Isolamento completo por repositório: `.devos/config.toml` (com migração automática de `.devos.toml`), `.devos/agents/`, `.devos/plane.yaml`, `.devos/skills.yaml`, `.devos/skills/`, `.devos/playbooks/`, `.devos/schemas/`, `.devos/protocols/` e `.devos/templates/` com namespace `<projeto>--<agente>`.
  - Registro e atualização automática de projetos no `./scripts/install.sh` (`upgrade-registered`).
- **Plane declarativo e seguro por projeto:**
  - `defaults/plane.yaml` e fluxo `devos plane pull | show | diff | apply` com confirmação explícita (exigindo digitar `aplicar` quando há remoções) e adoção automática de projetos já existentes no `devos init`.
  - Provisionamento idempotente de 10 agentes com usuários e tokens próprios (`devos plane sync-agents`, indexados em `secrets/plane-tokens/by-email/`).
  - Stack Plane Community self-hosted via Docker Compose (`plane/docker-compose.yml`).
- **Elenco de 10 agentes YAML independentes (`agents/*.yaml`):**
  - `manager`, `po`, `architect`, `sm`, `dev`, `dev-frontend`, `dev-backend`, `qa`, `security`, `devops`.
  - Roteamento de modelos (`DEVOS_MODEL` > `.devos/config.toml` > YAML default), variantes `-strong` (escalonamento) e `-fallback` (créditos/cota).
- **Driver unificado de runtime (`scripts/herdr_runtime.py`):**
  - Suporte nativo ao **Herdr TUI (`herdr`)** e ao **Herdr Core/GUI (`hc` / `herdr-app`)** com autodetecção (`devos runtime`) e comandos unificados (`devos ps`, `devos send`, `devos read`, `devos kill`, `devos wait`, `devos watch`).
  - Detecção automática de falta de créditos/cota (`devos check-credits`), reativação preservando worktree (`devos fallback`) e `devos wait --auto-fallback`.
- **Skills e Playbooks por projeto:**
  - `defaults/skills.yaml`, `devos skills ls | sync` com allowlist, skills locais e overrides por agente sincronizados em `.agents/skills/` (inclusive nas worktrees).
  - Suporte a playbooks por projeto em `.devos/playbooks/*.md`, `devos init --playbook <nome>`, `devos playbooks ls` e catálogo inicial (`playbooks/java-spring.md`, `playbooks/angular.md`).
- **Diagnóstico, governança e visão de produto:**
  - Comando `devos doctor [--no-live] [--json]` para diagnóstico completo do ambiente e de `.devos/`.
  - JSON Schemas oficiais em `schemas/` (`agent.schema.json`, `plane.schema.json`, `skills.schema.json`) vinculados nos YAMLs via `# yaml-language-server: $schema=...` e sincronizados em `.devos/schemas/`.
  - `ROADMAP.md`, `CHANGELOG.md` e `.ai-memory.toml` na raiz do repositório.
  - Integração com memória persistente compartilhada (`ai-memory`) e protocolo cirúrgico por papel (`protocols/memory-protocol.md`).
- **Testes automatizados e CI:**
  - Suíte `unittest` em `tests/` (`test_devos_lib.py`, `test_herdr_runtime.py`, `test_schemas.py`, `test_scripts_cli.py`) e workflow GitHub Actions em `.github/workflows/ci.yml`.

### Alterado
- **Guarda de despacho em `devos run`:** consulta estado e labels do card no Plane inclusive quando `--role` é informado, bloqueando (`exit 2`) estados finais (`Done`/`Cancelled`), gates humanos (`Blocked`/`Ready to Merge`) e cards com labels de documento/retrospectiva (`retro`/`doc`), com escape explícito `--force`.
- **Prompts base desacoplados de stack fixa:** `agents/architect.yaml`, `agents/dev-backend.yaml`, `agents/dev-frontend.yaml` e `agents/qa.yaml` agora consomem `{{PLAYBOOKS_DIR}}/` e os playbooks ativos do projeto em vez de exigir Java/Spring e Angular globalmente.
- **Documentação atualizada:** `README.md` e tutoriais `docs/01-primeiros-passos.md`, `docs/02-operando-uma-sprint.md` e `docs/03-modelos-agentes-e-troubleshoot.md` alinhados ao fluxo `.devos/` e aos comandos unificados do `devos`.

### Corrigido
- **`devos-worktree remove` e `git status` em worktrees:** `.agents/skills/` gerenciado pelo `devos` agora é excluído via `.git/info/exclude` e seus symlinks gerenciados são limpos antes de `git worktree remove`, evitando falhas em worktrees limpas.
- **`herdr_runtime._sanitize_herdr_agent_name`:** nomes sem caracteres alfanuméricos agora retornam `"agent"` em vez de `"a-"`.
- **`scripts/devos` (`read -r` com campos vazios):** substituído `IFS=$'\t'` por separador não-whitespace (`\x1f`) para evitar colapso de colunas vazias ao ler JSON do Plane/agentes.
