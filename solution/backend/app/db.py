"""Async engine/session helpers, in-place schema upgrade and seeding."""
from __future__ import annotations

import json

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from . import config, rules
from .models import Base, Book, Loan, Reader


def create_engine_and_session() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(
        config.DATABASE_URL,
        connect_args={"timeout": 30},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


async def upgrade_in_place(engine: AsyncEngine) -> None:
    """Create missing tables and add v2 columns to a v1 database, idempotently."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if config.DB_PATH.exists():
            result = await conn.execute(text("PRAGMA table_info(loans)"))
            columns = {row[1] for row in result.fetchall()}
            if columns and "renew_count" not in columns:
                await conn.execute(
                    text("ALTER TABLE loans ADD COLUMN renew_count INTEGER NOT NULL DEFAULT 0")
                )


async def seed_if_empty(session: AsyncSession) -> None:
    """Seed a brand-new database from the seed file; never duplicate rows."""
    count = (await session.execute(text("SELECT COUNT(*) FROM books"))).scalar_one()
    if count or not config.SEED_PATH.exists():
        return
    seed = json.loads(config.SEED_PATH.read_text(encoding="utf-8"))
    for item in seed["books"]:
        session.add(Book(**item))
    for item in seed["readers"]:
        session.add(Reader(**item))
    await session.flush()
    for item in seed["loans"]:
        session.add(Loan(renew_count=0, **item))
    await session.commit()


async def init_database(engine: AsyncEngine, factory: async_sessionmaker[AsyncSession]) -> None:
    await upgrade_in_place(engine)
    async with factory() as session:
        await seed_if_empty(session)


__all__ = ["create_engine_and_session", "init_database", "rules"]
