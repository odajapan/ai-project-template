"""Guard against the install-extras drift documented in AGENTS.md Setup.

This repo has drifted twice on the "canonical extras" string (see the P1
template audit): Makefile, CI, and AGENTS.md each independently listed a
different combination of optional-dependency groups. These checks assert
the canonical set (dev, claude, jira) stays in sync across the files that
quote it, so a future edit to one of them fails fast instead of silently
diverging again.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CANONICAL_EXTRAS = {"dev", "claude", "jira"}

# The untouched env.example shipped by the template (docs/TEMPLATE_INIT.md
# Phase 2 step 1 asks downstream projects to rewrite this). rename_project.sh
# never touches env.example (no matching extension in its FIND_FILES glob),
# so this string stays byte-identical across a bare rename.
DEFAULT_ENV_EXAMPLE = """\
# Copy this file to .env and fill in the values you need.
# .env is git-ignored; never commit real credentials.
# Format: KEY=value at column 0 — no leading whitespace, no quotes unless needed.

# --- Anthropic / Claude API -------------------------------------------------
# Only needed if this project uses the LLM layer (src/<pkg>/llm.py, the
# `ask`/`chat` CLI commands, examples/). Non-LLM projects can delete this block.
# ANTHROPIC_API_KEY=<your-api-key>

# Optional: override the default model. The default lives in src/<pkg>/llm.py
# (DEFAULT_MODEL) — keep the two in sync.
# CLAUDE_MODEL=claude-sonnet-5

# --- Project settings -------------------------------------------------------
# LOG_LEVEL=INFO
"""


def _extras_from(text: str, pattern: str) -> set[str]:
    match = re.search(pattern, text)
    assert match, f"pattern {pattern!r} not found"
    return set(match.group(1).split(","))


def test_makefile_default_extras_match_canonical() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text()
    extras = _extras_from(makefile, r"EXTRAS \?= ([\w,]+)")
    assert extras == CANONICAL_EXTRAS


def test_ci_extras_match_canonical() -> None:
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
    extras = _extras_from(ci, r'uv pip install --system -e "\.\[([\w,]+)\]"')
    assert extras == CANONICAL_EXTRAS


def test_agents_md_setup_extras_match_canonical() -> None:
    agents = (REPO_ROOT / "AGENTS.md").read_text()
    extras = _extras_from(agents, r'pip install -e "\.\[([\w,]+)\]"')
    assert extras == CANONICAL_EXTRAS


def test_requirements_txt_default_extras_match_canonical() -> None:
    requirements = (REPO_ROOT / "requirements.txt").read_text()
    extras = _extras_from(requirements, r"-e \.\[([\w,]+)\]")
    assert extras == CANONICAL_EXTRAS


def test_env_example_reviewed_after_template_rename() -> None:
    # This file is excluded from rename_project.sh's blind sed sweep
    # (scripts/rename_project.sh FIND_FILES) specifically so this literal
    # stays "your_project_name" after a rename — otherwise the sed would
    # rewrite it to the same new name as pyproject.toml's, and the skip
    # guard below would become trivially true forever.
    pyproject = (REPO_ROOT / "pyproject.toml").read_text()
    name_match = re.search(r'(?m)^name = "([^"]+)"', pyproject)
    assert name_match, "pyproject.toml has no [project] name field"
    if name_match.group(1) == "your_project_name":
        pytest.skip("template not yet initialized via /init-from-template")

    env_example = (REPO_ROOT / "env.example").read_text()
    assert env_example != DEFAULT_ENV_EXAMPLE, (
        "pyproject.toml was renamed away from the template default but "
        "env.example still matches the untouched template placeholder "
        "byte-for-byte. Run docs/TEMPLATE_INIT.md Phase 2 step 1 (rewrite "
        "env.example for this project's real variables). If the template "
        "defaults are genuinely correct as-is, add a comment noting that "
        "review (e.g. '# reviewed: defaults are correct for this project') "
        "to acknowledge it and unblock this check."
    )


# Learning edge from the /pr-review runs on PR #64 and #69: the command files
# are prose specs that cross-reference their own numbered steps ("go to 8.8",
# "steps 4-5") and the PR template's headings ("the `## Done when` section").
# Every renumbering or heading rename silently broke one of those references
# until a reviewer happened to notice. These checks make the references a
# machine-evaluable gate instead.

COMMANDS_DIR = REPO_ROOT / ".claude" / "commands"
_FENCE = re.compile(r"^\s*```")
_TOP_STEP = re.compile(r"^(\d+)\. ")
_SUB_STEP = re.compile(r"^ +(\d+)\. ")
# "step 7", "steps 4-5", "step 8.8"; the trailing group collects the rest of
# a list or range: "4-5" (hyphen or en dash), "4 and 5", "4, 5".
_STEP_WORD = re.compile(
    r"\bsteps?\s+(\d+(?:\.\d+)?)((?:\s*(?:[\u2013-]|,|and)\s*\d+(?:\.\d+)?)*)", re.I
)
# A bare "8.8" counts as a sub-step reference only when the file defines
# sub-steps under step 8 — "Python 3.12" never has a sub-step 12 to resolve.
_DOTTED = re.compile(r"(?<![\w.`])(\d+)\.(\d+)(?!\w)(?!\.\d)")


def _prose_lines(text: str) -> list[tuple[int, str]]:
    # Numbered lines inside fenced code blocks are output samples, not steps.
    lines, in_fence = [], False
    for number, line in enumerate(text.splitlines(), start=1):
        if _FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            lines.append((number, line))
    return lines


def _defined_steps(text: str) -> set[str]:
    steps: set[str] = set()
    current = None
    for _, line in _prose_lines(text):
        if top := _TOP_STEP.match(line):
            current = top.group(1)
            steps.add(current)
        elif (sub := _SUB_STEP.match(line)) and current is not None:
            steps.add(f"{current}.{sub.group(1)}")
    return steps


def _step_references(text: str) -> list[tuple[int, str]]:
    defined = _defined_steps(text)
    parents_with_substeps = {step.split(".")[0] for step in defined if "." in step}
    refs: list[tuple[int, str]] = []
    for number, line in _prose_lines(text):
        for match in _STEP_WORD.finditer(line):
            refs.append((number, match.group(1)))
            refs.extend(
                (number, ref) for ref in re.findall(r"\d+(?:\.\d+)?", match.group(2))
            )
        for match in _DOTTED.finditer(line):
            if match.group(1) in parents_with_substeps:
                refs.append((number, f"{match.group(1)}.{match.group(2)}"))
    return refs


def test_command_step_references_resolve() -> None:
    dangling, total = [], 0
    for path in sorted(COMMANDS_DIR.glob("*.md")):
        text = path.read_text()
        defined = _defined_steps(text)
        for line, ref in _step_references(text):
            total += 1
            if ref not in defined:
                dangling.append(f"{path.relative_to(REPO_ROOT)}:{line}: step {ref}")
    assert total > 0, "no step references found — the reference regexes are broken"
    assert not dangling, (
        f"Command files reference steps they do not define (renumbered?): {dangling}"
    )


def test_step_reference_check_detects_dangling() -> None:
    spec = "1. First.\n2. Second, see step 3.\n   1. Sub.\n   2. Go to 2.9.\n"
    assert _defined_steps(spec) == {"1", "2", "2.1", "2.2"}
    assert [ref for _, ref in _step_references(spec)] == ["3", "2.9"]


def test_pr_template_sections_match_agents_md() -> None:
    agents = " ".join((REPO_ROOT / "AGENTS.md").read_text().split())
    match = re.search(r"pull_request_template\.md` \(sections: (.+?) —", agents)
    assert match, "AGENTS.md no longer lists the PR template sections"
    listed = match.group(1).split(", ")
    template = (REPO_ROOT / ".github" / "pull_request_template.md").read_text()
    headings = re.findall(r"(?m)^## (.+?)\s*$", template)
    assert listed == headings, (
        "AGENTS.md's PR-body section list and the `## ` headings in "
        ".github/pull_request_template.md have drifted apart"
    )


# Learning edge from /pr-review on PR #93: `(assumed)` Done-when lines written
# as prose tripped on built-in commands and gitignored directories, and the
# review could only read them, not run them. /start-task now types each line
# as an allowlisted command with its expected result or a `(manual)`
# statement, and /pr-review step 5 runs exactly that allowlist. The allowlist
# clause is spelled out in both command files; this is the one copy each must
# equal, from "exactly" to the clause's end, so that widening it in one place
# — inside the clause or appended to it — fails here.

DONE_WHEN_ALLOWLIST = (
    "`make check`, `make test`, `make lint` or `make typecheck`, or "
    "`pytest` whose arguments are only `-q`, `-k <word>` and paths of the form "
    "`tests/…/test_*.py` or a directory under `tests/`"
)
DONE_WHEN_MAKE_TARGETS = {"check", "test", "lint", "typecheck"}
DONE_WHEN_TAGS = ("(manual)", "(assumed)")
# The clause runs from "exactly" to the sentence that follows it in each file;
# anchoring the end is what makes an appended "or `scripts/`" fail.
_ALLOWLIST_CLAUSE = re.compile(r"exactly (.+?)(?= — no `\.\.`|\. Name a test)")
# The passage of each command file that defines the Done-when forms.
DONE_WHEN_PASSAGES = {
    "start-task.md": (
        "`Done when` is the task's definition of done",
        "Do not start editing files",
    ),
    "pr-review.md": ("**Done-when check.**", "Running a check is not a fix"),
}


def _passage(name: str) -> str:
    text = (COMMANDS_DIR / name).read_text()
    begin, stop = DONE_WHEN_PASSAGES[name]
    assert begin in text, (
        f".claude/commands/{name} lost its Done-when passage ({begin!r})"
    )
    passage = text.split(begin, 1)[1]
    assert stop in passage, (
        f".claude/commands/{name}: {stop!r} no longer follows {begin!r}"
    )
    # The files wrap prose at 72 columns; compare on single-spaced text.
    return " ".join(passage.split(stop, 1)[0].split())


@pytest.mark.parametrize("name", sorted(DONE_WHEN_PASSAGES))
def test_done_when_allowlist_sentence_matches(name: str) -> None:
    passage = _passage(name)
    clause = _ALLOWLIST_CLAUSE.search(passage)
    assert clause, f".claude/commands/{name}: no 'exactly …' allowlist clause found"
    assert clause.group(1) == DONE_WHEN_ALLOWLIST, (
        f".claude/commands/{name}: the Done-when allowlist reads "
        f"{clause.group(1)!r}, not {DONE_WHEN_ALLOWLIST!r} — /start-task and "
        "/pr-review step 5 must name the same commands, and widening either "
        "is a security change"
    )
    # A second permitted command anywhere else in the passage widens the
    # allowlist just as surely as an edit to the clause.
    targets = set(re.findall(r"`make (\w+)`", passage))
    assert targets <= DONE_WHEN_MAKE_TARGETS, (
        f".claude/commands/{name}: Done-when passage names make targets "
        f"{sorted(targets - DONE_WHEN_MAKE_TARGETS)} outside the allowlist"
    )
    missing = [tag for tag in DONE_WHEN_TAGS if tag not in passage]
    assert not missing, (
        f".claude/commands/{name}: Done-when passage lost tags {missing}"
    )


def test_done_when_tags_named_in_pr_template() -> None:
    template = (REPO_ROOT / ".github" / "pull_request_template.md").read_text()
    section = template.split("## Done when", 1)[1].split("\n## ", 1)[0]
    missing = [tag for tag in DONE_WHEN_TAGS if tag not in section]
    assert not missing, (
        "the `## Done when` comment in .github/pull_request_template.md no "
        f"longer explains the tags {missing}"
    )


# Learning edge from /pr-review on PR #93: the README's "Project structure"
# tree and its slash-command list are prose copies of the repository layout
# and of .claude/commands/, and both had drifted for weeks before a README
# rewrite noticed. These checks make the two copies a gate: every path the
# tree names must exist (gitignored runtime directories excepted), and every
# `/command` the README names must be a project command, a skill, or one of
# the Claude Code built-ins listed here.

README = REPO_ROOT / "README.md"
# Claude Code's own commands, which have no file under .claude/.
BUILTIN_SLASH_COMMANDS = {"clear", "code-review"}
# "├── name/   ← note" or "└── a, b, c"; the prefix is one 4-column group
# ("│   " or "    ") per nesting level.
_TREE_ENTRY = re.compile(r"^((?:(?:│|\s)\s{3})*)(?:├|└)── (.+?)\s*(?:←.*)?$")
_SLASH_COMMAND = re.compile(r"`/([a-z][a-z-]*)(?=[` ])")


def _fenced_block_after(text: str, heading: str) -> str:
    section = text.split(f"## {heading}", 1)[1]
    return section.split("```", 2)[1]


def _tree_paths(tree: str) -> list[str]:
    paths: list[str] = []
    parents: list[str] = []
    for line in tree.splitlines():
        match = _TREE_ENTRY.match(line)
        if not match:
            continue  # a continuation of the previous entry's note
        depth = len(match.group(1)) // 4
        for entry in match.group(2).split(", "):
            name = entry.strip().rstrip("/")
            if "<" in name:
                continue  # a placeholder such as skills/<name>/SKILL.md
            paths.append("/".join([*parents[:depth], name]))
        parents[depth:] = [name]
    return paths


def _gitignored(path: str) -> bool:
    # A directory-only pattern (`.claude/worktrees/`) matches a path that does
    # not exist only when the query carries the trailing slash; CI checks out
    # a tree without the runtime directories a local clone has grown.
    for candidate in (path, path + "/"):
        result = subprocess.run(
            ["git", "check-ignore", "-q", candidate],
            cwd=REPO_ROOT,
            capture_output=True,
        )
        if result.returncode == 0:
            return True
    return False


def test_readme_tree_paths_exist() -> None:
    tree = _fenced_block_after(README.read_text(), "Project structure")
    paths = _tree_paths(tree)
    assert len(paths) > 20, "the README tree parser found almost nothing"
    missing = [
        path
        for path in paths
        if not (REPO_ROOT / path).exists() and not _gitignored(path)
    ]
    assert not missing, (
        f"README.md 'Project structure' names paths that do not exist: {missing}"
    )


def test_readme_tree_parser_nests_paths() -> None:
    tree = (
        "├── top.md          ← a note\n"
        "├── pkg/\n"
        "│   ├── a.py, b.py\n"
        "│   │                    ← continued note\n"
        "│   └── sub/\n"
        "│       └── deep.txt\n"
        "└── skills/<name>/SKILL.md\n"
    )
    assert _tree_paths(tree) == [
        "top.md",
        "pkg",
        "pkg/a.py",
        "pkg/b.py",
        "pkg/sub",
        "pkg/sub/deep.txt",
    ]


def _slash_commands(text: str) -> list[tuple[int, str]]:
    return [
        (number, name)
        for number, line in _prose_lines(text)
        for name in _SLASH_COMMAND.findall(line)
    ]


def test_readme_slash_commands_exist() -> None:
    found = _slash_commands(README.read_text())
    assert found, "no `/command` mentions found — the regex is broken"
    unknown = [
        f"README.md:{line}: /{name}"
        for line, name in found
        if name not in BUILTIN_SLASH_COMMANDS
        and not (COMMANDS_DIR / f"{name}.md").exists()
        and not (REPO_ROOT / ".claude" / "skills" / name / "SKILL.md").exists()
    ]
    assert not unknown, (
        "README.md names slash commands with no file under .claude/commands/ "
        f"or .claude/skills/ (add to BUILTIN_SLASH_COMMANDS if built in): {unknown}"
    )


def test_readme_slash_command_parser_skips_code_blocks() -> None:
    text = "Run `/land 93`.\n```\n/not-a-command\n```\nThen `/clear`.\n"
    assert _slash_commands(text) == [(1, "land"), (5, "clear")]


# Learning edge from the Deploy runs on main after PR #71-#73: the preflight
# job listed self-hosted runners with GITHUB_TOKEN, which GitHub never grants
# the Administration permission that endpoint needs, so every run 403'd --
# with or without a runner. The workflow had been reviewed three times and
# never once executed its own check.


def test_deploy_preflight_does_not_list_runners_with_github_token() -> None:
    deploy = (REPO_ROOT / ".github" / "workflows" / "deploy.yml").read_text()
    assert "/actions/runners" in deploy, "preflight no longer checks for a runner"
    assert "secrets.GITHUB_TOKEN" not in deploy, (
        "deploy.yml uses GITHUB_TOKEN; it cannot be granted Administration: "
        "read, so listing /actions/runners with it always 403s. Use the "
        "RUNNER_CHECK_TOKEN secret (docs/EC2_DEPLOY.md)."
    )
    assert "secrets.RUNNER_CHECK_TOKEN" in deploy
    setup_doc = (REPO_ROOT / "docs" / "EC2_DEPLOY.md").read_text()
    for name in ("RUNNER_CHECK_TOKEN", "DEPLOY_ENABLED"):
        assert name in deploy and name in setup_doc, (
            f"{name} must be documented in docs/EC2_DEPLOY.md wherever "
            "deploy.yml depends on it"
        )


# /template-sync (docs/TEMPLATE_SYNC.md) hangs off two files that nothing
# else exercises: the baseline ini and the SessionStart hook script. The
# baseline follows the env.example pattern above — the template ships it
# empty, a renamed project must fill it (or delete the file to opt out).

TEMPLATE_SYNC_INI = REPO_ROOT / ".claude" / "template-sync.ini"


def _template_sync_commit() -> str:
    # Read through `git config -f`, as the drift-check hook does, so quoting
    # and whitespace are interpreted exactly once, by git.
    result = subprocess.run(
        ["git", "config", "-f", str(TEMPLATE_SYNC_INI), "template.commit"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, "template-sync.ini has no template.commit key"
    return result.stdout.strip()


def test_template_sync_baseline_set_after_rename() -> None:
    pyproject = (REPO_ROOT / "pyproject.toml").read_text()
    name_match = re.search(r'(?m)^name = "([^"]+)"', pyproject)
    assert name_match, "pyproject.toml has no [project] name field"
    if name_match.group(1) == "your_project_name":
        assert TEMPLATE_SYNC_INI.exists(), "the template must ship the baseline file"
        assert _template_sync_commit() == "", (
            "the template itself must ship .claude/template-sync.ini with an "
            "empty template.commit, or every downstream clone starts out "
            "believing it already reviewed up to that commit"
        )
        return
    if not TEMPLATE_SYNC_INI.exists():
        pytest.skip("project opted out of template sync (ini deleted)")
    assert re.fullmatch(r"[0-9a-f]{40}", _template_sync_commit()), (
        "pyproject.toml was renamed away from the template default but "
        ".claude/template-sync.ini has no full 40-hex template.commit. Run "
        "/template-sync --init (docs/TEMPLATE_INIT.md Phase 0 step 10) — it "
        "writes `git rev-parse` of the baseline, never an abbreviated SHA or "
        "a ref name — or delete the ini file if this project never wants "
        "template reviews."
    )


def test_settings_hook_scripts_exist_and_are_executable() -> None:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    commands = [
        hook["command"]
        for entries in settings.get("hooks", {}).values()
        for entry in entries
        for hook in entry.get("hooks", [])
        if hook.get("type") == "command"
    ]
    scripts = re.findall(r"\.claude/hooks/([\w.-]+)", " ".join(commands))
    assert scripts, "no .claude/hooks/ scripts referenced from settings.json"
    for name in scripts:
        path = REPO_ROOT / ".claude" / "hooks" / name
        assert path.is_file(), f"settings.json references missing hook {path}"
        assert os.access(path, os.X_OK), f"hook script is not executable: {path}"


# Carry-backs from japan-market-index's review of the template (2026-11):
# two committed config files were wrong in ways nothing executed locally.
# `:*` in a permission rule is a word-boundary wildcard, so `claude/:*`
# never matched `claude/foo`; a comment key inside `mcpServers` made Claude
# Code refuse the copied .mcp.json.


def test_permission_rules_do_not_put_a_wildcard_after_a_separator() -> None:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    rules = [
        rule for bucket in settings.get("permissions", {}).values() for rule in bucket
    ]
    assert rules, "settings.json has no permission rules"
    bad = [rule for rule in rules if re.search(r"[^\w.]:\*\)$", rule)]
    assert not bad, (
        f"`:*` only matches after a word boundary; use `prefix/*` instead: {bad}"
    )


def test_mcp_example_keeps_only_servers_under_mcp_servers() -> None:
    example = json.loads((REPO_ROOT / ".mcp.json.example").read_text())
    for name, server in example["mcpServers"].items():
        assert isinstance(server, dict) and ("command" in server or "url" in server), (
            f"mcpServers.{name} is not a server definition; move comments to the "
            "top level or Claude Code will not load the copied .mcp.json"
        )
        assert not any(key.startswith("$") for key in server), (
            f"mcpServers.{name} carries a comment key; keep server entries clean"
        )


# A `model` in a project settings file re-applies on every launch and outranks
# the user-level default that /model saves, so the committed settings.json
# dropped it. The example kept a live `"model"` key until a downstream review
# of #88-#90 (2026-11) noticed it reintroduced the override for whoever copied it.
@pytest.mark.parametrize(
    "name", [".claude/settings.json", ".claude/settings.local.json.example"]
)
def test_project_settings_do_not_pin_a_model(name: str) -> None:
    settings = json.loads((REPO_ROOT / name).read_text())
    assert "model" not in settings, (
        f"{name} sets `model`, which overrides each user's /model pick; "
        "describe it as an opt-in in $comment_model instead"
    )


def _bash_rule_matches(rule: str, command: str) -> bool:
    # Claude Code's two Bash wildcards: a trailing `:*` matches the prefix
    # itself or the prefix followed by a space (word boundary); a bare `*`
    # matches any characters, spaces and colons included.
    if not rule.startswith("Bash(") or not rule.endswith(")"):
        return False
    pattern = rule[len("Bash(") : -1]
    if pattern.endswith(":*"):
        prefix = pattern[:-2]
        return command == prefix or command.startswith(prefix + " ")
    return fnmatch.fnmatchcase(command, pattern)


def test_push_allow_rule_does_not_outrun_the_push_deny_rules() -> None:
    # Review finding on PR #88: `Bash(git push origin claude/*)` also matches
    # `git push origin claude/x --force` and `claude/x:main`, and the deny
    # rules only saw the flag or `main` right after `git push`. Deny wins over
    # allow, so every forbidden form must hit a deny rule.
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    allow = settings["permissions"]["allow"]
    deny = settings["permissions"]["deny"]
    forbidden = [
        "git push --force origin claude/x",
        "git push -f origin claude/x",
        "git push origin claude/x --force",
        "git push origin claude/x --force-with-lease",
        "git push origin claude/x -f",
        "git push origin claude/x:main",
        "git push origin claude/x:master",
        "git push origin claude/x main",
        "git push origin claude/x HEAD:refs/heads/main",
        "git push origin claude/x +claude/y",
        "git push origin claude/x --mirror",
        "git push origin main",
        "git push origin master",
    ]
    for command in forbidden:
        assert any(_bash_rule_matches(r, command) for r in deny), (
            f"no deny rule catches {command!r}"
        )
    permitted = ["git push origin claude/x", "git checkout -b claude/x"]
    for command in permitted:
        assert any(_bash_rule_matches(r, command) for r in allow), (
            f"no allow rule matches {command!r}"
        )
        assert not any(_bash_rule_matches(r, command) for r in deny), (
            f"a deny rule also matches {command!r}"
        )


# Learning edge from the /pr-review harness plan (item 5, 2026-11-30): a
# No action verdict is the command's own reading of the code, so step 7 hands
# up to three such refutations per round to the verifier agent. The step and
# the agent must share one verdict vocabulary, and the cap must stay visible
# — every call is an opus run — so both are pinned here against the agent's
# rubric.

VERIFIER_VERDICTS = ("CONFIRMED", "PLAUSIBLE", "REFUTED")
# The passage runs from its bold lead-in to the start of step 8.
_NO_ACTION_VERIFY = re.compile(
    r"\*\*Verify the No action bucket\*\*(.+?)\n8\. \*\*", re.S
)


def test_pr_review_no_action_bucket_is_verified() -> None:
    text = (COMMANDS_DIR / "pr-review.md").read_text()
    match = _NO_ACTION_VERIFY.search(text)
    assert match, (
        ".claude/commands/pr-review.md step 7 lost its 'Verify the No action "
        "bucket' passage, or step 8 no longer follows it"
    )
    passage = " ".join(match.group(1).split())
    assert "`verifier` agent" in passage, (
        "the No action verification must name the `verifier` agent"
    )
    assert "at most 3 per round" in passage, (
        "the per-round verifier cap must stay explicit (and small: opus calls)"
    )
    assert "not verified (cap)" in passage, (
        "items over the cap must be labelled, not silently left as No action"
    )
    missing = [v for v in VERIFIER_VERDICTS if f"`{v}`" not in passage]
    assert not missing, f"step 7 does not say what to do on verdict {missing}"
    # The verifier's verdict is about the claim it is handed. Hand it the
    # refutation and every verdict reads backwards (review of PR #101, R1).
    assert "the finding verbatim as the claim to verify" in passage, (
        "step 7 must hand the verifier the finding as the claim; a REFUTED "
        "verdict then means the finding is wrong, which is what keeps No action"
    )
    assert "refutation as the claim" not in passage
    # The agent's own rules allow a pytest run, and a test can write into the
    # tree; the --no-fix promise holds only if the prompt forbids execution.
    assert "do not run tests or scripts" in passage, (
        "step 7 must tell the verifier to read and cite only, or a verifier "
        "test run can leave files in the tree in --no-fix mode"
    )
    rubric = (REPO_ROOT / ".claude" / "agents" / "verifier.md").read_text()
    missing = [v for v in VERIFIER_VERDICTS if f"**{v}**" not in rubric]
    assert not missing, (
        f".claude/agents/verifier.md no longer defines the verdict {missing} "
        "that /pr-review step 7 branches on"
    )


# docs/TEMPLATE_INIT.md Phase 0 is where a downstream project turns the
# sandbox on; CLAUDE.md, README.md and the exit criteria all point at that
# step by number. Pin the step and the two things it claims about
# settings.local.json.example, so a renumbering or a changed example block
# fails here instead of leaving a stale pointer.
TEMPLATE_INIT = REPO_ROOT / "docs" / "TEMPLATE_INIT.md"
SETTINGS_LOCAL_EXAMPLE = REPO_ROOT / ".claude" / "settings.local.json.example"
_SANDBOX_STEP = re.compile(r"(?m)^(\d+)\. Enable the sandbox\b")


def _phase0_step(text: str, number: str) -> str:
    phase0 = text.split("## Phase 0")[1].split("## Phase 1")[0]
    steps = re.split(r"(?m)^(?=\d+\. )", phase0)
    (step,) = [s for s in steps if s.startswith(f"{number}. ")]
    return " ".join(step.split())


def test_template_init_requires_sandbox_step() -> None:
    text = TEMPLATE_INIT.read_text()
    phase0 = text.split("## Phase 0")[1].split("## Phase 1")[0]
    match = _SANDBOX_STEP.search(phase0)
    assert match, "docs/TEMPLATE_INIT.md Phase 0 lost its 'Enable the sandbox' step"
    number = match.group(1)
    step = _phase0_step(text, number)
    for needle in (
        "`.claude/settings.local.json.example`",
        "`.claude/settings.local.json`",
        "`network.allowedDomains`",
        "`sandbox.enabled` to `true`",
        "`sandbox.network.strictAllowlist: true`",
        "`sandbox.allowUnsandboxedCommands: false`",
        "`~/.claude/settings.json`",
    ):
        assert needle in step, f"the sandbox step no longer names {needle}"
    # Whole-number match: "step 1" must not be satisfied by "step 10".
    pointer = re.compile(rf"Phase 0 step {number}(?!\d)")
    exit_criteria = text.split("## Exit criteria")[1]
    assert pointer.search(exit_criteria), (
        "the exit criteria do not list the sandbox step"
    )
    for rel in ("CLAUDE.md", "README.md"):
        assert pointer.search((REPO_ROOT / rel).read_text()), (
            f"{rel} points at a different TEMPLATE_INIT step than the sandbox "
            f"step (Phase 0 step {number}) — renumbered?"
        )
    example = json.loads(SETTINGS_LOCAL_EXAMPLE.read_text())
    sandbox = example["sandbox"]
    assert sandbox["enabled"] is False, (
        "the example ships with the sandbox off (the domain list is per project)"
    )
    assert sandbox["allowUnsandboxedCommands"] is False
    assert sandbox["network"]["allowedDomains"], "the example needs a seed allowlist"
    # The step says strictAllowlist is honored only in user/managed settings;
    # shipping it in the project example would suggest otherwise.
    assert "strictAllowlist" not in sandbox.get("network", {})


# Learning edge from PR #99 (2026-11-29): /pr-review's autonomous report step
# told Claude to run `gh pr comment`, which no allow rule covered, so an
# unattended run would stall on a prompt nobody answers. The command files on
# the unattended path (`/start-task` → `/implement` → `/finish-task` →
# `/pr-review`) are
# scanned for every `gh` / `git` command they instruct; each must match an
# allow rule in .claude/settings.json and no deny rule. _NOT_PROMPT_FREE lists,
# with the reason, the mentions that are exempt: a command the file names but
# never runs, or one it does run whose prompt is kept on purpose — the stall
# is the decision, so it is written down here. A dead entry fails too, so the
# list stays honest.
#
# The human-initiated files (`/land`, `/template-sync`, `/init-from-template`)
# run with someone at the keyboard, so a prompt there is a pause, not a stall.
# They get the same scan under a weaker rule: a deny hit is still an error (the
# command could not run in any mode), and a command with no allow rule is
# recorded in _PROMPT_KEPT with why the prompt is wanted, so the interactive
# flows' prompts are a list, not a surprise. An entry whose command later
# gains an allow rule is stale and fails too (`git grep` was one, until
# `Bash(git grep:*)` was added).

UNATTENDED_COMMANDS = (
    "start-task.md",
    "implement.md",
    "finish-task.md",
    "pr-review.md",
)
_NOT_PROMPT_FREE = {
    ("pr-review.md", "git revert"): "names the undo a Fix must allow; never run",
    ("pr-review.md", "git restore"): (
        "step 9 names it as the human's discard choice under Left local; never run"
    ),
    ("finish-task.md", "gh pr merge"): "step 7 forbids it; merging is /land",
}
INTERACTIVE_COMMANDS = ("land.md", "template-sync.md", "init-from-template.md")
_PROMPT_KEPT = {
    ("land.md", "gh pr merge"): "the merge is the human's gate; no rule, by design",
    ("land.md", "gh pr merge x --merge --delete-branch"): (
        "step 3's merge; the prompt is the human's last look"
    ),
    ("template-sync.md", "git apply --check"): (
        "step 7 dry-runs a template diff; the prompt names the file"
    ),
    ("template-sync.md", "git apply --index"): (
        "step 7 writes a template diff into the index; the prompt names the file"
    ),
}
# `python3 scripts/` is the step scripts (`pr_review_steps.py`): stdlib-only, so
# the commands call them without the venv, and the call needs its own rule.
_INLINE_COMMAND = re.compile(r"`((?:gh |git |python3 scripts/)[^`]*)`")
_FENCED_COMMAND = re.compile(r"^\s*((?:gh |git |python3 scripts/).*)$")
_SHELL_SEPARATOR = re.compile(r"\s*(?:&&|\|\||;|\|)\s*")
_REDIRECT = re.compile(r"\s+\d?>.*$")
_PLACEHOLDER = re.compile(r"<[^<>]+>|\$ARGUMENTS")
# Placeholders that stand for the task branch: `git push origin claude/*`
# must match them, so they are filled with a claude/ name.
_BRANCH_PLACEHOLDERS = ("<headRefName>", "<current-branch>")


def _normalize_command(raw: str) -> list[str]:
    for placeholder in _BRANCH_PLACEHOLDERS:
        raw = raw.replace(placeholder, "claude/x")
    raw = _PLACEHOLDER.sub("x", raw)
    commands = []
    for piece in _SHELL_SEPARATOR.split(raw):
        piece = _REDIRECT.sub("", piece).strip()
        if piece.startswith(("gh ", "git ", "python3 scripts/")):
            commands.append(piece)
    return commands


def _instructed_commands(text: str) -> set[str]:
    # Prose is matched per paragraph, not per line: a reflowed code span
    # (`gh pr checks <number>` / `--watch` in finish-task.md) wraps onto the
    # next line, and a line-by-line scan would silently skip it.
    commands: set[str] = set()
    in_fence = False
    paragraph: list[str] = []

    def flush() -> None:
        for raw in _INLINE_COMMAND.findall(" ".join(paragraph)):
            commands.update(_normalize_command(raw))
        paragraph.clear()

    for line in text.splitlines():
        if _FENCE.match(line):
            flush()
            in_fence = not in_fence
            continue
        if in_fence:
            match = _FENCED_COMMAND.match(line)
            if match:
                commands.update(_normalize_command(match.group(1)))
        elif line.strip():
            paragraph.append(line.strip())
        else:
            flush()
    flush()
    return commands


def _unlisted_commands(
    names: tuple[str, ...], exemptions: dict[tuple[str, str], str]
) -> tuple[list[str], set[tuple[str, str]]]:
    """Instructed commands of *names* that hit a deny rule or have no allow rule,
    minus *exemptions*; also which exemptions were actually used."""

    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    allow = settings["permissions"]["allow"]
    deny = settings["permissions"]["deny"]
    exempted: set[tuple[str, str]] = set()
    problems = []
    for name in names:
        commands = _instructed_commands((COMMANDS_DIR / name).read_text())
        assert commands, f"{name} instructs no gh/git/python3 command — parser broke?"
        for command in sorted(commands):
            # A deny hit is checked before the exemptions: an exemption excuses
            # a missing allow rule, never a command no mode can run.
            if any(_bash_rule_matches(r, command) for r in deny):
                problems.append(f"{name}: {command!r} hits a deny rule")
            elif (name, command) in exemptions:
                exempted.add((name, command))
            elif not any(_bash_rule_matches(r, command) for r in allow):
                problems.append(f"{name}: {command!r} has no allow rule")
    return problems, exempted


def test_unattended_commands_are_allowlisted() -> None:
    problems, exempted = _unlisted_commands(UNATTENDED_COMMANDS, _NOT_PROMPT_FREE)
    assert not problems, (
        "an unattended run would stall on a permission prompt for:\n  "
        + "\n  ".join(problems)
        + "\nadd a `Bash(<tool> <subcommand>:*)` rule to .claude/settings.json, "
        "or list the mention in _NOT_PROMPT_FREE with why the file does not run "
        "it, or why the prompt is wanted"
    )
    dead = set(_NOT_PROMPT_FREE) - exempted
    assert not dead, f"_NOT_PROMPT_FREE entries no longer in the command files: {dead}"


def test_interactive_commands_prompts_are_recorded() -> None:
    problems, exempted = _unlisted_commands(INTERACTIVE_COMMANDS, _PROMPT_KEPT)
    assert not problems, (
        "an interactive command file instructs a gh/git command that is neither "
        "allowed nor recorded:\n  "
        + "\n  ".join(problems)
        + "\na deny hit cannot run in any mode — change the command file; a "
        "missing allow rule either gets a `Bash(<tool> <subcommand>:*)` rule in "
        ".claude/settings.json or an entry in _PROMPT_KEPT with why the prompt "
        "is wanted"
    )
    dead = set(_PROMPT_KEPT) - exempted
    assert not dead, f"_PROMPT_KEPT entries no longer in the command files: {dead}"
    # An entry is also stale once its command has gained an allow rule: the
    # scan above still counts it as used (exemptions are checked before the
    # allow rules), so rerun without exemptions and name the entries the
    # prompt-list no longer needs.
    unexempted, _ = _unlisted_commands(INTERACTIVE_COMMANDS, {})
    still_prompting = {
        (name, command)
        for name, command in _PROMPT_KEPT
        if f"{name}: {command!r} has no allow rule" in unexempted
    }
    stale = set(_PROMPT_KEPT) - still_prompting
    assert not stale, (
        f"_PROMPT_KEPT entries whose command now has an allow rule: {stale}"
    )


def test_allowlisted_command_parser_normalizes() -> None:
    text = (
        "Run `git checkout main && git pull --ff-only origin main`, then\n"
        "`gh pr diff <number> > <scratchpad>/r1.diff` and\n"
        "`git push origin <headRefName>` (never force).\n"
        "```bash\n"
        "git fetch origin --prune\n"
        "python scripts/x.py --flag\n"
        "```\n"
        "7. Start `gh pr checks <number>\n"
        "   --watch` in the background — the span wraps onto the next line.\n"
        "\n"
        "Plain git in prose and `make check` are not commands here.\n"
    )
    assert _instructed_commands(text) == {
        "git checkout main",
        "git pull --ff-only origin main",
        "gh pr diff x",
        "git push origin claude/x",
        "git fetch origin --prune",
        "gh pr checks x --watch",
    }
    # Probe: a command the files do not use today must reach the allow check
    # and find no rule, otherwise the tripwire above cannot fire.
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    probe = _instructed_commands("then `git stash` the rest")
    assert probe == {"git stash"}
    assert not any(
        _bash_rule_matches(r, "git stash") for r in settings["permissions"]["allow"]
    )


# The /implement loop measures the working tree against the branch point, so
# a commit by the agent would hide work from the scope count and from
# /finish-task's commit grouping. The agent file and the step 3 brief must
# both forbid it.
def test_implementer_agent_forbids_staging_and_committing() -> None:
    agent = (REPO_ROOT / ".claude" / "agents" / "implementer.md").read_text()
    missing = [c for c in ("`git add`", "`git commit`") if c not in agent]
    assert not missing, (
        f".claude/agents/implementer.md no longer forbids {missing}; the "
        "/implement loop would see a committed tree as no work"
    )
    command = (REPO_ROOT / ".claude" / "commands" / "implement.md").read_text()
    assert "**no `git add`, no `git commit`**" in command, (
        "/implement step 3 must keep repeating the no-commit rule the agent file states"
    )


# Stock macOS and many Linux images ship no bare `python`; the step scripts
# are stdlib-only, so the commands must call them with `python3`.
def test_command_docs_call_pr_review_steps_with_python3() -> None:
    bare = re.compile(r"(?<!\w)python scripts/pr_review_steps")
    offenders = [
        str(p.relative_to(REPO_ROOT))
        for p in (REPO_ROOT / ".claude").rglob("*.md")
        if bare.search(p.read_text())
    ]
    assert not offenders, f"bare `python scripts/pr_review_steps` in {offenders}"
    agents = " ".join((REPO_ROOT / "AGENTS.md").read_text().split())
    assert "in an interactive session, the review loop" not in agents
    assert "autonomous runs included" in agents


# Delegated decisions (AGENTS.md): the command files and CLAUDE.md defer to
# that section by name, so a rename would leave them pointing at nothing and
# sessions would fall back to asking. The always-ask list is what keeps the
# delegation safe; each guard below names one entry it must keep.
DELEGATION_HEADING = "## Delegated decisions"
DELEGATION_REFERRERS = (
    "CLAUDE.md",
    ".claude/commands/land.md",
    ".claude/commands/start-task.md",
    ".claude/commands/finish-task.md",
    ".claude/commands/template-sync.md",
    ".claude/commands/pr-review.md",
    "docs/branch-protection.md",
    "README.md",
)
ALWAYS_ASK_GUARDS = (
    "Spending money",
    "irreversible",
    "Sending anything outside the repo",
    "terms-of-service",
    "loosens one of them",
    "A merge whose gate above does not hold",
    "deploys to a live service",
    "narrows this always-ask list",
)


def _delegation_section() -> str:
    text = (REPO_ROOT / "AGENTS.md").read_text()
    assert DELEGATION_HEADING in text
    return text.split(DELEGATION_HEADING, 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize("name", DELEGATION_REFERRERS)
def test_delegation_referrers_name_the_agents_md_section(name: str) -> None:
    _delegation_section()
    text = " ".join((REPO_ROOT / name).read_text().split())
    assert "`AGENTS.md` → Delegated decisions" in text


def test_delegation_always_ask_list_keeps_its_guards() -> None:
    always_ask = _delegation_section().split("**Always ask", 1)[1]
    flat = " ".join(always_ask.split())
    missing = [guard for guard in ALWAYS_ASK_GUARDS if guard not in flat]
    assert not missing


def test_delegation_keeps_autonomous_runs_from_merging() -> None:
    section = " ".join(_delegation_section().split())
    assert "they still never merge" in section
