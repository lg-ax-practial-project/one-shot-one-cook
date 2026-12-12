"""Copy a stopped backend's SQLite snapshot to a migrated PostgreSQL database."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import psycopg
from psycopg import sql

from app.repositories.db import postgres_transaction

# The order of pending deliveries matters. PostgreSQL generates its own rowid.
TABLES = {
    "records": ("kind", "owner", "id", "data"),
    "guest_tokens": ("digest", "owner", "issued", "expires"),
    "receipts": ("owner", "scope", "key", "digest", "code", "body", "created"),
    "outbox": ("job", "owner", "kind", "attempt"),
}


def snapshot(source):
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        rows = {
            table: db.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY rowid").fetchall()
            for table, columns in TABLES.items()
        }
    for kind, _, _, data in rows["records"]:
        record = json.loads(data)
        if kind == "job" and record["status"] in {"queued", "processing", "waiting_input"}:
            raise ValueError("Drain or finish outstanding jobs before migration")
    if rows["outbox"]:
        raise ValueError("Drain the delivery queue before migration")
    return rows


def compare(db, rows):
    for table, columns in TABLES.items():
        result = db.execute(sql.SQL("SELECT * FROM oneshot.{}").format(sql.Identifier(table)))
        actual = {tuple(row[k] for k in columns[:-1]): row[columns[-1]] for row in result}
        if len(actual) != len(rows[table]):
            raise ValueError(f"Row count mismatch in {table}")
        for *fields, value in rows[table]:
            expected = json.loads(value) if table == "records" else value
            if tuple(fields) not in actual or actual[tuple(fields)] != expected:
                raise ValueError(f"Data mismatch in {table}")


def migrate(source, *, apply=False):
    rows = snapshot(source)
    counts = {table: len(values) for table, values in rows.items()}
    with postgres_transaction(write=apply, owner=None) as db:
        if apply:
            db.execute("""LOCK TABLE oneshot.records, oneshot.guest_tokens,
                          oneshot.receipts, oneshot.outbox IN SHARE ROW EXCLUSIVE MODE""")
        occupied = any(
            db.execute(sql.SQL("SELECT 1 FROM oneshot.{} LIMIT 1").format(sql.Identifier(table))).fetchone()
            for table in TABLES
        )
        if occupied:
            compare(db, rows)
            return "already verified", counts
        if not apply:
            return "preview", counts
        owners = {row[columns.index("owner")] for table, columns in TABLES.items() for row in rows[table]}
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO oneshot.users(user_id) VALUES (%s) ON CONFLICT DO NOTHING",
                [(owner,) for owner in sorted(owners)],
            )
            for table, columns in TABLES.items():
                if not rows[table]:
                    continue
                statement = sql.SQL("INSERT INTO oneshot.{} ({}) VALUES ({})").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                cur.executemany(statement, rows[table])
        compare(db, rows)
    return "copied and verified", counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--apply", action="store_true", help="Copy into empty runtime tables")
    args = parser.parse_args()
    try:
        print(*migrate(args.source, apply=args.apply))
    except (sqlite3.Error, psycopg.Error, OSError, ValueError, KeyError, TypeError) as exc:
        # Connection and constraint errors can include credentials or row contents.
        parser.exit(1, f"Migration stopped ({type(exc).__name__}). Check snapshot, jobs and target.\n")
