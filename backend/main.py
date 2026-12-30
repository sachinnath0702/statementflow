
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.database import get_database_engine


logger = logging.getLogger(__name__)


app = FastAPI(
    title="StatementFlow API",
    description="StatementFlow Backend API",
    version="1.0.0"
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.get("/")
def home():

    return {
        "message": "Welcome to StatementFlow API",
        "status": "running"
    }


@app.get("/health")
def health_check():

    return {
        "status": "healthy",
        "service": "StatementFlow API"
    }


@app.get("/db-health")
def database_health_check():

    try:

        engine = get_database_engine()

        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "connected",
            "database": "PostgreSQL"
        }

    except Exception:

        logger.exception("Database connection failed")

        return {
            "status": "disconnected",
            "message": "Database connection unavailable"
        }
