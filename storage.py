"""Single-worker database boundary. PostgreSQL uses the private relay schema."""
import os
import sqlite3
import re
from pathlib import Path

TABLES = {
    "chats": "id,ref,data",
    "staff": "username,role,salt,verifier,enabled",
    "wa_links": "cid,sender,code,expires,number,last_at",
    "wa_inbox": "mid,number,stamp,body,state",
    "wa_out": "mid,cid,status",
}

DDL = """
CREATE TABLE chats(id TEXT PRIMARY KEY, ref TEXT UNIQUE, data TEXT,
                   rowid BIGSERIAL UNIQUE);
CREATE TABLE staff(username TEXT PRIMARY KEY, role TEXT NOT NULL,
                   salt TEXT NOT NULL, verifier TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE wa_links(cid TEXT PRIMARY KEY, sender TEXT UNIQUE, code TEXT UNIQUE,
                      expires BIGINT, number TEXT, last_at BIGINT DEFAULT 0);
CREATE TABLE wa_inbox(mid TEXT PRIMARY KEY, number TEXT, stamp BIGINT, body TEXT, state TEXT,
                      rowid BIGSERIAL UNIQUE);
CREATE INDEX wa_pending ON wa_inbox(rowid) WHERE state='new';
CREATE TABLE wa_out(mid TEXT PRIMARY KEY,cid TEXT,status TEXT);
CREATE TABLE migration(version INTEGER PRIMARY KEY, imported BIGINT NOT NULL,
                       completed TIMESTAMPTZ DEFAULT now());
"""


def import_sqlite(pg, filename):
    path = Path(filename).resolve(strict=True)
    backup = path.with_name(path.name + ".pre-postgres")
    temp = path.with_name(path.name + ".snapshot.tmp")
    source = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
    try:
        temp.unlink(missing_ok=True)
        snapshot = sqlite3.connect(temp)
        try:
            source.backup(snapshot)
            if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("SQLite integrity check failed")
            count = 0
            for table, columns in TABLES.items():
                query = f"SELECT {columns} FROM {table}"
                params = ",".join(["%s"] * len(columns.split(",")))
                for row in snapshot.execute(query+" ORDER BY rowid"):
                    copied = pg.execute(
                        f"INSERT INTO {table} ({columns}) VALUES ({params}) RETURNING {columns}", row
                    ).fetchone()
                    if copied != row or not copied[0]:
                        raise RuntimeError(f"Migration mismatch in {table}")
                    count += 1
                if pg.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != snapshot.execute(
                    f"SELECT count(*) FROM {table}").fetchone()[0]:
                    raise RuntimeError("Migration count mismatch")
        finally:
            snapshot.close()
        if backup.exists():
            raise RuntimeError("Existing migration snapshot requires review")
        temp.rename(backup)
        return count
    finally:
        source.close()


class Postgres:
    def __init__(self, url, source=None):
        self.url = url
        self.pg = self.connect()
        with self.pg.transaction():
            self.pg.execute("SELECT pg_advisory_xact_lock(72834719)")
            self.pg.execute("CREATE SCHEMA IF NOT EXISTS relay")
            if not self.pg.execute("SELECT to_regclass('relay.migration')").fetchone()[0]:
                self.pg.execute(DDL)
                imported = import_sqlite(self.pg, source) if source else 0
                self.pg.execute("INSERT INTO migration(version,imported) VALUES(1,%s)", (imported,))
            result = self.pg.execute("SELECT imported FROM migration WHERE version=1").fetchone()
            if not result:
                raise RuntimeError("Missing migration marker")
            self.imported = result[0]

    def connect(self):
        import psycopg
        conn = psycopg.connect(self.url, autocommit=True, connect_timeout=5,
                               options="-c statement_timeout=10000 -c search_path=relay")
        return conn

    def execute(self, sql, args=()):
        import psycopg
        if self.pg.closed:
            self.pg = self.connect()
        try:
            return self.pg.execute(sql.replace("?", "%s"), args)
        except psycopg.IntegrityError as exc:
            raise sqlite3.IntegrityError("Constraint violation") from exc

    def executescript(self, sql):
        # Startup DDL is static and never contains client data.
        with self.pg.transaction():
            for query in sql.split(";"):
                if query.strip():
                    self.execute(query)


def open_db(filename):
    if os.getenv("RELAY_DB", "sqlite") == "postgres" and filename != ":memory:":
        url = os.environ["DATABASE_URL"]
        if not url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError("PostgreSQL connection not configured")
        return Postgres(url, filename if os.getenv("IMPORT_SQLITE") == "1" else None)
    if filename != ":memory:" and os.getenv("RELAY_DB", "sqlite") != "sqlite":
        raise RuntimeError("Invalid RELAY_DB")
    if filename != ":memory:" and Path(filename + ".pre-postgres").exists():
        raise RuntimeError("PostgreSQL snapshot exists. Review before switching to SQLite.")
    return sqlite3.connect(filename, check_same_thread=False, isolation_level=None)


def snapshot(pg, filename):
    """Export a consistent, portable copy on the separate app volume."""
    from datetime import datetime, timezone
    from contextlib import closing
    directory = Path(filename).parent / "relay-backups"
    directory.mkdir(mode=0o700, exist_ok=True)
    day = datetime.now(timezone.utc).date().isoformat()
    dest = directory / f"relay-{day}.db"
    if dest.exists():
        with closing(sqlite3.connect(dest.resolve().as_uri()+"?mode=ro", uri=True)) as current:
            if current.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RuntimeError("Stored snapshot failed integrity check")
        return dest
    temp = directory / "pending.db"
    temp.unlink(missing_ok=True)
    with closing(pg.connect()) as conn, closing(sqlite3.connect(temp)) as output:
        schema = DDL.split("CREATE TABLE migration")[0]
        schema = re.sub(r",\s+rowid BIGSERIAL UNIQUE", "", schema)
        schema = schema.replace("wa_inbox(rowid)", "wa_inbox(state)")
        if "BIGSERIAL" in schema:
            raise RuntimeError("Unsupported snapshot schema")
        output.executescript(schema)
        with conn.transaction(), output:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            for table, columns in TABLES.items():
                params = ",".join("?" for _ in columns.split(","))
                query = f"SELECT {columns} FROM {table}"
                if table in ("chats","wa_inbox"):
                    query += " ORDER BY rowid"
                with conn.cursor(name="relay_export") as cursor:
                    cursor.execute(query)
                    output.executemany(f"INSERT INTO {table} ({columns}) VALUES ({params})",cursor)
                if conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != output.execute(
                    f"SELECT count(*) FROM {table}").fetchone()[0]:
                    raise RuntimeError("Snapshot count mismatch")
        if output.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Snapshot integrity check failed")
    temp.replace(dest)
    for old in sorted(directory.glob("relay-????-??-??.db"))[:-3]:
        old.unlink()
    return dest
