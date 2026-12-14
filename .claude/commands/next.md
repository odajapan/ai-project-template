---
description: Resume after /clear — read the handoff from memory and start the next task in its plan.
argument-hint: "[<task-name>]  (empty = the first task in the handoff plan)"
allowed-tools:
  - Bash
  - Read
  - Skill
---

# /next — pick up from the handoff

The other half of the "Session hygiene" section in CLAUDE.md: `/land`
and `/finish-task` (their last steps) write the handoff to memory and
suggest `/clear`; the human then types `/next` — or just "next", or the
same word in their language ("次", "続き") — and this command resumes
the work. Nothing has to be pasted back in.

## Steps

1. **Find the handoff.** Read memory — the auto-loaded memory files
   (`MEMORY.md` and the files it links) — for the most recent handoff:
   merged PR number and SHA, the remaining plan and its order, manual
   steps still open, learning-edge candidates. If memory holds no
   handoff, say so in one line and ask what to work on. Never invent a
   plan from the git log.
2. **Check it against the repo.** The handoff can be stale:
   - `git fetch origin --prune`, then confirm the recorded merge SHA is
     on `origin/main` (`git merge-base --is-ancestor <sha> origin/main`).
     If it is not, the merge it records never landed: report that and
     stop.
   - If the working tree is dirty or the current branch is not `main`
     and not merged, report it and stop — that is unfinished work the
     handoff does not know about.
   - Drop plan items whose PR has already merged since the handoff was
     written (`gh api "repos/{owner}/{repo}/pulls?state=closed&per_page=30"`).
3. **Show the open manual steps first.** Anything only the human can do
   (a setting to edit, a secret to set, a runner to register) goes at
   the top of the reply as a checklist — they are the steps a resumed
   session most often forgets. Do not perform them; they are on the
   always-ask list in `AGENTS.md` → Delegated decisions.
4. **Pick the task.** `$ARGUMENTS` names it if given; otherwise the
   first remaining item in the plan. A template drift notice recorded
   in the handoff makes `/template-sync` the task. If the plan is empty,
   say so, list the learning-edge candidates, and ask.
5. **Start it.** Run `/start-task <name>` with the scope and `Done when`
   lines the handoff records for that task (lines the human did not
   state are marked `(assumed)`). Under `AGENTS.md` → Delegated
   decisions, go on to the work without waiting; otherwise stop after
   the scope declaration for the human to confirm.
6. **Update memory.** Mark the task as started in the handoff (task
   name, branch) so a second `/next` does not start it again.

Report in the user's language (from CLAUDE.md or memory if set,
otherwise the language of their message): the task started, its branch,
and the manual steps still open — three lines at most.
