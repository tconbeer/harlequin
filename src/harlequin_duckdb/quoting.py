from __future__ import annotations

import re

_BARE_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def quote_identifier(name: str) -> str:
    """Return a double-quoted DuckDB identifier, escaping embedded quotes."""
    return '"' + name.replace('"', '""') + '"'


def quote_identifier_for_completion(
    name: str, reserved_keywords: set[str]
) -> str | None:
    """Return a quoted completion value when the name is not a bare identifier."""
    if not _BARE_IDENTIFIER.fullmatch(name) or name.casefold() in reserved_keywords:
        return quote_identifier(name)
    return None
