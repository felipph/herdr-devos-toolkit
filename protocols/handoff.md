# Protocolo de Handoff e Comunicação no Herdr (`devos` / `herdr` / `hc`)

Este protocolo funciona tanto no **Herdr TUI (`herdr`)** quanto no **Herdr GUI (`hc` + `herdr-app`)** usando os comandos unificados do `devos`.

## 1. Comunicação Curta no Terminal, Contexto Rico no Tracker

- **Nunca** envie blocos gigantes de código ou relatórios longos via `devos send`.
- Escreva o detalhamento completo no comentário do **issue tracker** (ou em um arquivo do repo) e envie apenas o resumo + referência do card via `devos send`.

Formato recomendado de reporte para o agente pai (`$DEVOS_PARENT_PANE` / `$HC_PARENT_ID` ou alvo informado na task):

```bash
devos send <TARGET> "[<PAPEL>] <ISSUE-ID> -> <NOVO_ESTADO>: <resumo em 1-2 linhas>"
```

Exemplo:
```bash
devos send sm "[DEV] PROJ-14 -> QA / Review: endpoint /auth implementado e 12/12 testes passando na branch feat/PROJ-14-auth."
```

## 2. Regras de Orquestração para Manager / Scrum Master

- Despache especialistas preferencialmente via `devos run <ISSUE-ID>` ou `devos run <ISSUE-ID> --role <agente>` (funciona no Herdr TUI e no `hc`, respeitando `.devos/agents/`, `.devos/tracker.yaml` e `.devos/skills.yaml` do projeto).
- Liste agentes ativos com `devos ps`, leia a saída com `devos read <nome> --lines 40` e aguarde conclusão com `devos wait <nome> --issue <ID> --auto-fallback` (nunca use `sleep` em loop).
- Encerre agentes filhos quando a etapa terminar e o resultado estiver salvo no tracker: `devos kill <name>`.
- Devs e QA **não** devem lançar sub-agentes por conta própria.

## 3. Escalonamento e Fallback por Falta de Créditos (Human-in-the-Loop)

- **Falta de créditos / limite de uso / cota excedida (`out of credits`, `usage limit`, `quota exceeded`, `RESOURCE_EXHAUSTED`, `402`/`429`):**
  - Se um agente filho parar ou falhar por falta de créditos, o **Manager** (ou **SM**) deve checar com `devos check-credits <terminal>` (ou `devos read <terminal> --lines 40`) e **reativá-lo imediatamente no modelo de fallback** preservando a worktree com `devos fallback <terminal>` (ou `devos run <ISSUE-ID> --role <agente> --fallback`).
  - Só escale para `Blocked` / Humano se o fallback já tiver sido tentado (`exit 2`) ou não estiver configurado.

Quando houver ambiguidade de negócio, falta de credenciais, erro repetido (mais de 2 tentativas) ou decisão arquitetural fora do escopo:
1. Comente claramente no tracker explicando o bloqueio e as opções.
2. Mova o card para o estado de bloqueio definido em `.devos/tracker.yaml` (padrão `Blocked`).
3. Notifique o Scrum Master / Manager (se houver pai) via `devos send` ou aguarde o Humano no terminal.
