# your_project_name

A template repository for Python-based data science projects, designed for
development with **Claude Code**.

This template assumes **Python 3.12 or later**.

After creating a new project from this template ("Use this template"), rename
the placeholder in one shot:

```bash
./scripts/rename_project.sh my_new_project
```

Then, before starting your first feature, walk through
[docs/TEMPLATE_INIT.md](docs/TEMPLATE_INIT.md) (or run `/init-from-template`
in Claude Code) to prune the scaffolding this project doesn't need and
re-anchor the docs. Later, `/template-sync` (or
[docs/TEMPLATE_SYNC.md](docs/TEMPLATE_SYNC.md) by hand) pulls down the
template changes worth having; a session-start hook says when there are
any.

---

## Getting started

### 1. uv (recommended)

[uv](https://docs.astral.sh/uv/) is a fast Python package manager:

```bash
pip install uv          # or: brew install uv
uv pip install -e ".[dev,claude,jira]"

# Heavier data-science extras (notebook/viz/docs/cloud), if this project
# needs them:
# uv pip install -e ".[dev,claude,jira,notebook,viz,docs,cloud]"
```

### 2. pip / venv

```bash
make venv            # this checkout's own .venv with the canonical extras (needs python3.12
                     # or VENV_PYTHON=/path/to/python); every make target then uses it
                     # without activation
make which_src       # shows the interpreter and the src/ make resolves
```

Or by hand (then activate it: without the marker `make venv` writes,
`make` keeps using whatever `python` is on PATH):

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -e ".[dev,claude,jira]"

# Heavier data-science extras (notebook/viz/docs/cloud), if this project
# needs them:
# pip install -e ".[dev,claude,jira,notebook,viz,docs,cloud]"
```

### 3. Conda

```bash
conda env create -f environment.yml
conda activate your_project_name
pip install -e ".[dev,claude,jira]"
```

### 4. Docker

```bash
docker build -t your_project_name:dev .
docker run --rm -it -v "$(pwd):/app" your_project_name:dev bash
```

### 5. Environment variables

```bash
cp env.example .env
# ANTHROPIC_API_KEY is only needed for the LLM layer (llm.py, ask/chat,
# examples/) — fill it in if this project uses it, otherwise leave it unset.
```

### 6. Pre-commit hooks (optional)

```bash
pre-commit install
```

### 7. Git branch guard hooks (recommended)

Wire the repo-local hooks in `.githooks/` so direct commits and pushes
to `main`/`master` are blocked locally:

```bash
make hooks
```

`.githooks/` owns commit time: it holds branch guards only, and the
pre-commit framework's hooks (`.pre-commit-config.yaml`) run on demand
through `make precommit`, not on `git commit`. `make check` is the gate.

---

## Common commands

```bash
make requirements   # Install project in editable mode with the canonical extras (dev,claude,jira)
make requirements-all  # ...plus the heavier data-science extras (notebook,viz,docs,cloud)
make venv           # Create this checkout's own .venv (canonical extras); make targets use it without activation
make which_src      # Show which interpreter and src/ make resolves (should be this checkout's)
make check          # Lint (ruff) + type check (mypy) + tests (pytest)
make lint           # Run ruff check over src/ and tests/
make format         # Format with ruff
make typecheck      # Run mypy on src/
make test           # Run pytest
make data           # Run the data pipeline
make precommit      # Run pre-commit hooks over all files (on demand; they do not run on git commit)
make activate       # Print the conda activate command
```

After installing the package, the CLI is available:

```bash
your_project_name hello
your_project_name hello Alice

# Talk to Claude (requires ANTHROPIC_API_KEY)
your_project_name ask "what is prompt caching?"
your_project_name chat        # interactive REPL
```

Runnable examples live in [`examples/`](examples/README.md):

```bash
python examples/simple_chat.py            # cached system prompt + token usage
python examples/agent_loop.py             # tool use loop
python examples/structured_extraction.py  # JSON → Pydantic
```

Slash commands available inside Claude Code (the full list, with the
reference skills, is in `.claude/CLAUDE.md`):

- `/start-task <name>` → `/implement` → `/finish-task` → `/pr-review` →
  `/land` — the task lifecycle, from branch to merge; see "Task workflow
  at a glance"
- `/next` — after `/clear`, resume from the handoff in memory and start
  the next task in the plan
- `/template-sync` — review and port what the upstream template changed
- `/llm-test` — verify the Claude API works end-to-end
- `/add-tool <name>` — scaffold a new `ToolDefinition`
- `/new-rule <name>` — add a new path-scoped rule
- `/new-clone <suffix> [session]` — dedicated clone (own `.venv`; `data/`
  shared via symlink once the project gitignores it as a whole) for a
  long-lived tmux session; optional, for `~/.config/tmux-projects` launchers

---

## Project structure

```
├── AGENTS.md              ← Shared instructions for every AI coding agent
├── CLAUDE.md              ← Claude Code specifics (reads AGENTS.md via @AGENTS.md)
├── Makefile               ← Common workflow commands
├── README.md
├── pyproject.toml         ← Dependencies and tool configuration (single source of truth)
├── requirements.txt       ← Convenience wrapper (installs dev extras via pyproject.toml)
├── environment.yml        ← Conda environment definition
├── Dockerfile
├── env.example            ← Environment variable template
├── .pre-commit-config.yaml  ← Hooks run on demand by make precommit, not on git commit
├── .mcp.json.example      ← MCP server config to copy to .mcp.json
├── .githooks/             ← pre-commit / pre-push branch guards (make hooks)
├── .github/
│   ├── CODEOWNERS         ← Owner review required on every PR (branch protection)
│   ├── ISSUE_TEMPLATE/, pull_request_template.md, dependabot.yml
│   └── workflows/
│       ├── ci.yml         ← make check on 3.12 / 3.13 + actionlint, then an
│       │                    advisory Claude PR review (needs a secret)
│       └── deploy.yml     ← Optional EC2 deploy on merge to main (docs/EC2_DEPLOY.md)
├── .claude/
│   ├── CLAUDE.md          ← Template baseline instructions for Claude Code
│   ├── settings.json      ← Claude Code permissions and hooks
│   ├── settings.local.json.example  ← Personal overrides + sandbox block to copy
│   ├── template-sync.ini  ← Upstream-template baseline read by /template-sync
│   ├── hooks/             ← PostToolUse: ruff-format the edited file only;
│   │                        SessionStart: one-line template-drift notice
│   ├── agents/            ← Role-based subagents (haiku / sonnet / opus)
│   ├── commands/          ← Project-specific slash commands
│   ├── skills/<name>/SKILL.md  ← On-demand reference skills (+ the /new-clone action skill)
│   ├── rules/             ← Path-scoped rules loaded per file context
│   └── worktrees/         ← Gitignored: worktrees Claude Code creates per task
│
├── src/
│   └── your_project_name/
│       ├── cli.py         ← Click CLI: hello / ask / chat
│       ├── utils.py       ← Shared utility helpers
│       ├── llm.py         ← Claude API wrapper (caching, streaming, tools, multi-turn)
│       ├── schemas.py     ← Pydantic models for tool defs and structured output
│       └── data/
│           └── make_dataset.py  ← Data pipeline entry point
│
├── examples/              ← Runnable Claude API examples
│   ├── simple_chat.py
│   ├── agent_loop.py
│   └── structured_extraction.py
│
├── tests/                 ← Mirrors src/; unit tests mock anthropic.Anthropic
│   ├── test_cli.py, test_utils.py, test_llm.py, test_exceptions.py
│   ├── test_claude_hooks.py, test_make_src.py, test_repo_consistency.py
│   │                        ← Guard the harness: hooks, make venv, AGENTS.md ↔ Makefile ↔ CI
│   ├── scripts/           ← Tests for scripts/
│   └── integration/       ← Real-API smoke test, skipped by make test
│
├── scripts/               ← Standalone CLI scripts (not part of the installable package)
│   ├── jira_task.py       ← Optional Jira <-> GitHub workflow: issue = branch = PR
│   ├── daily_report.py    ← Lists Jira tickets resolved on a given day
│   ├── pr_review_stats.py ← Aggregates the /pr-review run records left in PR bodies
│   ├── pr_review_steps.py ← Runs the deterministic /pr-review steps: resolve, args, tree, Done when, record
│   ├── new_clone.sh       ← Backs the /new-clone skill
│   ├── precommit_tool.sh  ← Runs ruff / mypy from this checkout's .venv for pre-commit
│   └── rename_project.sh
│
├── data/                  ← Shipped as an empty skeleton (.gitkeep only);
│   │                        contents are gitignored except .gitkeep
│   ├── raw/               ← Original immutable data
│   ├── interim/           ← Intermediate transformed data
│   ├── processed/         ← Final canonical datasets
│   └── external/          ← Third-party data
│
├── notebooks/             ← Jupyter notebooks
├── models/                ← Serialized models
├── reports/figures/       ← Generated figures
├── references/            ← Data dictionaries and manuals
├── docs/                  ← Sphinx documentation + workflow guides
│                            (TEMPLATE_INIT, TEMPLATE_SYNC, JIRA_GITHUB_WORKFLOW,
│                            EC2_DEPLOY, branch-protection)
└── deploy/                ← Optional: EC2 self-hosted-runner deploy
                              scripts (see docs/EC2_DEPLOY.md)
```

---

## Optional extras

All dependency definitions live in `pyproject.toml`.

| Extra | Contents |
|-------|----------|
| `dev` | pytest, ruff, mypy, pre-commit |
| `claude` | anthropic SDK |
| `notebook` | jupyterlab, ipykernel |
| `viz` | matplotlib, seaborn |
| `docs` | Sphinx |
| `cloud` | boto3, s3fs, aioboto3, awscli |
| `dashboard` | streamlit, fastapi, uvicorn |
| `vision` | torch, torchvision, opencv-python, pillow |
| `bigquery` | google-cloud-bigquery, db-dtypes |
| `jira` | requests, pyyaml — optional Jira ↔ GitHub workflow (`scripts/jira_task.py`, see [docs/JIRA_GITHUB_WORKFLOW.md](docs/JIRA_GITHUB_WORKFLOW.md)) |

Install any combination:

```bash
uv pip install -e .[dev,claude,notebook,viz]
```

---

## Dependency management

1. **Adding dependencies** — edit `pyproject.toml`, then reinstall:
   ```bash
   uv pip install -e ".[dev,claude,jira]"
   ```

2. **Lockfiles** — generate with uv for fully reproducible environments:
   ```bash
   uv pip compile --extra dev --extra notebook pyproject.toml -o requirements.lock
   ```

3. **Do not edit `requirements.txt` directly** — it is a thin wrapper around
   `pyproject.toml`.

---

## Task workflow at a glance

One task is one `claude/<task>` branch and one PR. The slash commands
below carry a task from scope declaration to merge; the diagram shows
where each loop closes, which gates must be green, and the dashed
*learning edge* that turns an unfixed review finding into a constraint
on the next task.

```mermaid
flowchart TD
    subgraph task["One task — one claude/task branch"]
        ST["/start-task name<br/>sync main, template-drift notice,<br/>cut branch, declare scope + Done when"]
        WORK["/implement<br/>implementer agent, one round"]
        CHECK{"Done-when commands<br/>+ make check"}
        FT["/finish-task<br/>make check, commit, push, gh pr create<br/>(Done when goes into the PR body)"]
    end

    subgraph pr["Pull request"]
        CI{"CI: checks, actionlint, web<br/>+ Claude review (advisory)"}
        subgraph loop["/pr-review fix loop — at most 10 reviews"]
            PRV["review round N<br/>code-reviewer agent reads the whole PR diff<br/>(round 1 also: lane pass, Done-when check)"]
            TRI{"triage each finding<br/>Fix is the default"}
            FIX["Fix: edit, make check,<br/>commit 'round N'"]
            NOACT["No action<br/>(reason quoted; a 'not a problem' reason<br/>goes to the verifier agent, at most 3 per round)"]
        end
        PUSH["push the fix commits once<br/>(CI reruns)"]
        ASK["Needs your decision<br/>irreversible lane, public interface,<br/>contradicts Done when, or a repeat finding"]
        LE["Candidate constraints<br/>(learning edge)"]
    end

    LAND{"/land — a human merges<br/>waits for CI; gate: branch protection"}
    MAIN[("main")]
    RULES["tests/, .claude/rules/,<br/>.claude/agents/, AGENTS.md"]

    ST --> WORK --> CHECK
    CHECK -- red --> WORK
    CHECK -- green --> FT
    FT --> CI
    FT --> PRV
    PRV --> TRI
    TRI -- Fix --> FIX
    TRI -- Ask --> ASK
    TRI -- "No action" --> NOACT
    NOACT -- "verifier: CONFIRMED or PLAUSIBLE<br/>→ triaged again" --> TRI
    FIX -- "re-review: round N+1" --> PRV
    FIX -- "round 2 changed only Markdown:<br/>re-review skipped" --> PUSH
    TRI -- "Fix bucket empty,<br/>or this was review 10" --> PUSH
    PUSH --> CI
    CI -- red --> WORK
    CI -- green --> LAND
    ASK --> LAND
    TRI -. "every finding the loop did not fix" .-> LE -.-> RULES
    RULES -. "constrains the next task" .-> ST
    LAND --> MAIN
```

How to read it (the terms are defined in `.claude/CLAUDE.md`, "Loop and
graph vocabulary"):

- **Loops** — `/implement` repeats implementer → Done-when commands +
  `make check` until every command line exits 0 (five rounds by default;
  a repeated failure or a scope overrun stops it earlier).
  `/pr-review` repeats review → triage → fix → `make check` → commit →
  re-review. Every round is a full review of the PR as it now stands,
  by the `code-reviewer` agent, not a review of the fixes alone. The cap
  of 10 reviews is a safety stop, not a target: the loop normally ends
  when the Fix bucket is empty. Two rules shorten it further — a finding
  that comes back after being fixed is moved to *Needs your decision*
  instead of being fixed again, and when round 2 changed only Markdown
  the third review is skipped, because a review of freshly written prose
  finds only new wording. The red arrows back to *implement* and the
  re-review arrow are **correction edges**: they return the same unit to
  its producer within one run.
- **Triage** — each finding lands in exactly one bucket. *Fix* is the
  default: a fix that one `git revert` undoes, with `make check` green
  and the human reading the diff before `/land`, is cheaper than a
  decision. *Ask* needs a reason you can quote: the file is in the
  `irreversible` lane, the fix changes a public interface beyond what
  the PR already changes, or it contradicts the PR's design or its
  `Done when`. *No action* is a finding the command can refute, pure
  style, or work beyond the PR's `Done when`; the reason is reported.
  A refutation is the command's own reading of the code, so up to three
  per round go to the `verifier` agent, and a `CONFIRMED` or
  `PLAUSIBLE` verdict sends the finding back through triage.
- **Gates** — `make check` locally, CI plus GitHub branch protection for
  the merge. `/finish-task` starts `/pr-review` without waiting for CI,
  because the review's gate is the local `make check`. The fix commits
  are pushed once, after the loop ends, and CI reruns on that push.
  `/land` is the human's decision to pass the merge gate; it waits for
  CI itself (`gh pr checks --watch`), so nothing in the loop merges on
  its own and nobody polls CI by hand.
- **Splitters** — the `Done when` lines declared in `/start-task` travel
  through the PR body and tell `/pr-review` what counts as done; an
  unmet line is reported as missing work, never fixed by the loop. The
  lane pass (`contained` / `wide` / `irreversible`, by blast radius)
  decides what the loop may fix on its own.
- **Learning edge** (dashed) — findings the fix loop did not resolve
  (*Needs your decision*, *fixable but not applied*, *skipped*) become
  *candidate constraints*, each phrased as a check with a target: a
  test, a path-scoped rule, an agent's lens, or an `AGENTS.md` line. The
  human picks which to write (`/new-rule <name>`, or the named test);
  the next `/start-task` begins under that constraint.
- **Records** — every `/pr-review` run but `ultra` appends one HTML
  comment to the PR body (`<!-- pr-review: … -->`: date, level, mode,
  rounds, the findings / Fix / Ask / No-action counts, how many
  No-action items the verifier checked and overturned, and the head
  SHA). It does not render; `scripts/pr_review_stats.py` reads the
  comments back through `gh pr list` and prints the per-run table and
  totals, so how many rounds a PR takes is measured, not remembered.
  The record and the command's other deterministic steps (resolving
  the PR, parsing the flags, checking the tree, typing the Done-when
  lines) run through `scripts/pr_review_steps.py`, one JSON object
  each; the model reads the result instead of applying the rules.
- **Modes** — `/pr-review --no-fix` (or `/finish-task --no-fix`) runs
  the lane pass, the Done-when check, one review, and the triage without
  editing, committing, or pushing a file; its writes are the run record
  above and, in an autonomous run, the report comment. `/pr-review
  ultra` hands the PR number to the cloud
  `/code-review` and reports later, so it implies `--no-fix`.
- **Milestones** — `/start-task` and `/land` run the template-drift
  check and print one line when the upstream template has moved
  (`/template-sync` is its own task). After the merge, `/land` cleans up
  the branch and worktrees, writes the handoff to memory, and suggests
  `/clear` with a handoff line; the next session resumes on "next".
- **Autonomous runs** (`--dangerously-skip-permissions`) follow the solid
  path through `/finish-task` and `/pr-review`, fix loop included, and
  stop at the review's report; when the report has something a human
  must act on, `/pr-review` posts it to the PR as a comment. Only
  `/land` is interactive.

---

## Autonomous Claude Code runs

This template is set up so Claude Code can be invoked with
`--dangerously-skip-permissions` for long, hands-off tasks without the
session being able to do anything genuinely dangerous. The guardrails:

- `AGENTS.md` "Security & forbidden actions" and "Scope & stop
  conditions", plus the "Autonomous runs" paragraph in `CLAUDE.md` —
  branching, commit, PR, and stop conditions.
- `.claude/settings.json` — `allow`/`deny` lists for the everyday
  autonomous-run commands; explicit denies for force push, push to
  `main`, `git reset --hard`, and reads *or writes* of `.env`. These are
  prefix matches on the command text, not a security boundary — the
  OS-level control is the `sandbox` block in
  `.claude/settings.local.json.example` (filesystem deny lists + network
  allowlist); enable it before unattended runs (`docs/TEMPLATE_INIT.md`
  Phase 0 step 11), and put
  `strictAllowlist: true` + `allowUnsandboxedCommands: false` in
  `~/.claude/settings.json` — in bypass-permissions mode the repo-level
  block alone still lets off-list hosts through. Merging
  is not enforced by a deny rule — see step 5 of "Recommended flow"
  below and `docs/branch-protection.md` for the actual gate.
- `.github/workflows/ci.yml` `review` job — automatic Claude review on
  every PR, run only after `checks` is green so a red PR spends no
  review, once the `ANTHROPIC_API_KEY` (or `CLAUDE_CODE_OAUTH_TOKEN`)
  secret is set; advisory, never a required check.
- `.claude/rules/data-raw-immutable.md`, `secrets.md`, `notebooks.md` —
  path-scoped guards that activate when matching files are in scope.
- `.githooks/pre-commit` and `.githooks/pre-push` — refuse direct
  commits and pushes to `main`/`master` and any `--force` push. Install
  with `make hooks`.
- `docs/branch-protection.md` — the GitHub-side server protections
  that make the above failsafe.

### Recommended flow

1. **Pre-flight**: scope declared, working tree clean, `make hooks`
   installed, no unstaged changes, `gh auth status` OK.
2. **Isolate** (optional but recommended) — run in a separate worktree:
   ```bash
   git worktree add ../$(basename "$PWD")-<task> -b claude/<task> origin/main
   cd ../$(basename "$PWD")-<task>
   ```
3. **Launch**:
   ```bash
   claude --dangerously-skip-permissions
   ```
4. **Inside the session**:
   - `/start-task <task-name>` — sync `main`, cut `claude/<task>`,
     re-read the rules, declare scope. An interactive session stops
     here for the human to confirm (under `AGENTS.md` → Delegated
     decisions it states the scope and starts); an autonomous run cannot wait, so
     it derives the `Done when` lines itself, marks each `(assumed)`,
     and proceeds — the human reviews those criteria in the PR body.
   - `/implement` — the `implementer` agent works from the Done-when
     lines; the commands and `make check` run by script until green.
   - `/finish-task` — run `make check`, commit in logical units, push
     `claude/<task>`, open the PR with `Done when` filled in, report
     the URL, and start `/pr-review` — the same default fix loop as an
     interactive session; the run **stops** at the review's report,
     which also goes to the PR as a comment when a human must act on it.
5. **A human decides the merge.** The autonomous run never runs
   `gh pr merge`; it ends at the review's report. Merging happens later, in an
   interactive session, when the human says the PR is ready — usually
   `/land <pr>`, which merges, syncs `main`, and cleans up — or in a
   session the human can still answer, once the merge gate in
   `AGENTS.md` → Delegated decisions holds. Branch protection on `main`
   is what enforces this, not a local rule.

### Checklist before launching

- [ ] Scope declared with the human
- [ ] Isolated worktree or fresh `claude/*` branch
- [ ] Working tree clean (`git status`)
- [ ] `gh auth status` is green
- [ ] `make hooks` installed in the worktree
- [ ] GitHub branch protection on `main` is set
      (`docs/branch-protection.md`)

---

<p><small>Project based on the <a target="_blank" href="https://drivendata.github.io/cookiecutter-data-science/">cookiecutter data science project template</a>.</small></p>
