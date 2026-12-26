# Protocolo do Issue Tracker

O **Issue Tracker configurado no projeto** (`.devos/tracker.yaml`) é a única fonte de verdade (*Source of Truth*) para o estado do trabalho.
Todo agente deve ler o contexto do card antes de agir e registrar decisões, dúvidas e evidências nos comentários do tracker.

Para inspecionar a configuração declarativa do fluxo (provedor, estados, gates, labels e campos) e o board do projeto, use:

```bash
devos tracker show
devos board
```

{{TRACKER_STRUCTURE}}

## Comandos do Provedor Ativo

Use sempre os comandos do provedor configurado para ler estado atualizado, atualizar cards, criar sub-tasks e comentar:

{{TRACKER_COMMANDS}}

## Regras Obrigatórias de Comentário

Todo comentário postado por um agente deve começar com a tag do papel em maiúsculas (ex: `[MANAGER]`, `[PO]`, `[ARCHITECT]`, `[SM]`, `[DEV]`, `[DEV-BACKEND]`, `[DEV-FRONTEND]`, `[DEVOPS]`, `[QA]`, `[SECURITY]`).
