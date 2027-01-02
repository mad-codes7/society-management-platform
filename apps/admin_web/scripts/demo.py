"""Local demo launcher. Run via start-dev.ps1. Never target shared databases."""
import os
import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import psycopg
from psycopg import sql
from dotenv import dotenv_values

web = Path(__file__).resolve().parents[1]
backend = web.parents[1] / "backend"
os.chdir(backend)
settings = dotenv_values(".env")
private = Path.home() / ".smp-admin-local"
setup = sys.argv[1:] == ["--setup"]
if sys.argv[1:] not in ([], ["--setup"], ["--demo-gates"]):
    raise SystemExit("Choose --setup, --demo-gates or no arguments.")
if setup:
    private.mkdir(mode=0o700, exist_ok=True)


def key(name):
    path = private / name
    if not path.exists():
        if not setup:
            raise SystemExit("Missing local secrets. Restore them before starting.")
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_hex(32) if name == "tokens" else secrets.token_urlsafe(48))
    value = path.read_text().strip()
    if len(value) < 32:
        raise SystemExit(f"Invalid local key in {path}")
    return value


def run(*args):
    subprocess.run([sys.executable, "-m", *args], check=True)


password = os.environ.get("SMP_DEMO_DB_PASSWORD", "society_dev_password")
target = "127.0.0.1:5433/society_management_demo"
url = f"postgresql://society_admin:{quote(password, safe='')}@{target}"
os.environ["DATABASE_URL"] = url
os.environ["JWT_SECRET_KEY"] = settings.get("JWT_SECRET_KEY") or key("jwt")
with psycopg.connect(url, connect_timeout=5) as db:
    marker = db.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()").fetchone()
    if marker != ("SMP local synthetic demo only",):
        raise SystemExit("Demo marker missing. Check docs/frontend-integration.md before continuing.")
if setup:
    run("alembic", "upgrade", "head")
run("alembic", "current", "--check-heads")
if sys.argv[1:] == ["--demo-gates"]:
    run("scripts.seed_demo", "--development-only")
    sys.exit(0)
secret = key("portal")
with psycopg.connect(url) as db:
    if not db.execute("SELECT to_regclass('public.auth_login_rate_windows')").fetchone()[0]:
        raise SystemExit("Login table missing despite current migrations. Check database with backend owner.")
    if setup:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='smp_portal'").fetchone():
            db.execute(sql.SQL("CREATE ROLE smp_portal LOGIN PASSWORD {}").format(sql.Literal(secret)))
        db.execute((web / "scripts/portal.sql").read_text())

portal = f"postgresql://smp_portal:{secret}@{target}"
with psycopg.connect(portal, connect_timeout=5) as db:
    db.execute("SELECT 1 FROM admin_web.sessions_v2 LIMIT 1")
    elevated = db.execute("""
        SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication
          OR EXISTS (SELECT FROM pg_auth_members WHERE member=pg_roles.oid)
          OR EXISTS (SELECT FROM pg_tables WHERE schemaname='public'
                     AND has_table_privilege(current_user, format('%I.%I',schemaname,tablename),
                                             'SELECT,INSERT,UPDATE,DELETE'))
        FROM pg_roles WHERE rolname=current_user
    """).fetchone()
    if elevated != (False,):
        raise SystemExit("Unexpected privileges for smp_portal. Review grants.")

local = web / ".env.local"
expected = {"BACKEND_URL": "http://127.0.0.1:8000", "PORTAL_DATABASE_URL": portal,
            "PORTAL_TOKEN_KEY": key("tokens")}
if setup:
    lines = local.read_text(encoding="utf-8-sig").splitlines() if local.exists() else []
    lines = [line for line in lines if line.partition("=")[0].strip() not in expected]
    lines.extend(f"{k}={v}" for k, v in expected.items())
    local.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Setup complete. Run start-dev.ps1.")
    sys.exit(0)
config = dotenv_values(local)
if any(config.get(k) != v for k, v in expected.items()):
    raise SystemExit("Local portal settings mismatch. Check .env.local and run setup-dev.ps1.")
print("Demo verified. In apps/admin_web run npm run dev.", flush=True)
run("uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000")
