---
description: Drive the task from its Done-when lines — the implementer agent works, then the Done-when commands and make check run by script, until every command line is green or a stop condition fires.
argument-hint: "[--rounds <n>]"
allowed-tools:
  - Agent
  - Bash
  - Read
  - Write
common_files:
  - AGENTS.md
  - .claude/agents/implementer.md
  - scripts/pr_review_steps.py
suggested_sequence:
  - find the scope declaration; stop without one
  - write its Done when to the scratchpad and measure the baseline
  - round: implementer agent → Done-when commands + make check → feed failures back
  - stop on green, round cap, repeated failure, or scope limit
  - report per line; hand over to /finish-task
---

# /implement — produce, check, correct, until Done when is green

This is the inner loop of the task workflow (`.claude/CLAUDE.md`, "Loop
and graph vocabulary"): produce → check → correct → repeat inside one
node, until a machine-evaluable check passes. The producer is the
`implementer` agent (sonnet, edit-capable); the check is the task's own
`Done when` lines, run by `scripts/pr_review_steps.py` exactly as
`/pr-review` will later run them from the PR body, plus `make check`.
The main session keeps the design: it writes the brief, reads the
measurement, and decides whether to go another round. It never takes
the agent's "it passes" as the result — the script's exit codes are.

It runs between `/start-task` and `/finish-task`. It does not commit,
push, or run `gh`, and its brief forbids the agent to stage or commit;
`/finish-task` groups the work into Conventional Commits. Its only
writes are the agent's edits in the tree and the scratchpad file below.

## Steps

1. **Find the scope declaration.** It is the `## Scope declaration —
   claude/<task>` block `/start-task` emitted earlier in this
   conversation. If there is none, or `git branch --show-current` is not
   the branch it names, stop: run `/start-task <name>` first — the
   Done-when lines are this loop's exit condition, and without them
   there is nothing to check against. `$ARGUMENTS` may carry
   `--rounds <n>` (default 5, at most 10); anything else is reported in
   one line and ignored.
2. **Write the check and measure the baseline.** Save the declaration's
   `Done when` lines, verbatim, as a `## Done when` section in
   `<scratchpad>/done-when.md` — one `- ` item per line, nothing else
   under the heading — and run
   ```bash
   python3 scripts/pr_review_steps.py done-when --body-file <scratchpad>/done-when.md --run
   ```
   Its JSON types every line as `/pr-review`'s Done-when check does:
   `command` (run when it is on the allowlist `/start-task` names;
   `exit_code` and `output_tail` are the evidence), `manual`, `untyped`.
   This first run is the **baseline**: a command line that already
   passes proves nothing about the task, and a named test that does not
   exist yet fails here, as it should. `status` `placeholder` means the
   declaration had no lines: stop and say so. A line that comes back
   `not run (not on the allowlist)` cannot be an exit condition: say
   so and treat it like a `manual` line. If no line is a runnable
   command, the loop has only `make check` to go on: say so in one line
   and continue — the declaration was the place to name a test.
3. **Round N** (1 ≤ N ≤ rounds). Run the `implementer` agent once, with
   a brief that contains: the scope declaration verbatim (Goal, In
   scope, Out of scope, Done when, Stop conditions); the absolute path
   from `git rev-parse --show-toplevel`, with "the task's files are
   under this path"; for round 1, the Done-when command lines that fail
   at the baseline with their `output_tail`; for later rounds, the lines
   that still fail with their `output_tail`, the `make check` tail from
   step 4, and "the previous round's edits are in the tree — read them
   before changing them"; the rules the agent already carries (the
   smallest change, tests mirror `src/`, mock the API, `make check`
   green, no push); and, repeated because it is the loop's exit
   condition: **no `git add`, no `git commit`** (the agent file states
   it too) — the loop measures the working tree against the branch
   point, and `/finish-task` makes the commits. Its reply is the
   agent's account of the round; step 4 is the measurement.
4. **Check.** Run step 2's command again, then `make check`; record ✓
   (`exit_code` 0) or ✗ per command line and `make check`'s exit code.
   - Every runnable command line ✓ and `make check` exited 0: the loop
     is done — go to step 6.
   - Otherwise apply the stop conditions, in this order. **Scope** is
     the declaration's own stop condition — more than 3 files or 500
     lines *beyond the In scope set* — measured from the branch point,
     so that nothing the agent staged or committed despite the brief
     drops out of the count, and in one Bash call, since a shell
     variable does not survive to the next: with
     `base=$(git merge-base main HEAD)`, take the files in
     `git diff --name-only $base` plus the untracked ones, keep those
     outside In scope, and stop with "scope limit" when they exceed 3
     or when `git diff --shortstat $base -- <those files>` plus the
     lines of the untracked ones among them exceeds 500 (insertions
     and deletions). Work inside the declared files, however large,
     is not a scope stop. **Repeated failure**: a command line failed in this round
     and the previous one with the same `failure_signature` — the
     script's summary of a failure (the failing tests' ids, or the
     tail with digits masked), so a new timing is not a new failure
     and make's own `Error 1` line alone is not the same one — two
     attempts did not resolve it (`AGENTS.md`, "Scope & stop
     conditions") → stop, "repeated failure". **Cap**: N equals
     rounds → stop, "round limit". A stop goes to step 6 with the tree
     as it is: nothing is reverted, the human reads the diff.
   - Else N+1, back to step 3.
5. **Manual and untyped lines** are not checked here — `/pr-review`
   reads for them once the PR exists, and the human sees them in the PR
   body. List them in the report as what remains to be judged.
6. **Report**, in the user's language (from CLAUDE.md or memory if set,
   otherwise the conversation's language; identifiers, paths and
   command output as-is):
   - **Done when**: one line per declared line — ✓ / ✗ / not run /
     manual / untyped — with the evidence: the command and the last
     line of its output.
   - **Rounds**: N, and per round one line of what changed, from the
     agent's account.
   - **make check**: its last line.
   - **Files**: `git status --short`.
   - **Why it stopped**: Done when green / round limit / repeated
     failure / scope limit / only `make check` to check.
   - **Next**: when green, `/finish-task` — it runs `make check` once
     more, commits in logical units, pushes, opens the PR with these
     lines under `## Done when`, and starts `/pr-review`. Otherwise,
     what the human has to decide: the line that would not pass and
     what the last round tried, or the scope that grew; the tree is
     left as it is.

## Notes

- The exit is a machine check; "looks done" is not one. A task with no
  test to name has `make check` → exit 0 and a `(manual)` line as its
  honest Done when, and this loop is then one round of implementer
  plus `make check`.
- Each round is a sonnet run plus a full `make check`. Five rounds is
  the default cap because a loop that needs more is usually a scope
  problem, not a persistence problem — stop and re-declare.
- Autonomous runs use it as written: nothing here asks a question, and
  nothing is written outside the tree and the scratchpad.
