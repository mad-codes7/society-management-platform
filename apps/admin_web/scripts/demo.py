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
private.mkdir(mode=0o700, exist_ok=True)


def key(name):
    path = private / name
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_urlsafe(48))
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
run("alembic", "upgrade", "head")
run("alembic", "current", "--check-heads")
secret = key("portal")
with psycopg.connect(url) as db:
    if not db.execute("SELECT to_regclass('public.auth_login_rate_windows')").fetchone()[0]:
        raise SystemExit("Login table missing despite current migrations. Check database with backend owner.")
    if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='smp_portal'").fetchone():
        db.execute(sql.SQL("CREATE ROLE smp_portal LOGIN PASSWORD {}").format(sql.Literal(secret)))
    db.execute((web / "scripts/portal.sql").read_text())
portal = f"postgresql://smp_portal:{secret}@{target}"
with psycopg.connect(portal) as db:
    db.execute("SELECT 1 FROM admin_web.admins LIMIT 1")
local = web / ".env.local"
lines = local.read_text(encoding="utf-8-sig").splitlines() if local.exists() else []
lines = [s for s in lines if s.partition("=")[0].strip() not in ("BACKEND_URL", "PORTAL_DATABASE_URL")]
lines.extend(["BACKEND_URL=http://127.0.0.1:8000", "PORTAL_DATABASE_URL=" + portal])
local.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Demo verified. In apps/admin_web run npm run dev.", flush=True)
run("uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000")
