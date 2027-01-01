
import os
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.models import Base


@lru_cache(maxsize=1)
def get_database_engine():

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError(
            "DATABASE_URL environment variable is missing"
        )

    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://",
            "postgresql+psycopg://",
            1
        )

    elif database_url.startswith("postgresql://"):
        database_url = database_url.replace(
            "postgresql://",
            "postgresql+psycopg://",
            1
        )

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=0,
        pool_timeout=30,
        pool_recycle=1800,
        connect_args={
            "sslmode": "require"
        }
    )

    return engine


@lru_cache(maxsize=1)
def get_session_factory():

    return sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=get_database_engine()
    )


def get_database_session():

    SessionLocal = get_session_factory()

    return SessionLocal()


def create_database_tables():

    engine = get_database_engine()

    Base.metadata.create_all(
        bind=engine
    )
