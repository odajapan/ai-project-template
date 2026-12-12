---
description: Cut a fresh claude/<task> branch from latest main and declare the task scope.
argument-hint: <task-name-kebab-case>
allowed-tools:
  - Bash
  - Read
common_files:
  - CLAUDE.md
  - .claude/CLAUDE.md
  - Makefile
  - pyproject.toml
suggested_sequence:
  - check git status
  - sync main
  - cut claude/<task> branch
  - re-read CLAUDE.md autonomous rules
  - emit scope declaration and wait for confirmation (autonomous runs proceed)
  - hand over to /implement
---

# /start-task — begin an autonomous task

Bootstrap a new autonomous run. The user provided the task name as
`$ARGUMENTS` (kebab-case; if not, convert it).

Steps:

1. Run `git status` and stop with a clear message if there are
   uncommitted changes. Never `stash` or auto-commit on the user's
   behalf.
2. Run `git fetch origin --prune` and then
   `git checkout main && git pull --ff-only origin main` to sync.
   Then run `.claude/hooks/template-drift-check.sh --force`: if it
   prints a line, repeat it to the user verbatim after the scope
   declaration and carry on — a template sync is its own task
   (`/template-sync`), never folded into this one. Silence means the
   baseline is current, uninitialized, or opted out; say nothing.
3. Run `git checkout -b claude/$ARGUMENTS`. If the branch already
   exists, stop and ask the user whether to resume it or pick a new
   name.
4. Re-read the "Security & forbidden actions" and "Scope & stop conditions"
   sections of `AGENTS.md`, plus `.claude/CLAUDE.md`, so the constraints are
   fresh in context.
5. Emit a short scope declaration in this exact shape and stop for the
   user to confirm before any further work (autonomous runs: see the
   exception after the shape):

   ```
   ## Scope declaration — claude/$ARGUMENTS

   Goal: <one sentence>

   In scope:
     - <path or change>
     - <path or change>

   Out of scope:
     - <path or change>

   Done when:
     - <an allowlisted command and its expected result, one per line:
       `make check` → exit 0; `pytest tests/x/test_y.py -k z -q` → 1 passed>
     - <a statement that cannot be a command, ending in `(manual)`:
       "the four hand-offs line up (manual)">

   Stop conditions:
     - >3 files or >500 lines added beyond the in-scope set
     - any change to data/raw/, models/, or a real env file (.env, .env.local,
       …). Editing env.example is in scope.
     - tests fail in a way I cannot diagnose in 2 attempts
   ```

   `Done when` is the task's definition of done, written before the code
   exists so the review can be held against it instead of against "looks
   done". Each line takes one of two forms, so that `/pr-review` can run
   it rather than judge it:
   - **A command with its expected result.** Only commands `/pr-review`
     step 5 will run: exactly `make check`, `make test`, `make lint` or
     `make typecheck`, or `pytest` whose arguments are only `-q`,
     `-k <word>` and paths of the form `tests/…/test_*.py` or a directory
     under `tests/`. Name a test that does not exist yet when the task
     is to write it — the line is then the test's specification.
   - **A statement ending in `(manual)`.** For what no command can
     check: a doc reads a certain way, two files agree. `/pr-review`
     checks it by reading and records the `file:line` it read. Before
     writing one, ask whether a test could replace it; most can.
   A line in neither form is reported by `/pr-review` as `untyped` — not
   failed, but visible — so the next task writes it properly.
   Derive the lines from the conversation; if the user has not said what
   done looks like, ask before emitting the declaration — except in an
   autonomous run (`--dangerously-skip-permissions` or unattended), which
   cannot wait for an answer: there, derive it from the task (`make
   check` → exit 0 plus the test or command that proves the task's
   behavior) and mark each such line `(assumed)`, so the human sees in
   the PR which criteria they never agreed to; a line can carry both
   tags, `(manual, assumed)`. `/finish-task` copies these lines into the
   PR body and `/pr-review` checks each one.

Do not start editing files until the user confirms the scope — except in
an autonomous run, which cannot wait: emit the declaration with its
`(assumed)` lines and proceed; the human reviews those criteria in the PR
body instead. Under `AGENTS.md` → Delegated decisions, do the same in an
interactive session: emit the declaration and start, unless the task
touches the always-ask list.

Once the scope stands, `/implement` drives the work from it: the
`implementer` agent works, the Done-when command lines and `make check`
run by script, and the failing output goes back to the agent until every
command line is green. Then `/finish-task` opens the PR.
