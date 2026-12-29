from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings

# DATABASE_URL es SecretStr: get_secret_value() extrae el str solo aquí,
# en el punto de construcción del motor (nunca en logs ni repr).
settings = get_settings()

async_engine = create_async_engine(
    settings.database_url.get_secret_value(),
    echo=True,
    future=True,
    pool_pre_ping=True,
)

async_session_maker = async_sessionmaker(
    bind=async_engine,
    expire_on_commit=False,
)


async def get_db():
    async with async_session_maker() as session:
        yield session
