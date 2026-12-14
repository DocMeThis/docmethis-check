# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""Read-only documentary views selected independently of Extract's runtime inventories."""

from __future__ import annotations

import ast
import symtable
from textwrap import dedent
from typing import TYPE_CHECKING

from docmethis_extract_python.api import ClassRecord, FunctionRecord, MethodType

from docmethis_check.models import DecoratorPolicy

if TYPE_CHECKING:
    from docmethis_extract_python.api import ModuleRecord

    from docmethis_check.config import CheckConfig

__all__ = ["documentary_attribute_inventory", "parameter_absence_is_known"]


def _class_node(record: ClassRecord) -> ast.ClassDef | None:
    """Parse the class skeleton supplied by Extract without reopening the checkout.

    Parameters
    ----------
    record : ClassRecord
        Extracted class whose source skeleton is parsed.

    Returns
    -------
    ast.ClassDef | None
        Top-level class node, or None when its source is unavailable or invalid.

    """
    if not isinstance(record.source_code, str):
        return None
    try:
        tree = ast.parse(dedent(record.source_code))
    except (SyntaxError, ValueError):
        return None
    return next((node for node in tree.body if isinstance(node, ast.ClassDef)), None)


def parameter_absence_is_known(record: FunctionRecord, config: CheckConfig, *, module_record: ModuleRecord | None = None) -> bool:
    """Choose whether absent signature names establish parameter ghosts.

    Parameters
    ----------
    record : FunctionRecord
        Source callable and its extracted decorator metadata.
    config : CheckConfig
        Selected conservative or explicit documentary contract.
    module_record : ModuleRecord | None
        Optional owner context for class decorators and native property accessors.

    Returns
    -------
    bool
        Whether signature absence may be used, without changing source facts.

    """
    if record.signature is None:
        return False
    if config.decorator_policy is DecoratorPolicy.EXPLICIT:
        return True
    owner = (
        next((owner for owner in module_record.classes if owner.qualified_name == record.parent_class), None)
        if module_record is not None
        else None
    )
    if owner is not None:
        node = _class_node(owner)
        if node is not None and node.decorator_list:
            return False
    if not record.signature.decorators:
        return True
    # A familiar spelling alone does not establish a native descriptor binding.
    if owner is None or owner.attribute_inventory is None:
        return False
    return all(
        decorator.is_known
        or (
            record.property_accessor is not None
            and owner is not None
            and owner.attribute_inventory is not None
            and decorator.full_decorator.rpartition(".")[2] in {"getter", "setter", "deleter"}
        )
        for decorator in record.signature.decorators
    )


def _instance_declarations(record: ClassRecord) -> set[str] | None:
    """Collect literal receiver writes without executing methods or entering closures.

    Parameters
    ----------
    record : ClassRecord
        Class whose available method bodies are inspected for receiver assignments.

    Returns
    -------
    set[str] | None
        Assigned attribute names, or None when any method source cannot be inspected.

    """
    names: set[str] = set()
    for method in record.methods:
        if not isinstance(method.source_code, str) or method.signature is None:
            return None
        try:
            tree = ast.parse(dedent(method.source_code))
        except (SyntaxError, ValueError):
            return None
        receivers = {record.qualified_name.rsplit(".", 1)[-1]}
        if method.method_kind is not MethodType.STATIC_METHOD and method.signature.parameters:
            receivers.add(method.signature.parameters[0].name)
        if not tree.body or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
            return None
        pending = list(tree.body[0].body)
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.ctx, ast.Store)
                and isinstance(node.value, ast.Name)
                and node.value.id in receivers
            ):
                names.add(node.attr)
            pending.extend(ast.iter_child_nodes(node))
    return names


def _literal_slot_declarations(node: ast.ClassDef) -> set[str] | None:
    """Collect explicit literal slots without treating a computed inventory as empty.

    Parameters
    ----------
    node : ast.ClassDef
        Class syntax whose ``__slots__`` declarations are inspected.

    Returns
    -------
    set[str] | None
        Literal slot names, or None when a slot declaration is computed or invalid.

    """
    names: set[str] = set()
    statements = list(node.body)
    while statements:
        statement = statements.pop()
        if isinstance(statement, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, (ast.AnnAssign, ast.AugAssign)):
            targets = [statement.target]
        else:
            targets = []
        if any(isinstance(target, ast.Name) and target.id == "__slots__" for target in targets) and statement.value is not None:
            try:
                slots = ast.literal_eval(statement.value)
            except (ValueError, TypeError, SyntaxError, RecursionError):
                return None
            if isinstance(slots, str):
                names.add(slots)
            elif isinstance(slots, (tuple, list, set, dict)) and all(isinstance(slot, str) for slot in slots):
                names.update(slots)
            else:
                return None
        statements.extend(ast.iter_child_nodes(statement))
    return names


def _local_declarations(record: ClassRecord) -> set[str] | None:
    """Collect local source declarations using symbol tables and literal slot evidence.

    Parameters
    ----------
    record : ClassRecord
        Class whose source declarations and method receiver writes are inspected.

    Returns
    -------
    set[str] | None
        Declared member names, or None when the source evidence is incomplete.

    """
    node = _class_node(record)
    if node is None:
        return None
    try:
        table = symtable.symtable(dedent(record.source_code), str(record.file_path), "exec")
    except (SyntaxError, ValueError):
        return None
    pending = list(table.get_children())
    while pending:
        scope = pending.pop()
        if scope.get_type() == "class" and scope.get_name() == node.name:
            writes = _instance_declarations(record)
            slots = _literal_slot_declarations(node)
            if writes is None or slots is None:
                return None
            names = {
                symbol.get_name()
                for symbol in scope.get_symbols()
                if symbol.is_assigned() or symbol.is_imported() or symbol.is_annotated()
            }
            return names | writes | slots
        pending.extend(scope.get_children())
    return None


def documentary_attribute_inventory(
    record: ClassRecord, config: CheckConfig, *, class_index: dict[str, ClassRecord] | None = None
) -> tuple[str, ...] | None:
    """Select a documentary member inventory without changing the extracted runtime facts.

    Parameters
    ----------
    record : ClassRecord
        Source owner whose Attributes documentation is checked.
    config : CheckConfig
        Selected decorator policy.
    class_index : dict[str, ClassRecord] | None
        Matching project classes used to include resolved source ancestors.

    Returns
    -------
    tuple[str, ...] | None
        Selected names, or None when the chosen view cannot establish absence.
        Explicit mode includes declarations, methods/properties, receiver writes and literal slots.

    """
    if config.decorator_policy is DecoratorPolicy.CONSERVATIVE:
        inventory = record.effective_attribute_inventory
        return tuple(inventory) if inventory is not None else None
    hierarchy = record.hierarchy
    if hierarchy is None:
        return None
    lineage = hierarchy.mro_list or ([record.qualified_name] if not hierarchy.direct_parents else [])
    if not lineage or lineage[0] != record.qualified_name:
        return None
    index = {**(class_index or {}), record.qualified_name: record}
    names: set[str] = set()
    for name in lineage:
        if name == "object":
            continue
        parent = index.get(name)
        if parent is None:
            return None
        declared = _local_declarations(parent)
        if declared is None:
            return None
        names.update(declared)
    return tuple(sorted(names))
