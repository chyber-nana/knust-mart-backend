# KNUST Mart backend deployment fix

## Render settings

Build Command:

```sh
pip install -r requirements.txt
```

Start Command:

```sh
alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Keep the commands above. The fix moves database schema changes out of FastAPI
worker startup and into Alembic revision `0023_consolidate_schema`. Alembic
also takes a PostgreSQL advisory lock while applying migrations so overlapping
startup/deploy processes serialize migration execution.

## Deployment precautions

1. Deploy one Render instance first (or temporarily scale to one instance).
2. Keep the existing production `DATABASE_URL`; do not reset or delete the DB.
3. Keep existing environment variables and VAPID settings in Render. Do not
   place real secrets in this ZIP or commit them to GitHub.
4. Watch the deploy logs for `Running upgrade ... -> 0023_consolidate_schema`.
5. Confirm the service reports a listening port and `/health` returns `{"ok":true}`.
6. Once healthy, scale instances back up if needed.

The migration is designed to tolerate the relevant columns/tables already
existing because older application startup code may have created them. Its
downgrade intentionally retains compatibility schema objects to avoid
accidentally deleting live marketplace data.

## Important

This package was statically checked (Python compilation and Alembic revision
chain). It was not run against your live Neon database. Review the first
production migration logs; do not manually edit `alembic_version` or drop tables
if a migration reports an error.
