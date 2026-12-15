# Tutorial 03 — Customizando Modelos, Agentes, Playbooks e Dicas de Campo

Este guia reúne como evoluir o **`herdr-dev-os`** para novos cenários e as principais lições aprendidas operando 3 Sprints completas na prática.

---

## 1. Controlando Modelos de IA (Custo vs. Inteligência)

Você tem **3 níveis de controle** (em ordem de precedência no `run-agent.sh`):

### Nível 1 — Override pontual para 1 execução (envvar)
```bash
DEVOS_MODEL=claude-opus-5-5-high devos run SYS-12 --role dev-backend
```

### Nível 2 — Override por projeto (`.devos.toml` no repositório alvo)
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

### Nível 3 — Padrão global por agente (`agents/<nome>.yaml`) com Fallback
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

## 2. Criando um Novo Agente Especialista

Quer adicionar, por exemplo, um `dev-mobile` ou `data-engineer`?

1. Crie `agents/dev-mobile.yaml` copiando `agents/dev-frontend.yaml` e ajustando `name`, `description`, `plane.user` e `prompt`.
2. Recarregue os templates e provisione o usuário dele no Plane:
   ```bash
   devos agents reload
   devos plane sync-agents
   ```
3. Ele já aparece em `devos agents ls`, `hc templates` e já tem usuário + token próprios em todos os projetos do Plane!

---

## 3. Adicionando Playbooks de Outras Stacks

Os playbooks ficam em `playbooks/` (já temos [java-spring.md](file:///home/felipph/Projects/herdr-dev-os/playbooks/java-spring.md) e [angular.md](file:///home/felipph/Projects/herdr-dev-os/playbooks/angular.md)).
Para outra stack (ex: Python/FastAPI, Go, React/Next.js):
1. Crie `playbooks/python-fastapi.md` definindo layout de pacotes, direção de dependências, anti-over-engineering e meta de cobertura.
2. Referencie o playbook no `docs/architecture.md` do projeto alvo — o Arquiteto, os Devs e o QA passam a cobrar automaticamente.

---

## 4. Lições de Campo & Troubleshooting (O que aprendemos na prática)

### 4.1. Nunca rode 2 agentes editando os mesmos arquivos em paralelo
- Se `Task A` e `Task B` editam `app.routes.ts` ou o mesmo módulo do backend, rode **uma após a outra** (ou deixe a `Task B` esperar o merge da `Task A`).
- **Sinal saudável:** um bom agente avisa `Blocked` quando percebe que a dependência ainda não está na `main`. Nesse caso, estacione a task em `Ready for Sprint` e remova a worktree. Quando retomar, o `devos-worktree` reseta automaticamente branches vazias para a `main` atual.

### 4.2. Agente "parece parado" no `devos wait`?
- Use sempre **`devos wait <terminal> --issue <ID> --timeout 480`** (ele detecta tanto o fim do turno quanto a mudança de estado no Plane).
- Se der timeout, espreite antes de matar:
  ```bash
  hc read <terminal> --lines 25
  git -C ../.worktrees/<repo>/<ID> status --short
  git -C ../.worktrees/<repo>/<ID> log -2 --oneline
  ```
- Muitas vezes o agente já está rodando `mvn test` ou editando o último spec. Se precisar dar um empurrão sem entrar no terminal, use `hc send <terminal> "<instrução curta>"`.

### 4.3. Conflito de porta em testes E2E (Playwright)
- Se você subiu a aplicação com `docker compose up -d` na porta `4200`, o Playwright (`ng serve` na porta `4200`) vai acusar porta ocupada.
- **Solução:** rode `docker compose down` antes de rodar `npm run e2e` localmente, e suba novamente com `docker compose up -d --build` para a validação ao vivo.

### 4.4. Cache do `planecli`
- Logo após outro agente atualizar um card, use sempre `planecli --no-cache wi show <ID>` ou `planecli --no-cache wi ls -p "<PROJETO>"` para garantir leitura fresca do servidor.

### 4.5. Memória fragmentada entre worktrees (`ai-memory`)
- Como cada worktree fica em `../.worktrees/<repo>/<ISSUE-ID>`, sem o arquivo `.ai-memory.toml` o harness pode indexar memórias sob o nome `<ISSUE-ID>` em vez do nome do projeto.
- **Solução obrigatória:** commite `project = "<nome-do-projeto>"` em `.ai-memory.toml` na raiz da `main` logo no setup inicial.

### 4.6. Checando a saúde geral do ambiente em 10 segundos
```bash
devos plane status          # containers do Plane de pé?
planecli whoami             # CLI autenticado?
devos agents ls             # agentes YAML + modelos + tokens [ok]?
devos memory status         # servidor ai-memory saudável?
hc ls --table               # algum terminal órfão sobrando?
```
