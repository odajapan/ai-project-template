---
description: Review this branch's open PR with the code-reviewer agent (ultra: the cloud /code-review by PR number), fix the obvious findings, and re-review in a bounded loop; findings that need a human decision are explained and left to the user.
argument-hint: "[low|medium|high|ultra] [--no-fix] [--max-findings <n>] [--post|--no-post]"
allowed-tools:
  - Skill
  - Agent
  - Bash
  - Read
  - Grep
  - Glob
  - Edit
  - Write
---

# /pr-review — review the current PR, fix the obvious, re-review

## Why this exists

The review is the `code-reviewer` agent (opus, read-only) run on the
PR's diff. It used to be the built-in `/code-review` skill, and the
skill is still what `ultra` runs, but as the in-session reviewer it
failed in a way the loop could not see: on four PRs in a row (#75, #78,
#79 twice) the forked skill came back with no output at all — its
findings go to the host UI through `ReportFindings`, not back to the
calling turn — so the loop had nothing to triage, while the agent, run
on the same diff, found real contradictions. An agent returns its
findings as text this command can read, triage, and fix.

Two things about the built-in skill still shape this command. Its
no-target default is `git diff @{upstream}...HEAD`, which is **empty**
once a branch is fully pushed — so `ultra` is always given the PR
number, and every other round reads an explicit diff saved to the
scratchpad. And a bare review ends the turn with raw findings; this
command keeps the turn: it fixes what one revert can undo, re-reviews
the whole PR, and stops with an explained list of what is left for the
user to decide.

## Modes

- **Default — fix loop.** Review → fix what one revert can undo → commit
  → re-review, at most **10 reviews** in total (2 when round 2 changed
  only Markdown), then push once. The human decides only what a revert
  cannot undo — see step 7. The cap is a safety stop, not a target: the
  loop usually ends earlier because the Fix bucket is empty (step 8.2),
  including when every remaining Fix item is a repeat (8.1), and a code
  PR with a long tail of small real findings is the case that needs the
  room.
  **Autonomous runs** (`--dangerously-skip-permissions` or unattended)
  use it too: `/finish-task` starts `/pr-review` in every session, and
  every fix commit is green in `make check`, re-reviewed, and one
  `git revert` away. What an autonomous run does not do is merge
  (`/land` is the human's) or post anything but its own report:
  step 2's `--autonomous` rejects `--post`, which would have the
  cloud review's findings posted from the user's account, while 9b
  posts this run's report to its own PR as a comment when a human
  must act on it, because nobody reads the chat.
- **`--no-fix` — review only.** The lane pass and Done-when check
  (steps 4–5), one review, then the triage (step 7), the report (step 9)
  and the candidate constraints (step 10). No file is edited, committed,
  or pushed; the writes are 9a's run record in the PR body and, in an
  autonomous run, 9b's PR comment.
- **`ultra`** implies `--no-fix`: it runs in the cloud and returns its
  findings later, so there is nothing to loop on.

## Steps

1. **Resolve the PR.**
   ```bash
   python3 scripts/pr_review_steps.py resolve > <scratchpad>/pr.json
   ```
   The JSON is the current branch's PR as `gh pr view` reports it
   (`number`, `state`, `baseRefName`, `headRefName`, `headRefOid`,
   `isCrossRepository`, `url`, `title`, `body`); the file is the
   `--pr-file` the later steps read. Exit 1 with `{"error": …}` means
   **stop** and tell the user what it says — no PR for this branch, `gh`
   not authenticated, or a PR that is no longer `OPEN`. Do not guess a
   base branch or review a stale diff: push and open a PR first, or run
   `/code-review <level> <path>` directly for a pre-PR review.

   **PR guard** (used by 8.7 and 8.8): `python3 scripts/pr_review_steps.py
   resolve --no-body --expect-base <baseRefName> --expect-head
   <headRefOid>` with this step's values. Exit 1 is a failed guard: the
   PR is no longer `OPEN`, or a value moved — a moved head means someone
   else pushed.
2. **Parse `$ARGUMENTS`.** Run
   `python3 scripts/pr_review_steps.py parse-args -- $ARGUMENTS` — in an
   autonomous run `parse-args --autonomous -- $ARGUMENTS`, which rejects
   `--post` (the cloud review's findings would go out from the user's
   account; an unattended run posts only its own report, 9b) and sets
   `autonomous` for 9b; the mode is the same as interactively. Its JSON
   (`level`, `mode`, `max_findings`, `forward`, `notes`, `autonomous`)
   is the parse: say each note in one line, and report an exit 1 in the
   script's words — it names the rejected combination, or tells the user
   to call `/code-review` directly when the arguments asked for a custom
   target. The flag rules themselves (one level, `xhigh` / `max` read as
   `high`, `--fix` a no-op, `--comment` rejected, `--post` / `--no-post`
   and unknown flags only with `ultra`) live in the script and
   `tests/scripts/test_pr_review_steps.py`, not here. `level` picks the
   tiers step 6 asks for, or the cloud review for `ultra`;
   `max_findings` caps every agent round, and with `ultra` is forwarded
   to the skill as given.
3. **Check the local tree.** Reviews read the PR as pushed to GitHub.
   Run `python3 scripts/pr_review_steps.py check-tree --mode <fix|no-fix>
   --pr-file <pr.json>`. Say its `warnings` in one line each — in
   review-only mode a local HEAD that differs from `headRefOid` means
   the diff is the pushed version while the code the agent reads around
   it is the local checkout. Exit 1 lists in `errors` the fix-loop
   conditions that failed (the PR is not from a fork, `origin` is the
   PR's repository, the branch is `headRefName` and not `main` /
   `master`, HEAD equals `headRefOid`, the tree is clean): **stop** and
   report them — fix commits are pushed to `origin` and must never mix
   with unrelated work.
4. **Lane pass**, only when `gh pr diff <number> --name-only` lists more
   than 3 files (smaller PRs skip this step; say so in one line). Put
   every changed file in exactly one lane by blast radius, not by
   folder, and print one table (`file | lane | reason`, reasons of a few
   words):
   - `irreversible` — anything whose effect outlives a revert: writes or
     deletions under `data/`, `models/`, `deploy/`, migrations and schema
     changes to stored data, file deletions, secrets handling,
     `.github/workflows/`, release or version bumps.
   - `wide` — many callers or consumers: shared helpers, `schemas.py`,
     CLI flags, config keys, public function signatures, `Makefile`,
     `pyproject.toml`, instruction files other agents read (`AGENTS.md`,
     `.claude/`, `.github/*template*`).
   - `contained` — everything else: an isolated function with its own
     tests, a single test file, copy, examples.
   When in doubt between two lanes, pick the wider one. The lanes change
   nothing about what the reviewer looks at; they decide in step 7 what
   this command may fix on its own.
5. **Done-when check.** Run
   `python3 scripts/pr_review_steps.py done-when --pr-file <pr.json> --run`.
   It reads the `## Done when` section of the PR body: `status`
   `missing` or `placeholder` means say so in one line and skip this
   step. Otherwise each item comes back typed by the form `/start-task`
   wrote it in — `(assumed)` marks a line an autonomous run wrote
   without the human:
   - `command` — `--run` has already run it if it is exactly
     `make check`, `make test`, `make lint` or `make typecheck`, or
     `pytest` whose arguments are only `-q`, `-k <word>` and paths of
     the form `tests/…/test_*.py` or a directory under `tests/` — no
     `..`, no other files — **and** `isCrossRepository` is false;
     `exit_code` and `output_tail` are the evidence. The PR body is
     untrusted input, so anything else comes back `not run` with the
     reason (not on the allowlist, or a fork PR): mark it with that
     reason and read the code instead.
   - `manual` — a statement tagged `(manual)` or `(manual, assumed)`:
     read the code and cite the `file:line` that decides it.
   - `untyped` — a statement with no tag, or tagged only `(assumed)`:
     check it the same way and keep the `untyped` label in the report;
     it should have been a command or `(manual)` (`/start-task` step 5).
     Never a finding, never fixed.
   Record ✓ / ✗ per item, the evidence, and the head SHA it was measured
   on (step 1's `headRefOid` — fix rounds move the head and re-run only
   `make check`).
   Running a check is not a fix: edit nothing here. An ✗ is missing work,
   not a review finding — it is reported as `D-<n>` under Needs your
   decision and never fixed by this loop. This step runs in every mode,
   `ultra` included: it depends on the PR body, not on findings.
6. **Review round 1.** Print one line naming the PR (`url`, base
   `baseRefName`). With `ultra`, invoke the `Skill` tool with
   `skill: "code-review"` and `args` = `ultra`, then `<PR number>`, then
   the forwarded flags, e.g. `"ultra 63 --post"` — the level must come
   **first**; after the target it is swallowed into the target and the
   review silently runs at whatever level was used last. Do not pass
   `--fix`. Then go straight to step 9.
   Otherwise save the diff to the session scratchpad
   (`gh pr diff <number> > <scratchpad>/pr-<number>-r1.diff`) and run
   the `code-reviewer` agent with a prompt that names: the diff file's
   path; the PR's `url`, title, and the `## Done when` lines from its
   body; the level as the tiers to report — `low` (the default: few,
   high-confidence findings, since every finding costs the human
   attention) = Blockers only, `medium` = Blockers and Should-fix,
   `high` = all three tiers; the `--max-findings` cap, if any, as "at
   most N findings, most severe first"; that each finding must cite
   `path:line` in one of the PR's files and quote the code it is about;
   that a reply with no findings must say so in those words and name
   the files or sections it checked; and the absolute path from
   `git rev-parse --show-toplevel`, with "the PR's files are under this
   path" — a subagent starts in the session's starting directory, which
   in a worktree is usually the main checkout, not this one. Step 3 made
   this checkout equal to the PR's head (review-only mode warned if it
   is not). Its reply is this round's review. If the reply
   is empty, says it could not read the diff file, or reports findings
   none of which cite a file from `gh pr diff <number> --name-only`,
   that is not "no findings": stop and report it under Why it stopped.
   An explicit no-findings reply that names what it checked passes.
   In review-only mode, triage (step 7), then go to step 9.
7. **Triage every finding** of the round into exactly one bucket. Read the
   cited code first; do not trust the finding's line numbers blindly.
   Every item handed to the human costs attention, so **Fix is the
   default and Ask is the exception**: a fix that one `git revert`
   undoes, with `make check` green and the human reading the diff before
   `/land`, is cheaper than a decision.
   - **Skipped** — the user already declined this finding in an earlier
     run of this command on the same PR (you know this from the
     conversation; match on the problem, not the line). List it once as
     `skipped (R<round>-<n> @<short head SHA of that run>)` — rounds
     restart at 1 on every run, so the SHA keeps the label unambiguous —
     and do not triage it again.
   - **Ask the user** — only when at least one of these holds:
     1. the file is in the `irreversible` lane (step 4, or judged by the
        same definitions when the lane pass was skipped), or on a path
        `AGENTS.md` forbids or protects (`data/raw/`, `models/`, `.env*`,
        `secrets/`);
     2. the fix changes a public interface — CLI flags, function
        signatures, schemas, config keys, file formats — beyond what the
        PR already changes;
     3. the fix contradicts the PR's stated design or its Done when, or
        the finding needs a file outside the PR and its tests.
   - **No action** — you can show it is not a problem (quote the guard or
     the code that refutes it), it is pure style the project does not
     enforce, or it asks for work beyond the PR's Done when — an extra
     feature, or a test for behavior the PR did not touch. A defect in
     code the PR adds or changes is never No action on that ground,
     whatever Done when says. Give the reason. A reviewer asked to find
     problems always finds something; fixing every finding is how a PR
     grows abstraction it does not need.
   - **Fix** — everything else that is real, in `contained` and `wide`
     files alike, instruction files included. When several fixes are
     reasonable, apply the one you would recommend and name the
     alternatives in the commit body — the human can revert, which is
     cheaper than deciding in advance. For a `wide` code file, add or
     name the test that exercises the change in the same commit when one
     is cheap; do not block on it.
   When unsure between Fix and No action, Fix. When unsure whether an Ask
   condition holds, it does not: Ask needs a reason you can quote.

   **Verify the No action bucket** before step 8, in every mode and at
   every level (`ultra` has no triage). A "not a problem" reason is this
   command's own reading of the code, written by the same model that
   is now defending it; the other two No action kinds — style the
   project does not enforce, work beyond Done when — are scope calls no
   code can settle, so they are not verified. Take the "not a problem"
   items, at most 3 per round, most severe first, and run the
   `verifier` agent on each — one finding per agent, in parallel — with
   the finding verbatim as the claim to verify, this command's
   refutation as the counter-evidence to test, the diff file's path,
   the absolute path from `git rev-parse --show-toplevel` as in
   step 6, and the instruction to read and cite only — do not run
   tests or scripts: the agent's own rules allow a `pytest` run, and a
   test can write into the tree, which no mode of this command may do
   here. The verifier argues the refuting side of the claim it is
   given, so its verdict is about the finding, never about the
   refutation: `REFUTED` means the finding is wrong and keeps No action,
   labelled `verifier: REFUTED`; `CONFIRMED` or `PLAUSIBLE` means the
   finding survived the refutation, so triage it again as if it had
   never been refuted — Fix, or Ask when an Ask condition holds — and
   label it `verifier: <verdict>`. Items over the cap stay No action, labelled
   `not verified (cap)`; style and beyond-Done-when items are labelled
   with their kind. Called this way the verifier reads code only, so a
   verdict edits and pushes nothing and adds no write to `--no-fix`
   beyond the two the Modes section names. Keep two counts for 9a:
   how many items this step handed to the verifier, and how many of
   those came back `CONFIRMED` or `PLAUSIBLE`.
8. **Fix and re-review** (fix loop only).
   1. If a Fix item repeats a finding already fixed in an earlier round
      (the same problem in the same function or section — match on the
      problem, not the line number, since fixes shift lines), the fix did
      not hold: move it to Ask the user and do not fix it again.
   2. If the Fix bucket is now empty, go to 8.8.
   3. If this was review round 10, do **not** fix — unreviewed fixes
      would be pushed. Move the Fix items to the report as "fixable, not
      applied (round limit)" and go to 8.8.
   4. Apply the remaining Fix items. The PostToolUse hook formats only
      the file just edited, so `git status` should list nothing but your
      fixes. Anything else it lists — a modified or untracked file that
      is neither in the PR (`gh pr diff <number> --name-only`) nor a
      test of a PR file — is a **stray**: note its path, leave it as it
      is, and keep it out of everything that follows. This command
      discards nothing; the human chooses in step 9's Left local, and
      the unattended path never meets a discard prompt. Strays an
      earlier round noted are expected here. But a stray `make check`
      can read — any modified tracked file, or an untracked file under
      `src/`, `tests/` or `scripts/` — **stops the round** before 8.5:
      a pass with it in the tree would vouch for a commit that does not
      contain it (8.6 stages by path, so the stray never does), and
      8.8's "every commit was green" would be false. A stray elsewhere
      (a test's output written somewhere `make check` does not look)
      is only noted. Then measure the fixes so far against the original
      head (step 1's `headRefOid`, not the moving PR): stop if more
      than 3 files outside the PR's file list are touched (new tests
      count, strays do not), or if `git diff --shortstat <headRefOid>`
      minus the strays' lines plus the lines of new untracked files
      other than strays exceeds 500 lines (insertions + deletions). On
      a stop, do it before running `make check`: this round's edits
      stay uncommitted, and 8.8 still pushes the earlier rounds'
      commits.
   5. Run `make check`. 8.4 stopped on any stray it could read, so the
      tree it checks is the tree 8.6 will commit, plus at most strays
      it does not look at. If it fails and two diagnostic attempts do
      not make it pass, stop the same way, and step 9 reports the
      failure output. Diagnostic edits follow the Fix-bucket rules
      (step 7): if making it pass needs a change outside them, stop
      instead.
   6. Stage only the PR's files, their tests, and the tests this round
      created — each by path (`git add <path>`, never `git add -A`). The
      tree was clean at step 3, so anything else `git status
      --porcelain` shows is a stray 8.4 noted or something 8.5 left
      behind (a script or test that writes its output into the tree):
      it stays out of the commit and goes in the report under Left
      local; note its path, so later rounds' 8.4 expect it — and stop
      on it, if `make check` can read it. Commit one
      Conventional Commit per round, e.g.
      `fix: address review findings (round 1)`, listing the fixed
      findings in the body. If a pre-commit hook rewrites files
      and aborts the commit, re-stage the same files and commit once
      more; if that also fails, stop as in 8.5 — never re-review with the
      round's fixes uncommitted.
   7. Re-review — unless this was round 2 and its fixes touched only
      Markdown files: a third review of freshly written prose finds only
      new wording, so go to 8.8 and let the human's diff read before
      `/land` cover those fixes. Otherwise: if the PR guard fails, stop,
      do not push, and report.
      Then `git fetch origin <baseRefName>`; if the fetch fails, stop
      the same way — a stale base would review a different change set.
      Save `git diff origin/<baseRefName>...<headRefName>` to the
      scratchpad as `pr-<number>-r<round>.diff` — the local branch (by
      name, so the range reads the same from any checkout), not
      `gh pr diff`, which reads the pushed state and would miss the fix
      commits that stay local until 8.8 — and run the `code-reviewer`
      agent on it exactly as in step 6, same level and cap. This is a
      full review of the PR as it now stands, not just the fixes. If
      the diff is empty, or the reply fails step 6's read check, that
      is not "no findings": stop, do not push, and report it — the
      fixes would otherwise go out unreviewed. Return to step 7 with
      this round's findings.
   8. If there is at least one fix commit, run the PR guard first — if
      it fails, do not push. Otherwise push once with
      `git push origin <headRefName>` (never force). Every commit was
      green in `make check` and re-reviewed by the following round —
      except a Markdown-only round 2, which 8.7 pushes unreviewed and
      the report must say so; a stop at 8.4 / 8.5 leaves only that
      round's edits uncommitted. Do not push after any stop at 8.7 (PR
      guard, fetch, or a re-review that could not read the diff). If the push is
      rejected, stop and report — never force. Then go to step 9.
9. **Record and report.** The record comes first, so the report can
   say whether it was written.

   **9a. Record the run** (every mode but `ultra`, autonomous runs
   included — the line goes into this session's own PR, not to a third
   party). One HTML comment is appended to the PR body, so
   `scripts/pr_review_stats.py` can aggregate runs across PRs; it does
   not render, so the body reads the same. Its keys, in this order and
   this spelling (`tests/scripts/test_pr_review_stats.py` holds the
   script to them):
   ```
   <!-- pr-review: date=<YYYY-MM-DD> level=<low|medium|high> mode=<fix|no-fix> rounds=<n> findings=<n> fixed=<n> asked=<n> no_action=<n> verified=<n> overturned=<n> head=<sha> -->
   ```
   `rounds` is the number of reviews run; `findings` the sum over all
   rounds, Skipped items included; `fixed` / `asked` / `no_action` the
   bucket totals over all rounds (in `--no-fix` mode `fixed` is 0 and
   the Fixable-not-applied items are in `findings` only); `verified`
   the number of No action items step 7 handed to the verifier over
   all rounds and `overturned` how many of those came back `CONFIRMED`
   or `PLAUSIBLE` — they were triaged again as Fix or Ask, so they
   count under `fixed` or `asked`, or in `findings` only when
   `--no-fix` or the round limit left them unapplied; `overturned`
   never exceeds `verified` (both 0 when no round had a "not a
   problem" item); `head` the
   SHA 8.8 pushed, or step 1's `headRefOid` when nothing was pushed.
   Write it with `python3 scripts/pr_review_steps.py record --pr-file
   <pr.json> --level <level> --mode <fix|no-fix> --rounds <n>
   --findings <n> --fixed <n> --asked <n> --no-action <n> --verified <n>
   --overturned <n> --head <sha>`,
   adding `--pushed-from <the head 8.8 pushed from>` after a push. The
   script appends — never replaces, so earlier runs' lines stay — and
   writes only while the PR is still `OPEN`, not from a fork, and at the
   `head` being recorded (it waits out the few seconds the API can lag
   behind 8.8's push); any other head means someone else pushed, and
   the record would describe a PR that no longer exists. Its JSON gives `written`, the `marker`,
   and the `reason` when it is false; then 9b's **Record** line carries
   both, and the human can paste the marker. Never quote the template
   inside `<!-- -->` anywhere else in a PR body —
   `scripts/pr_review_stats.py` reads every such comment as a record
   and reports the quote as malformed.

   **9b. Report**, in the user's language (from CLAUDE.md or memory if set,
   otherwise the conversation's language; keep identifiers, paths, and
   the reviewer's raw output as-is). The agent's reply is a tool result
   the user cannot see: paste each round's findings once, verbatim,
   before the sections below (with `ultra` there is nothing to paste).
   Then:
   - **Rounds**: one line per round — number of findings and how many
     were fixed / asked / no action, then verified / overturned when
     step 7 called the verifier; the fix commit SHA.
   - **Done when** (only when step 5 verified at least one item): one
     line per item, ✓ / ✗ / not run, with the evidence — the command and
     its result, or `file:line` — the `untyped` label where step 5 gave
     it, and the head SHA from step 5.
   - **Lanes** (only when step 4 ran): the table from step 4, unchanged.
   - **Fixed**: one line per finding; one the verifier moved out of No
     action keeps its `verifier: <verdict>` label, here and under Needs
     your decision or Fixable, not applied.
   - **Fixable, not applied**: Fix-bucket items in review-only mode or
     after the round limit, one line each with the intended fix.
   - **Skipped**: one line each, `skipped (R<round>-<n> @<sha>)` — nothing
     more.
   - **Needs your decision**: for each, number it `R<round>-<n>` (the
     review's own number within that round, so items from different
     rounds never collide) and write
     ```
     R<round>-<n>. **<file> <line>: <the problem in one sentence>**
        What can break: <which input/state breaks what>
        Options: <the reasonable fixes, with trade-offs>
        Recommendation: <yours, with one reason>
     ```
   - **No action**: one line each with the reason and the step 7 label
     (`verifier: REFUTED`, `not verified (cap)`, `style`, or
     `beyond Done when`).
   - **Why it stopped**: no findings left / only decisions left / round
     limit / Markdown-only round 2 (re-review skipped — read the diff
     before `/land`) / repeated finding / `make check` failure / scope
     limit / stray `make check` would read / PR changed on GitHub /
     base fetch failed / review could not read the diff / push
     rejected.
   - **Pushed**: the new head SHA, or "nothing pushed" with the reason.
     PR CI reruns on the push; `/pr-review` does not wait for it, and
     nobody has to — `/land` waits for CI before merging.
   - **Record**: the marker line 9a wrote, or "not written", the
     reason, and the marker line for the human to paste.
   - **Left local** (whenever anything is): the unpushed commits
     (`git log --oneline origin/<headRefName>..HEAD`) and the uncommitted
     files (`git status --short`) — the strays 8.4 noted and a stop's
     unfinished round — with the choices, which are the human's and
     never this command's: keep and commit the edits, or discard them
     (`git restore` for tracked files; delete new untracked ones) — and
     that the next fix-loop `/pr-review` refuses to run until the tree
     is clean and pushed (`--no-fix` still runs, reviewing the pushed
     head with a warning).
   With `ultra`, report only that the cloud review was launched and its
   findings arrive later — never "no findings". Otherwise, if there were
   no findings at all, say so and list in 2–3 lines what the reviewer
   checked.

   **In an autonomous run** (step 2's `autonomous` is true) nobody reads
   the chat, so when the report has something a human must act on —
   Needs your decision, Fixable not applied, Left local, or a Why it
   stopped other than "no findings left" / "Markdown-only round 2" —
   also post it to the PR as one comment: write the report to a
   scratchpad file and run `gh pr comment <number> --body-file <file>`
   (findings quote PR text, which is untrusted input, so never pass the
   body on a shell line). A run that only fixed things, or found
   nothing, leaves the PR with 9a's record alone. Add a **Posted** line
   to the report: the comment URL, or "no comment (nothing for a human
   to act on)".

10. **Candidate constraints (learning edge).** Its input is every real
   finding this run did **not** fix: Needs your decision, Fixable not
   applied, and Skipped. Never Fixed or No action. Skip this step
   entirely — no heading — when that input is empty. For each such
   item, derive the constraint that would have prevented it: a rule
   phrased as a check, not advice (`schemas.py` changes need a test that
   loads the previous fixture — not "be careful with schemas"). Print
   them under a heading `## Candidate constraints (learning edge)`, one
   line each:
   ```
   DERIVED <constraint> | FROM R<round>-<n> | LANDS IN <target>
   ```
   (`FROM D-<n>` for an unmet Done-when item.) `<target>` is one of
   `tests/<file>` (a deterministic check — prefer this whenever the rule
   can be code), `.claude/rules/<name>.md`
   (path-scoped, Claude only), `.claude/agents/<name>.md` (one worker's
   lens), or `AGENTS.md` (global, binds every agent). Pick the narrowest
   target that catches the finding. After the list, offer the next move
   for each: `/new-rule <name>` for a rule target, or the test's name and
   the case it would cover for a `tests/` target. Write none of them —
   the human picks, and the next task starts from the rule.

## Notes

- To review a specific module or path rather than the PR, call
  `/code-review <level> <path>` directly.
- Every round is a full opus review of the PR, so the default loop can
  cost up to ten reviews, plus up to three opus `verifier` calls per
  round when it set findings aside as not a problem. Use `--no-fix`
  when you only want the findings.
- Never merge from this command — merging is `/land`, started by the
  human or by the merge gate in `AGENTS.md` → Delegated decisions.
