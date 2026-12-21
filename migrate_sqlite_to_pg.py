#!/usr/bin/env python3
# ==========================================================================================
# DESCRIPTION: One-shot copy of a picframes SQLite database into an empty PostgreSQL database.
#   usage: DATABASE_URL=postgresql://... python migrate_sqlite_to_pg.py /config/picframes.db
#
# Creates the schema (schema_pg.sql), refuses to run if any table already has rows, copies every
# table, resets the SERIAL sequences, then checks row counts. Stop the app first: it must not
# write to the SQLite file while this runs. The SQLite file is only read, never changed.
# ==========================================================================================
import os
import sqlite3
import sys

import psycopg

HERE = os.path.dirname(os.path.abspath(__file__))


def main(sqlite_path):
    url = os.environ.get('DATABASE_URL')
    if not url:
        sys.exit("DATABASE_URL is not set")
    if not os.path.exists(sqlite_path):
        sys.exit(f"{sqlite_path} does not exist")

    src = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    tables = [r[0] for r in src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

    with psycopg.connect(url) as dst:
        with open(os.path.join(HERE, 'schema_pg.sql')) as f:
            dst.execute(f.read())
        dst.commit()

        pg_tables = {r[0] for r in dst.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
        unknown = [t for t in tables if t not in pg_tables]
        if unknown:
            sys.exit(f"SQLite tables with no Postgres table: {unknown}")

        for t in pg_tables:
            if dst.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]:
                sys.exit(f"Postgres table {t} already has rows; refusing to copy over it")

        copied = {}
        for t in tables:
            pg_cols = [r[0] for r in dst.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position", (t,))]
            src_cols = [r[1] for r in src.execute(f'PRAGMA table_info("{t}")')]
            extra = [c for c in src_cols if c not in pg_cols]
            if extra:
                sys.exit(f"{t}: SQLite columns with no Postgres column: {extra}")
            cols = [c for c in pg_cols if c in src_cols]
            rows = [tuple(r[c] for c in cols) for r in src.execute(
                f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM "{t}"')]
            if rows:
                with dst.cursor() as cur:
                    cur.executemany(
                        f'INSERT INTO "{t}" ({", ".join(cols)}) VALUES ({", ".join(["%s"] * len(cols))})', rows)
            copied[t] = len(rows)

        for t in ('users', 'playlists', 'playlist_entries'):
            dst.execute(
                f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), "
                f"GREATEST((SELECT COALESCE(MAX(id), 0) FROM {t}), 1), "
                f"(SELECT COUNT(*) > 0 FROM {t}))")

        bad = []
        for t, n in copied.items():
            got = dst.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
            if got != n:
                bad.append((t, n, got))
        if bad:
            dst.rollback()
            sys.exit(f"Row count mismatch, nothing committed: {bad}")
        dst.commit()

    for t in sorted(copied):
        print(f"{t:24s} {copied[t]}")
    print("done")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
