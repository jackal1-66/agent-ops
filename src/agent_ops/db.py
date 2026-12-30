"""Database connections and schema migrations."""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import resources
from typing import Any

from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg_pool import ConnectionPool

# An arbitrary constant: two processes that migrate at once wait for each other.
MIGRATION_LOCK = 7_340_071


class MigrationError(RuntimeError):
    """The migrations on disk do not fit the ones already applied."""


@dataclass(frozen=True)
class Migration:
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


def load_migrations() -> list[Migration]:
    folder = resources.files("agent_ops") / "migrations"
    files = (entry for entry in folder.iterdir() if entry.name.endswith(".sql"))
    return sorted((Migration(f.name, f.read_text("utf-8")) for f in files), key=lambda m: m.name)


def migrate(conn: Connection[Any], migrations: Iterable[Migration] | None = None) -> list[str]:
    """Apply the migrations that are missing, all in one transaction, and return their names."""
    wanted = load_migrations() if migrations is None else list(migrations)
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                name       text PRIMARY KEY,
                checksum   text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        rows = conn.execute("SELECT name, checksum FROM schema_migrations").fetchall()
        applied: dict[str, str] = dict(rows)
        unknown = applied.keys() - {m.name for m in wanted}
        if unknown:
            raise MigrationError(f"database has unknown migrations: {sorted(unknown)}")
        done = []
        for migration in wanted:
            if migration.name in applied:
                if applied[migration.name] != migration.checksum:
                    raise MigrationError(f"{migration.name} was changed after it was applied")
                continue
            # Bytes, because psycopg only accepts literal strings as a guard against SQL injection.
            conn.execute(migration.sql.encode())
            conn.execute(
                "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
                (migration.name, migration.checksum),
            )
            done.append(migration.name)
    return done


def open_pool(
    database_url: str, max_size: int = 8, timeout: float = 10
) -> ConnectionPool[Connection[TupleRow]]:
    """Open a pool and fail now, not at the first request, if the database is unreachable.

    With autocommit, only "with conn.transaction()" opens a transaction. Otherwise the first SELECT
    would, and it would stay open while the language model is writing.
    """
    pool: ConnectionPool[Connection[TupleRow]] = ConnectionPool(
        database_url,
        kwargs={"autocommit": True},
        min_size=1,
        max_size=max_size,
        open=False,
        # Test a connection before lending it: after a failover of the database the old ones are
        # dead, and without the test each of them would cost one failed request.
        check=ConnectionPool.check_connection,
    )
    try:
        pool.open(wait=True, timeout=timeout)
    except Exception:
        pool.close()
        raise
    return pool
