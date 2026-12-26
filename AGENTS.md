# AGENTS.md

Repository guide for coding agents working on **`herdr-dev-os`** (`herdr-devos-toolkit`).

## Context Pointers

- **Herdr pane, subagent orchestration & model routing (`HERDR_ENV=1`):** read [`HERDR.md`](HERDR.md) before inspecting layouts, splitting panes, selecting harness/model tiers by task complexity, starting agents (`agy`, `cursor`, etc.), prompting, reviewing, or closing panes in Herdr.
- **Product vision, principles, and phase roadmap:** read [`ROADMAP.md`](ROADMAP.md) before proposing architectural changes or planning new phases.

## Engineering Rules

- **Project-first (`.devos/`), tracker-agnostic & API-first:** all runtime commands operate via API against remote trackers/docs (Plane today; GitHub Issues and Jira/Confluence planned); `plane/` Docker Compose is strictly an optional local E2E sandbox.
- **Composable contracts & zero legacy baggage:** expose clean `--json` outputs/adapters and migrate registered projects via `install.sh` / upgrade scripts instead of carrying legacy compatibility layers indefinitely.
- **Deterministic guardrails over prompts:** enforce critical invariants (worktree isolation, workflow gates, explicit destructive confirmations) in code (`scripts/`), not only in agent prompts.
- **Cross-shell safety:** keep bash scripts compatible with macOS Bash 3.2 under `set -euo pipefail` (guard potentially empty arrays as `${ARR[@]+"${ARR[@]}"}`).
- **Verification before done:**
  - Bash syntax: `bash -n scripts/devos scripts/devos-init.sh scripts/install.sh scripts/run-agent.sh scripts/worktree.sh scripts/plane-provision-agents.sh`
  - Unit & CLI tests (Python 3.11+ with PyYAML): `python3 -m unittest discover -s tests -v`
