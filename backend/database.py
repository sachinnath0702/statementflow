
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.models import Base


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
    connect_args={
        "sslmode": "require"
    }
    )

    return engine


def get_database_session():

    engine = get_database_engine()

    SessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine
    )

    return SessionLocal()


def create_database_tables():

    engine = get_database_engine()

    Base.metadata.create_all(
        bind=engine
    )
