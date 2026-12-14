# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""Decorator policy selects a documentary view while preserving descriptive Extract facts."""

from __future__ import annotations

import subprocess
from copy import deepcopy
from typing import TYPE_CHECKING

import pytest
from docmethis_extract_python import api

from docmethis_check.cli import create_parser
from docmethis_check.config import CheckConfig, load_check_config
from docmethis_check.diagnostics import (
    base_diagnostics,
    diagnostics_for_file,
    documentary_attribute_inventory,
    produce_diagnostics,
)
from docmethis_check.models import DecoratorPolicy

if TYPE_CHECKING:
    from pathlib import Path

_SOURCE = '''from dataclasses import dataclass

@opaque
def operation(current: int) -> None:
    """Run the operation.

    Parameters
    ----------
    current : int
        Current input.
    legacy : int
        Decorator-added input.
    """
    pass

@dataclass
class Parameter:
    """Describe a parameter.

    Attributes
    ----------
    name : str
        Declared name.
    required : bool
        Decorator-added status.
    has_usable_default : bool
        Decorator-added default status.
    required_parameters : list[str]
        Decorator-added names.
    """
    name: str
'''


def _analyze(root: Path, source: str) -> api.ProjectRecord:
    (root / "module.py").write_text(source, encoding="utf-8")
    return api.analyze_project(root, skip_dynamic=True, write_cache=False)


def test_decorator_policy_configuration_and_cli_override(tmp_path: Path) -> None:
    assert load_check_config(tmp_path).decorator_policy is DecoratorPolicy.CONSERVATIVE
    (tmp_path / "pyproject.toml").write_text('[tool.docmethis.check]\ndecorator-policy = "explicit"\n', encoding="utf-8")
    assert load_check_config(tmp_path).decorator_policy is DecoratorPolicy.EXPLICIT
    assert load_check_config(tmp_path, decorator_policy="conservative").decorator_policy is DecoratorPolicy.CONSERVATIVE
    assert create_parser().parse_args(["--decorator-policy", "explicit"]).decorator_policy == "explicit"


@pytest.mark.parametrize("invalid", ["unknown", "", True, None, 1])
def test_invalid_decorator_policy_is_rejected(invalid: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        CheckConfig(decorator_policy=invalid)


@pytest.mark.parametrize("policy", list(DecoratorPolicy))
def test_s01_attributes_and_opaque_function_have_policy_scoped_ghosts(tmp_path: Path, policy: DecoratorPolicy) -> None:
    project = _analyze(tmp_path, _SOURCE)
    saved = deepcopy(project)
    module = project.modules[0]
    owner = module.classes[0]
    assert owner.attribute_inventory is owner.effective_attribute_inventory is None
    entries, _ = produce_diagnostics(module, CheckConfig(profile="strict", decorator_policy=policy), analysis_project=project)
    parameters = [entry.parameter_name for entry in entries if entry.code == "DMT-2002"]
    attributes = [entry.attribute_name for entry in entries if entry.code == "DMT-5102"]
    assert parameters == (["legacy"] if policy is DecoratorPolicy.EXPLICIT else [])
    expected_attributes = (
        {"required", "has_usable_default", "required_parameters"} if policy is DecoratorPolicy.EXPLICIT else set()
    )
    assert set(attributes) == expected_attributes
    assert all("explicit source declarations" in entry.message for entry in entries if entry.code == "DMT-5102")
    assert all(
        entry.docstring_sha256 and entry.docstring_span and entry.owner_symbol == "module.Parameter"
        for entry in entries
        if entry.code == "DMT-5102"
    )
    assert project == saved


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("legacy: int", True),
        ("__slots__ = ('legacy',)", True),
        ("@property\n    def legacy(self):\n        return 1", True),
        ("def __init__(self):\n        self.legacy = 1", True),
        ("def __init__(self):\n        self.legacy, self.current = (1, 2)", True),
        ("if enabled:\n        legacy = 1", True),
        ("def read(self):\n        return self.legacy", False),
    ],
)
def test_explicit_member_declarations_are_distinct_from_runtime_generation(tmp_path: Path, body: str, *, expected: bool) -> None:
    source = (
        '@opaque\nclass Container:\n    """Store values.\n\n    Attributes\n    ----------\n'
        '    legacy : int\n        Value.\n    """\n    ' + body + "\n"
    )
    project = _analyze(tmp_path, source)
    owner = project.modules[0].classes[0]
    assert owner.effective_attribute_inventory is None
    config = CheckConfig(decorator_policy="explicit")
    inventory = documentary_attribute_inventory(owner, config)
    assert inventory is not None
    assert ("legacy" in inventory) is expected
    entries, _ = produce_diagnostics(project.modules[0], config, analysis_project=project)
    assert bool([entry for entry in entries if entry.code == "DMT-5102"]) is not expected


def test_explicit_inherited_declarations_use_matching_source_ancestors(tmp_path: Path) -> None:
    (tmp_path / "parent.py").write_text("@opaque\nclass Parent:\n    inherited: int\n", encoding="utf-8")
    source = (
        'from parent import Parent\n@opaque\nclass Container(Parent):\n    """Store values.\n\n'
        "    Attributes\n    ----------\n    inherited : int\n        Parent value.\n"
        '    ghost : int\n        Generated value.\n    """\n    current: int\n'
    )
    project = _analyze(tmp_path, source)
    module = next(module for module in project.modules if module.module_name == "module")
    entries, _ = produce_diagnostics(module, CheckConfig(decorator_policy="explicit"), analysis_project=project)
    assert [entry.attribute_name for entry in entries if entry.code == "DMT-5102"] == ["ghost"]


def test_explicit_unknown_ancestry_stays_indeterminate(tmp_path: Path) -> None:
    project = _analyze(tmp_path, _SOURCE.replace("class Parameter:", "class Parameter(External):"))
    owner = project.modules[0].classes[0]
    assert documentary_attribute_inventory(owner, CheckConfig(decorator_policy="explicit")) is None


def test_conservative_keeps_independent_format_and_vocabulary_checks(tmp_path: Path) -> None:
    source = _SOURCE.replace("Run the operation.", "Run the forbidden operation.")
    project = _analyze(tmp_path, source.replace("Parameters\n    ----------", "Parameters\n    ---------"))
    entries, _ = produce_diagnostics(project.modules[0], CheckConfig(forbidden_terms=("forbidden",)), analysis_project=project)
    assert not [entry for entry in entries if entry.code == "DMT-2002"]
    assert [entry for entry in entries if entry.code.startswith("DMT-6")]


@pytest.mark.parametrize("policy", list(DecoratorPolicy))
def test_base_and_candidate_snapshots_use_the_same_policy(tmp_path: Path, policy: DecoratorPolicy) -> None:
    _analyze(tmp_path, _SOURCE)
    for args in (
        ("init",),
        ("add", "."),
        ("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "base"),
    ):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    config = CheckConfig(decorator_policy=policy)
    path = tmp_path / "module.py"
    base = base_diagnostics("HEAD", path, tmp_path, config)
    assert base is not None
    candidate = _SOURCE.replace("Describe a parameter.", "Describe a parameter.\n\n    Extra details.")
    head, _ = diagnostics_for_file(candidate, path, tmp_path, config)
    codes = {"DMT-2002", "DMT-5102"}
    expected = 4 if policy is DecoratorPolicy.EXPLICIT else 0
    assert len([entry for entry in base[0] if entry.code in codes]) == expected
    assert len([entry for entry in head if entry.code in codes]) == expected
    assert path.read_text(encoding="utf-8") == _SOURCE


@pytest.mark.parametrize("decorator", ["staticmethod", "opaque"])
@pytest.mark.parametrize("policy", list(DecoratorPolicy))
def test_native_and_opaque_method_contracts(tmp_path: Path, decorator: str, policy: DecoratorPolicy) -> None:
    method = _SOURCE[_SOURCE.index("@opaque\ndef operation") : _SOURCE.index("\n@dataclass")]
    lines = method.replace("@opaque", f"@{decorator}").splitlines()
    source = "class Container:\n" + "\n".join("    " + line if line else "" for line in lines)
    project = _analyze(tmp_path, source)
    entries, _ = produce_diagnostics(project.modules[0], CheckConfig(decorator_policy=policy), analysis_project=project)
    ghosts = [entry for entry in entries if entry.code == "DMT-2002"]
    assert bool(ghosts) is (policy is DecoratorPolicy.EXPLICIT or decorator == "staticmethod")


@pytest.mark.parametrize("policy", list(DecoratorPolicy))
def test_source_initializer_of_an_opaque_class_is_selected_only_explicitly(tmp_path: Path, policy: DecoratorPolicy) -> None:
    source = '''@opaque
class Container:
    """Store the supplied input.

    Parameters
    ----------
    current : int
        Current input.
    legacy : int
        Decorator-added input.
    """
    def __init__(self, current: int):
        self.current = current
'''
    project = _analyze(tmp_path, source)
    entries, _ = produce_diagnostics(project.modules[0], CheckConfig(decorator_policy=policy), analysis_project=project)
    ghosts = [entry.parameter_name for entry in entries if entry.code == "DMT-2002"]
    assert ghosts == (["legacy"] if policy is DecoratorPolicy.EXPLICIT else [])


def test_shadowed_native_decorator_name_does_not_prove_a_signature(tmp_path: Path) -> None:
    method = _SOURCE[_SOURCE.index("@opaque\ndef operation") : _SOURCE.index("\n@dataclass")]
    lines = method.replace("@opaque", "@staticmethod").splitlines()
    source = "def staticmethod(function):\n    return function\nclass Container:\n" + "\n".join(
        "    " + line if line else "" for line in lines
    )
    project = _analyze(tmp_path, source)
    module = project.modules[0]
    for policy in DecoratorPolicy:
        entries, _ = produce_diagnostics(module, CheckConfig(decorator_policy=policy), analysis_project=project)
        assert bool([entry for entry in entries if entry.code == "DMT-2002"]) is (policy is DecoratorPolicy.EXPLICIT)
