# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""C12 phase 0 policies and structured report contracts, without a detector."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from docmethis_verify import PatchGranularity, VerificationError, VerificationErrorType
from docmethis_verify.dmt import DMT_3002, DMT_5102

from docmethis_check.config import CheckConfig, load_check_config
from docmethis_check.formatters.json import format as format_json
from docmethis_check.models import CheckEntry, CheckResult, SymbolKind

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("code", [DMT_3002, DMT_5102])
def test_ghost_profiles_are_monotonic_and_overrides_remain_authoritative(code: str) -> None:
    """Both new rules use warning/warning/error and allow explicit disabling or promotion."""
    for profile, severity in (("loose", "warning"), ("standard", "warning"), ("strict", "error")):
        assert CheckConfig(profile=profile).severity_for(code, "disabled") == severity
        assert CheckConfig(profile=profile, severity={code: "disabled"}).severity_for(code, "error") == "disabled"
        assert CheckConfig(profile=profile, severity={code: "error"}).severity_for(code, "warning") == "error"


def test_project_configuration_accepts_registered_ghost_codes(tmp_path: Path) -> None:
    """The canonical TOML surface accepts both IDs and retains existing ghost policies."""
    (tmp_path / "pyproject.toml").write_text(
        '[tool.docmethis.check.severity]\nDMT-3002 = "error"\nDMT-5102 = "disabled"\n',
        encoding="utf-8",
    )
    config = load_check_config(tmp_path)

    assert config.severity_for(DMT_3002, "disabled") == "error"
    assert config.severity_for(DMT_5102, "error") == "disabled"
    assert config.severity_for("DMT-2002", "disabled") == "error"
    assert config.severity_for("DMT-4002", "disabled") == "error"
    with pytest.raises(ValueError, match="Invalid severity"):
        CheckConfig(severity={DMT_5102: "fatal"})


@pytest.mark.parametrize("attribute", [False, True], ids=["return-section", "attribute-entry"])
def test_ghost_report_preserves_structured_identity(attribute: bool) -> None:
    """The existing pivot carries the new contracts without parsing a human message."""
    error = (
        VerificationError(
            error_type=VerificationErrorType.ATTRIBUTE_GHOST,
            dmt_code=DMT_5102,
            section="Attributes",
            granularity=PatchGranularity.ENTRY,
            attribute_name="legacy",
            observed="legacy",
            detail="Documented attribute is absent.",
        )
        if attribute
        else VerificationError(
            error_type=VerificationErrorType.RETURNS_GHOST,
            dmt_code=DMT_3002,
            section="Returns",
            granularity=PatchGranularity.SECTION,
            expected="no_value",
            observed="int",
            detail="Documented value is not produced.",
        )
    )
    entry = CheckEntry(
        severity="warning",
        code=error.dmt_code,
        symbol="module.Container" if attribute else "module.close",
        symbol_kind=SymbolKind.CLASS if attribute else SymbolKind.FUNCTION,
        file="module.py",
        line_start=1,
        col_start=0,
        message=error.detail,
        section=error.section,
        attribute_name=error.attribute_name,
        owner_symbol="module.Container" if attribute else None,
        expected=error.expected,
        observed=error.observed,
        granularity=error.granularity.value,
        error_type=error.error_type.value,
        docstring_sha256="a" * 64,
    )
    payload = json.loads(format_json(CheckResult(checks=[entry])))
    finding = payload["checks"][0]

    assert payload["version"] == 1
    assert finding["code"] == error.dmt_code
    assert finding["section"] == error.section
    assert finding["observed"] == error.observed
    assert finding["granularity"] == error.granularity.value
    assert finding["error_type"] == error.error_type.value
    assert finding["docstring_sha256"] == "a" * 64
    if attribute:
        assert finding["symbol_kind"] == "class"
        assert finding["owner_symbol"] == "module.Container"
        assert finding["attribute_name"] == "legacy"
    else:
        assert finding["expected"] == "no_value"
        assert "attribute_name" not in finding
    assert "parameter_name" not in finding
    assert "diagnostic_key" not in finding
