# Society Management Platform · Roles and permissions

People can have different roles in different societies. The backend checks
the user's membership and permissions in the requested society before
allowing an action.

See [how permissions work](docs/rbac.md) and the [permission tests](backend/tests/test_rbac.py).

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

To load the starting roles and permissions into your local database, run
`python scripts/seed_rbac.py` from `backend`.
