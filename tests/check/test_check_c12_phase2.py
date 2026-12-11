# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""C12 detectors on synthetic source snapshots and real BASE/HEAD comparisons."""

from __future__ import annotations

import subprocess
from dataclasses import replace
from textwrap import dedent
from typing import TYPE_CHECKING

import pytest
from docmethis_extract_python import api

from docmethis_check.config import CheckConfig
from docmethis_check.diagnostics import diagnostics_for_file, documentable_class_exceptions, produce_diagnostics
from docmethis_check.models import CheckMode, MethodExceptionContract, SymbolKind
from docmethis_check.runner import run_check

if TYPE_CHECKING:
    from pathlib import Path

    from docmethis_check.models import CheckEntry

_GHOST_CODES = {"DMT-2002", "DMT-3002", "DMT-4002", "DMT-5102"}


def _entries(tmp_path: Path, source: str, *, config: CheckConfig | None = None, filename: str = "module.py") -> list[CheckEntry]:
    """Analyze the actual snapshot and its project context with the public diagnostic entry point."""
    source = dedent(source)
    path = tmp_path / filename
    path.write_text(source, encoding="utf-8")
    entries, _ = diagnostics_for_file(source, path, tmp_path, config or CheckConfig(profile="strict"))
    return [entry for entry in entries if entry.code in _GHOST_CODES]


@pytest.mark.parametrize("kind", ["class", "instance", "renamed"])
def test_removed_attribute_claims_keep_class_ownership(tmp_path: Path, kind: str) -> None:
    """Deleting either declaration kind or renaming it leaves one precise old-name finding."""
    source = (
        'class Container:\n    """Container.\n\n    Attributes\n    ----------\n'
        '    legacy : int\n        Legacy value.\n    """\n'
    )
    before = source + ("    legacy = 1\n" if kind != "instance" else "    def __init__(self):\n        self.legacy = 1\n")
    assert not [entry for entry in _entries(tmp_path, before) if entry.code == "DMT-5102"]
    after = source + ("    modern = 1\n" if kind == "renamed" else "    pass\n")
    entries = [entry for entry in _entries(tmp_path, after) if entry.code == "DMT-5102"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.attribute_name == entry.observed == "legacy"
    assert entry.symbol == entry.owner_symbol == "module.Container"
    assert entry.symbol_kind is SymbolKind.CLASS
    assert entry.error_type == "AttributeGhost"
    assert entry.granularity == "entry"
    assert entry.diagnostic_key.attribute_name == "legacy"
    assert entry.docstring_sha256


@pytest.mark.parametrize(
    ("name", "filename", "attribute", "selected", "expected"),
    [
        ("Container", "module.py", "legacy", api.Visibility.PUBLIC, "public"),
        ("Container", "module.py", "_legacy", api.Visibility.PUBLIC, None),
        ("Container", "module.py", "_legacy", api.Visibility.PROTECTED, "protected"),
        ("Container", "module.py", "__legacy", api.Visibility.PRIVATE, "private"),
        ("_Container", "module.py", "legacy", api.Visibility.PROTECTED, "protected"),
        ("Container", "_module.py", "legacy", api.Visibility.PROTECTED, "protected"),
        ("__Container", "module.py", "legacy", api.Visibility.PRIVATE, "private"),
    ],
)
def test_attribute_ghosts_use_member_module_and_owner_visibility(
    tmp_path: Path, *, name: str, filename: str, attribute: str, selected: api.Visibility, expected: str | None
) -> None:
    """A public class can be checked as the owner of an explicitly selected private entry."""
    source = (
        f'class {name}:\n    """Container.\n\n    Attributes\n    ----------\n'
        f'    {attribute} : int\n        Value.\n    """\n    pass\n'
    )
    entries = _entries(tmp_path, source, config=CheckConfig(include_visibility=frozenset({selected})), filename=filename)
    attributes = [entry for entry in entries if entry.code == "DMT-5102"]
    assert [entry.visibility for entry in attributes] == ([] if expected is None else [expected])


@pytest.mark.parametrize(
    "body",
    [
        "__slots__ = ('legacy',)",
        "@property\n    def legacy(self):\n        return 1",
        "def __getattr__(self, name):\n        return 1",
        "def __init__(self):\n        setattr(self, 'legacy', 1)",
        "def use(self):\n        return self.legacy",
    ],
)
def test_supported_and_unknown_attribute_sources_are_not_ghosts(tmp_path: Path, body: str) -> None:
    """Present or potentially injected attributes survive the negative check."""
    source = (
        'class Container:\n    """Container.\n\n    Attributes\n    ----------\n'
        f'    legacy : int\n        Value.\n    """\n    {body}\n'
    )
    assert not [entry for entry in _entries(tmp_path, source) if entry.code == "DMT-5102"]


def test_inherited_attributes_and_constructor_use_the_same_project_snapshot(tmp_path: Path) -> None:
    """The class's documented constructor is compared to a resolved imported parent."""
    (tmp_path / "parent.py").write_text(
        "class Parent:\n    inherited = 1\n    def __init__(self, current):\n        self.current = current\n",
        encoding="utf-8",
    )
    source = '''
    from parent import Parent

    class Container(Parent):
        """Container.

        Parameters
        ----------
        current, legacy : int
            Values.

        Attributes
        ----------
        inherited : int
            Parent value.
        """
        pass
    '''
    entries = _entries(tmp_path, source)
    assert [(entry.code, entry.parameter_name) for entry in entries] == [("DMT-2002", "legacy")]
    assert entries[0].symbol_kind is SymbolKind.CLASS
    assert entries[0].symbol == "module.Container"

    source = source.replace("from parent import Parent", "from parent import Parent\nfrom external import External")
    source = source.replace("Container(Parent)", "Container(External, Parent)")
    assert _entries(tmp_path, source) == []


def test_constructor_aliases_or_unknown_signatures_do_not_prove_ghosts(tmp_path: Path) -> None:
    """No fallback to a guessed constructor is allowed when binding or signature facts are incomplete."""
    source = '''
    class Container:
        """Container.

        Parameters
        ----------
        legacy : int
            Value.
        """
        def __init__(self, current):
            self.current = current
    '''
    assert [entry.parameter_name for entry in _entries(tmp_path, source) if entry.code == "DMT-2002"] == ["legacy"]
    project = api.analyze_project(tmp_path, skip_dynamic=True, write_cache=False)
    constructor = project.modules[0].classes[0].methods[0]
    constructor.signature_confidence = api.Confidence.ABSENT
    entries, _ = produce_diagnostics(project.modules[0], CheckConfig(), analysis_project=project)
    assert not [entry for entry in entries if entry.code == "DMT-2002"]

    source = source[: source.index("    def __init__")] + "    __init__ = external\n"
    assert _entries(tmp_path, source) == []


@pytest.mark.parametrize("returns", ["int", "value : int", "int | None"])
def test_return_ghosts_do_not_turn_into_missing_return_requests(tmp_path: Path, returns: str) -> None:
    """Removing a false Returns claim does not demand that same section again."""
    source = (
        'def operation() -> int:\n    """Operate.\n\n    Returns\n    -------\n'
        f'    {returns}\n        Value.\n    """\n    return None\n'
    )
    entries = _entries(tmp_path, source)
    assert [(entry.code, entry.observed) for entry in entries] == [("DMT-3002", returns)]
    entry = entries[0]
    assert entry.expected == "no_value"
    assert entry.error_type == "ReturnsGhost"
    assert entry.diagnostic_key.observed == returns
    cleaned = 'def operation() -> int:\n    """Operate."""\n    return None\n'
    path = tmp_path / "module.py"
    path.write_text(cleaned, encoding="utf-8")
    clean_entries, _ = diagnostics_for_file(cleaned, path, tmp_path, CheckConfig(profile="strict"))
    assert not {"DMT-3001", "DMT-3002", "DMT-3010"} & {entry.code for entry in clean_entries}


def test_class_aggregate_ghosts_preserve_known_non_required_sources(tmp_path: Path) -> None:
    """Filtered, propagated and inherited sources must not be mistaken for absent exceptions."""
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE, property_accessors=frozenset())
    source = '''
    class Container:
        """Container.

        Raises
        ------
        ValueError
            Known property source.
        KeyError
            Old source.
        """
        def operation(self):
            return None

        @property
        def value(self):
            raise ValueError()
    '''
    entries = _entries(tmp_path, source, config=config)
    assert [(entry.code, entry.observed) for entry in entries] == [("DMT-4002", "KeyError")]
    assert entries[0].symbol_kind is SymbolKind.CLASS
    assert _entries(tmp_path, source, config=replace(config, method_exception_contract=MethodExceptionContract.CALLABLE)) == []
    assert _entries(tmp_path, source, config=replace(config, symbol_kinds=frozenset({SymbolKind.CLASS}))) == []

    project = api.analyze_project(tmp_path, skip_dynamic=True, write_cache=False)
    project.modules[0].classes[0].methods[0].exceptions = None
    entries, _ = produce_diagnostics(project.modules[0], config, analysis_project=project)
    assert not [entry for entry in entries if entry.code == "DMT-4002"]


def test_method_return_claims_keep_class_binding_context(tmp_path: Path) -> None:
    """The Check projection retains a complete owner even when only methods are selected."""
    source = '''
    class Container:
        def operation(self) -> int:
            """Operate.

            Returns
            -------
            int
                Old value.
            """
            return None
    '''
    config = CheckConfig(symbol_kinds=frozenset({SymbolKind.METHOD}))
    entries = _entries(tmp_path, source, config=config)
    assert [(entry.code, entry.symbol_kind) for entry in entries] == [("DMT-3002", SymbolKind.METHOD)]
    assert _entries(tmp_path, source, config=replace(config, symbol_kinds=frozenset({SymbolKind.FUNCTION}))) == []
    wrapped = "@opaque_wrapper\n" + dedent(source).lstrip()
    assert _entries(tmp_path, wrapped, config=config) == []


def test_class_aggregate_respects_inheritance_and_overridden_sources(tmp_path: Path) -> None:
    """An inherited source is real until an effective override removes its behavior."""
    source = '''
    class Parent:
        def operation(self):
            raise ValueError()

    class Container(Parent):
        """Container.

        Raises
        ------
        ValueError
            Inherited source.
        KeyError
            Removed source.
        """
        pass
    '''
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)
    assert [entry.observed for entry in _entries(tmp_path, source, config=config)] == ["KeyError"]
    overridden = source.replace("        pass", "        def operation(self):\n            return None")
    assert [entry.observed for entry in _entries(tmp_path, overridden, config=config)] == ["ValueError", "KeyError"]


def test_only_existing_semantic_sections_are_checked(tmp_path: Path) -> None:
    """Class Returns and recognized-only sections remain outside C12's verification surface."""
    source = '''
    class Container:
        """Container.

        Returns
        -------
        int
            Ignored for the class itself.

        Yields
        ------
        int
            Ignored section.

        Methods
        -------
        legacy()
            Old method.

        See Also
        --------
        old_symbol
        """
        pass
    '''
    assert _entries(tmp_path, source) == []


def test_last_constructor_binding_is_the_reference(tmp_path: Path) -> None:
    """Positive and negative own-constructor checks agree on Python's last definition."""
    source = '''
    class Container:
        """Container.

        Parameters
        ----------
        current : int
            Value.
        """
        def __init__(self, legacy):
            self.legacy = legacy

        def __init__(self, current):
            self.current = current
    '''
    path = tmp_path / "module.py"
    path.write_text(dedent(source), encoding="utf-8")
    entries, _ = diagnostics_for_file(dedent(source), path, tmp_path, CheckConfig())
    assert not [entry for entry in entries if entry.symbol_kind is SymbolKind.CLASS and entry.code in {"DMT-2001", "DMT-2002"}]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.mark.parametrize("debt", [False, True], ids=["new-ghost", "existing-debt"])
def test_real_regression_filter_selects_private_attribute_owners(tmp_path: Path, debt: bool) -> None:
    """The runner retains a public class owner for private member checks and stable BASE keys."""
    source = (
        'class Container:\n    """Container.\n\n    Attributes\n    ----------\n'
        '    __legacy : int\n        Value.\n    """\n    def __init__(self):\n'
    )
    path = tmp_path / "module.py"
    path.write_text(source + ("        pass\n" if debt else "        self.__legacy = 1\n"), encoding="utf-8")
    for args in (("init",), ("config", "user.name", "Test"), ("config", "user.email", "test@example.org"), ("add", ".")):
        _git(tmp_path, *args)
    _git(tmp_path, "-c", "commit.gpgsign=false", "commit", "-m", "base")
    path.write_text(source.replace("Container.", "Updated container.") + "        pass\n", encoding="utf-8")
    config = CheckConfig(symbol_kinds=frozenset({SymbolKind.CLASS}), include_visibility=frozenset({api.Visibility.PRIVATE}))
    result = run_check(tmp_path, git_diff="HEAD", write_cache=False, config=config)
    assert [entry.code for entry in result.checks] == ([] if debt else ["DMT-5102"])
    if debt:
        result = run_check(tmp_path, git_diff="HEAD", write_cache=False, config=replace(config, check_mode=CheckMode.CATCHUP))
        assert [entry.code for entry in result.checks] == ["DMT-5102"]


@pytest.mark.parametrize("dia", [False, True])
@pytest.mark.parametrize("mode", [CheckMode.REGRESSION, CheckMode.CATCHUP])
@pytest.mark.parametrize("debt", [False, True])
def test_review_inherited_direct_checks_do_not_depend_on_dia(tmp_path: Path, *, dia: bool, mode: CheckMode, debt: bool) -> None:
    """Excluded parents still supply matching BASE/HEAD facts with DIA disabled or enabled."""
    parent = tmp_path / "_parent.py"
    before = (
        "class Parent:\n    inherited = 1\n    def __init__(self, current, legacy):\n"
        "        self.current = current\n        self.legacy = legacy\n"
    )
    after = before.replace("current, legacy):", "current):").replace("        self.legacy = legacy\n", "")
    parent.write_text(after if debt else before, encoding="utf-8")
    child = tmp_path / "child.py"
    source = '''from _parent import Parent

class Container(Parent):
    """Container.

    Parameters
    ----------
    current, legacy : int
        Inputs.

    Attributes
    ----------
    current, inherited, legacy : int
        Values.
    """
    pass
'''
    child.write_text(source, encoding="utf-8")
    for args in (("init",), ("config", "user.name", "Test"), ("config", "user.email", "test@example.org"), ("add", ".")):
        _git(tmp_path, *args)
    _git(tmp_path, "-c", "commit.gpgsign=false", "commit", "-m", "base")
    parent.write_text(after, encoding="utf-8")
    child.write_text(source.replace("Container.", "Updated container."), encoding="utf-8")
    config = CheckConfig(dia=dia, check_mode=mode, no_cache=True, exclude_paths=("_parent.py",))
    result = run_check(tmp_path, git_diff="HEAD", config=config)
    ghosts = [entry for entry in result.checks if entry.code in _GHOST_CODES]
    expected = [] if debt and mode is CheckMode.REGRESSION else [("DMT-2002", "legacy"), ("DMT-5102", "legacy")]
    assert sorted((entry.code, entry.parameter_name or entry.attribute_name) for entry in ghosts) == expected
    assert result.checked_files == [str(child)]


@pytest.mark.parametrize(
    ("methods", "expected"),
    [
        (
            (
                "@property\n    def value(self):\n        raise ValueError()\n"
                "    @value.setter\n    def value(self, value):\n        pass\n"
            ),
            ["KeyError"],
        ),
        (
            (
                "@property\n    def value(self):\n        pass\n"
                "    @value.setter\n    def value(self, value):\n        raise ValueError()\n"
            ),
            ["KeyError"],
        ),
        (
            (
                "@property\n    def value(self):\n        raise ValueError()\n"
                "    @value.setter\n    def value(self, value):\n        raise KeyError()\n"
                "    @value.getter\n    def value(self):\n        pass\n"
            ),
            ["ValueError"],
        ),
        (
            (
                "@property\n    def value(self):\n        raise ValueError()\n"
                "    @value.setter\n    def value(self, value):\n        raise KeyError()\n"
                "    @property\n    def value(self):\n        pass\n"
            ),
            ["ValueError", "KeyError"],
        ),
        (
            (
                "@property\n    def value(self):\n        raise ValueError()\n"
                "    @value.setter\n    def value(self, value):\n        raise KeyError()\n"
                "    def value(self):\n        pass\n"
            ),
            ["ValueError", "KeyError"],
        ),
        (
            (
                "@property\n    def value(self):\n        raise ValueError()\n"
                "    @value.deleter\n    def value(self):\n        raise KeyError()\n"
            ),
            [],
        ),
    ],
)
def test_review_property_bindings_keep_only_effective_accessors(tmp_path: Path, methods: str, expected: list[str]) -> None:
    """Accessor updates retain siblings, whereas a fresh property or method replaces the binding."""
    source = (
        'class Container:\n    """Container.\n\n    Raises\n    ------\n'
        '    ValueError\n        Getter source.\n    KeyError\n        Setter source.\n    """\n'
        f"    {methods}\n    def operation(self):\n        pass\n"
    )
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE, property_accessors=frozenset())
    assert [entry.observed for entry in _entries(tmp_path, source, config=config)] == expected


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ("pass", []),
        ("@property\n    def value(self):\n        pass", ["ValueError", "KeyError"]),
        ("def value(self):\n        pass", ["ValueError", "KeyError"]),
        ("@property\n    def value(self):\n        raise KeyError()", ["ValueError"]),
    ],
)
def test_review_inherited_property_replacement_drops_all_old_accessors(
    tmp_path: Path, override: str, expected: list[str]
) -> None:
    """MRO bindings preserve both parent accessors until the child replaces the property."""
    source = (
        "class Parent:\n    @property\n    def value(self):\n        raise ValueError()\n"
        "    @value.setter\n    def value(self, value):\n        raise KeyError()\n\n"
        'class Container(Parent):\n    """Container.\n\n    Raises\n    ------\n'
        '    ValueError\n        Getter source.\n    KeyError\n        Setter source.\n    """\n'
        f"    {override}\n    def operation(self):\n        pass\n"
    )
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)
    assert [entry.observed for entry in _entries(tmp_path, source, config=config)] == expected


@pytest.mark.parametrize(
    ("parents", "bases", "expected"),
    [
        ("class Parent:\n    pass\n", "Parent", ["legacy"]),
        ("class Parent:\n    def __new__(cls, legacy):\n        return 1\n", "Parent", []),
        (
            "class Root:\n    def __new__(cls, legacy):\n        return 1\nclass Parent(Root):\n    pass\n",
            "Parent",
            [],
        ),
        (
            (
                "class First:\n    def __init__(self):\n        pass\n"
                "class Parent:\n    def __new__(cls, legacy):\n        return 1\n"
            ),
            "First, Parent",
            [],
        ),
    ],
)
def test_review_constructor_checks_allocation_before_accepting_init(
    tmp_path: Path, parents: str, bases: str, expected: list[str]
) -> None:
    """An inherited __new__ may consume arguments and skip the child's own __init__."""
    source = (
        f'{parents}\nclass Container({bases}):\n    """Container.\n\n    Parameters\n    ----------\n'
        '    legacy : int\n        Allocation input.\n    """\n    def __init__(self):\n        pass\n'
    )
    assert [entry.parameter_name for entry in _entries(tmp_path, source) if entry.code == "DMT-2002"] == expected


@pytest.mark.parametrize("body", ["raise", "raise errors[0]", "raise factory().Error()"])
def test_review_unknown_escaping_class_exception_types_are_not_an_empty_scope(tmp_path: Path, body: str) -> None:
    """Real explicit raises can still have an unresolved type and cannot prove absence."""
    source = (
        'class Container:\n    """Container.\n\n    Raises\n    ------\n'
        f'    KeyError\n        Possible exception.\n    """\n    def operation(self):\n        {body}\n'
    )
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)
    assert not [entry for entry in _entries(tmp_path, source, config=config) if entry.code == "DMT-4002"]


@pytest.mark.parametrize(
    ("parameters", "body"),
    [
        ("self", "error = ValueError()\n        raise error"),
        ("self, error", "raise error"),
        ("self", "raise make_error()"),
    ],
)
def test_review2_aggregate_ghosts_require_resolved_exception_types(tmp_path: Path, parameters: str, body: str) -> None:
    """Variables, parameters and factories keep a real class aggregate inconclusive."""
    source = (
        "def make_error():\n    return ValueError()\n\n"
        'class Container:\n    """Container.\n\n    Raises\n    ------\n'
        f'    ValueError\n        Possible failure.\n    """\n    def operation({parameters}):\n        {body}\n'
    )
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)
    assert not [entry for entry in _entries(tmp_path, source, config=config) if entry.code == "DMT-4002"]


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize(
    ("replacement", "ghost"),
    [
        ("operation = None", True),
        ("operation: object = None", True),
        ("operation: object", False),
        ("operation = external", False),
        ("operation = None\n    def operation(self):\n        raise ValueError()", False),
        ("operation = None\n    def operation(self):\n        pass", True),
    ],
)
def test_review2_class_assignments_replace_methods_in_source_order(
    tmp_path: Path, replacement: str, *, inherited: bool, ghost: bool
) -> None:
    """Literal writes remove old exception sources and later definitions restore only their own behavior."""
    method = "    def operation(self):\n        raise ValueError()\n"
    source = (f"class Parent:\n{method}\n" if inherited else "") + (
        f'class Container{"(Parent)" if inherited else ""}:\n    """Container.\n\n    Raises\n    ------\n'
        '    ValueError\n        Old behavior.\n    """\n'
    )
    source += ("" if inherited else method) + f"    {replacement}\n"
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)
    assert [entry.observed for entry in _entries(tmp_path, source, config=config)] == (["ValueError"] if ghost else [])
    if ghost:
        cleaned = source.replace("\n    Raises\n    ------\n    ValueError\n        Old behavior.\n", "")
        path = tmp_path / "module.py"
        path.write_text(cleaned, encoding="utf-8")
        entries, _ = diagnostics_for_file(cleaned, path, tmp_path, config)
        assert not [entry for entry in entries if entry.code == "DMT-4301" and entry.symbol == "module.Container"]


@pytest.mark.parametrize(
    ("signature", "ghost"),
    [
        ('self, value=locals().setdefault("legacy", 1)', False),
        ('self, *, value=locals().setdefault("legacy", 1)', False),
        ("self, value=(legacy := 1)", False),
        ('self, value=lambda: locals().setdefault("legacy", 1)', True),
    ],
)
def test_review2_definition_defaults_use_the_class_namespace(tmp_path: Path, signature: str, *, ghost: bool) -> None:
    """Eager defaults can create class members, whereas a deferred lambda body owns its own locals."""
    source = (
        'class Container:\n    """Container.\n\n    Attributes\n    ----------\n'
        f'    legacy : int\n        Possible member.\n    """\n    def operation({signature}):\n        pass\n'
    )
    assert [entry.attribute_name for entry in _entries(tmp_path, source)] == (["legacy"] if ghost else [])


@pytest.mark.parametrize("selection", ["aggregate", "callable", "class-only", "method-only", "hidden-owner"])
def test_class_aggregate_fix_evidence_matches_diagnostics_without_losing_messages(tmp_path: Path, selection: str) -> None:
    """Fix gets all selected local facts while Check still emits one finding per exception name."""
    source = '''class Container:
    """Provide local operations."""
    def first(self):
        raise ValueError("first")
    def second(self):
        raise ValueError("second")
    def replaced(self):
        raise OSError()
    replaced = None
    def _hidden(self):
        raise RuntimeError()
    @property
    def value(self):
        raise KeyError()
'''
    (tmp_path / "module.py").write_text(source, encoding="utf-8")
    project = api.analyze_project(tmp_path, skip_dynamic=True, write_cache=False)
    module = project.modules[0]
    owner = module.classes[0]
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE, property_accessors=frozenset())
    if selection == "callable":
        config = replace(config, method_exception_contract=MethodExceptionContract.CALLABLE)
    elif selection == "class-only":
        config = replace(config, symbol_kinds=frozenset({SymbolKind.CLASS}))
    elif selection == "method-only":
        config = replace(config, symbol_kinds=frozenset({SymbolKind.METHOD}))
    elif selection == "hidden-owner":
        module.visibility = api.Visibility.PRIVATE
    evidence = documentable_class_exceptions(owner, config, visibility=module.visibility)
    entries, _ = produce_diagnostics(module, config, analysis_project=project)
    emitted = [entry.expected for entry in entries if entry.code == "DMT-4301"]
    if selection == "aggregate":
        assert [exception.exception_type for exception in evidence] == ["ValueError", "ValueError"]
        assert [exception.message for exception in evidence] == ["first", "second"]
        assert emitted == ["ValueError"]
    else:
        assert evidence == ()
        assert emitted == []


def test_post_patch_snapshot_preserves_crlf_and_clears_class_aggregate_diagnostic(tmp_path: Path) -> None:
    """CRLF snapshots must not gain extra carriage returns in Check's temporary extraction file."""
    source = '''class Container:
    """Provide local operations.

    Raises
    ------
    """
    def operation(self):
        raise ValueError("bad value")
'''
    candidate = source.replace(
        '    Raises\n    ------\n    """',
        '    Raises\n    ------\n    ValueError\n        Raised for a bad value.\n    """',
    )
    path = tmp_path / "module.py"
    config = CheckConfig(method_exception_contract=MethodExceptionContract.CLASS_AGGREGATE)

    source_entries, _ = diagnostics_for_file(source.replace("\n", "\r\n"), path, tmp_path, config)
    candidate_entries, _ = diagnostics_for_file(candidate.replace("\n", "\r\n"), path, tmp_path, config)

    assert [entry.code for entry in source_entries if entry.code == "DMT-4301"] == ["DMT-4301"]
    assert not [entry for entry in candidate_entries if entry.code == "DMT-4301"]
