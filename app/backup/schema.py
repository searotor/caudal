"""Is the schema of a database exactly the one of its revision? (stage 5, section 5.5)

What it is compared with is built here and now with the migrations themselves, in memory, so
there is no list to keep up to date. The text SQLite keeps cannot be compared as it is: when a
migration rebuilds a table, SQLAlchemy writes its constraints in no fixed order, and a database
that was created by 1.0.2 and upgraded differs from a new one in that. So each statement is cut
into tokens and the items between the outer brackets of a ``CREATE TABLE`` are compared as a set
with repetitions; every token counts, comments included.
"""

from __future__ import annotations

import re
import sqlite3
import warnings
from collections import Counter
from collections.abc import Iterable
from itertools import islice
from typing import Final

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy.dialects.sqlite.base import SQLiteIdentifierPreparer
from sqlalchemy.exc import SAWarning

from app.db.engine import alembic_config, create_db_engine

_TOKEN: Final = re.compile(
    r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|[A-Za-z_][A-Za-z0-9_$]*|[0-9]+|\s+|.""", re.DOTALL
)
_RESERVED: Final = frozenset(SQLiteIdentifierPreparer.reserved_words)

Schema = Counter[tuple[str, str, str, tuple[tuple[str, ...], ...]]]


def _token(text: str) -> str:
    if text[0] == '"' and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text[1:-1]):
        # A quoted name is the bare name, unless bare it would be a word of the language:
        # `IS NULL` and `IS "NULL"` are not the same condition.
        bare = text[1:-1].lower()
        return text if bare in _RESERVED else bare
    return text if text[0] in "\"'" else text.lower()


def _items(sql: str) -> tuple[tuple[str, ...], ...]:
    tokens = [_token(t) for t in _TOKEN.findall(sql) if not t.isspace()]
    if tokens[:2] != ["create", "table"] or "(" not in tokens or tokens[-1] != ")":
        return (tuple(tokens),)
    start = tokens.index("(")
    items: list[tuple[str, ...]] = []
    depth, current = 0, list[str]()
    for word in tokens[start + 1 : -1]:
        depth += (word == "(") - (word == ")")
        if depth < 0:  # something after the closing bracket of the table
            return (tuple(tokens),)
        if word == "," and depth == 0:
            items.append(tuple(current))
            current = []
        else:
            current.append(word)
    items.append(tuple(current))
    return (tuple(tokens[:start]), *sorted(items))


def _schema(rows: Iterable[tuple[object, ...]]) -> Schema | None:
    """None if there is a row that no migration writes."""
    found: Schema = Counter()
    for kind, name, table, sql in rows:
        if not (isinstance(kind, str) and isinstance(name, str) and isinstance(table, str)):
            return None
        if sql is None:
            items: tuple[tuple[str, ...], ...] = ()
        elif isinstance(sql, str):
            items = _items(sql)
        else:
            return None
        found[(kind, name, table, items)] += 1
    return found


_QUERY: Final = "SELECT type, name, tbl_name, sql FROM sqlite_master"
# The longest statement of the migrations is under a tenth of this; a longer one is not even read.
MAX_STATEMENT: Final = 100_000
_TOO_LONG: Final = """SELECT 1 FROM sqlite_master WHERE length(CAST(sql AS BLOB)) > :most
    OR length(CAST(name AS BLOB)) > 200 OR length(CAST(tbl_name AS BLOB)) > 200 LIMIT 1"""


def known_revisions() -> frozenset[str]:
    script = ScriptDirectory.from_config(alembic_config())
    return frozenset(s.revision for s in script.walk_revisions())


def expected_schema(revision: str) -> Schema:
    """The schema of ``revision``, one of ``known_revisions``, as its migrations write it."""
    engine = create_db_engine(":memory:")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SAWarning)  # reflection of indexes on expressions
            command.upgrade(alembic_config(engine), revision)
        with engine.connect() as conn:
            found = _schema(tuple(r) for r in conn.exec_driver_sql(_QUERY))
    finally:
        engine.dispose()
    if not found:
        raise RuntimeError("no schema")  # never compare against nothing
    return found


def same_schema(conn: sqlite3.Connection, revision: str) -> bool:
    """Every table, index, view and trigger of ``conn`` is one of ``revision``, and none is
    missing."""
    expected = expected_schema(revision)
    if conn.execute(_TOO_LONG, {"most": MAX_STATEMENT}).fetchone() is not None:
        return False
    # one more than there should be is enough to know
    return _schema(islice(conn.execute(_QUERY), expected.total() + 1)) == expected
