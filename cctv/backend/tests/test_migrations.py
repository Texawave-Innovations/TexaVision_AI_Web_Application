import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def _alembic(url, *args):
    env = {**os.environ, "ALEMBIC_DATABASE_URL": url}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                          capture_output=True, text=True)


def test_upgrade_downgrade_and_no_model_drift(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    for args in (("upgrade", "head"), ("check",), ("downgrade", "base"), ("upgrade", "head")):
        r = _alembic(url, *args)
        assert r.returncode == 0, r.stderr


def test_postgres_offline_sql_generates():
    r = _alembic("postgresql+psycopg2://u:p@localhost/db", "upgrade", "head", "--sql")
    assert r.returncode == 0 and "CREATE TABLE organizations" in r.stdout
