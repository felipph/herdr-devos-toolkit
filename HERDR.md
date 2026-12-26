# Piloting Agents in Herdr (`HERDR_ENV=1`)

Quick runbook for spawning, prompting, monitoring, and closing parallel coding agents inside Herdr TUI panes without rediscovering CLI syntax.

## Preconditions

- Confirm `HERDR_ENV=1` and capture `$HERDR_PANE_ID`, `$HERDR_TAB_ID`, `$HERDR_WORKSPACE_ID`.
- Every `herdr` control command talks to `$HERDR_SOCKET_PATH` (`~/.config/herdr/herdr.sock`); when running inside a sandboxed harness, run `herdr` commands directly (not chained with local shell commands) so only the socket call leaves the sandbox.
- Parse IDs from the JSON response (`.result.pane.pane_id`); always pass `--no-focus` when creating background panes so the user's focus stays on the pilot pane.

## Model Routing by Task Complexity

Pick the cheapest harness + model tier that fits the task; verify live slugs via `agy models` and check binary availability (`command -v cursor-agent` / `agy`) before spawning:

| Complexity | Primary Harness & Model | Alternative / Fallback | Typical Tasks |
| :--- | :--- | :--- | :--- |
| **Simple / trivial** | `agy` (`--model gemini-4-hydrogen-medium` or `gemini-4-hydrogen-high`) | — | Docs, surgical fixes, straightforward unit tests, shell wrapper edits |
| **Medium** | `cursor` (`--model grok-4.7-high`) | `agy` (`--model claude-sonnet-5-5-medium` / `claude-sonnet-5-5-high`, when quota allows) | Multi-file feature implementation with clear spec, moderate refactors |
| **Medium–hard** | `agy` (`--model gemini-4-neon-high`) | `agy` (`--model claude-sonnet-5-5-high`) | Cross-cutting logic, tricky debugging, piloting & reviewing lower-tier workers |
| **Complex / deep reasoning** | `agy` (`--model gemini-4-carbon-high`) or `agy`/`cursor` (`--model claude-opus-5-5-high`) | Switch between Carbon and Opus 5.5 if one hits quota | Architecture/RFCs, subtle security/concurrency audits, high-leverage design decisions |

- **Cross-tier review:** review code written by lower tiers (`hydrogen` / `grok-4.7`) with a stronger tier or different model family (`neon` / `sonnet` / `opus`) to maximize defect detection.
- **Quota & availability fallback:** if `cursor` is unavailable in the environment or out of credits, fall back directly to the same-tier `agy` alternative (or one tier up).

## Workflow: Spawn & Delegate Parallel Agents

1. **Check layout geometry** before splitting:
   ```bash
   herdr pane layout --pane "$HERDR_PANE_ID"
   ```
   Split a wide pane `--direction right`; split a tall sibling `--direction down` to avoid narrow columns.

2. **Create and label sibling pane(s)** in the target working directory:
   ```bash
   herdr pane split "$HERDR_PANE_ID" --direction right --cwd "$PWD" --no-focus
   # Capture .result.pane.pane_id (e.g. w1:p3)
   herdr pane rename w1:p3 worker-a
   ```
   Assign each parallel worker either **disjoint file ownership** or its own **git worktree**.

3. **Start a recognized interactive agent** in the empty shell pane (`herdr agent start` waits until the agent is `interactive_ready`):
   ```bash
   # Antigravity CLI (cheaper/fast model for delegated tasks)
   herdr agent start worker-a --kind agy --pane w1:p3 --timeout 60000 -- \
     --model gemini-4-hydrogen-high --dangerously-skip-permissions

   # Cursor CLI (when installed)
   herdr agent start worker-b --kind cursor --pane w1:p4 --timeout 60000 -- \
     --model grok-4.7-high --trust --approve-mcps -f
   ```
   Supported `--kind` values include `agy`, `cursor`, `codex`, `claude`, `gemini`, `opencode`, `kiro`, `grok`. Run `agy models` to verify current model slugs.

4. **Deliver the task and wait for completion**:
   For multi-line specs, write the brief to `/tmp/<task-brief>.md` and send a short single-line prompt (avoids macOS canonical line-length limits and shell quoting issues):
   ```bash
   herdr agent prompt worker-a "Read /tmp/worker-a-brief.md and complete every item strictly within your owned files. Validate and reply with a concise summary." --wait --timeout 300000
   ```
   Run parallel `herdr agent prompt ... --wait` calls as separate async background tasks; wait for completion notifications instead of polling in a loop.

5. **Inspect, steer, and clean up**:
   ```bash
   herdr agent list
   herdr agent get worker-a
   herdr agent read worker-a --source recent-unwrapped --lines 120
   herdr agent send-keys worker-a esc        # or ctrl+c
   herdr pane close w1:p3                    # close only panes you created
   ```

## Operational Guardrails

- **Stalled or blocked waits:** inspect `herdr agent get <name>` and `herdr agent read <name> --source recent-unwrapped --lines 120` before resending input—a timeout does not prove the prompt was missed.
- **Avoid bare `herdr`:** it opens/attaches the TUI. Use `herdr --skill` only if a subcommand changed in a newer Herdr release.
- **Keep the session intact:** close only panes spawned by your run; leave user panes and `herdr server` untouched.
- **Review and context hygiene:** always review worker diffs before accepting them; if fixes are needed, send them back to the worker, and reset (fresh pane/agent) or compact subagent sessions between cycles to avoid bloated context.
- **Worktree isolation when needed:** for parallel tasks that could touch overlapping files, isolate workers in separate git worktrees (`devos-worktree` or `git worktree add`).
