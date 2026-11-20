import os
from enum import Enum
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class RuntimeProfile(str, Enum):
    CENTRAL = "central"
    LOCAL = "local"
    LEGACY = "legacy"


def load_profile_environment(dotenv_path: str | os.PathLike | None = None) -> None:
    path = (
        Path(dotenv_path)
        if dotenv_path is not None
        else Path(__file__).resolve().parents[2] / ".env"
    )
    profile = (os.getenv("AEROGUARD_RUNTIME_PROFILE") or "").strip().lower()
    database_variables = {
        "DATABASE_URL",
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "AEROGUARD_LOCAL_DATABASE_URL",
    }
    allowed_process_variable = {
        RuntimeProfile.CENTRAL.value: "AEROGUARD_CENTRAL_DATABASE_URL",
        RuntimeProfile.LOCAL.value: "AEROGUARD_LOCAL_DATABASE_URL",
        RuntimeProfile.LEGACY.value: "DATABASE_URL",
    }.get(profile)
    dotenv_blocked_database_variables = {
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "AEROGUARD_LOCAL_DATABASE_URL",
    }
    if profile in {RuntimeProfile.CENTRAL.value, RuntimeProfile.LOCAL.value}:
        dotenv_blocked_database_variables.add("DATABASE_URL")

    if allowed_process_variable:
        for name in database_variables:
            if name != allowed_process_variable:
                os.environ.pop(name, None)

    for name, value in dotenv_values(path).items():
        if value is None or name in dotenv_blocked_database_variables:
            continue
        os.environ.setdefault(name, value)


def resolve_runtime_profile(
    environ: Mapping[str, str] | None = None,
) -> RuntimeProfile:
    values = os.environ if environ is None else environ
    configured = (values.get("AEROGUARD_RUNTIME_PROFILE") or "").strip().lower()
    if not configured:
        raise RuntimeError("AEROGUARD_RUNTIME_PROFILE must be set explicitly.")

    try:
        profile = RuntimeProfile(configured)
    except ValueError as exc:
        raise RuntimeError(
            "AEROGUARD_RUNTIME_PROFILE must be central or local."
        ) from exc

    if profile is RuntimeProfile.LEGACY:
        environment = (
            values.get("ENVIRONMENT")
            or values.get("APP_ENV")
            or values.get("ENV")
            or ""
        ).strip().lower()
        if environment in {"production", "prod"}:
            raise RuntimeError("The legacy runtime profile is disabled in production.")
        if values.get("AEROGUARD_ALLOW_LEGACY_PROFILE") != "1":
            raise RuntimeError(
                "The legacy runtime profile requires "
                "AEROGUARD_ALLOW_LEGACY_PROFILE=1."
            )

    return profile


def resolve_database_url(
    profile: RuntimeProfile,
    environ: Mapping[str, str] | None = None,
    *,
    protected_legacy_url: str | None = None,
) -> str:
    values = os.environ if environ is None else environ
    if profile is RuntimeProfile.LEGACY:
        key = "DATABASE_URL"
        database_url = (values.get(key) or "").strip()
        if not database_url:
            raise RuntimeError("DATABASE_URL must be configured for the legacy profile.")
        _validate_database_url(database_url, key)
        return database_url
    elif profile is RuntimeProfile.CENTRAL:
        key = "AEROGUARD_CENTRAL_DATABASE_URL"
        other_key = "AEROGUARD_LOCAL_DATABASE_URL"
    elif profile is RuntimeProfile.LOCAL:
        key = "AEROGUARD_LOCAL_DATABASE_URL"
        other_key = "AEROGUARD_CENTRAL_DATABASE_URL"
    else:
        raise RuntimeError("Unsupported runtime profile.")

    database_url = (values.get(key) or "").strip()
    if not database_url:
        raise RuntimeError(f"{key} must be configured for the {profile.value} profile.")

    profile_target = _database_target(database_url, key)
    other_url = (values.get(other_key) or "").strip()
    if other_url:
        other_target = _database_target(other_url, other_key)
        if profile_target == other_target:
            raise RuntimeError(
                "Central and Local database targets must be different."
            )
        raise RuntimeError(
            f"{profile.value} runtime has conflicting database configuration: "
            f"{other_key} must not be set."
        )

    legacy_url = protected_legacy_url or values.get("DATABASE_URL")
    if legacy_url and legacy_url.strip():
        legacy_target = _database_target_if_valid(legacy_url)
        if legacy_target is not None and profile_target == legacy_target:
            raise RuntimeError(
                f"{key} must not target the protected legacy database."
            )

    return database_url


def _validate_database_url(database_url: str, key: str) -> None:
    _database_target(database_url, key)


def _database_target_if_valid(database_url: str) -> tuple[str, ...] | None:
    try:
        return _database_target(database_url, "DATABASE_URL")
    except RuntimeError:
        return None


def _database_target(database_url: str, key: str) -> tuple[str, ...]:
    try:
        parsed = make_url(database_url)
        backend = parsed.get_backend_name().lower()
        if backend == "postgres":
            backend = "postgresql"
        if backend not in {"postgresql", "sqlite"}:
            raise RuntimeError(
                f"{key} must use a supported PostgreSQL or SQLite URL."
            )
        database = parsed.database or ""
        if backend == "sqlite":
            if database and database != ":memory:":
                database = os.path.normcase(os.path.abspath(database))
            return (backend, database)
        if not database:
            raise RuntimeError(f"{key} must include a PostgreSQL database name.")

        host = (parsed.host or "localhost").lower()
        port = parsed.port
        if port is None and backend in {"postgres", "postgresql"}:
            port = 5432
        return (backend, host, str(port or ""), database)
    except (ArgumentError, TypeError, ValueError):
        raise RuntimeError(
            f"{key} must be a valid SQLAlchemy database URL."
        ) from None
