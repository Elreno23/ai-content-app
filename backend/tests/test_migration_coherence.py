"""Coherencia entre Base.metadata y el esquema real de las migraciones.

Lección del drift de `chapters.summary` (H3.3/H3.4): los tests crean el esquema
desde metadata (`create_all`), por lo que un modelo con columnas que faltan en
las migraciones pasaba desapercibido hasta chocar contra la BD real. Este test
aplica `alembic upgrade head` sobre una BD efímera y compara contra la metadata.
"""

import os
import subprocess
import sys
import urllib.parse
from pathlib import Path

import psycopg2
import pytest
from dotenv import load_dotenv

from app.db.base import Base
import app.models  # noqa: F401  (pobla Base.metadata)

load_dotenv(r"C:\Users\ASUS\Desktop\ai-content\backend\.env")
DEV_URL = os.environ["DATABASE_URL"]
TEST_DB_NAME = "ai_content_coherence_test"
TEST_URL = DEV_URL.rsplit("/", 1)[0] + "/" + TEST_DB_NAME

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _psycopg2_connect(dbname: str):
    u = urllib.parse.urlparse(DEV_URL.replace("+asyncpg", "+psycopg2"))
    return psycopg2.connect(
        dbname=dbname,
        user=u.username,
        password=u.password,
        host=u.hostname,
        port=u.port,
    )


def _db_columns() -> dict[str, dict[str, str]]:
    conn = _psycopg2_connect(TEST_DB_NAME)
    cur = conn.cursor()
    cur.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema='public' ORDER BY table_name, ordinal_position"
    )
    result: dict[str, dict[str, str]] = {}
    for table, column, dtype in cur.fetchall():
        result.setdefault(table, {})[column] = dtype
    conn.close()
    return result


def _metadata_columns() -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for table in Base.metadata.tables.values():
        cols = {}
        for col in table.columns:
            if col.type.__class__.__name__ == "JSONB":
                cols[col.name] = "jsonb"
            elif col.type.__class__.__name__ == "Text":
                cols[col.name] = "text"
            else:
                cols[col.name] = col.type.__class__.__name__.lower()
        result[table.name] = cols
    return result


@pytest.fixture(scope="module")
def migrated_schema():
    conn = _psycopg2_connect("postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS {TEST_DB_NAME}")
    cur.execute(f"CREATE DATABASE {TEST_DB_NAME}")
    conn.close()
    env = {**os.environ, "DATABASE_URL": TEST_URL}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True,
        text=True,
        cwd=str(BACKEND_DIR),
        env=env,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    columns = _db_columns()
    yield columns
    conn = _psycopg2_connect("postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        f"WHERE datname = '{TEST_DB_NAME}' AND pid <> pg_backend_pid()"
    )
    cur.execute(f"DROP DATABASE {TEST_DB_NAME}")
    conn.close()


def _normalize(dtype: str) -> str:
    dtype = dtype.lower()
    if "character varying" in dtype or dtype == "varchar":
        return "string"
    if "timestamp" in dtype:
        return "datetime"
    if dtype == "integer":
        return "integer"
    return dtype


def test_every_metadata_table_exists_in_migrations(migrated_schema):
    meta = _metadata_columns()
    missing = [t for t in meta if t not in migrated_schema]
    assert missing == [], f"tablas en metadata ausentes en migraciones: {missing}"


def test_every_metadata_column_exists_in_migrations(migrated_schema):
    meta = _metadata_columns()
    problems = []
    for table, cols in meta.items():
        db_cols = migrated_schema.get(table, {})
        for col in cols:
            if col not in db_cols:
                problems.append(f"{table}.{col} falta en migraciones")
    assert problems == [], "columnas en metadata ausentes en migraciones: " + "; ".join(problems)


def test_no_extra_tables_in_migrations(migrated_schema):
    meta = set(_metadata_columns())
    alembic_version = {"alembic_version"}
    extra = [t for t in migrated_schema if t not in meta | alembic_version]
    assert extra == [], f"tablas en migraciones que el modelo ya no define: {extra}"
