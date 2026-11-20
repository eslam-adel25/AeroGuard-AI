from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
import os
from ..core.runtime_profile import (
    RuntimeProfile,
    load_profile_environment,
    resolve_database_url,
)
from ..models.base import Base

dotenv_path = Path(__file__).resolve().parents[2] / ".env"
load_profile_environment(dotenv_path)

configured_profile = (os.getenv("AEROGUARD_RUNTIME_PROFILE") or "").strip().lower()
protected_legacy_database_url = os.getenv("DATABASE_URL")


def _legacy_database_url_for_profile(profile: str, environ=None) -> str | None:
    if profile != RuntimeProfile.LEGACY.value:
        return None
    values = os.environ if environ is None else environ
    return (values.get("DATABASE_URL") or "").strip() or None


DATABASE_URL = _legacy_database_url_for_profile(configured_profile)


def _create_engine(database_url: str):
    if database_url.lower().startswith("sqlite"):
        return create_engine(
            database_url,
            connect_args={"check_same_thread": False},
        )
    return create_engine(
        database_url,
        pool_size=20,
        max_overflow=10,
        pool_pre_ping=True,
        pool_recycle=3600,
    )


def create_profile_engine(profile: RuntimeProfile):
    return _create_engine(
        resolve_database_url(
            profile,
            protected_legacy_url=protected_legacy_database_url,
        )
    )


engine = (
    _create_engine(DATABASE_URL)
    if DATABASE_URL
    else None
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _ensure_schema_compatibility(target_engine=None) -> None:
    """Add missing columns expected by the API when the database schema is older."""
    compatibility_engine = target_engine or engine
    if compatibility_engine is None:
        raise RuntimeError("DATABASE_URL is required for the legacy schema check.")
    try:
        with compatibility_engine.begin() as conn:
            for table in Base.metadata.sorted_tables:
                table_exists = conn.execute(
                    text(f"SELECT to_regclass('public.{table.name}')")
                ).scalar()
                if not table_exists:
                    continue

                existing_columns = {
                    row[0]
                    for row in conn.execute(
                        text("SELECT column_name FROM information_schema.columns WHERE table_name=:table_name"),
                        {"table_name": table.name},
                    ).fetchall()
                }

                for column in table.columns:
                    if column.name in existing_columns:
                        continue

                    column_type = column.type.compile(dialect=postgresql.dialect())
                    conn.execute(
                        text(
                            f"ALTER TABLE {table.name} ADD COLUMN IF NOT EXISTS {column.name} {column_type}"
                        )
                    )
    except Exception as exc:
        print(f"⚠️ Schema compatibility check skipped: {exc}")


# دالة الحصول على الجلسة (Dependency Injection)
def get_db():
    """
    توفير جلسة قاعدة بيانات لكل طلب API وإغلاقها فور الانتهاء 
    لضمان عدم استهلاك الذاكرة (صفحة 137).
    """
    if engine is None:
        raise RuntimeError("DATABASE_URL is not configured for the legacy runtime.")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()