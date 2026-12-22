# Python Testing Patterns — Advanced Reference

> **Nota de adaptación (AI Content Factory).** El proyecto usa PostgreSQL async (SQLAlchemy 2.0 + `asyncpg`) con base de datos real de test `ai_content_test`; no usa SQLite ni SQLAlchemy síncrono en su suite. `pytest-asyncio`, `pytest-cov`, `hypothesis` y `freezegun` no están instalados: trátalos como opcionales y no los añadas sin autorización. La configuración vigente está en `backend/tests/conftest.py`.

Advanced testing patterns including async code, monkeypatching, temporary files, conftest setup, property-based testing, database testing, CI/CD integration, and configuration.

## Pattern 6: Testing Async Code

El proyecto no tiene `pytest-asyncio` instalado. El patrón actual de la suite es definir un test síncrono y ejecutar el código async con `asyncio.run`, tal como hace `backend/tests/conftest.py` para preparar la base de datos:

```python
import asyncio
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


async def fetch_data(url: str) -> dict:
    await asyncio.sleep(0)
    return {"url": url, "data": "result"}


def test_fetch_data():
    result = asyncio.run(fetch_data("https://api.example.com"))
    assert result["url"] == "https://api.example.com"
    assert "data" in result


def test_concurrent_fetches():
    async def run():
        urls = ["url1", "url2", "url3"]
        return await asyncio.gather(*(fetch_data(url) for url in urls))

    results = asyncio.run(run())
    assert len(results) == 3
    assert all("data" in r for r in results)


def test_async_session():
    async def run():
        engine = create_async_engine("postgresql+asyncpg://localhost/test_db", poolclass=NullPool)
        try:
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                assert session is not None
        finally:
            await engine.dispose()

    asyncio.run(run())
```

Si en el futuro se aprueba `pytest-asyncio`, podrás usar `@pytest.mark.asyncio` y fixtures async con `pytest_asyncio.fixture`, pero no es la configuración actual del proyecto. Para endpoints HTTP, el patrón existente es `TestClient` síncrono con `app.dependency_overrides`; `httpx.AsyncClient` con `ASGITransport` también es válido si se ejecuta dentro de un test síncrono con `asyncio.run` o si se aprueba `pytest-asyncio`.

## Pattern 7: Monkeypatch for Testing

```python
# test_environment.py
import os
import pytest

def get_database_url() -> str:
    """Get database URL from environment."""
    return os.environ.get("DATABASE_URL", "postgresql://localhost/prod")


def test_database_url_default():
    """Test default database URL."""
    # Will use actual environment variable if set
    url = get_database_url()
    assert url


def test_database_url_custom(monkeypatch):
    """Test custom database URL with monkeypatch."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    assert get_database_url() == "postgresql://localhost/test"


def test_database_url_not_set(monkeypatch):
    """Test when env var is not set."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert get_database_url() == "postgresql://localhost/prod"


class Config:
    """Configuration class."""

    def __init__(self):
        self.api_key = "production-key"

    def get_api_key(self):
        return self.api_key


def test_monkeypatch_attribute(monkeypatch):
    """Test monkeypatching object attributes."""
    config = Config()
    monkeypatch.setattr(config, "api_key", "test-key")
    assert config.get_api_key() == "test-key"
```

## Pattern 8: Temporary Files and Directories

```python
# test_file_operations.py
import pytest
from pathlib import Path

def save_data(filepath: Path, data: str):
    """Save data to file."""
    filepath.write_text(data)


def load_data(filepath: Path) -> str:
    """Load data from file."""
    return filepath.read_text()


def test_file_operations(tmp_path):
    """Test file operations with temporary directory."""
    # tmp_path is a pathlib.Path object
    test_file = tmp_path / "test_data.txt"

    # Save data
    save_data(test_file, "Hello, World!")

    # Verify file exists
    assert test_file.exists()

    # Load and verify data
    data = load_data(test_file)
    assert data == "Hello, World!"


def test_multiple_files(tmp_path):
    """Test with multiple temporary files."""
    files = {
        "file1.txt": "Content 1",
        "file2.txt": "Content 2",
        "file3.txt": "Content 3"
    }

    for filename, content in files.items():
        filepath = tmp_path / filename
        save_data(filepath, content)

    # Verify all files created
    assert len(list(tmp_path.iterdir())) == 3

    # Verify contents
    for filename, expected_content in files.items():
        filepath = tmp_path / filename
        assert load_data(filepath) == expected_content
```

## Pattern 9: Custom Fixtures and Conftest

```python
# conftest.py
"""Shared fixtures for all tests."""
import pytest

@pytest.fixture(scope="session")
def database_url():
    """Provide database URL for all tests."""
    return "postgresql://localhost/test_db"


@pytest.fixture(autouse=True)
def reset_database(database_url):
    """Auto-use fixture that runs before each test."""
    # Setup: Clear database
    print(f"Clearing database: {database_url}")
    yield
    # Teardown: Clean up
    print("Test completed")


@pytest.fixture
def sample_user():
    """Provide sample user data."""
    return {
        "id": 1,
        "name": "Test User",
        "email": "test@example.com"
    }


@pytest.fixture
def sample_users():
    """Provide list of sample users."""
    return [
        {"id": 1, "name": "User 1"},
        {"id": 2, "name": "User 2"},
        {"id": 3, "name": "User 3"},
    ]


# Parametrized fixture
@pytest.fixture(params=["postgresql"])
def db_backend(request):
    """Fixture that runs tests with different database backends."""
    return request.param


def test_with_db_backend(db_backend):
    """This test will run 3 times with different backends."""
    print(f"Testing with {db_backend}")
    assert db_backend == "postgresql"
```

## Pattern 10: Property-Based Testing

> Requiere `hypothesis`, que no está instalado ni declarado en `backend/requirements.txt`. No instalar sin autorización; úsalo solo si el proyecto lo aprueba.

```python
# test_properties.py
from hypothesis import given, strategies as st
import pytest

def reverse_string(s: str) -> str:
    """Reverse a string."""
    return s[::-1]


@given(st.text())
def test_reverse_twice_is_original(s):
    """Property: reversing twice returns original."""
    assert reverse_string(reverse_string(s)) == s


@given(st.text())
def test_reverse_length(s):
    """Property: reversed string has same length."""
    assert len(reverse_string(s)) == len(s)


@given(st.integers(), st.integers())
def test_addition_commutative(a, b):
    """Property: addition is commutative."""
    assert a + b == b + a


@given(st.lists(st.integers()))
def test_sorted_list_properties(lst):
    """Property: sorted list is ordered."""
    sorted_lst = sorted(lst)

    # Same length
    assert len(sorted_lst) == len(lst)

    # All elements present
    assert set(sorted_lst) == set(lst)

    # Is ordered
    for i in range(len(sorted_lst) - 1):
        assert sorted_lst[i] <= sorted_lst[i + 1]
```

## Testing Database Code (PostgreSQL async del proyecto)

En AI Content Factory las pruebas de integración usan una base de datos PostgreSQL real (`ai_content_test`) creada y destruida por el fixture `test_db_url` de `backend/tests/conftest.py`, y una sesión async con `async_sessionmaker`. No uses SQLite en memoria para probar modelos o consultas específicos de PostgreSQL (JSONB, constraints, `asyncpg`).

Patrón alineado con `backend/tests/conftest.py`:

```python
import asyncio
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.db.base import Base


@pytest.fixture
def db_session(test_db_url):
    async def setup():
        engine = create_async_engine(test_db_url, poolclass=NullPool, echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        return engine

    engine = asyncio.run(setup())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def run_scenario(scenario):
        async with session_factory() as session:
            return await scenario(session)

    yield run_scenario
    asyncio.run(engine.dispose())


def test_create_series(db_session):
    from app.models.series import Series

    async def scenario(session):
        series = Series(name="Serie de prueba")
        session.add(series)
        await session.commit()
        await session.refresh(series)
        return series

    series = asyncio.run(db_session(scenario))
    assert series.id is not None
    assert series.name == "Serie de prueba"


def test_check_constraint_positive_chapters(db_session):
    from app.models.series import Series

    async def scenario(session):
        session.add(Series(name="Inválida", max_chapters_per_season=0))
        await session.commit()

    with pytest.raises(IntegrityError):
        asyncio.run(db_session(scenario))
```

Notas de contrato con el proyecto:

- Si el test necesita el cliente HTTP completo, reutiliza el fixture `client` de `conftest.py` (`TestClient`, `FakeProvider`, `FakeBridge`, `app.dependency_overrides`) en lugar de levantar otro engine.
- Para tests unitarios de servicios, sustituye el proveedor LLM o el bridge por dobles (los `Fake*` existentes o `unittest.mock.AsyncMock`) sin red.
- No importes modelos inventados en ejemplos reales: usa las rutas reales de `backend/app/models/` y `backend/app/services/`.
- `Base.metadata.create_all` es solo para preparar la BD de test; el esquema de producción se gestiona con Alembic.

## CI/CD Integration

> Referencia genérica: el proyecto no tiene actualmente un pipeline de CI versionado. No añadas workflows ni dependencias de cobertura sin autorización.

```yaml
# .github/workflows/test.yml
name: Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest

    strategy:
      matrix:
        python-version: ["3.9", "3.10", "3.11", "3.12"]

    steps:
      - uses: actions/checkout@v3

      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: ${{ matrix.python-version }}

      - name: Install dependencies
        run: |
          pip install -e ".[dev]"
          pip install pytest pytest-cov

      - name: Run tests
        run: |
          pytest --cov=myapp --cov-report=xml

      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          file: ./coverage.xml
```

## Configuration Files

```ini
# pytest.ini
[pytest]
testpaths = tests
python_files = test_*.py
python_classes = Test*
python_functions = test_*
addopts =
    -v
    --strict-markers
    --tb=short
    # --cov y --cov-report requieren pytest-cov (no instalado en el proyecto)
markers =
    slow: marks tests as slow
    integration: marks integration tests
    unit: marks unit tests
    e2e: marks end-to-end tests
```

```toml
# pyproject.toml
[tool.pytest.ini_options]
testpaths = ["tests"]
python_files = ["test_*.py"]
addopts = [
    "-v",
    "--strict-markers",
    "--tb=short",
]

[tool.coverage.run]
source = ["myapp"]
omit = ["*/tests/*", "*/migrations/*"]

[tool.coverage.report]
exclude_lines = [
    "pragma: no cover",
    "def __repr__",
    "raise AssertionError",
    "raise NotImplementedError",
]
```
