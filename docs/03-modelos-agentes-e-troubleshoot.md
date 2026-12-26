# Tutorial 03 — Customizando Modelos, Agentes, Playbooks e Dicas de Campo

Este guia reúne como evoluir o **`herdr-dev-os`** para novos cenários e as principais lições aprendidas operando 3 Sprints completas na prática.

---

## 1. Controlando Modelos de IA (Custo vs. Inteligência)

Você tem **3 níveis de controle** (em ordem de precedência no `run-agent.sh`):

### Nível 1 — Override pontual para 1 execução (envvar)
```bash
DEVOS_MODEL=claude-opus-5-5-high devos run SYS-12 --role dev-backend
```

### Nível 2 — Override por projeto (`.devos/config.toml` no repositório alvo)
Ideal se um projeto crítico (ex: pagamentos/auth) precisa de Opus em tudo, com fallback próprio por projeto:
```toml
[models]
dev-backend = "claude-opus-5-5-high"
dev-frontend = "grok-4.7-high"

[fallback_models]
qa = "gemini-4-neon-high"
architect = "gemini-4-neon-high"
```
> Nota: em modo fallback (`<agente>-fallback`), o `run-agent.sh` **não** herda `[models.<agente>]` (para evitar voltar ao modelo primário sem créditos). Ele respeita `DEVOS_MODEL`, depois `[fallback_models.<agente>]` (ou `[models.<agente>-fallback]`), e por fim o `runner.fallback.model` do YAML.

### Nível 3 — Definição do agente (`.devos/agents/<nome>.yaml` por projeto, ou `agents/<nome>.yaml` global) com Fallback
Cada agente pode declarar um `runner.fallback` com outro **code-agent** e/ou outro **modelo** (ex: `agy --dangerously-skip-permissions` + `gemini-4-neon-high`, ou `cursor-agent --trust --approve-mcps -f` + `grok-4.7-high`):
```yaml
runner:
  command: cursor-agent --trust --approve-mcps -f
  model: claude-opus-5-5-high              # modelo padrão do agente
  model_flag: --model                      # troque por -m se usar opencode
  escalation_model: claude-opus-5-5-high   # gera automaticamente o template "<nome>-strong"
  ready: quiet
  fallback:                                # gera automaticamente o template "<nome>-fallback"
    command: agy --dangerously-skip-permissions   # opcional (herda runner.command se omitido)
    model: gemini-4-neon-high                     # modelo de fallback
    model_flag: --model                           # opcional (padrão --model para outro CLI)
    ready: quiet                                  # opcional (herda runner.ready se omitido)
```
Outro exemplo usando o mesmo CLI com modelo mais barato:
```yaml
  fallback:
    command: cursor-agent --trust --approve-mcps -f
    model: grok-4.7-high
    ready: quiet
```
Depois de editar qualquer YAML, recarregue no Herdr:
```bash
devos agents reload
devos agents ls
```

### Detecção de Falta de Créditos e Reativação Automática
Quando um agente fica sem créditos / atinge limite de uso / cota (`out of credits`, `usage limit`, `quota exceeded`, `RESOURCE_EXHAUSTED`, `402`/`429`):
- **Via Manager (`devos manager`)**: o `manager` (e o `sm`) detecta o erro via `devos check-credits <terminal>` / `hc read` ou `devos wait --auto-fallback` e executa `devos fallback <terminal>` automaticamente, preservando a mesma worktree/CWD e continuando exatamente de onde o agente parou (sem loop se já estiver em fallback).
- **Manualmente ou em scripts**:
  ```bash
  devos check-credits qa-sys-2              # retorna exit 42 se detectar falta de créditos
  devos fallback qa-sys-2                   # encerra qa-sys-2 e reativa com qa-fallback na mesma worktree
  devos run SYS-2 --role qa --fallback      # sobe diretamente no modelo de fallback
  devos wait qa-sys-2 --issue SYS-2 --auto-fallback
  devos manager --fallback                  # reativa o próprio manager no fallback
  ```

> **Dica de assinatura (economia real):**
> Use `claude-opus-5-5-high` nos papéis de **alta alavancagem** (`po`, `architect`, `qa`, `security`), `claude-opus-5-5-medium` no `manager` e `grok-4.7-high` (sem `-fast` em background) nos devs. Quando o Arquiteto entrega um bom Mapa de Classes, o Grok 4.7 implementa muito bem — e o QA em Opus 5.5 funciona como rede de segurança de outra família de modelo.

---

## 2. Criando um Novo Agente Especialista (por Projeto ou Global)

Quer adicionar, por exemplo, um `dev-mobile` ou `data-engineer` **apenas no projeto atual**?

1. Crie `.devos/agents/dev-mobile.yaml` copiando `.devos/agents/dev-frontend.yaml` e ajustando `name`, `description`, `tracker.user` e `prompt`.
2. Recarregue os templates e configure/valide o token dele no tracker:
   ```bash
   devos agents reload
   printf '%s\n' "$MOBILE_TOKEN" | devos tracker auth set dev-mobile --email dev-mobile@sua-org.com --token-stdin --check
   devos tracker auth check
   ```
   *(Se estiver rodando apenas o sandbox Docker local em `plane/`, você pode usar `devos plane sandbox provision-agents`.)*
3. Ele já aparece em `devos agents ls` e possui usuário + token próprios no projeto!
   *(Para tornar o especialista padrão em todos os futuros projetos, crie também em `agents/dev-mobile.yaml` no repositório do toolkit e rode `devos agents reload --global`.)*

---

## 3. Adicionando Playbooks por Projeto e Outras Stacks

Cada projeto pode manter seus próprios playbooks em **`.devos/playbooks/*.md`** (descobertos e injetados automaticamente nos templates ao rodar `devos agents reload`), ou habilitar playbooks do catálogo global (`playbooks/` do toolkit) via `.devos/config.toml`:

```toml
[playbooks]
enabled = ["java-spring", "angular"]
```

Você também pode copiar playbooks do catálogo no setup inicial:

```bash
devos init -p "Meu Sistema" --playbook java-spring --playbook angular
devos playbooks ls
```

Para adicionar uma nova stack no projeto (ex.: Python/FastAPI, Go, React/Next.js):
1. Crie `.devos/playbooks/python-fastapi.md` definindo layout de pacotes, direção de dependências, anti-over-engineering e meta de cobertura.
2. Rode `devos agents reload` — o Arquiteto, os Devs e o QA recebem automaticamente o playbook do projeto.

---

## 4. Customizando Estrutura do Tracker, Docs e Skills por Projeto

- **Fluxo do Issue Tracker (`.devos/tracker.yaml`):**
  ```bash
  devos tracker show    # exibe estados, gates, labels e campos ativos
  devos tracker pull    # importa a configuração atual do projeto no tracker
  devos tracker diff    # mostra o plano de criação/atualização/remoção sem alterar nada
  devos tracker apply   # aplica no tracker com confirmação explícita
  devos tracker issue <ID> [--json]      # consulta um card via TrackerAdapter
  devos tracker board [--state <ESTADO>] [--json]
  ```
- **Docs / Specs (`.devos/config.toml` `[docs]`):**
  ```bash
  devos docs ls [--kind rfc|adr|retro|spec|doc] [--json]
  devos docs publish --title "<Título>" --kind rfc [--issue <ID>] --file rfc.md
  devos docs read <ref>
  ```
- **Skills (`.devos/skills.yaml` e `.devos/skills/<nome>/SKILL.md`):**
  ```bash
  devos skills ls [--json]   # lista skills habilitadas no projeto e por agente
  devos skills sync          # sincroniza symlinks em .agents/skills/
  ```

### 4.1. Múltiplos Workspaces / Tracker Remoto por Projeto

Você pode apontar cada repositório para uma instância ou workspace diferente no tracker remoto sem precisar reconfigurar `~/.plane_api` toda hora:

```toml
# .devos/config.toml
[tracker]
provider = "plane"
base_url = "https://api.plane.so"   # ou https://plane.outra-org.com
workspace = "cliente-x"
project = "APP"

[docs]
provider = "repo-markdown"          # ou "plane-pages"
dir = "docs"
```

- **Tokens isolados por instância e workspace:** os tokens gravados por `devos tracker auth set` ficam em `secrets/plane-tokens/instances/<instance_key>/by-email/` (e `default.token` quando configurado com `--default`).
- **Fallback `--default`:** se o time não criar contas separadas por agente no tracker remoto, cadastre um único token padrão (`devos tracker auth set --default --token-stdin --check`) — agentes sem token individual usam automaticamente o token `--default` daquela instância/workspace.
- **Injeção automática em runtime:** `devos-agent-exec`, `devos run`, `devos tracker` e `devos board` exportam automaticamente `PLANE_BASE_URL`, `PLANE_WORKSPACE` e `PLANE_API_KEY` resolvidos para o projeto atual.
- **Gestão e verificação:**
  ```bash
  devos tracker auth set <agente> --email <email> --token-stdin --check
  devos tracker auth status --json
  devos tracker auth check
  devos tracker auth remove <agente>   # ou --default
  ```

---

## 5. Lições de Campo & Troubleshooting (O que aprendemos na prática)

### 5.1. Nunca rode 2 agentes editando os mesmos arquivos em paralelo
- Se `Task A` e `Task B` editam `app.routes.ts` ou o mesmo módulo do backend, rode **uma após a outra** (ou deixe a `Task B` esperar o merge da `Task A`).
- **Sinal saudável:** um bom agente avisa `Blocked` quando percebe que a dependência ainda não está na `main`. Nesse caso, estacione a task em `Ready for Sprint` e remova a worktree. Quando retomar, o `devos-worktree` reseta automaticamente branches vazias para a `main` atual.

### 5.2. Agente "parece parado" no `devos wait`?
- Use sempre **`devos wait <terminal> --issue <ID> --timeout 480 --auto-fallback`** (ele detecta fim do turno, mudança de estado no Plane e falta de créditos).
- Se der timeout, espreite antes de matar:
  ```bash
  devos read <terminal> --lines 25
  git -C ../.worktrees/<repo>/<ID> status --short
  git -C ../.worktrees/<repo>/<ID> log -2 --oneline
  ```
- Muitas vezes o agente já está rodando testes ou editando o último arquivo. Se precisar dar um empurrão sem entrar no terminal, use `devos send <terminal> "<instrução curta>"`.

### 5.3. Conflito de porta em testes E2E (Playwright)
- Se você subiu a aplicação com `docker compose up -d` na porta `4200`, o Playwright (`ng serve` na porta `4200`) vai acusar porta ocupada.
- **Solução:** rode `docker compose down` antes de rodar `npm run e2e` localmente, e suba novamente com `docker compose up -d --build` para a validação ao vivo.

### 5.4. Leitura fresca do card (`devos tracker issue` / cache do `planecli`)
- Para consultar o card pelo contrato unificado do `devos`, use `devos tracker issue <ID> [--json]` ou `devos board [--state <ESTADO>]` (o adapter já consulta o Plane com `--no-cache`).
- Ao usar `planecli` diretamente para mutações (`wi update`, `wi comment`, `cycle add-item`), prefira sempre `--no-cache` nas leituras manuais (`planecli --no-cache wi show <ID>`).

### 5.5. Memória fragmentada entre worktrees (`ai-memory`)
- Como cada worktree fica em `../.worktrees/<repo>/<ISSUE-ID>`, sem o arquivo `.ai-memory.toml` o harness pode indexar memórias sob o nome `<ISSUE-ID>` em vez do nome do projeto.
- **Solução:** o `devos init` já cria `.ai-memory.toml` automaticamente com `project = "<repo-slug>"`; basta commitá-lo na `main`.

### 5.6. Checando a saúde geral do ambiente em 1 comando
```bash
devos doctor                # diagnóstico unificado (ferramentas, .devos/, triggers, tokens, skills, Plane remoto)
devos doctor --sandbox      # inclui verificação do sandbox Docker local (plane/)
devos runtime               # runtime detectado (herdr TUI ou hc) e contexto do projeto
devos ps                    # algum agente/pane órfão sobrando?
```
