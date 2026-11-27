"""Async SQLAlchemy engine, session factory, and database initialization."""

from __future__ import annotations

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

settings.ensure_sqlite_dir()

_connect_args: dict = {}
if settings.DATABASE_URL.startswith("sqlite"):
    _connect_args["check_same_thread"] = False

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    connect_args=_connect_args,
    pool_pre_ping=True,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields an async database session."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def _ensure_signal_extension_columns(conn) -> None:
    """Safely add nullable extension columns to existing `signals` table if absent."""
    from sqlalchemy import inspect, text

    def _migrate(sync_conn) -> None:
        insp = inspect(sync_conn)
        if "signals" not in insp.get_table_names():
            return
        existing = {col["name"] for col in insp.get_columns("signals")}
        additions = [
            ("event_id", "VARCHAR(64)"),
            ("approved_threshold", "FLOAT"),
            ("lifecycle_status", "VARCHAR(30)"),
            ("long_entry_status", "VARCHAR(40)"),
            ("invalidation_reason", "TEXT"),
        ]
        for col_name, col_type in additions:
            if col_name not in existing:
                sync_conn.execute(text(f"ALTER TABLE signals ADD COLUMN {col_name} {col_type}"))

        dt_type = "TIMESTAMP WITH TIME ZONE" if sync_conn.dialect.name == "postgresql" else "DATETIME"
        if "market_feature_observations" in insp.get_table_names():
            obs_existing = {col["name"] for col in insp.get_columns("market_feature_observations")}
            obs_additions = [
                ("signal_strength", "FLOAT"),
                ("original_parameters_json", "TEXT"),
                ("candle_open_timestamp", dt_type),
                ("signal_direction", "VARCHAR(16)"),
                ("eval_status", "VARCHAR(48)"),
                ("outcome_diagnostic", "TEXT"),
                ("outcome_source", "VARCHAR(48)"),
                ("outcome_evaluated_at", dt_type),
            ]
            for col_name, col_type in obs_additions:
                if col_name not in obs_existing:
                    sync_conn.execute(
                        text(f"ALTER TABLE market_feature_observations ADD COLUMN {col_name} {col_type}")
                    )

        if "qualifying_squeeze_snapshots" in insp.get_table_names():
            q_existing = {col["name"] for col in insp.get_columns("qualifying_squeeze_snapshots")}
            q_additions = [
                ("eval_status", "VARCHAR(48)"),
                ("outcome_diagnostic", "TEXT"),
                ("outcome_evaluated_at", dt_type),
            ]
            for col_name, col_type in q_additions:
                if col_name not in q_existing:
                    sync_conn.execute(
                        text(f"ALTER TABLE qualifying_squeeze_snapshots ADD COLUMN {col_name} {col_type}")
                    )

    await conn.run_sync(_migrate)


async def init_db() -> None:
    """Create all tables defined in the ORM models and apply safe incremental columns."""
    settings.ensure_sqlite_dir()
    from app.models.models import Base  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _ensure_signal_extension_columns(conn)
    logger.info("Database tables created / verified")


async def close_db() -> None:
    """Dispose of the engine connection pool."""
    await engine.dispose()
    logger.info("Database engine disposed")
