# Template baseline — Claude Code instructions

This file is the template-provided baseline for Claude Code.
Project-specific instructions go in `./CLAUDE.md` at the repo root.

Portable baseline (commands, code conventions, testing, security, git workflow)
lives in `../AGENTS.md` — read that first. Project-specific overview lives in
the repo root `README.md` — read it on demand, it is not auto-loaded.

---

## Where things are

| Concern | Entry point |
|---|---|
| Portable agent baseline | `../AGENTS.md` (read first) |
| Package source | `src/your_project_name/` — `cli.py` is the entry point |
| Tests | `tests/` (mirrors `src/`) |
| Gate | `make check` (see `Makefile`) |
| Standalone scripts | `scripts/` (not part of the installed package) |
| Long-lived service deploy (optional) | `docs/EC2_DEPLOY.md` |

Claude Code config under `.claude/`: `agents/`, `commands/`, `rules/`,
`skills/`, `settings.json`. **Do not maintain a file list here — it goes
stale.** To discover what exists, read each file's frontmatter
`description`:
`head -5 .claude/{agents,commands,rules}/*.md .claude/skills/*/SKILL.md`.

---

## Subagent delegation policy (token economy)

The main loop keeps design decisions and delegates mechanical work. Each
agent pins the cheapest model that does its job well:

| Task                                   | Agent           | Model  |
| -------------------------------------- | --------------- | ------ |
| "Where is X" lookups, read-only search | `explorer`      | haiku  |
| Run tests/lint, summarize pass/fail    | `test-runner`   | haiku  |
| Implement an agreed spec + tests       | `implementer`   | sonnet |
| Data diagnostics under `data/`         | `data-analyst`  | sonnet |
| Pre-PR review, design second opinion   | `code-reviewer` | opus   |
| Verify one claim/finding adversarially | `verifier`      | opus   |

Notes:

- The built-in `Explore` / `Plan` agents inherit the session model — for
  cheap lookups prefer the custom `explorer` (pinned to haiku).
- `code-reviewer` reviews a whole diff broadly; `verifier` judges a single
  claim (CONFIRMED / PLAUSIBLE / REFUTED). Feed verifier one finding at a
  time, ideally in parallel across findings.

### Loop and graph vocabulary

Shared terms for how work is orchestrated here, each with the mechanism
that implements it:

- **loop** — produce → check → correct → repeat, inside one node, until a
  machine-evaluable check passes (`make check` exit 0, never "looks good").
  Here: `/implement` — the `implementer` agent, then the task's Done-when
  command lines and `make check` by script, until every line exits 0.
  The `/pr-review` fix loop wraps that in a model review, capped at 10
  rounds because a reviewer's verdict is not machine-evaluable; it
  normally ends earlier, when the Fix bucket is empty, repeats included.
- **gate** — a verdict that decides what runs next. `make check` locally,
  CI + branch protection + `/land` for the merge.
- **worker** — one unit of work, one lens, its own context: the agents in
  the table above (`/pr-review`'s reviewer is `code-reviewer`; its check
  on No action findings is `verifier`, one finding per call) and the
  fresh reviewer behind `/code-review`.
- **splitter** — cuts the work. The human's `Done when` in `/start-task`
  (what counts as done); `/pr-review`'s lane pass (how far a change can
  blast: `contained` / `wide` / `irreversible`).
- **code node** — merge / dedupe / rank done by plain code, no model.
  None here yet: each reviewer dedupes model-side, and `/pr-review`'s
  cross-round repeat check is the manual stand-in. `/code-review ultra`
  is the ready-made multi-agent graph and the costliest review: ask the
  user before launching it — and before building one of your own.
- **correction edge** — short return path, this run only: a failed check
  sends the *unit* back to the producer (fix loop round N → N+1).
- **learning edge** — long return path, every later run: an accepted
  finding becomes a constraint (`/pr-review`'s candidate-constraints
  step → `/new-rule`, a test, an agent's lens). The human picks; nothing
  is written for them.

---

## Quick Start with Claude

After `make requirements` (or `pip install -e ".[dev,claude,jira]"`) and
setting `ANTHROPIC_API_KEY` in `.env`:

```bash
your_project_name ask "summarise prompt caching in one sentence"
your_project_name chat                 # interactive REPL
python examples/simple_chat.py         # runnable example
```

Slash commands (run inside Claude Code):

- `/init-from-template <name>` — first-run checklist: adapt the template
  to this project before the first feature task (see
  `docs/TEMPLATE_INIT.md`)
- `/llm-test` — verify Claude API connectivity
- `/add-tool <name>` — scaffold a new ToolDefinition + handler + test
- `/new-rule <name>` — create a path-scoped rule under `.claude/rules/`
- `/start-task <name>` — cut a `claude/<name>` branch and declare scope
- `/implement [--rounds <n>]` — drive the task from its Done-when lines:
  the `implementer` agent works, the Done-when commands and `make check`
  run by script, failures go back to the agent, until every command line
  is green (default 5 rounds; never commits or pushes)
- `/finish-task [--no-fix]` — run checks, push, open a PR, and start
  `/pr-review` while CI runs in the background
- `/pr-review [level] [--no-fix] [...]` — review this branch's open PR
  with the `code-reviewer` agent at `low` unless a level is given
  (`ultra`: the cloud `/code-review`); fixes what a revert can undo,
  re-reviews (max 10 reviews), and pushes; asks you only about what a
  revert cannot undo (flags: see the command file)
- `/land [<pr>...]` — merge PR(s), retarget stacked children, sync main, and clean up
- `/next [<task>]` — after `/clear`: read the handoff from memory, check it
  against the repo, list open manual steps, and `/start-task` the next
  task in the plan (typing just "next" does the same)
- `/template-sync [--check | --init]` — review what the upstream template
  changed since this project's baseline, port the changes the human
  picks, advance the baseline (see `docs/TEMPLATE_SYNC.md`); a
  `SessionStart` hook plus `/start-task` and `/land` print a one-line
  drift notice when the template has moved
- `/debug <traceback>` — diagnose and fix a Python error systematically
- `/add-example <name>` — scaffold a runnable script under `examples/`
- `/worktree` — show commands to spin up an isolated git worktree
- `/new-clone <suffix> [session]` — dedicated clone for a long-lived tmux
  session booted from a `~/.config/tmux-projects` launcher (worktrees get
  removed after merge; a clone does not). Implemented as the action skill
  `skills/new-clone/SKILL.md`; it clones the repo, links `data/` (when
  gitignored as a whole), runs `make venv` and edits
  `~/.config/tmux-projects`, so use it only on explicit request
- `/jira <subcommand>` — optional Jira ↔ GitHub workflow (issue = branch = PR);
  see `docs/JIRA_GITHUB_WORKFLOW.md`
- `/daily-report [--date YYYY-MM-DD]` — list Jira tickets completed on a day

Skills (reference docs — mention by name to load):

- `claude-sdk` — ClaudeClient patterns: caching, streaming, tool use, multi-turn
- `python-testing` — pytest conventions and mock patterns
- `agentic-engineering` — agent loops, tool use, subagents, structured output
- `eval-harness` — testing LLM outputs: deterministic checks, LLM-as-judge, golden set
- `codebase-onboarding` — map of this template, which files to read first
- `error-handling` — Python error-handling conventions
- `api-design` — REST API design
- `fastapi-patterns` — FastAPI + Pydantic + ClaudeClient patterns
