# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""Candidate graph facts must come from the same source as their extracted records."""

from __future__ import annotations

import copy
import subprocess
from typing import TYPE_CHECKING

import pytest
from docmethis_extract_python.api import ProjectRecord, analyze_project

from docmethis_check import diagnostics
from docmethis_check.config import CheckConfig

if TYPE_CHECKING:
    from pathlib import Path

_SOURCE = '''from backend import validate

class Parameter:
    """Describe a parameter."""

def deserialize_module_record() -> None:
    """Rebuild a module record.

    Raises
    ------
    ValueError
        If validation fails.
    """
    validate()
'''
_CONFIG = CheckConfig(profile="strict", severity={"DMT-4002": "error"})


def _write_project(root: Path, source: str) -> Path:
    (root / "pyproject.toml").write_text('[project]\nname = "snapshot-test"\nversion = "0.0.0"\n', encoding="utf-8")
    (root / "backend.py").write_text("def validate() -> None:\n    raise ValueError('invalid')\n", encoding="utf-8")
    path = root / "module.py"
    path.write_bytes(source.encode("utf-8"))
    return path


@pytest.mark.parametrize("remove_call", [False, True])
@pytest.mark.parametrize("provided_context", [False, True])
@pytest.mark.parametrize("crlf", [False, True])
def test_candidate_line_shift_preserves_calls_but_real_removal_is_detected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, remove_call: bool, provided_context: bool, crlf: bool
) -> None:
    """A docstring edit must not erase a callee's exception or modify files and shared context."""
    ending = "\r\n" if crlf else "\n"
    source = _SOURCE.replace("\n", ending)
    path = _write_project(tmp_path, source)
    candidate = _SOURCE.replace('    """Describe a parameter."""', '    """Describe a parameter.\n\n    More context.\n    """')
    if remove_call:
        candidate = candidate.replace("    validate()\n", "    pass\n")
    candidate = candidate.replace("\n", ending)
    context = None
    if provided_context:
        raw_records = []
        analyze_project(tmp_path, skip_dynamic=True, write_cache=False, raw_records=raw_records)
        context = ProjectRecord(project_root=tmp_path, project_name="test", modules=raw_records)
    saved_context = copy.deepcopy(context)
    projects = []
    original_produce = diagnostics.produce_diagnostics

    def observe(record: object, config: CheckConfig, **kwargs: object) -> object:
        projects.append(kwargs["analysis_project"])
        return original_produce(record, config, **kwargs)

    monkeypatch.setattr(diagnostics, "produce_diagnostics", observe)
    before, _ = diagnostics.diagnostics_for_file(source, path, tmp_path, _CONFIG, analysis_project=context)
    after, _ = diagnostics.diagnostics_for_file(candidate, path, tmp_path, _CONFIG, analysis_project=context)
    assert not [entry for entry in before if entry.symbol == "module.deserialize_module_record" and entry.code == "DMT-4002"]
    ghosts = [entry for entry in after if entry.symbol == "module.deserialize_module_record" and entry.code == "DMT-4002"]
    assert bool(ghosts) is remove_call
    enriched = next(module for module in projects[-1].modules if module.module_name == "module")
    function = next(function for function in enriched.functions if function.qualified_name == "module.deserialize_module_record")
    assert [edge.target_qname for edge in function.callgraph or ()] == ([] if remove_call else ["backend.validate"])
    assert any(exception.exception_type == "ValueError" for exception in function.exceptions or ()) is not remove_call
    assert enriched.imports[0].is_unused is remove_call
    assert enriched.file_path == function.file_path == enriched.classes[0].file_path == path.resolve()
    assert path.read_bytes() == source.encode("utf-8")
    assert context == saved_context


def test_base_revision_fallback_rebuilds_graph_after_extraction_temp_is_deleted(tmp_path: Path) -> None:
    """The cached BASE source, not the HEAD file, supplies the AST for each enrichment."""
    source = _SOURCE.replace("from backend import validate\n", "def validate() -> None:\n    raise ValueError('invalid')\n")
    path = _write_project(tmp_path, source)
    for args in (
        ("init",),
        ("add", "."),
        ("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "base"),
    ):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    path.write_text(source.replace("    validate()\n", "    pass\n"), encoding="utf-8")
    head = path.read_bytes()
    cache = {}
    result = diagnostics.base_diagnostics("HEAD", path, tmp_path, _CONFIG, snapshot_cache=cache)
    assert result is not None
    assert not [entry for entry in result[0] if entry.symbol == "module.deserialize_module_record" and entry.code == "DMT-4002"]
    saved_cache = copy.deepcopy(cache)
    scoped = CheckConfig(profile="strict", exception_documentation_depth=0, severity={"DMT-4002": "error"})
    scoped_result = diagnostics.base_diagnostics("HEAD", path, tmp_path, scoped, snapshot_cache=cache)
    assert scoped_result is not None
    assert [
        entry for entry in scoped_result[0] if entry.symbol == "module.deserialize_module_record" and entry.code == "DMT-4002"
    ]
    assert cache == saved_cache
    assert path.read_bytes() == head


def test_inherited_method_paths_are_restored_without_mutating_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Inherited method copies in other modules retain the parent's logical path after enrichment."""
    source = 'class Parent:\n    """Describe the parent."""\n    def work(self):\n        raise ValueError("invalid")\n'
    path = _write_project(tmp_path, source)
    backend = tmp_path / "backend.py"
    backend.write_text("from module import Parent\n\nclass Child(Parent):\n    pass\n", encoding="utf-8")
    raw_records = []
    analyze_project(tmp_path, skip_dynamic=True, write_cache=False, raw_records=raw_records)
    context = ProjectRecord(project_root=tmp_path, project_name="test", modules=raw_records)
    saved = copy.deepcopy(context)
    projects = []
    original_produce = diagnostics.produce_diagnostics

    def observe(record: object, config: CheckConfig, **kwargs: object) -> object:
        projects.append(kwargs["analysis_project"])
        return original_produce(record, config, **kwargs)

    monkeypatch.setattr(diagnostics, "produce_diagnostics", observe)
    candidate = source.replace("Describe the parent.", "Describe the parent.\n\n    More context.\n    ")
    diagnostics.diagnostics_for_file(candidate, path, tmp_path, _CONFIG, analysis_project=context)
    module = next(module for module in projects[0].modules if module.module_name == "backend")
    child = module.classes[0]
    assert child.inherited_methods
    assert all(method.file_path == path.resolve() for method in child.inherited_methods)
    assert module.file_path == child.file_path == backend.resolve()
    assert path.read_text(encoding="utf-8") == source
    assert context == saved
