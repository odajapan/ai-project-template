#!/usr/bin/env python3
"""Aggregate the run records ``/pr-review`` leaves in PR bodies.

``/pr-review`` step 9 appends one HTML comment per run to the PR body::

    <!-- pr-review: date=2026-11-29 level=low mode=fix rounds=3 findings=7
         fixed=5 asked=1 no_action=1 verified=1 overturned=0 head=4472def -->

(on one line). The comment does not render, so the body reads the same; this
script reads the comments back with ``gh pr list --json`` and prints one row
per run plus the totals, so "how many rounds does a PR take, and how much of
it is fixed without a human" is answered from the PRs rather than from memory.

Run from any checkout with ``gh`` authenticated::

    python3 scripts/pr_review_stats.py                 # merged PRs, newest 100
    python3 scripts/pr_review_stats.py --state all --limit 200
    python3 scripts/pr_review_stats.py --json          # the parsed runs as JSON
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Any

MARKER_PREFIX = "pr-review:"
# Every key a marker carries, in the order /pr-review writes them. The test
# suite holds .claude/commands/pr-review.md to this tuple.
FIELDS = (
    "date",
    "level",
    "mode",
    "rounds",
    "findings",
    "fixed",
    "asked",
    "no_action",
    "verified",
    "overturned",
    "head",
)
INT_FIELDS = (
    "rounds",
    "findings",
    "fixed",
    "asked",
    "no_action",
    "verified",
    "overturned",
)
# Step 7's verifier counts were added after the first records were written;
# a marker without them is an older run, not a malformed one.
OPTIONAL_FIELDS = ("verified", "overturned")
PR_STATES = ("merged", "open", "closed", "all")

_MARKER = re.compile(rf"<!--\s*{re.escape(MARKER_PREFIX)}\s*(.*?)\s*-->", re.S)
_TOKEN = re.compile(r"(\w+)=(\S+)")


@dataclass(frozen=True)
class Run:
    """One ``/pr-review`` run, as recorded in a PR body."""

    number: int
    title: str
    url: str
    date: str
    level: str
    mode: str
    rounds: int
    findings: int
    fixed: int
    asked: int
    no_action: int
    verified: int | None
    overturned: int | None
    head: str


def parse_markers(body: str) -> list[dict[str, str]]:
    """Return the ``key=value`` pairs of every marker comment in *body*."""

    return [dict(_TOKEN.findall(inner)) for inner in _MARKER.findall(body or "")]


def runs_from_pr(pr: dict[str, Any]) -> tuple[list[Run], list[str]]:
    """Parse one PR's markers into runs; malformed markers become warnings."""

    runs: list[Run] = []
    warnings: list[str] = []
    for index, fields in enumerate(parse_markers(pr.get("body", "")), start=1):
        missing = [
            key for key in FIELDS if key not in fields and key not in OPTIONAL_FIELDS
        ]
        if missing:
            warnings.append(f"#{pr['number']} run {index}: missing {missing}")
            continue
        present = [key for key in OPTIONAL_FIELDS if key in fields]
        if present and len(present) < len(OPTIONAL_FIELDS):
            warnings.append(
                f"#{pr['number']} run {index}: has {present} without "
                f"{[key for key in OPTIONAL_FIELDS if key not in fields]}"
            )
            continue
        try:
            counts = {key: int(fields[key]) for key in INT_FIELDS if key in fields}
        except ValueError as exc:
            warnings.append(f"#{pr['number']} run {index}: {exc}")
            continue
        runs.append(
            Run(
                number=int(pr["number"]),
                title=pr.get("title", ""),
                url=pr.get("url", ""),
                date=fields["date"],
                level=fields["level"],
                mode=fields["mode"],
                head=fields["head"],
                rounds=counts["rounds"],
                findings=counts["findings"],
                fixed=counts["fixed"],
                asked=counts["asked"],
                no_action=counts["no_action"],
                verified=counts.get("verified"),
                overturned=counts.get("overturned"),
            )
        )
    return runs, warnings


def collect(prs: list[dict[str, Any]]) -> tuple[list[Run], list[int], list[str]]:
    """Split *prs* into runs, PR numbers with no record, and warnings."""

    runs: list[Run] = []
    unrecorded: list[int] = []
    warnings: list[str] = []
    for pr in prs:
        pr_runs, pr_warnings = runs_from_pr(pr)
        runs.extend(pr_runs)
        warnings.extend(pr_warnings)
        if not pr_runs:
            unrecorded.append(int(pr["number"]))
    return runs, unrecorded, warnings


def fetch_prs(state: str, limit: int, repo: str | None = None) -> list[dict[str, Any]]:
    """List PRs through ``gh``; the body is where the markers live."""

    cmd = [
        "gh",
        "pr",
        "list",
        "--state",
        state,
        "--limit",
        str(limit),
        "--json",
        "number,title,url,body",
    ]
    if repo:
        cmd += ["--repo", repo]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    prs: list[dict[str, Any]] = json.loads(result.stdout)
    return prs


def _share(part: int, whole: int) -> str:
    return f"{part} ({100 * part // whole}%)" if whole else "0"


def _cell(count: int | None) -> str:
    return "-" if count is None else str(count)


def render(runs: list[Run], unrecorded: list[int], warnings: list[str]) -> str:
    """The per-run table followed by the totals."""

    header = (
        "PR",
        "date",
        "level",
        "mode",
        "rounds",
        "find",
        "fix",
        "ask",
        "none",
        "verif",
        "over",
    )
    rows = [
        (
            f"#{run.number}",
            run.date,
            run.level,
            run.mode,
            str(run.rounds),
            str(run.findings),
            str(run.fixed),
            str(run.asked),
            str(run.no_action),
            _cell(run.verified),
            _cell(run.overturned),
        )
        for run in sorted(runs, key=lambda run: (run.number, run.date))
    ]
    widths = [
        max(len(cell) for cell in column) for column in zip(header, *rows, strict=True)
    ]
    lines = [
        "  ".join(
            cell.ljust(w) for cell, w in zip(header, widths, strict=True)
        ).rstrip()
    ]
    lines += [
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]
    if not rows:
        lines.append("(no runs recorded)")

    recorded = sorted({run.number for run in runs})
    findings = sum(run.findings for run in runs)
    rounds = sum(run.rounds for run in runs)
    lines += [
        "",
        f"runs: {len(runs)} over {len(recorded)} PRs; "
        f"PRs without a record: {len(unrecorded)}",
        f"rounds: {rounds} total, {rounds / len(runs):.1f} per run"
        if runs
        else "rounds: 0",
        f"findings: {findings}; fixed {_share(sum(r.fixed for r in runs), findings)}, "
        f"asked {_share(sum(r.asked for r in runs), findings)}, "
        f"no action {_share(sum(r.no_action for r in runs), findings)}",
    ]
    checked = [run for run in runs if run.verified is not None]
    verified = sum(run.verified or 0 for run in checked)
    overturned = sum(run.overturned or 0 for run in checked)
    verifier_line = (
        f"verified: {verified} No-action items sent to the verifier over "
        f"{len(checked)} runs; overturned {_share(overturned, verified)}"
    )
    if len(checked) < len(runs):
        verifier_line += f"; {len(runs) - len(checked)} runs predate the field"
    lines.append(verifier_line)
    if unrecorded:
        lines.append("unrecorded: " + ", ".join(f"#{n}" for n in unrecorded))
    if warnings:
        lines += ["", "malformed records:", *(f"  {w}" for w in warnings)]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Aggregate the /pr-review run records left in PR bodies."
    )
    parser.add_argument("--state", choices=PR_STATES, default="merged")
    parser.add_argument("--limit", type=int, default=100, help="newest N PRs")
    parser.add_argument("--repo", default=None, help="OWNER/REPO (default: cwd)")
    parser.add_argument(
        "--json", action="store_true", help="print the parsed runs as JSON"
    )
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be a positive integer")

    try:
        prs = fetch_prs(args.state, args.limit, args.repo)
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        sys.exit(f"gh pr list failed: {detail.strip()}")

    runs, unrecorded, warnings = collect(prs)
    if args.json:
        print(json.dumps([asdict(run) for run in runs], indent=2))
    else:
        print(render(runs, unrecorded, warnings), end="")
    return 0


if __name__ == "__main__":  # pragma: no cover - manual script entry point
    raise SystemExit(main())
