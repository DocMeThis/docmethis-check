# Copyright (c) 2026 DocMeThis SAS. All rights reserved.

"""Map semantic ghost targets to their original Python docstring lines."""

from __future__ import annotations

import ast
import io
import tokenize
from inspect import cleandoc
from typing import TYPE_CHECKING

from docmethis_verify import VerificationErrorType
from docmethis_verify.docstring.locations import find_numpy_docstring_span

if TYPE_CHECKING:
    from docmethis_extract_python.api import ClassRecord, FunctionRecord
    from docmethis_verify import VerificationError

__all__ = ["ghost_docstring_location"]

_GHOST_TYPES = frozenset(
    {
        VerificationErrorType.PARAMETER_GHOST,
        VerificationErrorType.RETURNS_GHOST,
        VerificationErrorType.RAISES_GHOST,
        VerificationErrorType.ATTRIBUTE_GHOST,
    },
)


def ghost_docstring_location(
    record: FunctionRecord | ClassRecord, error: VerificationError
) -> tuple[tuple[int, int] | None, int | None]:
    """Preserve symbol coordinates while locating a ghost within its own documented section.

    Parameters
    ----------
    record : FunctionRecord | ClassRecord
        Documented symbol supplying its cleaned docstring, source snippet and physical docstring anchor.
    error : VerificationError
        Ghost finding identifying the section and optional entry to locate.

    Returns
    -------
    tuple[tuple[int, int] | None, int | None]
        Half-open character span in the LF-normalized docstring body and one-based physical source line. Either location may be
        None when unavailable or ambiguous; unsupported error categories return two None values.

    """
    if error.error_type not in _GHOST_TYPES:
        return None, None
    body = (record.existing_docstring or "").replace("\r\n", "\n").replace("\r", "\n")
    name = None
    if error.error_type is VerificationErrorType.PARAMETER_GHOST:
        name = error.parameter_name
    elif error.error_type is VerificationErrorType.ATTRIBUTE_GHOST:
        name = error.attribute_name
    elif error.error_type is VerificationErrorType.RAISES_GHOST:
        name = error.observed
    # ponytail: O(ghosts * body length); share a per-body index if large documents dominate.
    span = find_numpy_docstring_span(body, error.section, name=name)
    line = _source_line(record, body, span[0]) if span is not None else None
    return span, line


def _source_line(record: FunctionRecord | ClassRecord, body: str, offset: int) -> int | None:
    """Map clean semantic lines only when a matching literal provides reliable physical lines.

    Parameters
    ----------
    record : FunctionRecord | ClassRecord
        Symbol supplying the source snippet and one-based docstring anchor.
    body : str
        Cleaned docstring body normalized to LF, which the source literal must reproduce.
    offset : int
        Character offset of the target within the cleaned body.

    Returns
    -------
    int | None
        One-based physical source line, or None when the literal, anchor or escape mapping is unreliable.

    """
    literal = _first_docstring_literal(record.source_code or "", record.qualified_name.rsplit(".", maxsplit=1)[-1])
    if literal is None or record.docstring_line_start is None:
        return None
    try:
        raw = ast.literal_eval(literal)
    except (ValueError, SyntaxError):
        return None
    if not isinstance(raw, str) or cleandoc(raw).replace("\r\n", "\n").replace("\r", "\n") != body:
        return None
    if "\n" not in literal:
        return record.docstring_line_start
    quote = next(index for index, character in enumerate(literal) if character in {"'", '"'})
    if "r" not in literal[:quote].lower() and "\\" in literal:
        # ponytail: escaped multiline literals keep semantic spans; add escape maps for finer physical locations.
        return None
    lines = raw.expandtabs().split("\n")
    margin = min((len(line) - len(line.lstrip()) for line in lines[1:] if line.strip()), default=0)
    cleaned = [lines[0].lstrip(), *(line[margin:] for line in lines[1:])]
    leading = 0
    while leading < len(cleaned) and not cleaned[leading]:
        leading += 1
    return record.docstring_line_start + leading + body[:offset].count("\n")


def _first_docstring_literal(source: str, name: str) -> str | None:
    """Tokenize the first definition header and statement, including non-AST class skeletons.

    Parameters
    ----------
    source : str
        Symbol source snippet or class skeleton to tokenize.
    name : str
        Unqualified name expected on the snippet's first function or class definition.

    Returns
    -------
    str | None
        Source spelling of the leading string literal, including quotes and prefixes, or None for an absent, mismatched or
        unparseable definition.

    """
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None
    definition = next(
        (index for index, token in enumerate(tokens) if token.type == tokenize.NAME and token.string in {"def", "class"}),
        None,
    )
    if definition is None or tokens[definition + 1].string != name:
        return None
    depth = 0
    for index in range(definition + 2, len(tokens)):
        token = tokens[index]
        if token.type != tokenize.OP:
            continue
        if token.string in {"(", "[", "{"}:
            depth += 1
        elif token.string in {")", "]", "}"}:
            depth -= 1
        elif token.string == ":" and depth == 0:
            following = next(
                (
                    candidate
                    for candidate in tokens[index + 1 :]
                    if candidate.type
                    not in {
                        tokenize.NL,
                        tokenize.NEWLINE,
                        tokenize.INDENT,
                        tokenize.COMMENT,
                    }
                ),
                None,
            )
            return following.string if following is not None and following.type == tokenize.STRING else None
    return None
