@AGENTS.md

# Claude Code specifics

- Template baseline and harness map: `.claude/CLAUDE.md`
- Path-scoped rules (auto-loaded): `.claude/rules/`
- On-demand skills: `.claude/skills/`
- Slash commands: `.claude/commands/`

**Branch prefix for Claude Code sessions:** `claude/<task-name-kebab-case>`
(e.g. `claude/harden-for-autonomous-runs`).

**Task lifecycle, interactive and autonomous alike:** start a task with
`/start-task` (syncs `main`, cuts the branch, declares scope and `Done
when`) and open the PR with `/finish-task` (runs `make check`, pushes,
fills the PR body from the scope declaration, and starts `/pr-review`
while CI runs — in autonomous runs too, which then stop at the review's
report). Reproducing those steps by hand with `git checkout -b` and
`gh pr create` skips the `Done when` hand-off and the review loop — fall
back to the raw commands only when the slash command cannot run, and say
so in the PR.

**Autonomous runs** (`--dangerously-skip-permissions` or unattended sessions):
the guardrails in `AGENTS.md` are backed by `.claude/settings.json` deny rules —
force-push, push to `main`/`master`, `git reset --hard`, destructive `rm -rf`,
and reads *or writes* of real `.env` files and `secrets/`. **Merging is not
blocked by a deny rule** — the authoritative gate is GitHub branch protection
(`docs/branch-protection.md`). Autonomous runs open the PR, run
`/pr-review` (fix loop included; the report is posted to the PR when a
human must act on it), and stop — they never merge, even when a human
started them. Sessions a human can still answer follow `AGENTS.md` →
Delegated decisions: they `/land` on their own once its merge gate holds.

**Permission rules are tripwires, not a security boundary.** They match the
command text as a prefix: `Bash(rm -rf:*)` does not see `/bin/rm -rf` or
`bash -c '...'`, a `Read(.env)` deny does not stop a Python one-liner from
opening the file, and `curl`/`wget`/`python:*` reach the network freely.
The OS-level control is Claude Code's **sandbox** — filesystem `denyRead` /
`denyWrite` for `.env`, `secrets/`, `data/raw/`, `models/`, plus a network
`allowedDomains` allowlist. A ready-to-copy block is in
`.claude/settings.local.json.example`. It is off by default only because the
domain list has no one-size-fits-all value; enabling it is `docs/TEMPLATE_INIT.md`
Phase 0 step 11, due before the project's first unattended run. **Two settings must live in
`~/.claude/settings.json` (or managed settings), not in the repo**, or
`--dangerously-skip-permissions` auto-approves the gap: `sandbox.network.strictAllowlist: true` (project files cannot set it) and
`sandbox.allowUnsandboxedCommands: false` (a project `true` would override
a repo-level `false`).

**The PostToolUse hook ruff-formats only the file just edited** (see
`.claude/hooks/format-edited-file.sh`); lint autofix stays in `make format`.

## Session hygiene (/clear suggestions)

A long conversation carries the trial-and-error log of already-merged work into
the next task, where it is noise. Claude should **proactively suggest `/clear`
at natural milestones** — but only when ALL of these hold:

- The unit of work is complete: the PR is merged and any follow-through
  (pipeline re-runs, deploys) is done.
- Nothing is still running: no background agents, tasks, or benchmarks.
- The working tree is clean, and temporary worktrees / local branches are
  cleaned up.
- Knowledge worth keeping has been persisted: memory (progress, lessons),
  CLAUDE.md (spec changes), and the PR body (design decisions, measurements).
- **The handoff itself is in memory**: the remaining plan and its order,
  manual steps still open (a setting the human must edit, a secret to
  set), candidate constraints from the learning edge, and the PR number
  with its merge SHA. `/clear` erases the conversation, not memory, so
  the next session can start from the single word "next" (or the
  user's equivalent; `/next` does the resuming) and pick up from there — nothing has to be pasted
  back in.

Under `AGENTS.md` → Delegated decisions the session does not wait for
the `/clear`: it writes the handoff to memory, suggests `/clear` in one
line, and starts the next task in the plan.

When suggesting, attach a one-line handoff for the next session (open
questions, the premise of the next task). That line is a summary for the
human to read, not the record: write memory first, then suggest. Never
suggest `/clear` mid-task, with uncommitted changes, or while anything is
still running — the context needed to continue would be lost.
