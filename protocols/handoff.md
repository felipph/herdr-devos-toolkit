# Protocolo de Handoff e Comunicação no Herdr (`hc`)

## 1. Comunicação Curta no `hc`, Contexto Rico no Plane

- **Nunca** envie blocos gigantes de código ou relatórios longos via `hc send`.
- Escreva o detalhamento completo no comentário do **Plane** (ou em um arquivo do repo) e envie apenas o resumo + referência do card via `hc send`.

Formato recomendado de reporte para o agente pai (`$HC_PARENT_ID` ou endereço informado na task):

```bash
hc send <TARGET> "[<PAPEL>] <ISSUE-ID> -> <NOVO_ESTADO>: <resumo em 1-2 linhas>"
```

Exemplo:
```bash
hc send sm "[DEV] PROJ-14 -> QA / Review: endpoint /auth implementado e 12/12 testes passando na branch feat/PROJ-14-auth."
```

## 2. Regras de Orquestração para o Scrum Master

- Sempre lance agentes filhos com `--bg` e `--name <papel>-<issue-id>` (ex: `dev-proj-14`, `qa-proj-14`).
- Nunca use `sleep` ou loops de polling: use `hc wait --children any` ou `hc wait --children all`.
- Encerre agentes filhos quando a etapa terminar e o resultado estiver salvo no Plane: `hc kill <name> && hc rm <name>`.
- Devs e QA **não** devem lançar sub-agentes por conta própria.

## 3. Escalonamento e Fallback por Falta de Créditos (Human-in-the-Loop)

- **Falta de créditos / limite de uso / cota excedida (`out of credits`, `usage limit`, `quota exceeded`, `RESOURCE_EXHAUSTED`, `402`/`429`):**
  - Se um agente filho parar ou falhar por falta de créditos, o **Manager** (ou **SM**) deve checar com `devos check-credits <terminal>` (ou `hc read <terminal> --lines 40`) e **reativá-lo imediatamente no modelo de fallback** preservando a worktree com `devos fallback <terminal>` (ou `devos run <ISSUE-ID> --role <agente> --fallback`).
  - Só escale para `Blocked` / Humano se o fallback já tiver sido tentado (`exit 2`) ou não estiver configurado.

Quando houver ambiguidade de negócio, falta de credenciais, erro repetido (mais de 2 tentativas) ou decisão arquitetural fora do escopo:
1. Comente claramente no Plane explicando o bloqueio e as opções.
2. Mova o card para `Blocked` (ou mantenha no estado de aprovação humana).
3. Notifique o Scrum Master / Manager (se houver pai) ou aguarde o Humano no terminal.
