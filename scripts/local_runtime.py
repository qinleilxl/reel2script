"""Local development commands; credentials stay in ignored var/ files, never printed.
Install PostgreSQL/Redis/FFmpeg before `setup`. Production uses Docker Compose instead.
"""

import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
VAR = ROOT / "var"
VAR.mkdir(exist_ok=True)
VAR.chmod(0o700)
command = sys.argv[1] if len(sys.argv) > 1 else "help"
if command == "setup":
    pg_override = os.environ.get("R2S_PG_BIN")
    pg = Path(pg_override) if pg_override else None
    if pg is None:
        executable = shutil.which("pg_ctl")
        if executable:
            pg = Path(executable).parent
        elif shutil.which("brew"):
            result = subprocess.run(
                ["brew", "--prefix", "postgresql@17"], capture_output=True, text=True, check=True
            )
            pg = Path(result.stdout.strip()) / "bin"
    if pg is None or not all((pg / name).is_file() for name in ["initdb", "pg_ctl", "psql", "createdb"]):
        raise SystemExit("Install PostgreSQL 17 client/server tools; add them to PATH or set R2S_PG_BIN.")
    if not shutil.which("redis-server"):
        raise SystemExit("Install redis-server and add it to PATH before setup.")
    db_user = os.environ.get("R2S_LOCAL_DB_USER", "app")
    local = VAR / "local.env"
    if not local.exists():
        password = secrets.token_urlsafe(32)
        local.write_text(
            f"DATABASE_URL=postgresql+psycopg://{quote(db_user, safe='')}:{password}@127.0.0.1:55432/reel2script\nREDIS_URL=redis://127.0.0.1:56379/0\nSESSION_SECRET={secrets.token_urlsafe(48)}\nWORK_DIR={VAR}/work\n"
        )
        local.chmod(0o600)
        pw = VAR / "db.password"
        pw.write_text(password)
        pw.chmod(0o600)
    from dotenv import dotenv_values

    existing_url = urlsplit(dotenv_values(local)["DATABASE_URL"])
    # Reuse the existing local role; never rewrite a developer's database credentials.
    from urllib.parse import unquote

    db_user = unquote(existing_url.username or db_user)
    if not (VAR / "postgres/PG_VERSION").exists():
        subprocess.run(
            [
                str(pg / "initdb"),
                "-U",
                db_user,
                "-D",
                str(VAR / "postgres"),
                "-A",
                "scram-sha-256",
                "--pwfile",
                str(VAR / "db.password"),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        with (VAR / "postgres/postgresql.conf").open("a") as file:
            file.write(f"\nlisten_addresses='127.0.0.1'\nport=55432\nunix_socket_directories='{VAR}'\n")
    status = subprocess.run(
        [str(pg / "pg_ctl"), "-D", str(VAR / "postgres"), "status"], stdout=subprocess.DEVNULL
    )
    if status.returncode:
        subprocess.run(
            [str(pg / "pg_ctl"), "-D", str(VAR / "postgres"), "-l", str(VAR / "postgres.log"), "start"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    from dotenv import load_dotenv

    load_dotenv(local, override=True)
    url = urlsplit(os.environ["DATABASE_URL"])
    env = {**os.environ, "PGPASSWORD": unquote(url.password or "")}
    exists = subprocess.run(
        [
            str(pg / "psql"),
            "-h",
            "127.0.0.1",
            "-p",
            "55432",
            "-U",
            db_user,
            "postgres",
            "-tAc",
            "SELECT 1 FROM pg_database WHERE datname='reel2script'",
        ],
        env=env,
        capture_output=True,
        check=True,
    )
    if not exists.stdout.strip():
        subprocess.run(
            [str(pg / "createdb"), "-h", "127.0.0.1", "-p", "55432", "-U", db_user, "reel2script"],
            env=env,
            check=True,
        )
    (VAR / "redis").mkdir(exist_ok=True)
    subprocess.run(
        [
            "redis-server",
            "--bind",
            "127.0.0.1",
            "--port",
            "56379",
            "--dir",
            str(VAR / "redis"),
            "--appendonly",
            "yes",
            "--daemonize",
            "yes",
            "--pidfile",
            str(VAR / "redis.pid"),
            "--logfile",
            str(VAR / "redis.log"),
        ],
        check=True,
    )
    (VAR / "work").mkdir(exist_ok=True)
    print("Local PostgreSQL/Redis ready; private configuration saved under var/.")
    raise SystemExit(0)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / "infra/.env")
load_dotenv(VAR / "local.env", override=True)
sys.path.insert(0, str(ROOT / "services/api"))
os.environ["PYTHONPATH"] = str(ROOT / "services/api")
if command == "migrate":
    subprocess.run(
        [str(Path(sys.executable).parent / "alembic"), "-c", "services/api/alembic.ini", "upgrade", "head"],
        check=True,
    )
elif command == "api":
    os.execv(
        sys.executable,
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--no-access-log"],
    )
elif command == "worker":
    from app.config import settings

    (VAR / "worker.pid").write_text(str(os.getpid()))
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "app.workers.tasks.celery",
            "worker",
            "--loglevel=WARNING",
            "--pool=threads",
            f"--concurrency={settings().worker_concurrency}",
        ],
    )
elif command == "scheduler":
    os.execv(sys.executable, [sys.executable, "-m", "app.workers.scheduler"])
elif command == "account":
    from app.db import session_factory
    from app.models.tables import User
    from app.auth.service import hasher
    from sqlalchemy import select

    with session_factory()() as db:
        user = db.scalar(select(User).where(User.email == "pilot@reel2script.local"))
        if not user:
            password = secrets.token_urlsafe(20)
            db.add(User(email="pilot@reel2script.local", password_hash=hasher.hash(password)))
            db.commit()
            account = VAR / "local-account.json"
            account.write_text(json.dumps({"email": "pilot@reel2script.local", "password": password}))
            account.chmod(0o600)
    print("Local pilot account ready (var/local-account.json); never used by production.")
else:
    print("Usage: .venv/bin/python scripts/local_runtime.py setup|migrate|api|worker|scheduler|account")
