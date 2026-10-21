"""Isolated Compose-only encrypted PostgreSQL roundtrip. No R2 / production access."""

import os
import subprocess
import tempfile
import uuid
from pathlib import Path
import psycopg
from psycopg import sql
from app.config import settings
from sqlalchemy.engine import make_url

config = settings()
assert config.app_env == "development" and os.environ.get("R2S_COMPOSE_ACCEPTANCE") == "1"
url = make_url(config.database_url)
target = "r2s_test_restore_" + uuid.uuid4().hex
connection = url.set(drivername="postgresql").render_as_string(hide_password=False)
env = {
    **os.environ,
    "PGHOST": url.host,
    "PGPORT": str(url.port or 5432),
    "PGUSER": url.username,
    "PGPASSWORD": url.password,
    "PGDATABASE": url.database,
}


def counts(db):
    names = [row[0] for row in db.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")]
    return {
        name: db.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name))).fetchone()[0]
        for name in names
    }


with psycopg.connect(connection, autocommit=True) as admin, tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    expected = counts(admin)
    subprocess.run(["pg_dump", "--format=custom", "--file", str(folder / "source.dump")], env=env, check=True)
    subprocess.run(["age-keygen", "-o", str(folder / "identity")], capture_output=True, check=True)
    public = subprocess.check_output(["age-keygen", "-y", str(folder / "identity")]).decode().strip()
    subprocess.run(
        ["age", "-r", public, "-o", str(folder / "cipher.age"), str(folder / "source.dump")], check=True
    )
    subprocess.run(
        [
            "age",
            "-d",
            "-i",
            str(folder / "identity"),
            "-o",
            str(folder / "restored.dump"),
            str(folder / "cipher.age"),
        ],
        check=True,
    )
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    try:
        subprocess.run(
            [
                "pg_restore",
                "--exit-on-error",
                "--no-owner",
                "--dbname",
                target,
                str(folder / "restored.dump"),
            ],
            env=env,
            check=True,
        )
        with psycopg.connect(
            url.set(drivername="postgresql", database=target).render_as_string(hide_password=False)
        ) as restored:
            assert counts(restored) == expected
    finally:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(target)))
print("Encrypted dump/restore matched table counts; temporary key and restore database removed.")
