# Changelog

Todas as mudanças relevantes deste projeto serão documentadas neste arquivo.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e este projeto adota [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Unreleased]

- Próximas entregas planejadas no [ROADMAP.md](ROADMAP.md) (Fase 1 / `v0.1.0`: Plane 100% remoto API-first e multi-workspace por projeto, removendo acoplamento ao Docker local).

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
