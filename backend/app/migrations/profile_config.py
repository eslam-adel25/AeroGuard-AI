import os
from collections.abc import Mapping

from alembic.config import Config

from ..core.runtime_profile import RuntimeProfile, resolve_database_url


_PROFILE_SETTINGS = {
    RuntimeProfile.CENTRAL: (
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "alembic_version_central",
    ),
    RuntimeProfile.LOCAL: (
        "AEROGUARD_LOCAL_DATABASE_URL",
        "alembic_version_local",
    ),
}


def resolve_migration_url(
    profile: RuntimeProfile,
    environ: Mapping[str, str] | None = None,
) -> str:
    if profile not in _PROFILE_SETTINGS:
        raise RuntimeError("Only Central and Local migration profiles are supported.")

    values = os.environ if environ is None else environ
    configured_profile = (values.get("AEROGUARD_RUNTIME_PROFILE") or "").strip().lower()
    if configured_profile != profile.value:
        raise RuntimeError(
            f"AEROGUARD_RUNTIME_PROFILE must be {profile.value} for this migration."
        )

    return resolve_database_url(
        profile,
        environ=values,
        protected_legacy_url=values.get("DATABASE_URL"),
    )


def configure_migration_context(
    config: Config,
    profile: RuntimeProfile,
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    configured_url = config.get_main_option("sqlalchemy.url", "")
    if configured_url.strip():
        raise RuntimeError(
            "Profile migration URLs must come from their explicit environment variable."
        )

    url = resolve_migration_url(profile, environ)
    _, version_table = _PROFILE_SETTINGS[profile]
    return url, version_table
