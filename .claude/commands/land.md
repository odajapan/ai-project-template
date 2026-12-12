---
description: Merge PR(s), retarget stacked children, sync main, and clean up.
argument-hint: "[<pr-number>... | current]  (empty = PR for current branch)"
allowed-tools:
    - Bash
---

# /land — merge a PR and tidy up

Run when a human has decided a PR is ready to merge, or when the merge
gate in `AGENTS.md` → Delegated decisions holds. Claude performs the
full landing sequence so nobody hand-pastes `gh`/`git` commands.

Only use in a session a human can answer — interactive, or under
Delegated decisions. **Autonomous runs
(`--dangerously-skip-permissions`) must never merge** — open the PR and
stop. See `AGENTS.md` → Branch, commit & PR workflow.

## Arguments

- No args → the PR for the current branch (`gh pr view --json number`).
- One or more PR numbers → land each, in the given order.
- A phrase like "all dependabot" → resolve with
  `gh pr list --author app/dependabot --json number`.

## Steps (per PR)

1. **Wait for green, then verify it's mergeable.** `gh pr checks <n>
   --watch` blocks until every check has finished, so a PR whose CI is
   still running after a `/pr-review` push needs no human to poll and
   retry. If it reports `no checks reported`, wait 30 s and start the
   watch again, up to 5 times, then stop and report. If any required
   check ends `fail` or `cancel`, stop and report its URL; do not merge a
   red PR. Then `gh pr view <n> --json mergeStateStatus` should be
   `CLEAN` (retry once after a short wait if `UNKNOWN` — GitHub is still
   recomputing after a prior merge).
2. **Retarget stacked children first.** `gh pr list --base <branch>
--json number` — any open PR based on this branch would be
   auto-closed when the branch is deleted. Retarget each to main:
   `gh pr edit <child> --base main`.
3. **Merge and delete the branch.** `gh pr merge <n> --merge
--delete-branch`.
4. **Sync local main.** `git checkout main && git pull --ff-only origin
main`.
5. **Prune local state.** Delete the merged local branch
   (`git branch -d <branch>`), then `git worktree prune`.

## After all PRs

6. **Clean stale worktrees.** First move into the main checkout,
   because this session may itself be running inside a worktree the
   next command removes — the Bash tool carries the working directory
   from one call to the next, but not shell variables, so `cd` rather
   than remembering the path:
   `cd "$(git worktree list --porcelain | head -n 1 | cut -d' ' -f2-)"`.
   Then, under `.claude/worktrees/` (gitignored runtime state), remove
   any worktree whose branch is merged into main or that is detached:
   `git worktree remove --force <path>`. If a worktree looks active
   (unmerged branch, uncommitted work), **list it and stop** rather
   than removing it.
7. **Check template drift — once, from the main checkout.** Still in
   the directory step 6 moved to, run
   `CLAUDE_PROJECT_DIR=$PWD .claude/hooks/template-drift-check.sh --force`.
   Run from a directory step 6 deleted, the hook exits silently, and
   silence reads as "no drift". A merge is the natural point to look
   upstream: if it prints a line, relay it and suggest `/template-sync`
   as the next task. Silence means nothing to do.
8. **Write the handoff to memory, then suggest `/clear`.** Per the
   "Session hygiene" section in CLAUDE.md: first record in memory the
   merged PR number and SHA, the remaining plan, any manual step still
   open, and the learning-edge candidates; then, only if the working
   tree is clean and nothing is still running, propose `/clear` with a
   one-line handoff — a summary of that record for the human, who
   starts the next session with "next". If the drift check reported
   anything, put it in memory and in the handoff line. Under
   `AGENTS.md` → Delegated decisions, do not wait for the `/clear`:
   start the next task in the plan (a template drift notice makes
   `/template-sync` that task).

If any step blocks and the cause is non-obvious, stop and report before
guessing. Never use `gh pr merge` outside this flow — started by the
human, or by the Delegated decisions merge gate.
