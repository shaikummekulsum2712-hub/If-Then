from app.config import settings

from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

# permanent network pipeline bw server and database 
engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
    connect_args={"statement_cache_size": 0},
)


# giving out sessions for each call
AsyncSessionLocal = async_sessionmaker(
    bind = engine,
    expire_on_commit = False
    )

# base class 
class Base(DeclarativeBase):
    pass

#safety wrapper open db when an api requests and closes when request finishes
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session

