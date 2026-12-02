"""Shared source-offset and AST helpers for safe migration rewriters."""

from __future__ import annotations

import ast


def ast_pos_to_char_offset(lines: list[str], lineno: int, col_offset: int) -> int:
    """Convert a 1-based AST line number and UTF-8 byte column offset to a str character offset."""
    line_start = sum(len(line) for line in lines[: lineno - 1])
    char_col = len(lines[lineno - 1].encode("utf-8")[:col_offset].decode("utf-8"))
    return line_start + char_col


def ast_span_to_char_offsets(text: str, node: ast.AST) -> tuple[int, int] | None:
    """Convert an AST node's span to (start_char, end_char) character offsets into text."""
    lineno = getattr(node, "lineno", None)
    col_offset = getattr(node, "col_offset", None)
    end_lineno = getattr(node, "end_lineno", None)
    end_col_offset = getattr(node, "end_col_offset", None)
    if lineno is None or col_offset is None or end_lineno is None or end_col_offset is None:
        return None
    lines = text.splitlines(keepends=True)
    if lineno < 1 or end_lineno < 1 or lineno > len(lines) or end_lineno > len(lines):
        return None
    return (
        ast_pos_to_char_offset(lines, lineno, col_offset),
        ast_pos_to_char_offset(lines, end_lineno, end_col_offset),
    )
