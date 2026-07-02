"""
database.py
-----------
Handles the PostgreSQL connection for Eve.
All other modules import `get_db` and `engine` from here.

Uses SQLAlchemy for clean, safe database access.
Reads connection details from .env so no passwords are hardcoded.
"""

import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

# Load .env file
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL not found in .env file. "
        "Make sure your .env file exists and contains DATABASE_URL."
    )

# Create the engine (the actual connection to Postgres)
engine = create_engine(
    DATABASE_URL,
    echo=False,          # Set to True if you want to see every SQL query printed
    pool_pre_ping=True,  # Automatically reconnect if the connection drops
)

# Session factory — each request gets its own session
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy table models."""
    pass


def get_db():
    """
    FastAPI dependency that provides a database session per request.
    Automatically closes the session when the request is done.

    Usage in a route:
        @app.get("/something")
        def my_route(db: Session = Depends(get_db)):
            ...
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_connection():
    """Quick check that the database is reachable. Run this file directly to test."""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT version()"))
            version = result.fetchone()[0]
            print(f"✓ Connected to PostgreSQL: {version}")
            return True
    except Exception as e:
        print(f"✗ Could not connect to PostgreSQL: {e}")
        print("  Check your DATABASE_URL in .env and make sure Postgres is running.")
        return False


if __name__ == "__main__":
    test_connection()