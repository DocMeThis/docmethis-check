# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""Check must retain the propagated Raises findings already selected by Verify."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from docmethis_extract_python.api import ExceptionRecord, FunctionRecord, MethodType, Provenance, Visibility
from docmethis_verify.docstring.models import GeneratedDocstring
from docmethis_verify.models.contracts import VerificationRequest
from docmethis_verify.verification.raises_verification import verify_raises_missing

from docmethis_check.config import CheckConfig
from docmethis_check.diagnostics import diagnostics_for_file, diagnostics_for_function

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("distance", [0, 1, 2])
@pytest.mark.parametrize("depth", [0, 1, 2])
def test_check_and_verify_select_the_same_exception_distances(tmp_path: Path, distance: int, depth: int) -> None:
    """Provenance is not a second documentary exclusion after Verify's depth selection."""
    function = FunctionRecord(
        qualified_name="module.operation",
        file_path=tmp_path / "module.py",
        line_start=1,
        line_end=3,
        col_start=0,
        col_end=0,
        method_kind=MethodType.FUNCTION,
        visibility=Visibility.PUBLIC,
        parent_class=None,
        parent_module="module",
        existing_docstring="Run the operation.",
        exceptions=[
            ExceptionRecord(
                exception_type="ValueError",
                message="invalid",
                raise_line=3,
                provenance=Provenance.LOCAL_INFERENCE if distance == 0 else Provenance.CALLGRAPH_PROPAGATION,
                propagation_depth=distance,
                exception_type_resolved=True,
            )
        ],
    )
    verified = verify_raises_missing(
        VerificationRequest(
            function_record=function,
            generated_docstring=GeneratedDocstring(summary="Run the operation."),
            exception_documentation_depth=depth,
        )
    )
    entries, _ = diagnostics_for_function(function, CheckConfig(profile="strict", exception_documentation_depth=depth))
    expected = ["ValueError"] if distance <= depth else []
    assert [error.expected for error in verified if error.dmt_code == "DMT-4001"] == expected
    raises = [entry for entry in entries if entry.code == "DMT-4001"]
    assert [entry.expected for entry in raises] == expected
    assert all(entry.section == "Raises" and entry.granularity == "entry" and entry.docstring_sha256 for entry in raises)


@pytest.mark.parametrize("depth", [0, 1, 2])
def test_real_callgraph_keeps_direct_indirect_caught_and_reraised_facts(tmp_path: Path, depth: int) -> None:
    """The integration path keeps catch handling and local-preferred deduplication."""
    source = '''def leaf() -> None:
    """Reject the operation."""
    raise ValueError("invalid")

def direct() -> None:
    """Run the operation."""
    leaf()

def indirect() -> None:
    """Run the operation."""
    direct()

def caught() -> None:
    """Handle the operation."""
    try:
        leaf()
    except ValueError:
        pass

def reraised() -> None:
    """Run the operation."""
    try:
        leaf()
    except ValueError:
        raise
'''
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")
    entries, _ = diagnostics_for_file(source, path, tmp_path, CheckConfig(profile="strict", exception_documentation_depth=depth))
    raised_by = [entry.symbol for entry in entries if entry.code == "DMT-4001"]
    expected = {"module.leaf", "module.reraised"}
    if depth >= 1:
        expected.add("module.direct")
    if depth >= 2:
        expected.add("module.indirect")
    assert set(raised_by) == expected
    assert len(raised_by) == len(expected)
