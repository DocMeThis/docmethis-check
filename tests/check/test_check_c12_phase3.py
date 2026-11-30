# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""C12 positions and output views retain the diagnosed symbol and document identity."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import replace
from textwrap import dedent
from typing import TYPE_CHECKING

import pytest
from docmethis_extract_python import api

from docmethis_check.config import CheckConfig
from docmethis_check.diagnostics import diagnostics_for_file
from docmethis_check.formatters.github import format as format_github
from docmethis_check.formatters.json import format as format_json
from docmethis_check.formatters.text import format as format_text
from docmethis_check.models import AnnotationPlacement, CheckMode, CheckResult, CheckSummary, MethodExceptionContract, SymbolKind
from docmethis_check.runner import run_check

if TYPE_CHECKING:
    from pathlib import Path

    from docmethis_check.models import CheckEntry

_CLAIMS = {
    "DMT-2002": ("Parameters\n----------\nlegacy : int\n    Old input.", "legacy : int", "def target(current):", "return None"),
    "DMT-3002": ("Returns\n-------\nint\n    Old output.", "Returns", "def target() -> int:", "return None"),
    "DMT-4002": ("Raises\n------\nValueError\n    Old source.", "ValueError", "def target():", "return None"),
    "DMT-5102": ("Attributes\n----------\nlegacy : int\n    Old member.", "legacy : int", "class Target:", "pass"),
}


def _case(code: str, leading: int = 0) -> tuple[str, str, str]:
    """Keep collisions in another symbol and prose while changing the literal layout."""
    claim, header, definition, body = _CLAIMS[code]
    prefix = (
        'class Other:\n    """Other.\n\n    Attributes\n    ----------\n'
        '    legacy : int\n        Other.\n    """\n    legacy = 1\n\n'
    )
    document = f"Summary mentions legacy and ValueError.\n\n{claim}\n\nNotes\n-----\nlegacy and ValueError are prose."
    content = (("\n" * leading) + "    " if leading else "") + document.replace("\n", "\n    ")
    source = prefix + f'{definition}\n    """{content}\n    """\n    {body}\n'
    return source, header, document


def _find(tmp_path: Path, source: str, code: str) -> CheckEntry:
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")
    entries, _ = diagnostics_for_file(source, path, tmp_path, CheckConfig(profile="strict"))
    matches = [entry for entry in entries if entry.code == code and entry.symbol.rsplit(".", 1)[-1] in {"target", "Target"}]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize("code", list(_CLAIMS))
@pytest.mark.parametrize("leading", [0, 1, 2], ids=["inline-summary", "quote-own-line", "leading-blank"])
def test_ghost_positions_are_physical_and_spans_are_hash_body_relative(tmp_path: Path, code: str, leading: int) -> None:
    """Positions do not depend on the first matching name in a file or on quote layout."""
    source, header, document = _case(code, leading)
    entry = _find(tmp_path, source, code)
    expected_line = [index for index, line in enumerate(source.splitlines(), 1) if line.strip() == header][-1]
    assert entry.annotation_line == expected_line
    assert entry.line_start < entry.docstring_line <= expected_line
    assert source.splitlines()[entry.line_start - 1].lstrip().startswith(("def target", "class Target"))
    assert entry.docstring_sha256 == hashlib.sha256(document.encode()).hexdigest()
    assert entry.docstring_span is not None
    target = document[slice(*entry.docstring_span)]
    assert target.startswith(header)
    assert "Notes\n-----" not in target
    assert "Other." not in target
    assert "Summary mentions" not in target
    if code == "DMT-3002":
        assert target == _CLAIMS[code][0]
    else:
        assert "Old " in target

    crlf_entry = _find(tmp_path, source.replace("\n", "\r\n"), code)
    assert (crlf_entry.docstring_span, crlf_entry.docstring_sha256, crlf_entry.annotation_line) == (
        entry.docstring_span,
        entry.docstring_sha256,
        entry.annotation_line,
    )


@pytest.mark.parametrize("code", list(_CLAIMS))
def test_json_text_and_github_honor_all_placements(tmp_path: Path, code: str) -> None:
    """The same report supplies precise document locations without replacing symbol bounds."""
    source, header, _document = _case(code, 2)
    entry = _find(tmp_path, source, code)
    result = CheckResult(checks=[entry], summary=CheckSummary(error_count=1), checked_files=["module.py"])
    payload = json.loads(format_json(result))["checks"][0]
    assert payload["annotation_line"] == entry.annotation_line
    assert payload["line_start"] == entry.line_start
    assert payload["docstring_span"] == {"start": entry.docstring_span[0], "end": entry.docstring_span[1]}

    for placement, line in (
        (AnnotationPlacement.SIGNATURE, entry.line_start),
        (AnnotationPlacement.DOCSTRING, entry.docstring_line),
        (AnnotationPlacement.PRECISE, entry.annotation_line),
    ):
        github = format_github(result, annotation_placement=placement)
        text = format_text(result, project_root=tmp_path, color="never", annotation_placement=placement)
        assert f",line={line}," in github
        assert ",col=0," not in github
        assert f"{line}:" in text
        if placement is AnnotationPlacement.PRECISE:
            assert header in text
    if code == "DMT-5102":
        assert "absent from the effective class inventory" in text
        assert "is not documented" not in text
    if code == "DMT-3002":
        assert "Required: no_value" not in text


def test_class_constructor_and_aggregate_entries_use_the_class_literal(tmp_path: Path) -> None:
    """An inherited constructor's source line is never used for the class's stale entry."""
    (tmp_path / "parent.py").write_text(
        "class Parent:\n    def __init__(self, current): self.current = current\n", encoding="utf-8"
    )
    source = dedent('''
    from parent import Parent
    class Target(Parent):
        """
        Target.

        Parameters
        ----------
        legacy : int
            Old input.

        Raises
        ------
        ValueError
            Old source.
        """
        def operation(self): return None
    ''')
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)
    entries, _ = diagnostics_for_file(source, path, tmp_path, config)
    ghosts = [entry for entry in entries if entry.symbol == "module.Target" and entry.code in {"DMT-2002", "DMT-4002"}]
    assert {entry.code for entry in ghosts} == {"DMT-2002", "DMT-4002"}
    for entry in ghosts:
        marker = "legacy : int" if entry.code == "DMT-2002" else "ValueError"
        assert source.splitlines()[entry.annotation_line - 1].strip() == marker
        assert entry.symbol == "module.Target"
        assert entry.owner_symbol is None
        assert entry.symbol_kind is SymbolKind.CLASS
        assert entry.docstring_span is not None


def test_ambiguous_entries_and_unavailable_literals_do_not_invent_lines(tmp_path: Path) -> None:
    """Spans may survive unavailable source, but duplicate entries stay physically ambiguous."""
    source, _header, _document = _case("DMT-5102")
    source = source.replace(
        "    legacy : int\n        Old member.", "    legacy : int\n        Old member.\n    legacy : str\n        Duplicate."
    )
    entry = _find(tmp_path, source, "DMT-5102")
    assert entry.annotation_line is None
    assert entry.docstring_span is None

    source, _header, _document = _case("DMT-5102")
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")
    project = api.analyze_project(tmp_path, skip_dynamic=True, write_cache=False)
    record = next(record for record in project.modules[0].classes if record.qualified_name == "module.Target")
    record.source_code = None
    from docmethis_check.diagnostics import diagnostics_for_class  # noqa: PLC0415

    entries, _ = diagnostics_for_class(record, CheckConfig())
    ghost = next(entry for entry in entries if entry.code == "DMT-5102")
    assert ghost.docstring_span is not None
    assert ghost.annotation_line is None


def test_escaped_literals_keep_semantic_spans_without_fabricating_physical_lines(tmp_path: Path) -> None:
    """Virtual newlines in a single physical literal all belong to its actual source line."""
    source = (
        'def target(current):\n    """Summary.\\n\\nParameters\\n----------\\nlegacy : int\\n    Old input."""\n    return None\n'
    )
    entry = _find(tmp_path, source, "DMT-2002")
    assert entry.docstring_span is not None
    assert entry.annotation_line == entry.docstring_line == 2

    multiline = (
        'def target(current):\n    """Summary.\n\n    Parameters\n    ----------\n'
        '    legacy : int\n        Old\\tinput.\n    """\n    return None\n'
    )
    entry = _find(tmp_path, multiline, "DMT-2002")
    assert entry.docstring_span is not None
    assert entry.annotation_line is None


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.mark.parametrize("code", list(_CLAIMS))
def test_line_moves_do_not_turn_existing_ghosts_into_regressions(tmp_path: Path, code: str) -> None:
    """Document spans and hashes are transport facts, not baseline diagnostic identities."""
    source, _header, _document = _case(code)
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")
    for args in (("init",), ("config", "user.name", "Test"), ("config", "user.email", "test@example.org"), ("add", ".")):
        _git(tmp_path, *args)
    _git(tmp_path, "-c", "commit.gpgsign=false", "commit", "-m", "baseline")
    path.write_text("\n\n" + source.replace("Summary mentions", "Updated summary mentions"), encoding="utf-8")
    config = CheckConfig(dia=False)
    regression = run_check(tmp_path, git_diff="HEAD", write_cache=False, config=config)
    assert not [entry for entry in regression.checks if entry.code == code]
    catchup = run_check(tmp_path, git_diff="HEAD", write_cache=False, config=replace(config, check_mode=CheckMode.CATCHUP))
    assert [entry for entry in catchup.checks if entry.code == code]
