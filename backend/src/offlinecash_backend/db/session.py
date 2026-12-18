"""SQLAlchemy engine and session factory setup."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from offlinecash_backend.config import BackendSettings


def create_db_engine(settings: BackendSettings) -> Engine:
    """Create a SQLAlchemy 2.x Engine configured for PostgreSQL (or test override)."""
    if settings.database_url.startswith("postgresql"):
        return create_engine(
            settings.database_url,
            echo=settings.db_echo,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,
            future=True,
        )
    if not settings.allow_non_postgres_for_tests:
        raise ValueError("Non-PostgreSQL database URLs are disabled outside explicit test mode")
    return create_engine(
        settings.database_url,
        echo=settings.db_echo,
        connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a SQLAlchemy 2.x sessionmaker."""
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )
