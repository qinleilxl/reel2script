"""Explicit disposable Compose acceptance: real containers/DB/Redis/Caddy, no AI or R2."""

import argparse
import http.cookiejar
import json
from pathlib import Path
import secrets
import subprocess
import time
import urllib.request
import urllib.error
import uuid

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-disposable", action="store_true")
    parser.add_argument("--http-port", type=int, default=80)
    parser.add_argument("--https-port", type=int, default=443)
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--keep-running", action="store_true", help="Keep a successful isolated stack for local review")
    args = parser.parse_args()
    if not args.confirm_disposable:
        raise SystemExit("Pass --confirm-disposable; requires vacant selected ports (defaults: 80/443/8000)")
    ports = [args.http_port, args.https_port, args.api_port]
    if any(not 1 <= port <= 65535 for port in ports) or len(set(ports)) != len(ports):
        raise SystemExit("Choose three distinct host ports in 1..65535")
    origin = "http://localhost" + (f":{args.http_port}" if args.http_port != 80 else "")
    envfile = ROOT / "infra/.env"
    if envfile.exists():
        raise SystemExit("Refusing to overwrite an existing infra/.env; use a clean checkout")
    project = "r2s-acceptance-" + uuid.uuid4().hex[:12]
    template = (ROOT / "infra/.env.example").read_text()
    password = secrets.token_hex(24)
    session_secret = secrets.token_hex(32)
    template = (
        template.replace("app:CHANGE_ME@", "app:" + password + "@")
        .replace("POSTGRES_PASSWORD=CHANGE_ME", "POSTGRES_PASSWORD=" + password)
        .replace(
            "SESSION_SECRET=CHANGE_ME_TO_A_RANDOM_VALUE_USE_OPENSSL_RAND_HEX_32",
            "SESSION_SECRET=" + session_secret,
        )
    )
    template = template.replace("PUBLIC_WEB_ORIGIN=http://localhost", "PUBLIC_WEB_ORIGIN=" + origin)
    template = template.replace("API_PUBLIC_ORIGIN=http://localhost", "API_PUBLIC_ORIGIN=" + origin)
    template += f"\nHTTP_PORT={args.http_port}\nHTTPS_PORT={args.https_port}\nAPI_PORT={args.api_port}\nWEB_BIND_ADDRESS=127.0.0.1\n"
    envfile.write_text(template)
    envfile.chmod(0o600)
    compose = [
        "docker",
        "compose",
        "--project-name",
        project,
        "--env-file",
        "infra/.env",
        "-f",
        "infra/compose.yaml",
    ]

    def run(args, source=None):
        result = subprocess.run(
            compose + args, cwd=ROOT, input=source, text=True, capture_output=True, check=True
        )
        return result.stdout + (result.stderr if args[0] == "logs" else "")

    account = {"email": "compose-a@test.invalid", "password": secrets.token_urlsafe(24)}
    other = {"email": "compose-b@test.invalid", "password": secrets.token_urlsafe(24)}
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    csrf = ""

    def request(path, method="GET", body=None, key=None, expected=200):
        req = urllib.request.Request(
            origin + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Content-Type": "application/json",
                "Origin": origin,
                "X-CSRF-Token": csrf,
                "Idempotency-Key": key or str(uuid.uuid4()),
            },
        )
        try:
            with opener.open(req, timeout=15) as response:
                status = response.status
                data = response.read()
        except urllib.error.HTTPError as error:
            status = error.code
            data = error.read()
        assert status == expected, (method, path, status)
        return json.loads(data)

    report = {"models": 0, "r2_writes": 0, "checks": [], "url": origin, "project": project}
    succeeded = False

    def passed(name):
        report["checks"].append(name)
        print("PASS", name, flush=True)

    try:
        run(["up", "-d", "--build", "--wait", "--wait-timeout", "240"])
        readiness_error = None
        for _ in range(30):
            try:
                request("/health/ready")
                break
            except Exception as error:
                readiness_error = f"{type(error).__name__}: {error}"
                time.sleep(2)
        else:
            raise RuntimeError("Compose readiness failed: " + str(readiness_error))
        passed("Caddy API PostgreSQL Redis readiness")
        source = """from app.db import session_factory
from app.models.tables import User
from app.auth.service import hasher
import json,sys
accounts=json.load(sys.stdin)
with session_factory()() as db:
 for account in accounts: db.add(User(email=account['email'],password_hash=hasher.hash(account['password'])))
 db.commit()
"""
        # Pass credentials only over stdin; never command arguments or CI logs.
        run(["exec", "-T", "api", "python", "-c", source], json.dumps([account, other]))
        csrf = request("/api/v1/auth/login", "POST", account)["csrf_token"]
        first = request(
            "/api/v1/projects", "POST", {"name": "Compose isolated acceptance"}, "same-project", 201
        )
        assert (
            request("/api/v1/projects", "POST", {"name": "Compose isolated acceptance"}, "same-project", 201)[
                "id"
            ]
            == first["id"]
        )
        passed("login CSRF and business idempotency")
        episode = request(
            "/api/v1/projects/" + first["id"] + "/episodes", "POST", {"episode_no": 1}, expected=201
        )
        request("/api/v1/episodes/" + episode["id"] + "/analyze", "POST", {}, expected=409)
        passed("missing media explicitly blocks generation")
        request("/api/v1/auth/logout", "POST", {})
        csrf = request("/api/v1/auth/login", "POST", other)["csrf_token"]
        request("/api/v1/projects/" + first["id"], expected=404)
        passed("owner authorization")
        request("/api/v1/auth/logout", "POST", {})
        csrf = request("/api/v1/auth/login", "POST", account)["csrf_token"]
        request("/api/v1/operations/status")
        run(["restart", "api", "worker", "scheduler"])
        for _ in range(30):
            try:
                request("/health/ready")
                break
            except Exception:
                time.sleep(2)
        else:
            raise RuntimeError("Restart readiness failed")
        assert request("/api/v1/projects/" + first["id"])["id"] == first["id"]
        passed("restart preserves login and metadata")
        request("/api/v1/projects/" + first["id"], "DELETE")
        request("/api/v1/projects/" + first["id"], expected=404)
        for _ in range(30):
            state = run(
                [
                    "exec",
                    "-T",
                    "api",
                    "python",
                    "-c",
                    "from app.db import session_factory;from app.models.tables import AnalysisRun;from sqlalchemy import select;db=session_factory()();print(db.scalar(select(AnalysisRun.state).where(AnalysisRun.kind=='cleanup').order_by(AnalysisRun.created_at.desc()).limit(1)))",
                ]
            ).strip()
            if state == "ready":
                break
            if state == "failed":
                raise RuntimeError("Empty project cleanup failed")
            time.sleep(2)
        else:
            raise RuntimeError("Cleanup did not finish")
        passed("Worker cleanup without configured cloud storage for empty project")
        exports = (ROOT / "tests/compose/export_formats.py").read_text()
        fixture = (ROOT / "tests/fixtures/omni.synthetic.json").read_text()
        run(["exec", "-T", "api", "python", "-c", exports], fixture)
        passed("four synthetic export formats inside real container")
        backup = (ROOT / "tests/compose/backup_roundtrip.py").read_text()
        run(["exec", "-T", "-e", "R2S_COMPOSE_ACCEPTANCE=1", "api", "python", "-"], backup)
        passed("real PostgreSQL age encrypted backup restore")
        counts = run(
            [
                "exec",
                "-T",
                "api",
                "python",
                "-c",
                "from app.db import session_factory;from app.models.tables import ModelUsage,MediaAsset;from sqlalchemy import select,func;db=session_factory()();assert db.scalar(select(func.count()).select_from(ModelUsage))==0;assert db.scalar(select(func.count()).select_from(MediaAsset))==0;print('zero model calls or media assets')",
            ]
        )
        assert "zero model" in counts
        passed("no model calls or media storage")
        target = ROOT / "var/compose-acceptance.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(report, indent=2))
        if args.keep_running:
            accounts = ROOT / "var/compose-accounts.private.json"
            accounts.write_text(json.dumps({"primary": account, "other": other}))
            accounts.chmod(0o600)
        succeeded = True
    except Exception as error:
        # This checkout contains only disposable credentials and explicit test data.
        # Redact those credentials before exposing bounded container diagnostics in CI.
        folder = ROOT / "var"
        folder.mkdir(exist_ok=True)
        try:
            logs = run(["logs", "--no-color", "--tail", "50"])
            if isinstance(error, subprocess.CalledProcessError):
                logs = (error.stdout or "") + (error.stderr or "") + logs
            failure = folder / "compose-failure.log"
            failure.write_text(logs)
            failure.chmod(0o600)
            for secret in [password, session_secret, account["password"], other["password"]]:
                logs = logs.replace(secret, "[REDACTED]")
            print(logs[-12000:], flush=True)
        except Exception:
            pass
        raise
    finally:
        if succeeded and args.keep_running:
            print("Isolated stack kept running at " + origin + "; accounts are in ignored var/compose-accounts.private.json", flush=True)
        else:
            try:
                run(["down", "--volumes", "--remove-orphans"])
            finally:
                envfile.unlink()


if __name__ == "__main__":
    main()
