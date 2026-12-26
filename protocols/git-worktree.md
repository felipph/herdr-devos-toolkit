# Protocolo de Git Worktree

Para permitir múltiplos Devs trabalhando em paralelo sem conflitos no mesmo repositório, **nenhum agente edita código diretamente na branch principal (`main`/`master`)**.

## 1. Convenção de Branch e Worktree

- **Branch:** `feat/<ISSUE-ID>-<slug>` (ou `fix/<ISSUE-ID>-<slug>` para bugs)
- **Pasta da worktree:** criada pelo helper `worktree.sh` fora do diretório do repo principal:
  `<parent-do-repo>/.worktrees/<nome-do-repo>/<ISSUE-ID>`

## 2. Helper `worktree.sh`

O **Scrum Master** (ou o comando `devos`) cria a worktree antes de subir o agente `dev`:

```bash
# Criar worktree para uma issue (a partir da branch base atualizada)
devos-worktree create <REPO_PATH> <ISSUE-ID> [slug] [base-branch]

# Listar worktrees ativas
devos-worktree ls <REPO_PATH>

# Remover worktree após merge (Done)
devos-worktree remove <REPO_PATH> <ISSUE-ID>
```

## 3. Regras para Devs e QA

1. **Dev** trabalha exclusivamente dentro do `--cwd` da sua worktree.
2. Commits devem referenciar o ID da issue: `feat(PROJ-12): descrição curta`.
3. Antes de mover para `QA / Review`, o Dev deve garantir:
   - `git status` limpo (tudo commitado na branch da task)
   - Testes e lint do projeto executados e passando (registrar output resumido no tracker)
4. **QA** revisa o diff contra a branch base (`git diff <base>...HEAD`) e roda os testes na mesma worktree (sem alterar código de produção, a menos que instruído).
5. **Merge** na branch principal é feito pelo **Humano** no Gate #3 (`Ready to Merge` -> `Done`), nesta fase Human-in-the-Loop.
