"""Integration test. Creates a disposable database on a local test server only."""
import os
import secrets
import tempfile
import unittest
from pathlib import Path

import psycopg
from psycopg import sql

if __name__ == "__main__":
    url = os.environ["TEST_PG_URL"]
    kwargs = psycopg.conninfo.conninfo_to_dict(url)
    if kwargs.get("host") != "127.0.0.1" or kwargs.get("hostaddr"):
        raise SystemExit("Use a local test cluster")
    name = "relay_test_" + secrets.token_hex(6)
    target = psycopg.conninfo.make_conninfo(url, dbname=name)
    os.environ.update(DATABASE=":memory:", TMS_API_KEY="", ENABLE_EVAL="1", DEMO="0")
    import app
    import storage
    from fastapi.testclient import TestClient

    with psycopg.connect(url, autocommit=True) as root, tempfile.TemporaryDirectory() as temp:
        root.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            src = str(Path(temp) / "pilot.db")
            with storage.open_db(src) as original:
                app.db.execute("INSERT INTO staff VALUES('pilot','admin','salt','hash',1)")
                app.db.execute("INSERT INTO chats VALUES('one','ref','{}')")
                app.db.execute("INSERT INTO wa_inbox VALUES('m','phone',1,'text','done')")
                app.db.execute("INSERT INTO wa_out VALUES('o','one','accepted')")
                app.db.execute("INSERT INTO wa_links VALUES('one','sender',NULL,1,'phone',2)")
                app.db.backup(original)
            pg = storage.Postgres(target, src)
            assert pg.imported == 5
            assert Path(src+".pre-postgres").exists()
            pg.execute("UPDATE chats SET data=? WHERE id=?", ('{"test":1,"tenant":"fixture","id":"one"}', 'one'))
            pg.pg.close()
            app.db = app.wa.db = storage.Postgres(target, src)
            assert app.load("one") == {"test":1,"tenant":"fixture","id":"one"}
            assert app.db.execute("SELECT count(*) FROM staff").fetchone()[0] == 1
            assert app.db.execute("SELECT count(*) FROM wa_inbox").fetchone()[0] == 1
            snapshot = storage.snapshot(app.db,src)
            with storage.open_db(str(snapshot)) as restored:
                assert restored.execute("SELECT data FROM chats").fetchone()[0] == '{"test":1,"tenant":"fixture","id":"one"}'
                assert restored.execute("SELECT username FROM staff").fetchone()[0] == "pilot"
                assert restored.execute("SELECT mid FROM wa_inbox ORDER BY rowid").fetchone()[0] == "m"
            with TestClient(app.app) as client:
                assert client.get("/healthz").json()["database"] == "postgres"
                assert client.get("/api/system").status_code == 401
                app.app.dependency_overrides[app.admin] = lambda: {}
                assert client.get("/api/system").json()["imported"] == 5
                app.app.dependency_overrides.clear()
            suite = unittest.defaultTestLoader.discover(".")
            result = unittest.TextTestRunner().run(suite)
            if not result.wasSuccessful():
                raise SystemExit(1)
            print("PostgreSQL migration, restart, health, permissions and suite passed")
        finally:
            root.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
