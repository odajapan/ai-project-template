#!/usr/bin/env python3
"""The deterministic steps of ``/pr-review``, as subcommands.

Steps 1, 2, 3, 5 and 9a of ``.claude/commands/pr-review.md`` are rules —
which ``gh`` fields to read, which flags combine, when the local tree is fit
for a fix loop, which Done-when commands may run, when the run record may be
written — that the model used to apply by hand from the prose on every run.
This script is now where those rules live, with ``tests/scripts/`` holding
them: the command file names the subcommand, reads its one JSON object, and
says what to do with it. Steps 4 and 6-8 (lanes, review, triage, fixes)
stay with the model.

Each subcommand prints one JSON object on stdout. Exit 0 means "continue";
exit 1 means the command must stop, and the object carries ``error``::

    python3 scripts/pr_review_steps.py resolve > pr.json
    python3 scripts/pr_review_steps.py resolve --expect-base main \\
        --expect-head <sha> --no-body                     # the PR guard
    python3 scripts/pr_review_steps.py parse-args -- low --no-fix
    python3 scripts/pr_review_steps.py check-tree --mode fix --pr-file pr.json
    python3 scripts/pr_review_steps.py done-when --pr-file pr.json --run
    python3 scripts/pr_review_steps.py done-when --body-file done-when.md --run
    python3 scripts/pr_review_steps.py record --pr-file pr.json --level low \\
        --mode fix --rounds 2 --findings 3 --fixed 2 --asked 1 \\
        --no-action 0 --verified 1 --overturned 0 --head <sha> \\
        [--pushed-from <sha>]

Only ``record`` writes anything (the PR body, through ``gh pr edit``) and
only ``done-when --run`` executes a command from the PR body — and only one
the allowlist admits. Everything else reads ``gh`` and ``git``.

``done-when --body-file`` is the same check on a local file instead of the
PR: ``/implement`` writes the scope declaration's ``## Done when`` section to
the scratchpad and runs it before any PR exists, so the task's definition of
done is the loop's exit condition and not only the review's.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

# Same directory as this file: sys.path[0] when run as a script, and the tests
# put scripts/ on sys.path the same way.
import pr_review_stats as stats

PR_VIEW_FIELDS = (
    "number,state,baseRefName,headRefName,headRefOid,isCrossRepository,url,title,body"
)
LEVELS = ("low", "medium", "high", "ultra")
LEVEL_ALIASES = {"xhigh": "high", "max": "high"}
MODES = ("fix", "no-fix")
# Mirrors the allowlist sentence in start-task.md and pr-review.md step 5.
DONE_WHEN_MAKE_TARGETS = ("check", "test", "lint", "typecheck")
DONE_WHEN_HEADING = "## Done when"
DONE_WHEN_TAGS = ("manual", "assumed")
RECORD_RETRIES = 3
RECORD_RETRY_SECONDS = 5
OUTPUT_TAIL_LINES = 15

_SSH_REMOTE = re.compile(
    r"^(?:ssh://)?git@github\.com[:/](?P<repo>[^/\s]+/[^/\s]+?)(?:\.git)?/?$"
)
_HTTPS_REMOTE = re.compile(
    r"^https://github\.com/(?P<repo>[^/\s]+/[^/\s]+?)(?:\.git)?/?$"
)
_PR_URL = re.compile(r"^https://github\.com/(?P<repo>[^/\s]+/[^/\s]+)/pull/\d+$")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_ITEM_START = re.compile(r"^\s*[-*]\s+(.*)$")
_TAGS = re.compile(r"\s*\((?P<tags>(?:manual|assumed)(?:,\s*(?:manual|assumed))?)\)$")
_COMMAND_ITEM = re.compile(r"^`(?P<cmd>[^`]+)`\s*(?:→|->)\s*(?P<expected>.+)$")
_PYTEST_PATH = re.compile(r"^tests(?:/[A-Za-z0-9_.-]+)*/?$")
_TEST_FILE = re.compile(r"^test_[A-Za-z0-9_-]*\.py$")
_KEYWORD = re.compile(r"^\w+$")


class Stop(Exception):
    """The command must stop; the message is what the report says under Why."""


def run(cmd: Sequence[str], *, check: bool = True) -> str:
    """Run one ``gh`` / ``git`` command and return its stdout."""

    result = subprocess.run(list(cmd), check=False, capture_output=True, text=True)
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise Stop(f"{' '.join(cmd[:3])} failed: {detail}")
    return result.stdout


# --- step 1: resolve the PR, and the PR guard -------------------------------


def pr_view(number: int | None = None) -> dict[str, Any]:
    """``gh pr view`` for the current branch (or *number*) as a dict."""

    cmd = ["gh", "pr", "view"]
    if number is not None:
        cmd.append(str(number))
    cmd += ["--json", PR_VIEW_FIELDS]
    try:
        out = run(cmd)
    except Stop as exc:
        raise Stop(
            "no PR for the current branch, or gh is not authenticated "
            f"({exc}) — push the branch and open a PR first, or run "
            "/code-review <level> <path> for a pre-PR review"
        ) from exc
    pr: dict[str, Any] = json.loads(out)
    return pr


def resolve(
    *,
    number: int | None = None,
    expect_base: str | None = None,
    expect_head: str | None = None,
) -> dict[str, Any]:
    """Step 1. With the ``expect_*`` values of an earlier call it is the PR guard."""

    pr = pr_view(number)
    if pr.get("state") != "OPEN":
        raise Stop(
            f"PR #{pr.get('number')} is {pr.get('state')}, not OPEN — "
            "not reviewing a stale diff"
        )
    if expect_base is not None and pr.get("baseRefName") != expect_base:
        raise Stop(
            f"PR guard: base moved from {expect_base} to {pr.get('baseRefName')}"
        )
    if expect_head is not None and not _same_sha(pr.get("headRefOid", ""), expect_head):
        raise Stop(
            f"PR guard: head moved from {expect_head} to {pr.get('headRefOid')} "
            "— someone else pushed"
        )
    return pr


def _same_sha(full: str, other: str) -> bool:
    # Reports and markers carry short SHAs; gh returns the full one.
    shorter, longer = sorted((full, other), key=len)
    return len(shorter) >= 7 and longer.startswith(shorter)


# --- step 2: the command's own arguments -------------------------------------


def parse_review_args(
    words: Sequence[str], *, autonomous: bool = False
) -> dict[str, Any]:
    """Apply step 2 to ``$ARGUMENTS``; raises ``Stop`` with the rejection.

    *autonomous* rejects ``--post`` — the cloud review's findings would be
    posted from the user's account, and an unattended run posts only its
    own report (``--no-post`` passes) — and sets ``autonomous`` in the
    result so step 9b posts that report to the PR. The mode is not
    changed: an autonomous run uses the same fix loop as an interactive
    one.
    """

    tokens: list[str] = []
    for word in words:
        if word.startswith("--") and "=" in word:
            tokens.extend(word.split("=", 1))
        else:
            tokens.append(word)

    notes: list[str] = []
    levels: list[str] = []
    post_flags: list[str] = []
    other_flags: list[str] = []
    other_words: list[str] = []
    fix_flag = no_fix = comment = False
    max_findings: str | None = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        lower = token.lower()
        if lower in LEVEL_ALIASES:
            levels.append(LEVEL_ALIASES[lower])
            notes.append(f"{token} is accepted as {LEVEL_ALIASES[lower]}")
        elif lower in LEVELS:
            levels.append(lower)
        elif token == "--no-fix":
            no_fix = True
        elif token == "--fix":
            fix_flag = True
        elif token == "--comment":
            comment = True
        elif token in ("--post", "--no-post"):
            post_flags.append(token)
        elif token == "--max-findings":
            value = tokens[index + 1] if index + 1 < len(tokens) else None
            valid = value in ("all", "default") or (
                value is not None and value.isdecimal() and int(value) > 0
            )
            if not valid:
                got = f", not {value!r}" if value is not None else " (none given)"
                raise Stop(
                    f"--max-findings needs a positive integer, all, or default{got}"
                )
            max_findings = value
            index += 1
        elif token.startswith("--"):
            other_flags.append(token)
        else:
            other_words.append(token)
        index += 1

    if autonomous and "--post" in post_flags:
        raise Stop(
            "autonomous run: --post is rejected — it posts the cloud review's "
            "findings from your account; the run posts only its own report"
        )

    extra = other_words + levels[1:]
    if extra:
        raise Stop(
            f"unexpected argument(s) {extra} — for a custom target (a path, a PR "
            "number, a second level) call /code-review directly"
        )
    level = levels[0] if levels else "low"
    ultra = level == "ultra"
    if fix_flag and no_fix:
        raise Stop("--fix and --no-fix contradict each other")
    if fix_flag and ultra:
        raise Stop(
            "ultra with --fix is rejected: the cloud review returns its findings "
            "later, so there is nothing to fix in this turn"
        )
    if fix_flag:
        notes.append("--fix is a no-op: fixing is the default")
    if comment:
        raise Stop(
            "--comment is rejected: the agent cannot post to the PR; run "
            "/code-review <level> <PR number> --comment directly"
        )
    if post_flags and not ultra:
        raise Stop(f"{' '.join(post_flags)} is allowed only with ultra")
    if other_flags and not ultra:
        raise Stop(f"unknown flag(s) {other_flags}: the agent takes no flags")

    forward = post_flags + other_flags
    cap: int | None = None
    if max_findings is not None:
        if ultra:
            forward += ["--max-findings", max_findings]
        elif max_findings.isdecimal():
            cap = int(max_findings)
    return {
        "level": level,
        "mode": "no-fix" if (no_fix or ultra) else "fix",
        "max_findings": cap,
        "forward": forward,
        "notes": notes,
        "autonomous": autonomous,
    }


# --- step 3: the local tree ---------------------------------------------------


def repo_of_remote(url: str) -> str | None:
    """``owner/repo`` of a GitHub remote URL in SSH or HTTPS form, lower-cased."""

    for pattern in (_SSH_REMOTE, _HTTPS_REMOTE):
        if match := pattern.match(url.strip()):
            return match.group("repo").lower()
    return None


def repo_of_pr_url(url: str) -> str | None:
    """``owner/repo`` of a ``https://github.com/<owner>/<repo>/pull/<n>`` URL."""

    match = _PR_URL.match(url.strip())
    return match.group("repo").lower() if match else None


def check_tree(pr: dict[str, Any], mode: str) -> dict[str, Any]:
    """Step 3: is the checkout fit for *mode*? ``errors`` non-empty means stop."""

    head = run(["git", "rev-parse", "HEAD"]).strip()
    result: dict[str, Any] = {"ok": True, "head": head, "warnings": [], "errors": []}
    pr_head = str(pr.get("headRefOid", ""))
    if mode == "no-fix":
        if not _same_sha(head, pr_head):
            result["warnings"].append(
                f"local HEAD {head[:7]} is not the PR head {pr_head[:7]}: the "
                "diff is the pushed version while the surrounding code the "
                "agent reads is the local checkout, so local-only commits are "
                "not in the diff"
            )
        return result

    errors: list[str] = []
    if pr.get("isCrossRepository"):
        errors.append("the PR comes from a fork (isCrossRepository)")
    remote = run(["git", "remote", "get-url", "origin"], check=False).strip()
    pr_repo = repo_of_pr_url(str(pr.get("url", "")))
    if pr_repo is None or repo_of_remote(remote) != pr_repo:
        errors.append(
            f"origin ({remote or 'missing'}) is not the PR's repository "
            f"({pr.get('url')}) — fix commits are pushed to origin"
        )
    branch = run(["git", "branch", "--show-current"]).strip()
    if branch != pr.get("headRefName"):
        errors.append(
            f"current branch {branch!r} is not the PR head {pr.get('headRefName')!r}"
        )
    if branch in ("main", "master"):
        errors.append(f"current branch is {branch}")
    if not _same_sha(head, pr_head):
        errors.append(
            f"local HEAD {head[:7]} is not the PR head {pr_head[:7]} — push or "
            "pull first"
        )
    if run(["git", "status", "--porcelain"]).strip():
        errors.append("the working tree is not clean — commit or stash first")
    result["errors"] = errors
    result["ok"] = not errors
    if errors:
        result["error"] = "fix loop refused: " + "; ".join(errors)
    return result


# --- step 5: the Done-when section --------------------------------------------


def done_when_section(body: str) -> str | None:
    """The text under ``## Done when`` up to the next ``## `` heading, or None."""

    lines = (body or "").splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.strip() == DONE_WHEN_HEADING), None
    )
    if start is None:
        return None
    section: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        section.append(line)
    return "\n".join(section)


def done_when_items(section: str) -> list[str]:
    """The list items of a Done-when section, continuation lines joined."""

    items: list[str] = []
    for line in _HTML_COMMENT.sub("", section).splitlines():
        if match := _ITEM_START.match(line):
            items.append(match.group(1).strip())
        elif items and line.strip():
            items[-1] = f"{items[-1]} {line.strip()}"
    return [item for item in items if item]


def is_allowlisted(argv: Sequence[str]) -> bool:
    """Step 5's command allowlist, on the parsed command (not its text)."""

    if not argv:
        return False
    if argv[0] == "make":
        return len(argv) == 2 and argv[1] in DONE_WHEN_MAKE_TARGETS
    if argv[0] != "pytest":
        return False
    rest = list(argv[1:])
    index = 0
    while index < len(rest):
        arg = rest[index]
        if arg == "-k":
            index += 1
            if index >= len(rest) or not _KEYWORD.match(rest[index]):
                return False
        elif arg != "-q":
            if not _PYTEST_PATH.match(arg) or ".." in arg.split("/"):
                return False
            # A dotted last component is a file: only test_*.py may run
            # (pytest collects test*.txt as doctests).
            last = arg.rstrip("/").rsplit("/", 1)[-1]
            if "." in last and not _TEST_FILE.match(last):
                return False
        index += 1
    return True


def classify_done_when(body: str, *, cross_repository: bool = False) -> dict[str, Any]:
    """Step 5 without running anything: each item's kind and whether it may run."""

    section = done_when_section(body)
    if section is None:
        return {"status": "missing", "items": []}
    items = done_when_items(section)
    if not items:
        return {"status": "placeholder", "items": []}

    out: list[dict[str, Any]] = []
    for text in items:
        tags: list[str] = []
        core = text
        if match := _TAGS.search(text):
            tags = [tag.strip() for tag in match.group("tags").split(",")]
            core = text[: match.start()].rstrip()
        item: dict[str, Any] = {"text": text, "assumed": "assumed" in tags}
        if command := _COMMAND_ITEM.match(core):
            try:
                argv = shlex.split(command.group("cmd"))
            except ValueError:
                argv = []
            allowed = is_allowlisted(argv)
            runnable = allowed and not cross_repository
            if runnable:
                reason = None
            elif allowed:
                reason = "not run (PR comes from a fork)"
            else:
                reason = "not run (not on the allowlist)"
            item.update(
                kind="command",
                argv=argv,
                expected=command.group("expected").strip(),
                runnable=runnable,
                reason=reason,
            )
        elif "manual" in tags:
            item["kind"] = "manual"
        else:
            item["kind"] = "untyped"
        out.append(item)
    return {"status": "ok", "items": out}


def checkout_python(cwd: Path) -> str:
    """The interpreter whose ``pytest`` tests this checkout: its .venv, else ours."""

    venv_python = cwd / ".venv" / "bin" / "python"
    return str(venv_python) if venv_python.exists() else sys.executable


def command_to_run(argv: Sequence[str], cwd: Path) -> list[str]:
    """``make`` uses the checkout's .venv itself; ``pytest`` must be made to."""

    if argv and argv[0] == "pytest":
        return [checkout_python(cwd), "-m", "pytest", *argv[1:]]
    return list(argv)


_PYTEST_SUMMARY_PREFIXES = ("FAILED ", "ERROR ")


def failure_signature(output: Sequence[str]) -> list[str]:
    """What makes two failing runs the same failure, for /implement's repeat stop.

    pytest's short-summary lines name the failing tests (the message after
    `` - `` is dropped: it can carry addresses and timings); when there are
    none — ruff, mypy, make's own ``Error 1`` — the tail with every digit
    replaced, so run times, counts and line numbers do not tell runs apart.
    """

    summary = {
        line.split(" - ", 1)[0]
        for line in output
        if line.startswith(_PYTEST_SUMMARY_PREFIXES)
    }
    if summary:
        return sorted(summary)
    return [re.sub(r"\d+", "#", line) for line in output[-OUTPUT_TAIL_LINES:]]


def run_done_when_commands(result: dict[str, Any], cwd: Path) -> dict[str, Any]:
    """Run every ``runnable`` item of *result* in *cwd*; record exit code, tail,
    and — on failure — the ``failure_signature``."""

    for item in result["items"]:
        if not item.get("runnable"):
            continue
        command = command_to_run(item["argv"], cwd)
        item["ran"] = command
        try:
            completed = subprocess.run(
                command, cwd=cwd, check=False, capture_output=True, text=True
            )
        except OSError as exc:
            item["exit_code"] = None
            item["output_tail"] = [f"could not run {command[0]}: {exc}"]
            continue
        output = completed.stdout.splitlines() + completed.stderr.splitlines()
        item["exit_code"] = completed.returncode
        item["output_tail"] = output[-OUTPUT_TAIL_LINES:]
        item["failure_signature"] = (
            None if completed.returncode == 0 else failure_signature(output)
        )
    return result


# --- step 9a: the run record --------------------------------------------------


def marker(fields: dict[str, Any]) -> str:
    """The HTML comment ``scripts/pr_review_stats.py`` reads back."""

    pairs = " ".join(f"{key}={fields[key]}" for key in stats.FIELDS)
    return f"<!-- {stats.MARKER_PREFIX} {pairs} -->"


def record(
    number: int,
    fields: dict[str, Any],
    *,
    pushed_from: str | None = None,
    view: Callable[[int], dict[str, Any]] = pr_view,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Step 9a: append the marker to the PR body if the PR is still the one reviewed."""

    line = marker(fields)
    try:
        pr = view(number)
    except Stop as exc:
        return {"written": False, "marker": line, "reason": str(exc)}
    # Right after a push the API can return the previous head for a few seconds.
    retries = 0
    while (
        pushed_from
        and _same_sha(str(pr.get("headRefOid", "")), pushed_from)
        and retries < RECORD_RETRIES
    ):
        sleep(RECORD_RETRY_SECONDS)
        try:
            pr = view(number)
        except Stop as exc:
            return {"written": False, "marker": line, "reason": str(exc)}
        retries += 1

    head = str(pr.get("headRefOid", ""))
    reason: str | None = None
    if pr.get("state") != "OPEN":
        reason = f"PR is {pr.get('state')}, not OPEN"
    elif pr.get("isCrossRepository"):
        reason = "PR comes from a fork"
    elif not _same_sha(head, str(fields["head"])):
        reason = f"PR head is {head[:7]}, not {fields['head']} — someone else pushed"
    if reason is not None:
        return {"written": False, "marker": line, "reason": reason}

    body = str(pr.get("body") or "").rstrip("\n")
    with tempfile.TemporaryDirectory() as tmp:
        body_file = Path(tmp) / "body.md"
        body_file.write_text(f"{body}\n\n{line}\n")
        try:
            run(["gh", "pr", "edit", str(number), "--body-file", str(body_file)])
        except Stop as exc:
            return {"written": False, "marker": line, "reason": str(exc)}
    return {"written": True, "marker": line, "reason": None}


# --- CLI ----------------------------------------------------------------------


def _load_pr(path: str) -> dict[str, Any]:
    try:
        pr: dict[str, Any] = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise Stop(f"cannot read the PR file {path}: {exc}") from exc
    return pr


def _read_body(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError as exc:
        raise Stop(f"cannot read the Done-when file {path}: {exc}") from exc


class _Parser(argparse.ArgumentParser):
    """Usage errors become a Stop, so every exit-1 output is the same JSON shape."""

    def error(self, message: str) -> NoReturn:
        raise Stop(f"{self.prog}: {message}")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        description="Run the deterministic steps of /pr-review; one JSON object each."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_resolve = sub.add_parser("resolve", help="step 1 (and the PR guard)")
    p_resolve.add_argument("--number", type=int, default=None)
    p_resolve.add_argument("--expect-base", default=None, metavar="BRANCH")
    p_resolve.add_argument("--expect-head", default=None, metavar="SHA")
    p_resolve.add_argument(
        "--no-body", action="store_true", help="omit the body (guard calls)"
    )

    sub.add_parser("parse-args", help="step 2: parse-args -- <$ARGUMENTS>")

    p_tree = sub.add_parser("check-tree", help="step 3")
    p_tree.add_argument("--mode", choices=MODES, required=True)
    p_tree.add_argument("--pr-file", required=True, help="output of resolve")

    p_done = sub.add_parser("done-when", help="step 5 (and the /implement check)")
    done_source = p_done.add_mutually_exclusive_group(required=True)
    done_source.add_argument("--pr-file", help="output of resolve")
    done_source.add_argument(
        "--body-file",
        help="a local file holding the `## Done when` section (/implement)",
    )
    p_done.add_argument(
        "--run", action="store_true", help="run the allowlisted commands"
    )

    p_record = sub.add_parser("record", help="step 9a")
    p_record.add_argument("--pr-file", required=True, help="output of resolve")
    p_record.add_argument("--date", default=dt.date.today().isoformat())
    p_record.add_argument("--level", choices=LEVELS[:-1], required=True)
    p_record.add_argument("--mode", choices=MODES, required=True)
    for name in stats.INT_FIELDS:
        p_record.add_argument(f"--{name.replace('_', '-')}", type=int, required=True)
    p_record.add_argument("--head", required=True, metavar="SHA")
    p_record.add_argument(
        "--pushed-from",
        default=None,
        metavar="SHA",
        help="the head before 8.8's push; retried while gh still reports it",
    )
    return parser


def _dispatch(argv: list[str]) -> dict[str, Any]:
    args = _build_parser().parse_args(argv)
    if args.command == "resolve":
        pr = resolve(
            number=args.number,
            expect_base=args.expect_base,
            expect_head=args.expect_head,
        )
        if args.no_body:
            pr.pop("body", None)
        return pr
    if args.command == "check-tree":
        return check_tree(_load_pr(args.pr_file), args.mode)
    if args.command == "done-when":
        if args.body_file:
            # A local file is this checkout's own declaration, never a fork's.
            result = classify_done_when(_read_body(args.body_file))
        else:
            pr = _load_pr(args.pr_file)
            result = classify_done_when(
                str(pr.get("body") or ""),
                cross_repository=bool(pr.get("isCrossRepository")),
            )
        if args.run:
            top = run(["git", "rev-parse", "--show-toplevel"]).strip()
            run_done_when_commands(result, Path(top))
        return result
    pr = _load_pr(args.pr_file)
    negative = [name for name in stats.INT_FIELDS if getattr(args, name) < 0]
    if negative:
        raise Stop(f"counts cannot be negative: {negative}")
    if args.overturned > args.verified:
        raise Stop(
            f"overturned ({args.overturned}) cannot exceed verified "
            f"({args.verified}): only an item the verifier saw can be overturned"
        )
    fields = {key: getattr(args, key) for key in stats.FIELDS}
    return record(int(pr["number"]), fields, pushed_from=args.pushed_from)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv[:1] == ["parse-args"]:
            rest = argv[1:]
            autonomous = rest[:1] == ["--autonomous"]
            if autonomous:
                rest = rest[1:]
            words = rest[1:] if rest[:1] == ["--"] else rest
            result = parse_review_args(words, autonomous=autonomous)
        else:
            result = _dispatch(argv)
    except Stop as exc:
        result = {"error": str(exc)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if "error" in result else 0


if __name__ == "__main__":  # pragma: no cover - manual script entry point
    raise SystemExit(main())
