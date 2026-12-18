# Protocolo do Plane (`planecli`)

O **Plane** é a única fonte de verdade (*Source of Truth*) para o estado do trabalho.
Todo agente deve ler o contexto do card antes de agir e registrar decisões, dúvidas e evidências nos comentários do Plane.

{{PLANE_STRUCTURE}}

## Comandos `planecli` Mais Usados

Sempre prefira `--no-cache` quando precisar de estado recém-atualizado por outro agente.

```bash
# Ler um card completo (descrição + comentários)
planecli --no-cache wi show <ISSUE-ID>
planecli --no-cache wi show <ISSUE-ID> --json

# Listar cards por estado
planecli --no-cache wi ls -p "<PROJECT>" --state "<ESTADO>"

# Atualizar estado ou descrição
planecli wi update <ISSUE-ID> --state "<ESTADO>"
planecli wi update <ISSUE-ID> -d "Nova descrição..."

# Criar sub-task vinculada a uma Story pai
planecli wi create "Título da sub-task" -p "<PROJECT>" --parent <PARENT-ID> --state "<ESTADO>" --priority medium -d "Descrição técnica..."

# Comentar no card (use sempre prefixo com seu papel)
planecli comment create <ISSUE-ID> --body "[DEV] Resumo do que foi feito..."

# Cycles / Sprints (quando habilitado em .devos/plane.yaml)
planecli cycle ls -p "<PROJECT>"
planecli cycle create "Sprint 1" -p "<PROJECT>" --start-date YYYY-MM-DD --end-date YYYY-MM-DD
planecli cycle add-item "Sprint 1" <ISSUE-ID> -p "<PROJECT>"
```

## Regras Obrigatórias de Comentário

Todo comentário postado por um agente deve começar com a tag do papel em maiúsculas (ex: `[MANAGER]`, `[PO]`, `[ARCHITECT]`, `[SM]`, `[DEV]`, `[DEV-BACKEND]`, `[DEV-FRONTEND]`, `[DEVOPS]`, `[QA]`, `[SECURITY]`).
