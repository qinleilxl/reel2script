"""Encrypted off-site backup / explicit restore. Requires PostgreSQL client + age.
Backup: BACKUP_AGE_RECIPIENT=age1... PYTHONPATH=services/api python scripts/backup.py backup
Restore only into a NEW, empty target DB: ... restore --key backups/...age --identity /private/age.key --target-db ...
"""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlsplit
from app.config import settings
from app.media.storage import Storage

parser = argparse.ArgumentParser()
parser.add_argument("action", choices=["backup", "restore"])
parser.add_argument("--key")
parser.add_argument("--identity")
parser.add_argument("--target-db")
args = parser.parse_args()
config = settings()
url = urlsplit(config.database_url.replace("postgresql+psycopg://", "postgresql://"))
environment = {
    **os.environ,
    "PGHOST": url.hostname or "",
    "PGPORT": str(url.port or 5432),
    "PGUSER": url.username or "",
    "PGPASSWORD": url.password or "",
    "PGDATABASE": url.path.lstrip("/"),
}
storage = Storage(config)
with tempfile.TemporaryDirectory() as directory:
    directory = Path(directory)
    plain, cipher = directory / "snapshot.dump", directory / "snapshot.dump.age"
    if args.action == "backup":
        recipient = os.environ.get("BACKUP_AGE_RECIPIENT")
        if not recipient:
            raise SystemExit("BACKUP_AGE_RECIPIENT required; private decrypt key must stay outside the VPS")
        subprocess.run(["pg_dump", "--format=custom", "--file", str(plain)], env=environment, check=True)
        subprocess.run(["age", "-r", recipient, "-o", str(cipher), str(plain)], check=True)
        key = "backups/" + datetime.now(timezone.utc).strftime("%Y/%m/%d/%H%M%S") + ".dump.age"
        storage.upload(cipher, key, "application/octet-stream")
        print("Encrypted backup uploaded:", key)
    else:
        if not args.key or not args.key.startswith("backups/") or not args.identity or not args.target_db:
            raise SystemExit(
                "Provide --key backups/... --identity private-key-file --target-db NEW_EMPTY_DATABASE"
            )
        if args.target_db == environment["PGDATABASE"]:
            raise SystemExit(
                "Refusing to restore over active database; restore to a new empty database first"
            )
        # Backups may exceed the media limit; stream with S3 directly to a private temporary file.
        storage.client.download_file(storage.bucket, args.key, str(cipher))
        subprocess.run(["age", "-d", "-i", args.identity, "-o", str(plain), str(cipher)], check=True)
        environment["PGDATABASE"] = args.target_db
        subprocess.run(
            ["pg_restore", "--exit-on-error", "--no-owner", "--dbname", args.target_db, str(plain)],
            env=environment,
            check=True,
        )
        print(
            "Restore completed into the requested new database. Verify row counts and application access before cutover."
        )
