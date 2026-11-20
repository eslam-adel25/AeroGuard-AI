import io
import ast
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.runtime_profile import RuntimeProfile
from app.migrations.profile_config import (
    configure_migration_context,
    resolve_migration_url,
)
from app.models.base import Base as LegacyBase
from app.models.central import CENTRAL_TABLES, CentralBase
from app.models.local import LocalBase


PROFILE_CONFIG = {
    RuntimeProfile.CENTRAL: (
        "alembic-central.ini",
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "AEROGUARD_LOCAL_DATABASE_URL",
        "alembic_version_central",
        CentralBase.metadata,
    ),
    RuntimeProfile.LOCAL: (
        "alembic-local.ini",
        "AEROGUARD_LOCAL_DATABASE_URL",
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "alembic_version_local",
        LocalBase.metadata,
    ),
}

EXPECTED_LOCAL_TABLES = {
    "system_settings",
    "cameras",
    "restricted_zones",
    "detections",
    "trackings",
    "ai_events",
    "reports",
    "user_settings",
    "activity_logs",
    "local_sessions",
    "local_identity_users",
    "local_customer_profiles",
    "local_feature_entitlements",
    "local_license_states",
    "local_revocation_events",
}


def _environment(profile, url, *, legacy_url=None, other_url=None):
    profile_key = PROFILE_CONFIG[profile][1]
    other_key = PROFILE_CONFIG[profile][2]
    values = {
        "AEROGUARD_RUNTIME_PROFILE": profile.value,
        profile_key: url,
    }
    if legacy_url is not None:
        values["DATABASE_URL"] = legacy_url
    if other_url is not None:
        values[other_key] = other_url
    return values


@pytest.mark.parametrize("profile", [RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL])
def test_migration_url_requires_explicit_matching_profile_and_url(profile):
    _, profile_key, _, _, _ = PROFILE_CONFIG[profile]
    with pytest.raises(RuntimeError, match=profile_key):
        resolve_migration_url(profile, {"AEROGUARD_RUNTIME_PROFILE": profile.value})

    url = f"postgresql://user:secret@localhost/{profile.value}"
    with pytest.raises(RuntimeError, match="AEROGUARD_RUNTIME_PROFILE"):
        resolve_migration_url(
            profile,
            {profile_key: url, "AEROGUARD_RUNTIME_PROFILE": "legacy"},
        )
    with pytest.raises(RuntimeError, match="AEROGUARD_RUNTIME_PROFILE"):
        resolve_migration_url(profile, {profile_key: url})

    with pytest.raises(RuntimeError, match=profile_key):
        resolve_migration_url(
            profile,
            {
                profile_key: url,
                "DATABASE_URL": url,
                "AEROGUARD_RUNTIME_PROFILE": profile.value,
            },
        )


@pytest.mark.parametrize("profile", [RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL])
def test_migration_url_rejects_malformed_and_other_profile_urls(profile):
    _, profile_key, other_key, _, _ = PROFILE_CONFIG[profile]
    malformed = _environment(profile, "postgresql://secret_user:secret_password@")
    with pytest.raises(RuntimeError, match=profile_key) as error:
        resolve_migration_url(profile, malformed)
    assert "secret_user" not in str(error.value)
    assert "secret_password" not in str(error.value)

    values = _environment(profile, f"sqlite:///{profile.value}.sqlite")
    values[other_key] = "sqlite:///other.sqlite"
    with pytest.raises(RuntimeError, match=other_key):
        resolve_migration_url(profile, values)

    values[other_key] = values[profile_key]
    with pytest.raises(RuntimeError, match="targets must be different"):
        resolve_migration_url(profile, values)


@pytest.mark.parametrize("profile", [RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL])
def test_migration_url_never_falls_back_to_legacy_or_ini_url(profile):
    config_name, profile_key, _, _, _ = PROFILE_CONFIG[profile]
    config = Config(str(ROOT / config_name))
    legacy_only = {
        "AEROGUARD_RUNTIME_PROFILE": profile.value,
        "DATABASE_URL": "sqlite:///legacy.sqlite",
    }
    with pytest.raises(RuntimeError, match=profile_key):
        resolve_migration_url(profile, legacy_only)

    config.set_main_option("sqlalchemy.url", "sqlite:///ini-default.sqlite")
    with pytest.raises(RuntimeError, match="explicit environment variable"):
        configure_migration_context(
            config,
            profile,
            _environment(profile, "sqlite:///profile.sqlite"),
        )


@pytest.mark.parametrize("profile", [RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL])
def test_migration_url_rejects_detectable_legacy_database_match(profile):
    _, profile_key, _, _, _ = PROFILE_CONFIG[profile]
    values = _environment(
        profile,
        "postgresql://user:secret@db.example.test:5432/shared",
        legacy_url="postgresql://another:password@db.example.test/shared",
    )
    with pytest.raises(RuntimeError, match=profile_key) as error:
        resolve_migration_url(profile, values)
    assert "secret" not in str(error.value)
    assert "password" not in str(error.value)


def test_migration_metadata_ownership_and_legacy_history_are_separate():
    assert set(CentralBase.metadata.tables) == set(CENTRAL_TABLES)
    assert set(LocalBase.metadata.tables) == EXPECTED_LOCAL_TABLES

    central_history = ROOT / "alembic_central" / "versions"
    local_history = ROOT / "alembic_local" / "versions"
    central_revisions = {
        path.stem.split("_", 1)[0]
        for path in central_history.glob("*.py")
        if path.name != "__init__.py"
    }
    assert central_revisions == {
        "bfd7afb97a2f",
        "c081fac4b37a",
        "f5d1a2c9b473",
        "a6d9e2f41730",
        "c7f1a9d2e4b6",
        "2a7f61c0d3b4",
        "c3e8f1a2b7d4",
        "e4b7c1d9a602",
    }
    assert len(list(local_history.glob("*.py"))) == 6
    signing_migration = (
        central_history / "f5d1a2c9b473_central_signing_key_registry.py"
    ).read_text(encoding="utf-8")
    assert 'revision: str = "f5d1a2c9b473"' in signing_migration
    assert 'down_revision: Union[str, None] = "c081fac4b37a"' in signing_migration
    desktop_migration = (
        central_history / "a6d9e2f41730_desktop_oauth_device_binding.py"
    ).read_text(encoding="utf-8")
    assert 'revision: str = "a6d9e2f41730"' in desktop_migration
    assert 'down_revision: Union[str, None] = "f5d1a2c9b473"' in desktop_migration
    assert "central_signing_keys" not in "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "alembic_local" / "versions").glob("*.py")
    )

    legacy_config = Config(str(ROOT / "alembic.ini"))
    assert Path(legacy_config.get_main_option("script_location")).name == "alembic"
    assert {
        path.name for path in (ROOT / "alembic" / "versions").glob("00[1-7]*.py")
    } == {
        "001_initial_schema.py",
        "002_prod_schema_baseline.py",
        "003_abandoned_bag_timeout.py",
        "004_customer_profiles.py",
        "005_restore_abandoned_bag_settings.py",
        "006_customer_tenant_membership.py",
        "007_owner_rejection_metadata.py",
    }
    assert set(LegacyBase.metadata.tables).isdisjoint(
        {"local_sessions", "local_identity_users", "local_customer_profiles"}
    )

    for metadata in (CentralBase.metadata, LocalBase.metadata):
        owned = set(metadata.tables)
        for table in metadata.tables.values():
            for constraint in table.foreign_key_constraints:
                assert {
                    element.target_fullname.split(".")[-2]
                    for element in constraint.elements
                } <= owned


@pytest.mark.parametrize("profile", [RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL])
def test_disposable_sqlite_baselines_upgrade_downgrade_and_isolate(
    profile, tmp_path, monkeypatch
):
    config_name, profile_key, other_key, version_table, metadata = PROFILE_CONFIG[profile]
    database_path = tmp_path / f"{profile.value}.sqlite3"
    url = "sqlite:///" + database_path.as_posix()
    monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", profile.value)
    monkeypatch.setenv(profile_key, url)
    monkeypatch.delenv(other_key, raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    config = Config(str(ROOT / config_name))
    command.upgrade(config, "head")
    command.upgrade(config, "head")

    engine = create_engine(url)
    try:
        actual = set(inspect(engine).get_table_names())
        assert actual == set(metadata.tables) | {version_table}
        assert set(metadata.tables) == (
            set(CENTRAL_TABLES)
            if profile is RuntimeProfile.CENTRAL
            else EXPECTED_LOCAL_TABLES
        )

        for table_name in metadata.tables:
            expected_table = metadata.tables[table_name]
            actual_columns = {
                column["name"]: column
                for column in inspect(engine).get_columns(table_name)
            }
            assert set(actual_columns) == set(expected_table.columns.keys())
            for column in expected_table.columns:
                actual_column = actual_columns[column.name]
                assert actual_column["nullable"] == column.nullable
                if column.server_default is not None:
                    assert actual_column["default"] is not None
            assert set(
                inspect(engine).get_pk_constraint(table_name)["constrained_columns"]
            ) == {column.name for column in expected_table.primary_key.columns}

            expected_checks = {
                constraint.name
                for constraint in expected_table.constraints
                if constraint.__class__.__name__ == "CheckConstraint"
            }
            actual_checks = {
                constraint["name"]
                for constraint in inspect(engine).get_check_constraints(table_name)
            }
            assert actual_checks == expected_checks
            expected_indexes = {
                (
                    index.name,
                    tuple(column.name for column in index.columns),
                    bool(index.unique),
                )
                for index in expected_table.indexes
            }
            actual_indexes = {
                (
                    index["name"],
                    tuple(index["column_names"]),
                    bool(index["unique"]),
                )
                for index in inspect(engine).get_indexes(table_name)
            }
            assert actual_indexes == expected_indexes

            expected_unique_constraints = {
                (
                    constraint.name,
                    tuple(column.name for column in constraint.columns),
                )
                for constraint in expected_table.constraints
                if constraint.__class__.__name__ == "UniqueConstraint"
            }
            actual_unique_constraints = {
                (constraint["name"], tuple(constraint["column_names"]))
                for constraint in inspect(engine).get_unique_constraints(table_name)
            }
            assert actual_unique_constraints == expected_unique_constraints

            for foreign_key in inspect(engine).get_foreign_keys(table_name):
                assert foreign_key["referred_table"] in metadata.tables

        if profile is RuntimeProfile.LOCAL:
            camera_fks = inspect(engine).get_foreign_keys("cameras")
            assert {
                foreign_key["referred_table"] for foreign_key in camera_fks
            } == {"local_identity_users", "local_customer_profiles"}
            assert "local_identity_users" in {
                foreign_key["referred_table"]
                for foreign_key in inspect(engine).get_foreign_keys("ai_events")
            }
            assert "local_identity_users" in {
                foreign_key["referred_table"]
                for foreign_key in inspect(engine).get_foreign_keys("reports")
            }
            for table_name in (
                "detections",
                "restricted_zones",
                "trackings",
                "ai_events",
            ):
                assert any(
                    foreign_key["referred_table"] == "cameras"
                    and foreign_key["constrained_columns"]
                    == ["camera_id", "customer_profile_id"]
                    and foreign_key["referred_columns"]
                    == ["camera_id", "customer_profile_id"]
                    for foreign_key in inspect(engine).get_foreign_keys(table_name)
                )
            assert any(
                foreign_key["referred_table"] == "trackings"
                and foreign_key["constrained_columns"]
                == ["track_id", "customer_profile_id"]
                for foreign_key in inspect(engine).get_foreign_keys("ai_events")
            )
    finally:
        engine.dispose()

    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        assert set(inspect(engine).get_table_names()) == set(metadata.tables) | {
            version_table
        }
    finally:
        engine.dispose()


@pytest.mark.parametrize("profile", [RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL])
def test_postgresql_offline_sql_compiles_without_connecting(profile, monkeypatch):
    config_name, profile_key, other_key, version_table, metadata = PROFILE_CONFIG[profile]
    url = f"postgresql://offline:offline@localhost/{profile.value}_offline"
    monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", profile.value)
    monkeypatch.setenv(profile_key, url)
    monkeypatch.delenv(other_key, raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    config = Config(str(ROOT / config_name))
    output = io.StringIO()
    config.output_buffer = output
    command.upgrade(config, "head", sql=True)
    generated = output.getvalue()

    assert f"CREATE TABLE {version_table}" in generated
    assert all(f"CREATE TABLE {table}" in generated for table in metadata.tables)
    assert "UUID" in generated
    if profile is RuntimeProfile.CENTRAL:
        assert "fk_users_customer_profile" in generated


def test_profile_configs_have_no_database_url_defaults():
    for config_name, *_ in PROFILE_CONFIG.values():
        config = Config(str(ROOT / config_name))
        assert config.get_main_option("sqlalchemy.url", "") == ""


def test_baseline_upgrades_are_schema_only():
    migration_paths = [
        ROOT / "alembic_central" / "versions" / "bfd7afb97a2f_central_schema_baseline.py",
        ROOT / "alembic_local" / "versions" / "47edb328c859_local_schema_baseline.py",
    ]
    for path in migration_paths:
        module = ast.parse(path.read_text(encoding="utf-8"))
        upgrade = next(
            node
            for node in module.body
            if isinstance(node, ast.FunctionDef) and node.name == "upgrade"
        )
        called_operations = {
            node.func.attr
            for node in ast.walk(upgrade)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "op"
        }
        assert not called_operations & {"drop_table", "execute", "bulk_insert"}


def test_profile_migrations_do_not_mutate_the_other_database(tmp_path, monkeypatch):
    profile_databases = {}
    for profile in (RuntimeProfile.CENTRAL, RuntimeProfile.LOCAL):
        _, profile_key, other_key, _, _ = PROFILE_CONFIG[profile]
        database_path = tmp_path / f"{profile.value}-isolation.sqlite3"
        url = "sqlite:///" + database_path.as_posix()
        monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", profile.value)
        monkeypatch.setenv(profile_key, url)
        monkeypatch.delenv(other_key, raising=False)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        command.upgrade(Config(str(ROOT / PROFILE_CONFIG[profile][0])), "head")
        profile_databases[profile] = url

        for existing_profile, existing_url in profile_databases.items():
            engine = create_engine(existing_url)
            try:
                tables = set(inspect(engine).get_table_names())
                _, _, _, version_table, metadata = PROFILE_CONFIG[existing_profile]
                assert tables == set(metadata.tables) | {version_table}
            finally:
                engine.dispose()
