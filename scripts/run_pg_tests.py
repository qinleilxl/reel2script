"""Create/drop an isolated r2s_test_* DB; never migrate or truncate the supplied admin DB."""

import argparse
import os
import subprocess
import sys
import uuid
from pathlib import Path
import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url
from dotenv import dotenv_values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-env-file", type=Path, help="Explicit local env file providing DATABASE_URL")
    args = parser.parse_args()
    dsn = (
        dotenv_values(args.admin_env_file).get("DATABASE_URL")
        if args.admin_env_file
        else os.environ.get("R2S_TEST_POSTGRES_ADMIN_DSN")
    )
    if not dsn:
        raise SystemExit(
            "Provide R2S_TEST_POSTGRES_ADMIN_DSN or --admin-env-file; no implicit production configuration"
        )
    url = make_url(dsn)
    assert url.drivername.startswith("postgresql")
    database = "r2s_test_" + uuid.uuid4().hex
    admin = url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    target = url.set(drivername="postgresql+psycopg", database=database).render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        try:
            env = {
                **os.environ,
                "DATABASE_URL": target,
                "R2S_TEST_POSTGRES_DSN": target,
                "SESSION_SECRET": "synthetic-pg-only-12345678901234567890",
                "PYTHONPATH": "services/api",
            }
            for args in [
                ["-m", "alembic", "-c", "services/api/alembic.ini", "upgrade", "head"],
                ["-m", "alembic", "-c", "services/api/alembic.ini", "check"],
                ["-m", "pytest", "tests/postgres", "-q"],
            ]:
                subprocess.run([sys.executable, *args], env=env, check=True)
        finally:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))
    print("PostgreSQL migration/check/concurrency passed; disposable database removed.")


if __name__ == "__main__":
    main()
