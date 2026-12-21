# ==========================================================================================
# DESCRIPTION: PostgreSQL backend for db.py. Wraps psycopg so the existing sqlite3-style call
#              sites (conn.execute(sql, params).fetchone()['col'], '?' placeholders,
#              INSERT OR REPLACE/IGNORE, cursor.lastrowid) keep working unchanged.
# DEPENDENCIES: psycopg (v3) with psycopg_pool
#
# Used only when DATABASE_URL is set; without it db.py keeps using SQLite.
# ==========================================================================================
import os
import re
import threading

import psycopg
from psycopg_pool import ConnectionPool

IntegrityError = psycopg.errors.IntegrityError
OperationalError = psycopg.OperationalError

_pool = None
_pool_lock = threading.Lock()
_schema_cache = {}
_schema_lock = threading.Lock()


class Row:
    """Row readable by column name or by position, like sqlite3.Row."""
    __slots__ = ('_names', '_values')

    def __init__(self, names, values):
        self._names = names
        self._values = values

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        try:
            return self._values[self._names.index(key)]
        except ValueError:
            raise IndexError(f"No item with that key: {key!r}") from None

    def keys(self):
        return list(self._names)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __eq__(self, other):
        return tuple(self._values) == (tuple(other._values) if isinstance(other, Row) else tuple(other))

    def __repr__(self):
        return f"Row({dict(zip(self._names, self._values))})"


def _row_factory(cursor):
    names = [d.name for d in cursor.description] if cursor.description else []

    def make(values):
        return Row(names, tuple(values))
    return make


def _pool_get():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = ConnectionPool(
                    os.environ['DATABASE_URL'],
                    min_size=1,
                    max_size=int(os.environ.get('DATABASE_POOL_MAX', '10')),
                    kwargs={'row_factory': _row_factory},
                    open=True,
                )
    return _pool


def reset_pool():
    """Close the pool (tests, and gunicorn post-fork)."""
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


# --------------------------------------------------------------------------------
# SQL translation: sqlite dialect -> postgres
# --------------------------------------------------------------------------------

_INSERT_RE = re.compile(
    r'^\s*INSERT\s+OR\s+(REPLACE|IGNORE)\s+INTO\s+(\w+)\s*(\(([^)]*)\))?\s*(VALUES\s*\((.*)\)|SELECT\b.*)\s*;?\s*$',
    re.IGNORECASE | re.DOTALL)


def _split_top_level(s):
    parts, depth, cur, quote = [], 0, [], None
    for ch in s:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            cur.append(ch)
        elif ch == '(':
            depth += 1
            cur.append(ch)
        elif ch == ')':
            depth -= 1
            cur.append(ch)
        elif ch == ',' and depth == 0:
            parts.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append(''.join(cur))
    return parts


def _table_info(conn, table):
    """(ordered columns, {column: default expr or None}, [pk columns]) from the live schema."""
    with _schema_lock:
        info = _schema_cache.get(table)
    if info:
        return info
    cur = conn.execute(
        "SELECT column_name, column_default FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position", (table,))
    cols = [(r[0], r[1]) for r in cur.fetchall()]
    cur = conn.execute(
        "SELECT a.attname FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = %s::regclass AND i.indisprimary ORDER BY array_position(i.indkey, a.attnum)",
        (table,))
    pk = [r[0] for r in cur.fetchall()]
    info = ([c for c, _ in cols], dict(cols), pk)
    with _schema_lock:
        _schema_cache[table] = info
    return info


def clear_schema_cache():
    with _schema_lock:
        _schema_cache.clear()


def _placeholders(sql):
    return sql.replace('%', '%%').replace('?', '%s')


def translate(sql, conn=None):
    m = _INSERT_RE.match(sql)
    if m:
        verb, table, _, col_text, body, values_text = m.groups()
        verb = verb.upper()
        if col_text is not None:
            cols = [c.strip() for c in col_text.split(',')]
        else:
            all_cols, _, _ = _table_info(conn, table)
            n = len(_split_top_level(values_text))
            cols = all_cols[:n]
        base = f"INSERT INTO {table} ({', '.join(cols)}) {body}"
        if verb == 'IGNORE':
            sql = base + " ON CONFLICT DO NOTHING"
        else:
            all_cols, defaults, pk = _table_info(conn, table)
            sets = []
            for c in all_cols:
                if c in pk:
                    continue
                if c in cols:
                    sets.append(f"{c} = EXCLUDED.{c}")
                else:
                    # sqlite REPLACE deletes the row, so unlisted columns go back to their defaults
                    d = defaults.get(c)
                    sets.append(f"{c} = {d if d is not None else 'NULL'}")
            if sets:
                sql = base + f" ON CONFLICT ({', '.join(pk)}) DO UPDATE SET " + ', '.join(sets)
            else:
                sql = base + " ON CONFLICT DO NOTHING"
    sql = re.sub(r'\bLIKE\b', 'ILIKE', sql)  # sqlite LIKE ignores ASCII case
    return _placeholders(sql)


class Cursor:
    def __init__(self, conn):
        self._conn = conn
        self._cur = conn._raw.cursor()
        self.rowcount = -1

    def execute(self, sql, params=()):
        self._cur.execute(translate(sql, self._conn._raw), params)
        self.rowcount = self._cur.rowcount
        return self

    def executemany(self, sql, seq):
        self._cur.executemany(translate(sql, self._conn._raw), seq)
        self.rowcount = self._cur.rowcount
        return self

    @property
    def lastrowid(self):
        try:
            return self._conn._raw.execute("SELECT lastval()").fetchone()[0]
        except psycopg.Error:
            self._conn._raw.rollback()
            return None

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur)

    @property
    def description(self):
        return self._cur.description


class Connection:
    """sqlite3.Connection look-alike on a pooled psycopg connection."""

    def __init__(self):
        self._pool = _pool_get()
        self._raw = self._pool.getconn()
        self._closed = False

    def cursor(self):
        return Cursor(self)

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)

    def executemany(self, sql, seq):
        return self.cursor().executemany(sql, seq)

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._raw.rollback()  # like sqlite3: uncommitted work is discarded on close
        finally:
            self._pool.putconn(self._raw)

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def connect():
    return Connection()
