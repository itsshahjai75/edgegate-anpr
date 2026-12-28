"""SQLAlchemy database setup with mandatory SQLite WAL mode."""

from __future__ import annotations

from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config import ensure_directories, settings


ensure_directories()

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    """Enable WAL mode, foreign keys, and safe concurrency pragmas."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA busy_timeout=5000;")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_sqlite_journal_mode(db: Session) -> str:
    """Query active SQLite journal mode."""
    result = db.execute(text("PRAGMA journal_mode;")).scalar()
    return str(result or "").lower()


def ensure_schema_migrations() -> None:
    """Safely add new columns to existing SQLite tables without losing client data."""
    expected_columns: dict[str, list[tuple[str, str]]] = {
        "users": [
            ("resident_id", "INTEGER"),
        ],
        "authorized_vehicles": [
            ("resident_id", "INTEGER"),
            ("flat_number", "VARCHAR(64)"),
            ("mobile_number", "VARCHAR(32)"),
            ("email", "VARCHAR(160)"),
            ("vehicle_brand", "VARCHAR(64)"),
            ("vehicle_model", "VARCHAR(64)"),
            ("is_member", "BOOLEAN NOT NULL DEFAULT 1"),
            ("plate_syntax_valid", "BOOLEAN NOT NULL DEFAULT 1"),
        ],
        "cameras": [
            ("camera_type", "VARCHAR(16) NOT NULL DEFAULT 'ENTRY'"),
            ("speed_profile", "VARCHAR(32) NOT NULL DEFAULT 'HIGH_SPEED_25KMH'"),
            ("stream_mode", "VARCHAR(24) NOT NULL DEFAULT 'AUTO_BEST'"),
            ("windshield_enabled", "BOOLEAN NOT NULL DEFAULT 0"),
        ],
        "scan_logs": [
            ("camera_type", "VARCHAR(16) NOT NULL DEFAULT 'ENTRY'"),
            ("vehicle_type", "VARCHAR(32) NOT NULL DEFAULT 'Unknown'"),
            ("vehicle_brand", "VARCHAR(64) NOT NULL DEFAULT 'Unknown'"),
            ("vehicle_model", "VARCHAR(64)"),
            ("resident_id", "INTEGER"),
            ("member_name", "VARCHAR(120)"),
            ("flat_number", "VARCHAR(64)"),
            ("verification_tier", "VARCHAR(24) NOT NULL DEFAULT 'RED_DENIED'"),
            ("is_verified", "BOOLEAN NOT NULL DEFAULT 0"),
            ("is_member_matched", "BOOLEAN NOT NULL DEFAULT 0"),
            ("guard_action", "VARCHAR(32) NOT NULL DEFAULT 'DENIED'"),
            ("response_time_ms", "FLOAT NOT NULL DEFAULT 0.0"),
            ("snapshot_path_2", "VARCHAR(500)"),
            ("snapshot_path_3", "VARCHAR(500)"),
            ("plate_crop_path", "VARCHAR(500)"),
        ],
    }
    with engine.begin() as conn:
        for table, columns in expected_columns.items():
            existing_rows = conn.execute(text(f"PRAGMA table_info({table});")).fetchall()
            if not existing_rows:
                continue
            existing_names = {row[1] for row in existing_rows}
            for col_name, col_def in columns:
                if col_name not in existing_names:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def};"))
