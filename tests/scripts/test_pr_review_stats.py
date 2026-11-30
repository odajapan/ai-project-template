"""Tests for ``scripts/pr_review_stats.py``.

``gh`` is the only system boundary and is mocked; nothing here touches the
network. ``scripts/`` is not a package, so it is put on ``sys.path`` directly
(see ``test_jira_task.py`` for why not a second ``conftest.py``).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import pr_review_stats as stats  # noqa: E402

MARKER = (
    "<!-- pr-review: date=2026-11-29 level=low mode=fix rounds=3 findings=7 "
    "fixed=5 asked=1 no_action=1 verified=1 overturned=0 head=4472def -->"
)
# A record written before step 7 counted its verifier calls (PRs #96-#102).
LEGACY_MARKER = (
    "<!-- pr-review: date=2026-11-30 level=high mode=no-fix rounds=1 "
    "findings=3 fixed=0 asked=1 no_action=1 head=abc1234 -->"
)


def _pr(number: int, body: str, title: str = "t") -> dict[str, object]:
    return {
        "number": number,
        "title": title,
        "url": f"https://github.com/o/r/pull/{number}",
        "body": body,
    }


# ---------------------------------------------------------------------------
# Parsing


def test_parse_markers_reads_every_comment_and_ignores_prose() -> None:
    body = (
        "## Summary\n\nText with key=value in prose.\n\n"
        + MARKER
        + "\n\n<!--  pr-review:  date=2026-11-30 level=high mode=no-fix rounds=1\n"
        "findings=2 fixed=0 asked=1 no_action=1 head=abc1234  -->\n"
        "<!-- an unrelated comment -->\n"
    )
    parsed = stats.parse_markers(body)
    assert [m["date"] for m in parsed] == ["2026-11-29", "2026-11-30"]
    assert parsed[1]["mode"] == "no-fix"
    assert set(parsed[0]) == set(stats.FIELDS)


def test_parse_markers_empty_body() -> None:
    assert stats.parse_markers("") == []
    assert stats.parse_markers(None) == []  # type: ignore[arg-type]  # gh may emit null


def test_runs_from_pr_builds_typed_runs() -> None:
    runs, warnings = stats.runs_from_pr(_pr(95, "intro\n" + MARKER, title="x"))
    assert warnings == []
    assert runs == [
        stats.Run(
            number=95,
            title="x",
            url="https://github.com/o/r/pull/95",
            date="2026-11-29",
            level="low",
            mode="fix",
            rounds=3,
            findings=7,
            fixed=5,
            asked=1,
            no_action=1,
            verified=1,
            overturned=0,
            head="4472def",
        )
    ]


def test_runs_from_pr_accepts_legacy_markers_without_verifier_counts() -> None:
    runs, warnings = stats.runs_from_pr(_pr(96, LEGACY_MARKER))
    assert warnings == []
    assert len(runs) == 1
    assert runs[0].no_action == 1
    assert runs[0].verified is None and runs[0].overturned is None


def test_runs_from_pr_rejects_half_of_the_verifier_pair() -> None:
    # Only a hand-edited marker can carry one of the two; record writes both.
    body = MARKER.replace(" overturned=0", "")
    runs, warnings = stats.runs_from_pr(_pr(9, body))
    assert runs == []
    assert warnings == ["#9 run 1: has ['verified'] without ['overturned']"]


def test_runs_from_pr_rejects_non_integer_verifier_counts() -> None:
    body = MARKER.replace("verified=1", "verified=one")
    runs, warnings = stats.runs_from_pr(_pr(8, body))
    assert runs == []
    assert len(warnings) == 1 and "one" in warnings[0]


def test_runs_from_pr_reports_malformed_markers_without_dropping_good_ones() -> None:
    body = (
        "<!-- pr-review: date=2026-11-29 level=low rounds=1 -->\n"
        "<!-- pr-review: date=2026-11-29 level=low mode=fix rounds=x findings=1 "
        "fixed=1 asked=0 no_action=0 head=abc -->\n" + MARKER
    )
    runs, warnings = stats.runs_from_pr(_pr(7, body))
    assert len(runs) == 1 and runs[0].rounds == 3
    assert len(warnings) == 2
    assert "missing" in warnings[0] and "'mode'" in warnings[0]
    assert warnings[1].startswith("#7 run 2:")


def test_collect_separates_unrecorded_prs() -> None:
    runs, unrecorded, warnings = stats.collect(
        [_pr(1, MARKER + "\n" + MARKER), _pr(2, "no record"), _pr(3, MARKER)]
    )
    assert [r.number for r in runs] == [1, 1, 3]
    assert unrecorded == [2]
    assert warnings == []


# ---------------------------------------------------------------------------
# Rendering


def test_render_table_and_totals() -> None:
    runs, unrecorded, warnings = stats.collect(
        [
            _pr(1, MARKER),
            _pr(2, LEGACY_MARKER),
            _pr(3, ""),
        ]
    )
    out = stats.render(runs, unrecorded, warnings)
    lines = out.splitlines()
    assert lines[0].split() == [
        "PR", "date", "level", "mode", "rounds", "find", "fix", "ask", "none",
        "verif", "over",
    ]  # fmt: skip
    assert lines[1].split() == [
        "#1",
        "2026-11-29",
        "low",
        "fix",
        "3",
        "7",
        "5",
        "1",
        "1",
        "1",
        "0",
    ]
    assert lines[2].split() == [
        "#2",
        "2026-11-30",
        "high",
        "no-fix",
        "1",
        "3",
        "0",
        "1",
        "1",
        "-",
        "-",
    ]
    assert "runs: 2 over 2 PRs; PRs without a record: 1" in out
    assert "rounds: 4 total, 2.0 per run" in out
    assert "findings: 10; fixed 5 (50%), asked 2 (20%), no action 2 (20%)" in out
    assert (
        "verified: 1 No-action items sent to the verifier over 1 runs; "
        "overturned 0 (0%); 1 runs predate the field" in out
    )
    assert "unrecorded: #3" in out
    assert "malformed" not in out


def test_render_with_no_runs_does_not_divide_by_zero() -> None:
    out = stats.render([], [4, 5], ["#4 run 1: missing ['head']"])
    assert "(no runs recorded)" in out
    assert "rounds: 0" in out
    assert "fixed 0, asked 0, no action 0" in out
    assert "verified: 0 No-action items sent to the verifier over 0 runs" in out
    assert "predate" not in out
    assert "malformed records:\n  #4 run 1: missing ['head']" in out


# ---------------------------------------------------------------------------
# gh boundary and CLI


def _completed(stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["gh"], returncode=0, stdout=stdout, stderr=""
    )


def test_fetch_prs_builds_the_gh_command() -> None:
    with mock.patch.object(
        stats.subprocess, "run", return_value=_completed("[]")
    ) as run:
        assert stats.fetch_prs("all", 20, "o/r") == []
    cmd = run.call_args.args[0]
    assert cmd[:3] == ["gh", "pr", "list"]
    assert cmd[cmd.index("--state") + 1] == "all"
    assert cmd[cmd.index("--limit") + 1] == "20"
    assert cmd[cmd.index("--json") + 1] == "number,title,url,body"
    assert cmd[-2:] == ["--repo", "o/r"]
    assert run.call_args.kwargs["check"] is True


def test_fetch_prs_omits_repo_by_default() -> None:
    with mock.patch.object(
        stats.subprocess, "run", return_value=_completed("[]")
    ) as run:
        stats.fetch_prs("merged", 100)
    assert "--repo" not in run.call_args.args[0]


def test_main_prints_table(capsys: pytest.CaptureFixture[str]) -> None:
    payload = json.dumps([_pr(95, MARKER)])
    with mock.patch.object(stats.subprocess, "run", return_value=_completed(payload)):
        assert stats.main([]) == 0
    out = capsys.readouterr().out
    assert "#95" in out and "runs: 1 over 1 PRs" in out


def test_main_json_dumps_runs(capsys: pytest.CaptureFixture[str]) -> None:
    payload = json.dumps([_pr(95, MARKER)])
    with mock.patch.object(stats.subprocess, "run", return_value=_completed(payload)):
        assert stats.main(["--json", "--state", "all"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == [
        {
            "number": 95, "title": "t", "url": "https://github.com/o/r/pull/95",
            "date": "2026-11-29", "level": "low", "mode": "fix", "rounds": 3,
            "findings": 7, "fixed": 5, "asked": 1, "no_action": 1, "verified": 1,
            "overturned": 0, "head": "4472def",
        }
    ]  # fmt: skip


def test_main_rejects_bad_limit_and_state() -> None:
    with pytest.raises(SystemExit):
        stats.main(["--limit", "0"])
    with pytest.raises(SystemExit):
        stats.main(["--state", "draft"])


def test_main_reports_gh_failure(capsys: pytest.CaptureFixture[str]) -> None:
    error = subprocess.CalledProcessError(1, ["gh"], stderr="not logged in\n")
    with (
        mock.patch.object(stats.subprocess, "run", side_effect=error),
        pytest.raises(SystemExit) as exc,
    ):
        stats.main([])
    assert "gh pr list failed: not logged in" in str(exc.value)


# ---------------------------------------------------------------------------
# /pr-review step 9a must write exactly what this script reads.

_COMMAND_FILE = REPO_ROOT / ".claude" / "commands" / "pr-review.md"
_MARKER_LINE = re.compile(r"^\s*(<!--\s*pr-review:.*?-->)\s*$", re.M)


def test_pr_review_command_marker_template_matches_fields() -> None:
    text = _COMMAND_FILE.read_text()
    templates = _MARKER_LINE.findall(text)
    assert len(templates) == 1, (
        ".claude/commands/pr-review.md must show the marker template exactly once"
    )
    keys = re.findall(r"(\w+)=<", templates[0])
    assert tuple(keys) == stats.FIELDS, (
        "the marker keys in .claude/commands/pr-review.md step 9a and FIELDS in "
        "scripts/pr_review_stats.py have drifted apart"
    )
    assert "scripts/pr_review_stats.py" in text
    assert "Record" in text.split("**Left local**", 1)[0]


def test_pr_review_record_step_precedes_report() -> None:
    # Learning edge from /pr-review on PR #96: the report's **Record** line
    # was defined before the step that produces it, so the report could not
    # be filled in as ordered. The record step must come first in the file.
    text = _COMMAND_FILE.read_text()
    record_step = text.index("**9a. Record the run**")
    report_step = text.index("**9b. Report**")
    record_line = text.index("- **Record**:")
    assert record_step < report_step < record_line, (
        ".claude/commands/pr-review.md: the record step (9a) must precede the "
        "report (9b) and its **Record** line"
    )
