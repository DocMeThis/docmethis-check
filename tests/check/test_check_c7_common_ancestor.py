# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""C7 regressions for nonlinear pushes."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING

import pytest

from docmethis_check import cli, runner
from docmethis_check.git_diff import NoDiffBaseError, diff_range_for_env
from docmethis_check.models import CheckResult

if TYPE_CHECKING:
    from pathlib import Path


def _git(root: Path, *args: str) -> str:
    """Run Git in the temporary repository and return stdout."""
    outcome = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return outcome.stdout.strip()


def _initialize_repository(root: Path) -> None:
    """Create a minimal Git repository for the diff scenarios."""
    _git(root, "init")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")


def _commit(root: Path, message: str) -> str:
    """Commit the current contents and return the created SHA."""
    _git(root, "add", ".")
    _git(root, "commit", "-m", message)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove CI variables that could affect the tests."""
    for variable in (
        "GITHUB_BASE_REF",
        "GITHUB_BEFORE_SHA",
        "GITHUB_EVENT_NAME",
        "GITHUB_REF_NAME",
        "GITHUB_SHA",
        "GITHUB_WORKSPACE",
        "CI_PIPELINE_SOURCE",
        "CI_COMMIT_BEFORE_SHA",
        "CI_COMMIT_BRANCH",
        "CI_COMMIT_SHA",
        "CI_MERGE_REQUEST_DIFF_BASE_SHA",
        "CI_MERGE_REQUEST_SOURCE_BRANCH_SHA",
        "CI_MERGE_REQUEST_EVENT_TYPE",
    ):
        monkeypatch.delenv(variable, raising=False)


def test_nonlinear_push_uses_common_ancestor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Analyze a rewritten history from its latest common ancestor."""
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    ancestor = _commit(tmp_path, "ancestor")

    module.write_text("x = 2\n", encoding="utf-8")
    previous_sha = _commit(tmp_path, "old history")

    _git(tmp_path, "checkout", "-b", "rewritten", ancestor)
    module.write_text("x = 3\n", encoding="utf-8")
    new_sha = _commit(tmp_path, "new history")

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", previous_sha)
    monkeypatch.setenv("GITHUB_SHA", new_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "rewritten")

    outcome = diff_range_for_env(git="git", project_root=tmp_path)

    assert outcome.revision_spec == f"{ancestor}..{new_sha}"
    assert outcome.strategy == "github_nonlinear_before_after_merge_base"
    assert outcome.completeness == "complete_relative_to_common_ancestor"
    assert outcome.reason == "before_sha_not_ancestor_of_sha"


def test_disjoint_base_ref_does_not_prevent_common_ancestor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A disjoint configured base still allows the common ancestor before and after."""
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    ancestor = _commit(tmp_path, "ancestor")

    module.write_text("x = 2\n", encoding="utf-8")
    previous_sha = _commit(tmp_path, "old history")

    _git(tmp_path, "checkout", "-b", "rewritten", ancestor)
    module.write_text("x = 3\n", encoding="utf-8")
    new_sha = _commit(tmp_path, "new history")

    _git(tmp_path, "checkout", "--orphan", "base-disjoint")
    _git(tmp_path, "rm", "-f", "module.py")
    module.write_text("x = 4\n", encoding="utf-8")
    disjoint_base = _commit(tmp_path, "disjoint base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", disjoint_base)

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", previous_sha)
    monkeypatch.setenv("GITHUB_SHA", new_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "rewritten")

    outcome = diff_range_for_env(git="git", project_root=tmp_path, base_ref="main")

    assert outcome.revision_spec == f"{ancestor}..{new_sha}"
    assert outcome.strategy == "github_nonlinear_before_after_merge_base"
    assert outcome.completeness == "complete_relative_to_common_ancestor"


def test_nonlinear_push_prefers_merge_base_with_base_ref(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A configured base takes priority over the ancestor before and after."""
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    ancestor = _commit(tmp_path, "ancestor")

    module.write_text("x = 2\n", encoding="utf-8")
    previous_sha = _commit(tmp_path, "old history")

    _git(tmp_path, "checkout", "-b", "rewritten", ancestor)
    module.write_text("x = 3\n", encoding="utf-8")
    new_sha = _commit(tmp_path, "new history")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", previous_sha)

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", previous_sha)
    monkeypatch.setenv("GITHUB_SHA", new_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "rewritten")

    outcome = diff_range_for_env(git="git", project_root=tmp_path, base_ref="main")

    assert outcome.revision_spec == f"{ancestor}..{new_sha}"
    assert outcome.strategy == "github_nonlinear_merge_base"
    assert outcome.completeness == "complete_relative_to_base"
    assert outcome.reason == "before_sha_not_ancestor_of_sha"


def test_nonlinear_push_head_commit_uses_last_commit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The head_commit fallback uses the parent of HEAD when one exists."""
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    _commit(tmp_path, "parent")
    module.write_text("x = 2\n", encoding="utf-8")
    head_sha = _commit(tmp_path, "head")

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", "0" * 40)
    monkeypatch.setenv("GITHUB_SHA", head_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "new-branche")

    outcome = diff_range_for_env(
        git="git",
        project_root=tmp_path,
        on_nonlinear_push_without_base="head_commit",
    )

    assert outcome.revision_spec == f"{head_sha}^..{head_sha}"
    assert outcome.strategy == "github_head_commit_only"
    assert outcome.completeness == "partial"
    assert outcome.reason == "initial_branch_push_without_base"


def test_nonlinear_push_warns_when_before_sha_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The warn fallback handles a force-push whose old SHA is not local."""
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    head_sha = _commit(tmp_path, "head")

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", "1" * 40)
    monkeypatch.setenv("GITHUB_SHA", head_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "main")

    outcome = diff_range_for_env(
        git="git",
        project_root=tmp_path,
        on_nonlinear_push_without_base="warn",
    )

    assert outcome.revision_spec is None
    assert outcome.strategy == "github_no_reliable_base"
    assert outcome.completeness == "none"
    assert outcome.reason == "nonlinear_push_without_base"
    assert outcome.head_rev == head_sha


def test_nonlinear_push_head_commit_rejects_root_commit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The head_commit fallback rejects a root commit without a parent."""
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    head_sha = _commit(tmp_path, "root")

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", "0" * 40)
    monkeypatch.setenv("GITHUB_SHA", head_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "new-branche")

    with pytest.raises(NoDiffBaseError, match="first repository commit"):
        diff_range_for_env(
            git="git",
            project_root=tmp_path,
            on_nonlinear_push_without_base="head_commit",
        )


@pytest.mark.parametrize("provider", ["github", "gitlab"])
@pytest.mark.parametrize("fail_on_warning", [True, False])
@pytest.mark.parametrize("dia", [True, False])
def test_missing_ancestor_warn_produces_annotations_and_json(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    provider: str,
    fail_on_warning: bool,
    dia: bool,
) -> None:
    """An unresolved diff stays visible and non-blocking without inventing a diagnostic.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture supplying an isolated CI event and preventing extraction.
    tmp_path : Path
        Temporary repository with disjoint histories.
    capsys : pytest.CaptureFixture[str]
        Fixture capturing the text report.
    provider : str
        CI provider whose push variables are simulated.
    fail_on_warning : bool
        Whether genuine warning diagnostics would be blocking.
    dia : bool
        Whether documentation impact analysis is enabled.

    """
    _initialize_repository(tmp_path)
    module = tmp_path / "module.py"
    module.write_text("x = 1\n", encoding="utf-8")
    previous_sha = _commit(tmp_path, "old root")

    _git(tmp_path, "checkout", "--orphan", "new-root")
    _git(tmp_path, "rm", "-f", "module.py")
    module.write_text("x = 2\n", encoding="utf-8")
    new_sha = _commit(tmp_path, "new root")

    if provider == "github":
        monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
        monkeypatch.setenv("GITHUB_BEFORE_SHA", previous_sha)
        monkeypatch.setenv("GITHUB_SHA", new_sha)
        monkeypatch.setenv("GITHUB_REF_NAME", "new-root")
    else:
        monkeypatch.setenv("CI_COMMIT_BEFORE_SHA", previous_sha)
        monkeypatch.setenv("CI_COMMIT_SHA", new_sha)
        monkeypatch.setenv("CI_COMMIT_BRANCH", "new-root")
    monkeypatch.setattr(
        runner,
        "analyze_project",
        lambda *_args, **_kwargs: pytest.fail("M1 must not run without a reliable base"),
    )

    report = tmp_path / "report.json"
    annotations = tmp_path / "annotations.txt"
    args = [
        str(tmp_path),
        "--github-output-file",
        str(annotations),
        "--json-output-file",
        str(report),
        "--on-nonlinear-push-without-base",
        "warn",
        "--dia" if dia else "--no-dia",
    ]
    if fail_on_warning:
        args.append("--fail-on-warning")
    code = cli.main(args)

    output = annotations.read_text(encoding="utf-8")
    data = json.loads(report.read_text(encoding="utf-8"))
    assert code == 0
    assert "::warning title=DocMeThis inconclusive diff::" in output
    assert data["diff"] == {
        "strategy": f"{provider}_no_reliable_base",
        "completeness": "none",
        "reason": "nonlinear_push_without_base",
        "head_rev": new_sha,
    }
    assert data["summary"]["checks"] == {"pass": 0, "warning": 0, "error": 0, "total": 0}
    assert data["summary"]["checked_files"] == 0
    assert data["checks"] == []
    if dia:
        assert data["impact_analysis"]["completeness"] == "inconclusive"
    else:
        assert "impact_analysis" not in data

    text_args = [str(tmp_path), "--on-nonlinear-push-without-base", "warn", "--dia" if dia else "--no-dia"]
    if fail_on_warning:
        text_args.append("--fail-on-warning")
    assert cli.main(text_args) == 0
    text = capsys.readouterr().out
    assert "DocMeThis Check — WARN" in text
    assert "Analysis skipped:" in text
    assert "0 checks" in text
    assert "No documentation issues found" not in text
    assert "1 warning" not in text


@pytest.mark.parametrize("fail_on_warning", [True, False])
def test_missing_ancestor_fail_remains_blocking(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    fail_on_warning: bool,
) -> None:
    """The explicit fail policy rejects an unresolved diff independently of diagnostic warning policy.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture supplying a push whose previous commit is unavailable.
    tmp_path : Path
        Temporary Git repository.
    capsys : pytest.CaptureFixture[str]
        Fixture capturing the CLI error.
    fail_on_warning : bool
        Whether warning diagnostics would also be blocking.

    """
    _initialize_repository(tmp_path)
    (tmp_path / "module.py").write_text("x = 1\n", encoding="utf-8")
    head_sha = _commit(tmp_path, "head")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", "1" * 40)
    monkeypatch.setenv("GITHUB_SHA", head_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    args = [str(tmp_path), "--on-nonlinear-push-without-base", "fail"]
    args.append("--fail-on-warning" if fail_on_warning else "--no-fail-on-warning")

    assert cli.main(args) == 2
    assert "no reliable diff base" in capsys.readouterr().err


def test_real_diagnostic_warning_still_obeys_fail_on_warning(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A valid push still blocks on an extracted DMT warning when fail-on-warning is enabled.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture supplying a linear push with a reliable base.
    tmp_path : Path
        Temporary project whose function loses its Returns documentation.

    """
    _initialize_repository(tmp_path)
    (tmp_path / "pyproject.toml").write_text('[tool.docmethis.check.severity]\n"DMT-3001" = "warning"\n', encoding="utf-8")
    module = tmp_path / "module.py"
    module.write_text(
        'def operation() -> int:\n    """Return a value.\n\n    Returns\n    -------\n'
        '    int\n        Produced value.\n    """\n    return 1\n',
        encoding="utf-8",
    )
    previous_sha = _commit(tmp_path, "documented return")
    module.write_text('def operation() -> int:\n    """Return a value."""\n    return 1\n', encoding="utf-8")
    head_sha = _commit(tmp_path, "missing return documentation")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_BEFORE_SHA", previous_sha)
    monkeypatch.setenv("GITHUB_SHA", head_sha)
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    report = tmp_path / "report.json"
    args = [
        str(tmp_path),
        "--profile",
        "standard",
        "--no-dia",
        "--no-cache",
        "--on-nonlinear-push-without-base",
        "warn",
        "--json-output-file",
        str(report),
    ]

    for flag, expected_code in (("--fail-on-warning", 1), ("--no-fail-on-warning", 0)):
        assert cli.main([*args, flag]) == expected_code
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["diff"]["completeness"] == "complete"
        assert data["summary"]["checks"]["warning"] == 1
        assert [(check["code"], check["severity"]) for check in data["checks"]] == [("DMT-3001", "warning")]


def test_inaccessible_json_report_returns_cli_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A write error is an infrastructure error, not a diagnostic."""
    monkeypatch.setattr(cli, "run_check", lambda **_kwargs: CheckResult())
    report = tmp_path / "inaccessible-directory" / "report.json"

    code = cli.main([str(tmp_path), "--json-output-file", str(report)])

    assert code == 2
    assert "docmethis_check:" in capsys.readouterr().err
