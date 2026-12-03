# PostgreSQL setup on Windows (TexaVision)

Status on this machine: PostgreSQL 16 is installed and its service `postgresql-x64-16` is running on port 5432.
What is missing is a dedicated application role/database and its password in `backend\.env`.
(If PostgreSQL were not installed: download the free installer from postgresql.org, or `winget install PostgreSQL.PostgreSQL.16`, keep port 5432, and remember the `postgres` password you set.)

## 1. Create the role and databases (once)

Open PowerShell and run (you will be asked for the **postgres superuser password** chosen at install time):

```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -h localhost -U postgres -f "C:\Users\TTS\Desktop\New folder\cctv\docs\postgres\setup.sql"
```

When `\password texavision` prompts, type a NEW strong password for the application role (twice).
This creates role `texavision` (no superuser rights), database `texavision` (the real data) and `texavision_test` (used only by automated tests, which refuse to run against any database whose name does not end in `_test`). Re-running the script is safe; it never drops anything.

## 2. Put the settings in backend\.env (never commit this file)

Append these lines to `backend\.env`, replacing `YOUR_PASSWORD` (URL-encode special characters such as `@` -> `%40`):

```
DATABASE_URL=postgresql+asyncpg://texavision:YOUR_PASSWORD@localhost:5432/texavision
DATABASE_URL_SYNC=postgresql+psycopg2://texavision:YOUR_PASSWORD@localhost:5432/texavision
SECRET_KEY=<output of: .venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))">
```

`.env` is git-ignored. Nothing in the source tree contains the password.

## 3. Apply the schema to the real database

```powershell
cd "C:\Users\TTS\Desktop\New folder\cctv\backend"
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic current
```

## 4. Run the live PostgreSQL validation (uses only texavision_test)

```powershell
$env:TEST_DATABASE_URL_SYNC  = "postgresql+psycopg2://texavision:YOUR_PASSWORD@localhost:5432/texavision_test"
$env:TEST_DATABASE_URL_ASYNC = "postgresql+asyncpg://texavision:YOUR_PASSWORD@localhost:5432/texavision_test"
cd "C:\Users\TTS\Desktop\New folder\cctv\backend"
..\.venv\Scripts\python.exe -m pytest tests/test_postgres_live.py -v
```

It runs Alembic upgrade -> downgrade -> upgrade -> drift check, multi-organization tenant isolation over real connections, FK cascade and enum enforcement, and `/api/v1/health/db`.
Close the PowerShell window afterwards so the variables disappear.

## 5. Restart the app

Run `STOP-CCTV.cmd` then `START-CCTV.cmd`; then `http://localhost:8000/api/v1/health/db` should return `{"status":"ok","database":"connected"}`.
