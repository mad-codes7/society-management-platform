# Society Management Platform

This branch contains the Flutter app for residents and the Python backend.
Start with the [Resident app guide](apps/resident_mobile/README.md) to explore
the screens without setting up a database.

## Run the API locally

Start PostgreSQL from the project root with `docker compose up -d db`.

In `backend`, activate a Python virtual environment and install the dependencies
with `python -m pip install -r requirements.txt`. Use [.env.example](backend/.env.example)
to set up `backend/.env` with a local database URL and a private signing key.

On a fresh development database, run these commands from `backend`.

```sh
alembic upgrade head
python -m uvicorn app.main:app --reload
```

Open [Swagger](http://localhost:8000/docs) to try the API.
If you need a first platform administrator, run `python scripts/create_super_admin.py` from `backend`.

Before upgrading an existing database, [read the migration guide](docs/phase1-migration-runbook.md).
Some changes require restoring a backup to undo them.

## Run the tests

Set `TEST_DATABASE_URL` in your terminal to a separate, disposable PostgreSQL
database. Never point it at your development or production database.

From `backend`, run `python -m pytest -q`.

See [project status](PROGRESS.md), [sign-in](docs/authentication.md) and
[access rules](docs/rbac.md) for details.
