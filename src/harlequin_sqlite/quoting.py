from __future__ import annotations

import re

_BARE_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_KEYWORDS = frozenset(
    """
    abort action add after all alter analyze and as asc attach autoincrement before
    begin between by cascade case cast check collate column commit conflict constraint
    create cross current current_date current_time current_timestamp database default
    deferrable deferred delete desc detach distinct do drop each else end escape except
    exclude exclusive exists explain fail filter first following for foreign from full
    generated glob group groups having if ignore immediate in index indexed initially
    inner insert instead intersect into is isnull join key last left like limit match
    materialized natural no not nothing notnull null nulls of offset on or order others
    outer over partition plan pragma preceding primary query raise range recursive
    references regexp reindex release rename replace restrict returning right rollback
    row rows savepoint select set table temp temporary then ties to transaction trigger
    unbounded union unique update using vacuum values view virtual when where window
    with without
    """.split()
)


def quote_identifier(name: str) -> str:
    """name as a double-quoted SQLite identifier, with any `"` in it doubled."""
    return '"' + name.replace('"', '""') + '"'


def quote_identifier_for_completion(name: str) -> str | None:
    """Return a quoted completion value when the name is not a bare identifier."""
    if not _BARE_IDENTIFIER.fullmatch(name) or name.casefold() in _KEYWORDS:
        return quote_identifier(name)
    return None
