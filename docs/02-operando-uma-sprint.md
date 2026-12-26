# Tutorial 02 — Operando uma Sprint Completa (Passo a Passo Real)

Este guia reproduz exatamente o fluxo que usamos nas Sprints 1, 2 e 3 da Pokédex: **do Brainstorm até o código em produção, testes >= 90%, QA com Opus 5.5 e Retrospectiva salva na memória**.

---

## Os Dois Jeitos de Pilotar

1. **Modo Gerente (`devos manager`)**: você abre uma conversa persistente com o Engineering Manager (`claude-opus-5-5-medium`) e manda instruções em linguagem natural (*"cria a sprint 2, despacha SYS-1 e SYS-2 em paralelo"*).
2. **Modo Direto (`devos run <ID>`)**: você aciona cada fase diretamente pelo estado do card no Plane. É o melhor jeito para **aprender e calibrar** cada papel.

Abaixo está o roteiro completo no **Modo Direto** (que o `manager` e o `sm` também seguem por baixo dos panos).

---

## Fase 1 — Brainstorm → Refinamento com o PO (Opus 5.5 High)

1. Crie um card bruto na coluna `Brainstorm`:
   ```bash
   planecli wi create "Cadastro de clientes com busca e exportação CSV" \
     -p "Meu Sistema" --state "Brainstorm" --priority high \
     -d "Preciso de CRUD de clientes, busca por nome/CPF e exportação CSV. Cobertura >= 90%."
   ```
2. Acione o roteador no diretório do projeto:
   ```bash
   devos run SYS-1 --attach
   ```
   Como o card está em `Brainstorm`, o `devos` sobe automaticamente o **`po`** (`claude-opus-5-5-high`, usuário `PO Agent` no Plane).
3. **Gate Humano #1:** o PO vai analisar lacunas e postar perguntas numeradas no Plane (com recomendações!).
   - Se estiver conectado no terminal/pane, responda direto (ex: *"Aceito recomendações 1–5; pode escrever a Story e mover para Architecture"*).
   - Ou envie de fora usando o comando unificado (funciona no Herdr TUI e no `hc`):
     ```bash
     devos send po-sys-1 "Aceito as recomendações 1–5. Escreva a User Story completa e mova SYS-1 para Architecture."
     devos wait po-sys-1 --issue SYS-1 --auto-fallback
     ```
4. Quando `SYS-1` estiver em `Architecture`, encerre o agente do PO:
   ```bash
   devos kill po-sys-1
   ```

---

## Fase 2 — Arquitetura & Quebra em Sub-tasks (Opus 5.5 High)

1. Rode novamente o mesmo comando:
   ```bash
   devos run SYS-1
   devos wait architect-sys-1 --timeout 300
   ```
   Agora que `SYS-1` está em `Architecture`, o `devos` acorda automaticamente o **`architect`** (`claude-opus-5-5-high`).
2. O Arquiteto vai:
   - Ler a codebase real + memória do projeto (`ai-memory`) + playbooks ativos do projeto (`.devos/playbooks/`).
   - Escrever e publicar o **RFC + Mapa de Classes** nos comentários de `SYS-1` e via `DocsAdapter` (`devos docs publish --title "RFC SYS-1" --kind rfc --issue SYS-1 --file ...`).
   - Criar as **sub-tasks técnicas** (`SYS-2`, `SYS-3`, `SYS-4`...) com arquivos alvo, contratos, testes obrigatórios e `Depende de:`.
3. **Gate Humano #2:** leia o board e as sub-tasks criadas (`devos board` ou `devos tracker issue SYS-2`), confira os RFCs (`devos docs ls --kind rfc`), ajuste prioridades se quiser e encerre o agente do Arquiteto:
   ```bash
   devos kill architect-sys-1
   ```

---

## Fase 3 — Planejando a Cycle (Sprint) e Disparando Devs em Paralelo (Grok 4.7 High)

1. Crie a Sprint no Plane e **vincule todas as stories e sub-tasks nela**:
   ```bash
   planecli cycle create "Sprint 1" -p "Meu Sistema" --start-date 2026-12-13 --end-date 2026-12-27
   for id in SYS-1 SYS-2 SYS-3 SYS-4; do
     planecli cycle add-item "Sprint 1" "$id" -p "Meu Sistema"
   done
   ```
2. **Regra de ouro do paralelismo:** só dispare em paralelo tasks que **não dependem uma da outra** e **não editam os mesmos arquivos** (ex: uma task de `backend/` + uma task de `frontend/`).
3. Mova as tasks da onda atual para `In Progress` e dispare os especialistas:
   ```bash
   planecli wi update SYS-2 --state "In Progress"
   planecli wi update SYS-3 --state "In Progress"

   devos run SYS-2 --role dev-backend
   devos run SYS-3 --role dev-frontend
   ```
   O `devos` cria automaticamente uma **git worktree isolada** para cada card em `../.worktrees/<repo>/<ID>` (branch `feat/<ID>-task`) e inicia cada agente em `grok-4.7-high` com sua própria identidade no Plane.
4. Acompanhe o progresso sem atrapalhar (funciona no Herdr TUI nativo e no `hc`):
   ```bash
   devos ps                                  # vê todos os agentes ativos (suporta --json)
   devos read dev-backend-sys-2 --lines 30   # espreita a saída sem anexar
   devos wait dev-backend-sys-2 --issue SYS-2 --timeout 480 --auto-fallback
   ```

---

## Fase 4 — Revisão de QA com Modelo "Cabeçudo" (Opus 5.5 High)

Quando o Dev terminar, ele commita na worktree, posta as evidências de teste no Plane e move o card para **`QA / Review`**.

1. Encerre o agente do Dev e acione o QA na **mesma worktree**:
   ```bash
   devos kill dev-backend-sys-2
   devos run SYS-2
   devos wait qa-sys-2 --issue SYS-2 --timeout 360 --auto-fallback
   ```
   Como `SYS-2` está em `QA / Review`, o `devos` sobe o **`qa` (`claude-opus-5-5-high`)** — uma família de modelo diferente da que escreveu o código, o que aumenta drasticamente a captura de bugs sutis e desvios de contrato.

2. **Se o QA APROVAR (`Ready to Merge`) — Gate Humano #3:**
   Revise o diff se quiser, faça o merge na `main`, limpe a worktree e marque `Done`:
   ```bash
   devos kill qa-sys-2
   git merge --no-ff feat/SYS-2-task -m "merge: SYS-2 <resumo>"
   devos-worktree remove . SYS-2
   git branch -d feat/SYS-2-task
   planecli wi update SYS-2 --state "Done"
   ```
   > **Guarda de segurança:** depois que o card está em `Done` (ou em qualquer gate humano como `Blocked`/`Ready to Merge`), o `devos run` bloqueia despachos acidentais inclusive com `--role` — use `--force` apenas se quiser sobrescrever intencionalmente.

3. **Se o QA REPROVAR (`In Progress`):**
   - Encerre o QA (`devos kill qa-sys-2`).
   - Se a `main` avançou enquanto o dev trabalhava, atualize a worktree antes de relançar:
     ```bash
     git -C ../.worktrees/meu-sistema/SYS-2 merge --no-edit main
     ```
   - Relance o mesmo especialista (`devos run SYS-2 --role dev-backend`) — ele vai ler o comentário `[QA]` no Plane e corrigir os pontos exatos.
   - **Escalonamento:** se reprovar uma 2ª vez ou travar num bug difícil, acione com modelo mais forte via `DEVOS_MODEL`:
     ```bash
     DEVOS_MODEL=claude-opus-5-5-high devos run SYS-2 --role dev-backend
     ```

---

## Fase 5 — Retrospectiva da Sprint, `devos docs` e `ai-memory`

Ao concluir todas as entregas da Sprint, peça ao `manager` (`devos manager`) para conduzir a retrospectiva lendo os comentários `[QA]` e `[DEV-*]` dos cards concluídos, consolidar *Keep / Problems / Ações*, publicar formalmente via `DocsAdapter`:

```bash
devos docs publish --title "Retrospectiva Sprint 1" --kind retro --file retro-sprint-1.md
devos docs ls --kind retro
```

E salvar os aprendizados técnicos no `ai-memory` (em `retros/sprint-1.md`).

---

**Próximo passo:** [Tutorial 03 — Customizando Modelos, Agentes e Dicas de Campo](03-modelos-agentes-e-troubleshoot.md).
