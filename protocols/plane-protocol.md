# Protocolo do Plane (`planecli`)

O **Plane** é a única fonte de verdade (*Source of Truth*) para o estado do trabalho.
Todo agente deve ler o contexto do card antes de agir e registrar decisões, dúvidas e evidências nos comentários do Plane.

## 1. Máquina de Estados (Colunas Oficiais)

| Estado | Grupo | Dono / Atuação | Gate Humano? |
| :--- | :--- | :--- | :--- |
| `Brainstorm` | `backlog` | Humano cria a ideia bruta | Entrada |
| `Refinement (PO)` | `backlog` | **PO** analisa, pergunta e escreve a Story | Sim — Humano aprova e move para `Architecture` |
| `Architecture` | `unstarted` | **Arquiteto** escreve RFC e cria sub-tasks | Sim — Humano aprova e move para `Ready for Sprint` |
| `Ready for Sprint` | `unstarted` | **SM** puxa para a Cycle/Sprint e despacha | Opcional |
| `In Progress` | `started` | **Dev** implementa em git worktree isolada | Não |
| `QA / Review` | `started` | **QA** valida critérios de aceite + diff + testes | Não |
| `Blocked` | `started` | Qualquer papel trava aqui e escala pro SM/Humano | Sim |
| `Ready to Merge` | `started` | Aprovado pelo QA, aguardando merge humano | Sim — Humano revisa e mergeia |
| `Done` | `completed` | Mergeado na branch principal e worktree limpa | Fim |

## 2. Comandos `planecli` Mais Usados

Sempre prefira `--no-cache` quando precisar de estado recém-atualizado por outro agente.

```bash
# Ler um card completo (descrição + comentários)
planecli --no-cache wi show <ISSUE-ID>
planecli --no-cache wi show <ISSUE-ID> --json

# Listar cards por estado
planecli --no-cache wi ls -p "<PROJECT>" --state "Brainstorm"
planecli --no-cache wi ls -p "<PROJECT>" --state "Ready for Sprint"

# Atualizar estado ou descrição
planecli wi update <ISSUE-ID> --state "QA / Review"
planecli wi update <ISSUE-ID> -d "Nova descrição..."

# Criar sub-task vinculada a uma Story pai
planecli wi create "Título da sub-task" -p "<PROJECT>" --parent <PARENT-ID> --state "Ready for Sprint" --priority medium -d "Descrição técnica..."

# Comentar no card (use sempre prefixo com seu papel)
planecli comment create <ISSUE-ID> --body "[DEV] Resumo do que foi feito..."

# Cycles / Sprints
planecli cycle ls -p "<PROJECT>"
planecli cycle create "Sprint 1" -p "<PROJECT>" --start-date YYYY-MM-DD --end-date YYYY-MM-DD
planecli cycle add-item "Sprint 1" <ISSUE-ID> -p "<PROJECT>"
```

## 3. Regras Obrigatórias de Comentário

Todo comentário postado por um agente deve começar com a tag do papel:
`[MANAGER]`, `[PO]`, `[ARCHITECT]`, `[SM]`, `[DEV]`, `[DEV-BACKEND]`, `[DEV-FRONTEND]`, `[DEVOPS]`, `[QA]`, `[SECURITY]`.

Use o formato compacto de handoff:
```text
[<PAPEL>] <ISSUE-ID>
Branch: <branch> @ <sha>   Modelo: <$DEVOS_AGENT_MODEL>
Mudanças: <resumo objetivo por camada/módulo>
Checks: <comandos e resultado resumido>
Próximo: <estado/papel seguinte ou bloqueio>
```
