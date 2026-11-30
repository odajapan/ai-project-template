"""Tests for ``scripts/pr_review_steps.py``.

``gh`` and ``git`` are the system boundary and are mocked through
``subprocess.run``; nothing here touches the network or the real checkout.
``scripts/`` is not a package, so it is put on ``sys.path`` directly (see
``test_jira_task.py`` for why not a second ``conftest.py``).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import pr_review_stats as stats  # noqa: E402
import pr_review_steps as steps  # noqa: E402

HEAD = "1492275aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER = "348575abbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
BODY = (
    "## Summary\n\nx\n\n## Done when\n\n"
    "<!-- The task's definition of done -->\n\n"
    "- `make check` → exit 0\n"
    "- `pytest tests/scripts/test_pr_review_stats.py -q` → all passed\n"
    "  (assumed)\n"
    "- the two files agree (manual)\n"
    "- `rg --pre cat .env` → nothing\n"
    "- it looks right (assumed)\n"
    "- it looks right\n\n"
    "## Verification steps\n\n1. x\n"
)


def _pr(**overrides: Any) -> dict[str, Any]:
    pr: dict[str, Any] = {
        "number": 96,
        "state": "OPEN",
        "baseRefName": "main",
        "headRefName": "claude/x",
        "headRefOid": HEAD,
        "isCrossRepository": False,
        "url": "https://github.com/odajapan/ai-project-template/pull/96",
        "title": "t",
        "body": BODY,
    }
    pr.update(overrides)
    return pr


class FakeProcs:
    """``subprocess.run`` stand-in: answers by command prefix, records calls."""

    def __init__(self) -> None:
        self.answers: dict[tuple[str, ...], tuple[int, str, str]] = {}
        self.calls: list[list[str]] = []

    def answer(self, *prefix: str, out: str = "", code: int = 0, err: str = "") -> None:
        self.answers[prefix] = (code, out, err)

    def __call__(
        self, cmd: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(cmd))
        for prefix, (code, out, err) in self.answers.items():
            if tuple(cmd[: len(prefix)]) == prefix:
                return subprocess.CompletedProcess(cmd, code, out, err)
        raise AssertionError(f"unexpected command {cmd}")


@pytest.fixture
def procs() -> Iterator[FakeProcs]:
    fake = FakeProcs()
    with mock.patch.object(steps.subprocess, "run", fake):
        yield fake


@pytest.fixture
def gh_view(procs: FakeProcs) -> Callable[..., dict[str, Any]]:
    def _set(**overrides: Any) -> dict[str, Any]:
        pr = _pr(**overrides)
        procs.answer("gh", "pr", "view", out=json.dumps(pr))
        return pr

    return _set


@pytest.fixture
def clean_tree(procs: FakeProcs) -> FakeProcs:
    procs.answer("git", "rev-parse", "HEAD", out=f"{HEAD}\n")
    procs.answer(
        "git", "remote", out="git@github.com:odajapan/ai-project-template.git\n"
    )
    procs.answer("git", "branch", out="claude/x\n")
    procs.answer("git", "status", out="")
    return procs


# --- step 2: parse-args -------------------------------------------------------


def test_parse_review_args_defaults_to_low_fix_loop() -> None:
    assert steps.parse_review_args([]) == {
        "level": "low",
        "mode": "fix",
        "max_findings": None,
        "forward": [],
        "notes": [],
        "autonomous": False,
    }


def test_parse_review_args_accepts_aliases_and_case() -> None:
    result = steps.parse_review_args(["XHIGH"])
    assert result["level"] == "high"
    assert result["notes"] == ["XHIGH is accepted as high"]
    assert steps.parse_review_args(["Medium"])["level"] == "medium"


def test_parse_review_args_splits_flag_equals_value() -> None:
    result = steps.parse_review_args(["--max-findings=3"])
    assert result["max_findings"] == 3


@pytest.mark.parametrize("value", ["all", "default"])
def test_parse_review_args_all_and_default_mean_no_cap(value: str) -> None:
    assert steps.parse_review_args(["--max-findings", value])["max_findings"] is None


@pytest.mark.parametrize(
    "words",
    [
        ["--max-findings"],
        ["--max-findings", "0"],
        ["--max-findings", "--no-fix"],
        ["--max-findings", "\u00b2"],
    ],
)
def test_parse_review_args_rejects_bad_max_findings(words: list[str]) -> None:
    with pytest.raises(steps.Stop, match="--max-findings needs"):
        steps.parse_review_args(words)


def test_parse_review_args_fix_is_a_noop_note() -> None:
    result = steps.parse_review_args(["--fix"])
    assert result["mode"] == "fix"
    assert result["notes"] == ["--fix is a no-op: fixing is the default"]


def test_parse_review_args_no_fix_selects_review_only() -> None:
    assert steps.parse_review_args(["--no-fix"])["mode"] == "no-fix"


@pytest.mark.parametrize(
    ("words", "pattern"),
    [
        (["--fix", "--no-fix"], "contradict"),
        (["ultra", "--fix"], "ultra with --fix"),
        (["--comment"], "--comment is rejected"),
        (["--post"], "only with ultra"),
        (["low", "--no-post"], "only with ultra"),
        (["--verbose"], "agent takes no flags"),
        (["low", "69"], "custom target"),
        (["low", "high"], "custom target"),
        (["src/x.py"], "custom target"),
    ],
)
def test_parse_review_args_rejections(words: list[str], pattern: str) -> None:
    with pytest.raises(steps.Stop, match=pattern):
        steps.parse_review_args(words)


def test_parse_review_args_ultra_forwards_flags_and_implies_no_fix() -> None:
    result = steps.parse_review_args(
        ["--post", "ultra", "--max-findings", "all", "--verbose"]
    )
    assert result == {
        "level": "ultra",
        "mode": "no-fix",
        "max_findings": None,
        "forward": ["--post", "--verbose", "--max-findings", "all"],
        "notes": [],
        "autonomous": False,
    }


def test_parse_review_args_autonomous_keeps_the_fix_loop() -> None:
    # Decided 2026-11-29: an unattended run reviews and fixes like an
    # interactive one; only the merge stays with a human.
    result = steps.parse_review_args([], autonomous=True)
    assert result["mode"] == "fix"
    assert result["autonomous"] is True
    assert result["notes"] == []
    assert steps.parse_review_args([])["autonomous"] is False
    no_fix = steps.parse_review_args(["--no-fix"], autonomous=True)
    assert no_fix["mode"] == "no-fix"


def test_parse_review_args_autonomous_applies_the_same_flag_rules() -> None:
    with pytest.raises(steps.Stop, match="contradict"):
        steps.parse_review_args(["--fix", "--no-fix"], autonomous=True)
    result = steps.parse_review_args(["--fix"], autonomous=True)
    assert result["mode"] == "fix"
    assert result["notes"] == ["--fix is a no-op: fixing is the default"]


def test_parse_review_args_autonomous_rejects_post_even_with_ultra() -> None:
    with pytest.raises(steps.Stop, match="autonomous run: --post is rejected"):
        steps.parse_review_args(["ultra", "--post"], autonomous=True)
    assert steps.parse_review_args(["ultra", "--post"])["forward"] == ["--post"]
    no_post = steps.parse_review_args(["ultra", "--no-post"], autonomous=True)
    assert no_post["forward"] == ["--no-post"]


# --- step 1: resolve and the PR guard ----------------------------------------


def test_resolve_returns_the_open_pr(
    gh_view: Callable[..., dict[str, Any]], procs: FakeProcs
) -> None:
    pr = gh_view()
    assert steps.resolve() == pr
    assert procs.calls == [["gh", "pr", "view", "--json", steps.PR_VIEW_FIELDS]]


def test_resolve_passes_the_number_through(
    gh_view: Callable[..., dict[str, Any]], procs: FakeProcs
) -> None:
    gh_view()
    steps.resolve(number=96)
    assert procs.calls[0][:4] == ["gh", "pr", "view", "96"]


def test_resolve_stops_when_pr_is_not_open(
    gh_view: Callable[..., dict[str, Any]],
) -> None:
    gh_view(state="MERGED")
    with pytest.raises(steps.Stop, match="MERGED, not OPEN"):
        steps.resolve()


def test_resolve_stops_when_gh_fails(procs: FakeProcs) -> None:
    procs.answer("gh", "pr", "view", code=1, err="no pull requests found")
    with pytest.raises(
        steps.Stop, match=r"no PR for the current branch.*no pull requests"
    ):
        steps.resolve()


def test_resolve_guard_passes_on_unchanged_base_and_head(
    gh_view: Callable[..., dict[str, Any]],
) -> None:
    gh_view()
    assert steps.resolve(expect_base="main", expect_head=HEAD[:7])["number"] == 96


@pytest.mark.parametrize(
    ("kwargs", "pattern"),
    [
        ({"expect_base": "develop"}, "base moved"),
        ({"expect_head": OTHER}, "head moved"),
    ],
)
def test_resolve_guard_stops_when_pr_moved(
    gh_view: Callable[..., dict[str, Any]], kwargs: dict[str, str], pattern: str
) -> None:
    gh_view()
    with pytest.raises(steps.Stop, match=pattern):
        steps.resolve(**kwargs)


# --- step 3: check-tree -------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "repo"),
    [
        (
            "git@github.com:Odajapan/ai-project-template.git",
            "odajapan/ai-project-template",
        ),
        ("ssh://git@github.com/o/r", "o/r"),
        ("https://github.com/o/r.git", "o/r"),
        ("https://github.com/o/r/", "o/r"),
        ("https://gitlab.com/o/r.git", None),
        ("", None),
    ],
)
def test_repo_of_remote(url: str, repo: str | None) -> None:
    assert steps.repo_of_remote(url) == repo


def test_repo_of_pr_url() -> None:
    assert steps.repo_of_pr_url("https://github.com/O/R/pull/7") == "o/r"
    assert steps.repo_of_pr_url("https://github.com/O/R") is None


def test_check_tree_review_only_warns_on_local_commits(procs: FakeProcs) -> None:
    procs.answer("git", "rev-parse", "HEAD", out=f"{OTHER}\n")
    result = steps.check_tree(_pr(), "no-fix")
    assert result["ok"] is True
    assert result["errors"] == []
    assert "local-only commits are not in the diff" in result["warnings"][0]
    assert all(call[:2] == ["git", "rev-parse"] for call in procs.calls)


def test_check_tree_review_only_is_quiet_when_heads_match(procs: FakeProcs) -> None:
    procs.answer("git", "rev-parse", "HEAD", out=f"{HEAD}\n")
    assert steps.check_tree(_pr(), "no-fix")["warnings"] == []


def test_check_tree_fix_loop_passes_a_clean_matching_tree(
    clean_tree: FakeProcs,
) -> None:
    result = steps.check_tree(_pr(), "fix")
    assert result["ok"] is True
    assert result["errors"] == []
    assert "error" not in result


def test_check_tree_fix_loop_accepts_https_origin(clean_tree: FakeProcs) -> None:
    clean_tree.answer(
        "git", "remote", out="https://github.com/odajapan/ai-project-template\n"
    )
    assert steps.check_tree(_pr(), "fix")["ok"] is True


@pytest.mark.parametrize(
    ("setup", "pattern"),
    [
        (lambda p: p.answer("git", "status", out=" M x.py\n"), "not clean"),
        (lambda p: p.answer("git", "branch", out="main\n"), "current branch is main"),
        (lambda p: p.answer("git", "branch", out="claude/other\n"), "not the PR head"),
        (
            lambda p: p.answer("git", "rev-parse", "HEAD", out=f"{OTHER}\n"),
            "push or pull",
        ),
        (
            lambda p: p.answer("git", "remote", out="git@github.com:o/fork.git\n"),
            "not the PR's repository",
        ),
        (
            lambda p: p.answer("git", "remote", code=2, err="no such remote"),
            "origin \\(missing\\)",
        ),
    ],
)
def test_check_tree_fix_loop_refuses(
    clean_tree: FakeProcs, setup: Callable[[FakeProcs], None], pattern: str
) -> None:
    setup(clean_tree)
    result = steps.check_tree(_pr(), "fix")
    assert result["ok"] is False
    assert result["error"].startswith("fix loop refused: ")
    assert any(re.search(pattern, error) for error in result["errors"]), result


def test_check_tree_fix_loop_refuses_a_fork(clean_tree: FakeProcs) -> None:
    result = steps.check_tree(_pr(isCrossRepository=True), "fix")
    assert result["errors"] == ["the PR comes from a fork (isCrossRepository)"]


# --- step 5: done-when --------------------------------------------------------


def test_done_when_section_stops_at_next_heading() -> None:
    section = steps.done_when_section(BODY)
    assert section is not None
    assert "`make check`" in section
    assert "Verification" not in section
    assert steps.done_when_section("## Summary\n\nx\n") is None


def test_done_when_items_join_continuations_and_drop_comments() -> None:
    items = steps.done_when_items(steps.done_when_section(BODY) or "")
    assert (
        items[1]
        == "`pytest tests/scripts/test_pr_review_stats.py -q` → all passed (assumed)"
    )
    assert not any("definition of done" in item for item in items)
    assert len(items) == 6


def test_done_when_items_treat_empty_bullets_as_placeholder() -> None:
    template = (REPO_ROOT / ".github" / "pull_request_template.md").read_text()
    assert steps.classify_done_when(template) == {"status": "placeholder", "items": []}


def test_classify_done_when_reports_a_missing_section() -> None:
    assert steps.classify_done_when("## Summary\n") == {
        "status": "missing",
        "items": [],
    }


@pytest.mark.parametrize(
    ("argv", "allowed"),
    [
        (["make", "check"], True),
        (["make", "typecheck"], True),
        (["make", "format"], False),
        (["make", "check", "-j2"], False),
        (["pytest"], True),
        (["pytest", "-q"], True),
        (["pytest", "tests/scripts/test_pr_review_stats.py", "-q"], True),
        (["pytest", "tests/scripts", "-k", "marker"], True),
        (["pytest", "tests/"], True),
        (["pytest", "tests/scripts/helper.py"], False),
        (["pytest", "tests/test_x.txt"], False),
        (["pytest", "tests/README.md"], False),
        (["pytest", "tests/fixtures/data.json"], False),
        (["pytest", "tests/../src/x.py"], False),
        (["pytest", "src/test_x.py"], False),
        (["pytest", "-k", "a or b"], False),
        (["pytest", "-k"], False),
        (["pytest", "-x"], False),
        (["pytest", "--pdb"], False),
        (["rg", "--pre", "cat", ".env"], False),
        (["git", "log", "--output=x"], False),
        ([], False),
    ],
)
def test_is_allowlisted(argv: list[str], allowed: bool) -> None:
    assert steps.is_allowlisted(argv) is allowed


def test_classify_done_when_types_every_line() -> None:
    result = steps.classify_done_when(BODY)
    assert result["status"] == "ok"
    kinds = [
        (i["kind"], i["assumed"], i.get("runnable"), i.get("reason"))
        for i in result["items"]
    ]
    assert kinds == [
        ("command", False, True, None),
        ("command", True, True, None),
        ("manual", False, None, None),
        ("command", False, False, "not run (not on the allowlist)"),
        ("untyped", True, None, None),
        ("untyped", False, None, None),
    ]
    first = result["items"][0]
    assert first["argv"] == ["make", "check"]
    assert first["expected"] == "exit 0"


def test_classify_done_when_reads_both_tags() -> None:
    result = steps.classify_done_when(
        "## Done when\n\n- two files agree (manual, assumed)\n"
    )
    assert result["items"][0]["kind"] == "manual"
    assert result["items"][0]["assumed"] is True


def test_classify_done_when_never_runs_for_a_fork() -> None:
    result = steps.classify_done_when(BODY, cross_repository=True)
    command = result["items"][0]
    assert command["runnable"] is False
    assert command["reason"] == "not run (PR comes from a fork)"


def test_run_done_when_commands_records_exit_and_tail(
    procs: FakeProcs, tmp_path: Path
) -> None:
    procs.answer(
        "make",
        "check",
        code=2,
        out="\n".join(f"line {n}" for n in range(30)),
        err="boom",
    )
    procs.answer(sys.executable, "-m", "pytest", out="2 passed\n")
    result = steps.classify_done_when(BODY)
    steps.run_done_when_commands(result, tmp_path)
    ran = result["items"][0]
    assert ran["exit_code"] == 2
    assert ran["ran"] == ["make", "check"]
    assert len(ran["output_tail"]) == steps.OUTPUT_TAIL_LINES
    assert ran["output_tail"][-1] == "boom"
    assert ran["failure_signature"] == steps.failure_signature(
        [f"line {n}" for n in range(30)] + ["boom"]
    )
    assert result["items"][1]["failure_signature"] is None, "a pass has none"
    assert "exit_code" not in result["items"][3], "the rg line must never run"
    assert [call[:3] for call in procs.calls] == [
        ["make", "check"],
        [sys.executable, "-m", "pytest"],
    ]


def test_failure_signature_names_the_failing_tests_without_messages() -> None:
    output = [
        "F.                                     [100%]",
        "FAILED tests/test_a.py::test_x - AssertionError: 0.31s vs 0.29s",
        "ERROR tests/test_b.py - ImportError: no module",
        "==== 1 failed, 1 error, 7 passed in 0.42s ====",
    ]
    assert steps.failure_signature(output) == [
        "ERROR tests/test_b.py",
        "FAILED tests/test_a.py::test_x",
    ]
    # The same failure a second later, with a new timing, is the same failure.
    again = [
        line.replace("0.42s", "1.07s").replace("0.31s", "0.33s") for line in output
    ]
    assert steps.failure_signature(again) == steps.failure_signature(output)


def test_failure_signature_without_summary_lines_ignores_digits() -> None:
    ruff = ["E501 Line too long (94 > 88)", "  --> src/x.py:837:89", "Found 1 error."]
    make = ["make: *** [Makefile:139: test] Error 1"]
    assert steps.failure_signature(ruff + make) == [
        "E# Line too long (# > #)",
        "  --> src/x.py:#:#",
        "Found # error.",
        "make: *** [Makefile:#: test] Error #",
    ]
    # A different failing recipe is a different failure even though make's
    # own exit line is the same shape.
    other = ["Found 2 errors.", "make: *** [Makefile:90: lint] Error 1"]
    assert steps.failure_signature(other) != steps.failure_signature(make)


def test_command_to_run_prefers_the_checkout_venv(tmp_path: Path) -> None:
    pytest_line = ["pytest", "tests/scripts", "-q"]
    assert steps.command_to_run(pytest_line, tmp_path) == [
        sys.executable, "-m", "pytest", "tests/scripts", "-q"
    ]  # fmt: skip
    venv_python = tmp_path / ".venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.touch()
    assert steps.command_to_run(pytest_line, tmp_path)[0] == str(venv_python)
    assert steps.command_to_run(["make", "check"], tmp_path) == ["make", "check"]


def test_run_done_when_commands_records_a_missing_executable(
    tmp_path: Path,
) -> None:
    def missing(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if cmd[0] == "make":
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")
        raise FileNotFoundError(2, "No such file or directory", cmd[0])

    result = steps.classify_done_when(BODY)
    with mock.patch.object(steps.subprocess, "run", missing):
        steps.run_done_when_commands(result, tmp_path)
    assert result["items"][0]["exit_code"] == 0
    failed = result["items"][1]
    assert failed["exit_code"] is None
    assert failed["output_tail"][0].startswith("could not run ")
    assert "No such file" in failed["output_tail"][0]


# --- step 9a: record ----------------------------------------------------------


def _fields(**overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "date": "2026-11-29",
        "level": "low",
        "mode": "fix",
        "rounds": 2,
        "findings": 3,
        "fixed": 2,
        "asked": 1,
        "no_action": 0,
        "verified": 0,
        "overturned": 0,
        "head": HEAD[:7],
    }
    fields.update(overrides)
    return fields


def test_marker_round_trips_through_the_stats_parser() -> None:
    line = steps.marker(_fields())
    parsed = stats.parse_markers(line)
    assert len(parsed) == 1
    assert tuple(parsed[0]) == stats.FIELDS
    assert parsed[0]["head"] == HEAD[:7]
    assert parsed[0]["no_action"] == "0"


def test_record_appends_the_marker_to_the_body(procs: FakeProcs) -> None:
    written: dict[str, str] = {}

    def fake_edit(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        procs.calls.append(cmd)
        written["body"] = Path(cmd[cmd.index("--body-file") + 1]).read_text()
        return subprocess.CompletedProcess(cmd, 0, "", "")

    pr = _pr(body="## Summary\n\nx\n\n<!-- pr-review: earlier -->\n")
    with mock.patch.object(steps.subprocess, "run", fake_edit):
        result = steps.record(96, _fields(), view=lambda n: pr)
    assert result["written"] is True
    assert result["reason"] is None
    assert (
        written["body"]
        == f"## Summary\n\nx\n\n<!-- pr-review: earlier -->\n\n{result['marker']}\n"
    )
    assert procs.calls[0][:4] == ["gh", "pr", "edit", "96"]


def test_record_retries_through_the_post_push_lag() -> None:
    views = [_pr(headRefOid=OTHER), _pr(headRefOid=OTHER), _pr(headRefOid=HEAD)]
    slept: list[float] = []
    with mock.patch.object(steps, "run", return_value="") as edit:
        result = steps.record(
            96,
            _fields(),
            pushed_from=OTHER[:7],
            view=lambda n: views.pop(0),
            sleep=slept.append,
        )
    assert result["written"] is True
    assert slept == [steps.RECORD_RETRY_SECONDS, steps.RECORD_RETRY_SECONDS]
    assert edit.call_count == 1


def test_record_gives_up_after_the_retries() -> None:
    slept: list[float] = []
    with mock.patch.object(steps, "run") as edit:
        result = steps.record(
            96,
            _fields(),
            pushed_from=OTHER[:7],
            view=lambda n: _pr(headRefOid=OTHER),
            sleep=slept.append,
        )
    assert result["written"] is False
    assert "someone else pushed" in result["reason"]
    assert len(slept) == steps.RECORD_RETRIES
    edit.assert_not_called()


@pytest.mark.parametrize(
    ("overrides", "pattern"),
    [
        ({"state": "MERGED"}, "MERGED, not OPEN"),
        ({"isCrossRepository": True}, "fork"),
        ({"headRefOid": OTHER}, "someone else pushed"),
    ],
)
def test_record_skips_when_the_pr_is_not_the_one_reviewed(
    overrides: dict[str, Any], pattern: str
) -> None:
    with mock.patch.object(steps, "run") as edit:
        result = steps.record(96, _fields(), view=lambda n: _pr(**overrides))
    assert result["written"] is False
    assert pattern in result["reason"]
    assert result["marker"] == steps.marker(_fields())
    edit.assert_not_called()


def test_record_reports_a_failed_edit(procs: FakeProcs) -> None:
    procs.answer("gh", "pr", "edit", code=1, err="HTTP 502")
    result = steps.record(96, _fields(), view=lambda n: _pr())
    assert result["written"] is False
    assert "HTTP 502" in result["reason"]


# --- CLI ----------------------------------------------------------------------


def _main(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> tuple[int, dict[str, Any]]:
    code = steps.main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_main_parse_args_takes_the_words_after_the_separator(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, result = _main(["parse-args", "--", "high", "--no-fix"], capsys)
    assert code == 0
    assert (result["level"], result["mode"]) == ("high", "no-fix")
    code, result = _main(["parse-args", "--comment"], capsys)
    assert code == 1
    assert result["error"].startswith("--comment is rejected")


def test_main_parse_args_autonomous_switch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, result = _main(["parse-args", "--autonomous", "--", "--fix"], capsys)
    assert code == 0
    assert result["mode"] == "fix"
    assert result["autonomous"] is True
    argv = ["parse-args", "--autonomous", "--", "ultra", "--post"]
    code, result = _main(argv, capsys)
    assert code == 1
    assert result["error"].startswith("autonomous run: --post is rejected")
    code, result = _main(["parse-args", "--", "--autonomous"], capsys)
    assert code == 1, "after the separator it is just an unknown flag"


def test_main_resolve_no_body_drops_the_body(
    gh_view: Callable[..., dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    gh_view()
    code, result = _main(["resolve", "--no-body", "--expect-head", HEAD], capsys)
    assert code == 0
    assert "body" not in result
    assert result["headRefOid"] == HEAD


def test_main_resolve_stop_is_exit_1_with_error(
    gh_view: Callable[..., dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    gh_view(state="CLOSED")
    code, result = _main(["resolve"], capsys)
    assert code == 1
    assert "CLOSED" in result["error"]


def test_main_check_tree_refusal_is_exit_1(
    clean_tree: FakeProcs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_tree.answer("git", "status", out="?? stray\n")
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    code, result = _main(
        ["check-tree", "--mode", "fix", "--pr-file", str(pr_file)], capsys
    )
    assert code == 1
    assert result["ok"] is False
    assert "not clean" in result["error"]
    code, result = _main(
        ["check-tree", "--mode", "no-fix", "--pr-file", str(pr_file)], capsys
    )
    assert code == 0


def test_main_done_when_run_executes_only_allowlisted_commands(
    procs: FakeProcs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    procs.answer("git", "rev-parse", "--show-toplevel", out=f"{tmp_path}\n")
    procs.answer("make", "check", out="ok\n")
    procs.answer(sys.executable, "-m", "pytest", out="2 passed\n")
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    code, result = _main(["done-when", "--pr-file", str(pr_file), "--run"], capsys)
    assert code == 0
    assert [item.get("exit_code") for item in result["items"]] == [
        0,
        0,
        None,
        None,
        None,
        None,
    ]
    assert ["rg", "--pre", "cat", ".env"] not in procs.calls


def test_main_done_when_body_file_runs_the_local_declaration(
    procs: FakeProcs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    procs.answer("git", "rev-parse", "--show-toplevel", out=f"{tmp_path}\n")
    procs.answer("make", "check", out="ok\n")
    procs.answer(sys.executable, "-m", "pytest", out="2 passed\n")
    body_file = tmp_path / "done-when.md"
    body_file.write_text(BODY)
    code, result = _main(["done-when", "--body-file", str(body_file), "--run"], capsys)
    assert code == 0
    assert result["status"] == "ok"
    # Same typing and allowlist as the PR-body form; a local file is never a
    # fork's, so every allowlisted command runs.
    assert [item["kind"] for item in result["items"]] == [
        "command", "command", "manual", "command", "untyped", "untyped",
    ]  # fmt: skip
    assert [item.get("exit_code") for item in result["items"]] == [
        0, 0, None, None, None, None,
    ]  # fmt: skip
    assert result["items"][3]["reason"] == "not run (not on the allowlist)"
    assert ["rg", "--pre", "cat", ".env"] not in procs.calls


def test_main_done_when_body_file_stops_on_a_missing_file(
    procs: FakeProcs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, result = _main(
        ["done-when", "--body-file", str(tmp_path / "absent.md")], capsys
    )
    assert code == 1
    assert "absent.md" in result["error"]
    assert procs.calls == []


def test_main_done_when_body_file_and_pr_file_are_exclusive(
    procs: FakeProcs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    body_file = tmp_path / "done-when.md"
    body_file.write_text(BODY)
    code, result = _main(
        ["done-when", "--pr-file", str(pr_file), "--body-file", str(body_file)],
        capsys,
    )
    assert code == 1
    assert "not allowed with" in result["error"]
    code, result = _main(["done-when"], capsys)
    assert code == 1
    assert "required" in result["error"]


def test_main_done_when_without_run_touches_nothing(
    procs: FakeProcs, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    code, result = _main(["done-when", "--pr-file", str(pr_file)], capsys)
    assert code == 0
    assert procs.calls == []
    assert result["status"] == "ok"


def test_main_record_writes_through_gh(
    gh_view: Callable[..., dict[str, Any]],
    procs: FakeProcs,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh_view()
    procs.answer("gh", "pr", "edit", out="")
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    argv = [
        "record", "--pr-file", str(pr_file), "--date", "2026-11-29",
        "--level", "low", "--mode", "no-fix", "--rounds", "1", "--findings", "1",
        "--fixed", "0", "--asked", "0", "--no-action", "0", "--verified", "0",
        "--overturned", "0", "--head", HEAD[:7],
    ]  # fmt: skip
    code, result = _main(argv, capsys)
    assert code == 0
    assert result["written"] is True
    assert stats.parse_markers(result["marker"])[0]["mode"] == "no-fix"
    assert [call[:3] for call in procs.calls] == [
        ["gh", "pr", "view"],
        ["gh", "pr", "edit"],
    ]


def test_main_record_rejects_negative_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    argv = [
        "record", "--pr-file", str(pr_file), "--level", "low", "--mode", "fix",
        "--rounds", "1", "--findings", "-1", "--fixed", "0", "--asked", "0",
        "--no-action", "0", "--verified", "0", "--overturned", "0",
        "--head", HEAD[:7],
    ]  # fmt: skip
    code, result = _main(argv, capsys)
    assert code == 1
    assert "negative" in result["error"]


def test_main_record_rejects_overturned_above_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    argv = [
        "record", "--pr-file", str(pr_file), "--level", "low", "--mode", "fix",
        "--rounds", "1", "--findings", "2", "--fixed", "1", "--asked", "0",
        "--no-action", "1", "--verified", "1", "--overturned", "2",
        "--head", HEAD[:7],
    ]  # fmt: skip
    code, result = _main(argv, capsys)
    assert code == 1
    assert "overturned (2) cannot exceed verified (1)" in result["error"]


def test_main_record_requires_the_verifier_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    argv = [
        "record", "--pr-file", str(pr_file), "--level", "low", "--mode", "fix",
        "--rounds", "1", "--findings", "0", "--fixed", "0", "--asked", "0",
        "--no-action", "0", "--head", HEAD[:7],
    ]  # fmt: skip
    code, result = _main(argv, capsys)
    assert code == 1
    assert "--verified" in result["error"]


def test_main_record_refuses_ultra(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr_file = tmp_path / "pr.json"
    pr_file.write_text(json.dumps(_pr()))
    argv = [
        "record", "--pr-file", str(pr_file), "--level", "ultra", "--mode", "fix",
        "--rounds", "1", "--findings", "0", "--fixed", "0", "--asked", "0",
        "--no-action", "0", "--verified", "0", "--overturned", "0",
        "--head", HEAD[:7],
    ]  # fmt: skip
    code, result = _main(argv, capsys)
    assert code == 1
    assert "--level: invalid choice: 'ultra'" in result["error"]


def test_main_usage_error_is_exit_1_with_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, result = _main(["check-tree", "--mode", "fix"], capsys)
    assert code == 1
    assert "--pr-file" in result["error"]


def test_record_keeps_the_marker_when_the_view_fails() -> None:
    def failing_view(number: int) -> dict[str, Any]:
        raise steps.Stop("gh pr view failed: HTTP 502")

    with mock.patch.object(steps, "run") as edit:
        result = steps.record(96, _fields(), view=failing_view)
    assert result["written"] is False
    assert result["marker"] == steps.marker(_fields())
    assert "HTTP 502" in result["reason"]
    edit.assert_not_called()


def test_record_keeps_the_marker_when_a_retry_view_fails() -> None:
    views: list[Callable[[], dict[str, Any]]] = [
        lambda: _pr(headRefOid=OTHER),
        lambda: (_ for _ in ()).throw(steps.Stop("gh pr view failed: timeout")),
    ]
    with mock.patch.object(steps, "run") as edit:
        result = steps.record(
            96,
            _fields(),
            pushed_from=OTHER[:7],
            view=lambda n: views.pop(0)(),
            sleep=lambda s: None,
        )
    assert result["written"] is False
    assert result["marker"] == steps.marker(_fields())
    assert "timeout" in result["reason"]
    edit.assert_not_called()


def test_main_unreadable_pr_file_is_a_stop(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, result = _main(
        ["done-when", "--pr-file", str(tmp_path / "missing.json")], capsys
    )
    assert code == 1
    assert "cannot read the PR file" in result["error"]


# --- the command file names the subcommands ----------------------------------


_COMMAND_FILE = REPO_ROOT / ".claude" / "commands" / "pr-review.md"


@pytest.mark.parametrize(
    ("step", "subcommand"),
    [
        ("1. **Resolve the PR.**", "resolve"),
        ("2. **Parse `$ARGUMENTS`.**", "parse-args"),
        ("3. **Check the local tree.**", "check-tree"),
        ("5. **Done-when check.**", "done-when"),
        ("**9a. Record the run**", "record"),
    ],
)
def test_pr_review_command_step_names_its_subcommand(
    step: str, subcommand: str
) -> None:
    text = _COMMAND_FILE.read_text()
    assert step in text, f"pr-review.md lost the step heading {step!r}"
    after = text.split(step, 1)[1]
    following = f"\n{int(step[0]) + 1}. **" if step[0].isdigit() else "**9b."
    body = after.split(following, 1)[0]
    assert body != after, f"no step follows {step!r} in pr-review.md"
    assert f"scripts/pr_review_steps.py {subcommand}" in body, (
        f"pr-review.md step {step!r} does not run the {subcommand} subcommand"
    )
