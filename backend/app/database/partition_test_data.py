from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from sqlalchemy import MetaData, Table, create_engine, func, select, text, update
from sqlalchemy.engine import Engine, URL

from ..models.central import CentralBase
from ..models.local import LocalBase


CENTRAL_DATABASE = "aeroguard_central_test"
LOCAL_DATABASE_PREFIX = "aeroguard_local_test_"
EXPECTED_SOURCE_DATABASE = "aeroguard_db"
EXPECTED_SOURCE_REVISION = "005_restore_abandoned_bag"
SOURCE_TABLES = (
    "roles",
    "users",
    "customer_profiles",
    "customer_feature_permissions",
    "email_verifications",
    "refresh_tokens",
    "activity_logs",
    "system_settings",
    "cameras",
    "restricted_zones",
    "detections",
    "trackings",
    "ai_events",
    "reports",
    "user_settings",
)
CENTRAL_SOURCE_TABLES = (
    "roles",
    "users",
    "customer_profiles",
    "customer_feature_permissions",
    "email_verifications",
    "refresh_tokens",
    "activity_logs",
)
LOCAL_SOURCE_TABLES = (
    "system_settings",
    "cameras",
    "restricted_zones",
    "detections",
    "trackings",
    "ai_events",
    "reports",
    "user_settings",
    "activity_logs",
)
LOCAL_TABLES = (
    "local_customer_profiles",
    "local_identity_users",
    "local_feature_entitlements",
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
)
CENTRAL_TABLE_ORDER = (
    "roles",
    "users",
    "customer_profiles",
    "customer_feature_permissions",
    "email_verifications",
    "refresh_tokens",
    "activity_logs",
)
LOCAL_TABLE_ORDER = LOCAL_TABLES
SCHEMA_TARGETS = {
    "roles": ("roles",),
    "users": ("users",),
    "customer_profiles": ("customer_profiles",),
    "customer_feature_permissions": ("customer_feature_permissions",),
    "email_verifications": ("email_verifications",),
    "refresh_tokens": ("refresh_tokens", "local_sessions"),
    "activity_logs": ("activity_logs",),
    "system_settings": ("system_settings",),
    "cameras": ("cameras",),
    "restricted_zones": ("restricted_zones",),
    "detections": ("detections",),
    "trackings": ("trackings",),
    "ai_events": ("ai_events",),
    "reports": ("reports",),
    "user_settings": ("user_settings",),
}
PROFILE_COMPATIBILITY_COLUMNS = {
    "rejection_message",
    "rejected_at",
    "rejected_by_user_id",
}
EXCLUDED_SECRET_TABLES = {"email_verifications", "refresh_tokens"}
MANIFEST_NAMES = (
    "customer_to_target.json",
    "table_validation.json",
    "quarantine.json",
    "media_manifest.json",
)


def _key(value: Any) -> str:
    return str(value) if value is not None else ""


def _normalize_account_status(value: Any) -> str | None:
    normalized = str(value or "").strip().upper()
    return normalized if normalized in {"PENDING", "ACTIVE", "INACTIVE"} else None


def _profile_candidates(
    user_id: Any,
    users_by_id: Mapping[str, Mapping[str, Any]],
    profiles_by_owner: Mapping[str, Sequence[Mapping[str, Any]]],
) -> set[str]:
    candidates = {_key(p["customer_profile_id"]) for p in profiles_by_owner.get(_key(user_id), ())}
    user = users_by_id.get(_key(user_id))
    if user and user.get("customer_profile_id") is not None:
        candidates.add(_key(user["customer_profile_id"]))
    return candidates


def _resolve_tenant(
    explicit_profile_id: Any,
    user_id: Any,
    users_by_id: Mapping[str, Mapping[str, Any]],
    profiles_by_owner: Mapping[str, Sequence[Mapping[str, Any]]],
) -> tuple[str | None, str]:
    candidates = _profile_candidates(user_id, users_by_id, profiles_by_owner)
    explicit = _key(explicit_profile_id)
    if explicit:
        if explicit in candidates:
            return explicit, "explicit-profile-owner-match"
        return None, "explicit-profile-does-not-match-owner"
    if len(candidates) == 1:
        return next(iter(candidates)), "unique-owner-profile-inference"
    if not candidates:
        return None, "no-owner-profile"
    return None, "multiple-owner-profiles"


def _quarantine(
    entries: list[dict[str, Any]],
    table: str,
    row: Mapping[str, Any],
    reason: str,
    id_column: str,
) -> None:
    entries.append(
        {
            "table": table,
            "record_id": _key(row.get(id_column)),
            "reason": reason,
        }
    )


def build_partition_plan(
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
    source_counts: Mapping[str, int],
    feature_keys: Sequence[str] | None = None,
) -> dict[str, Any]:
    users_by_id = {_key(row["user_id"]): row for row in rows["users"]}
    roles_by_id = {_key(row["role_id"]): row for row in rows["roles"]}
    profiles = list(rows["customer_profiles"])
    profiles_by_id = {_key(row["customer_profile_id"]): row for row in profiles}
    profiles_by_owner: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for profile in profiles:
        profiles_by_owner[_key(profile["user_id"])].append(profile)

    quarantine: list[dict[str, Any]] = []
    camera_profiles: dict[str, str] = {}
    camera_rows: dict[str, Mapping[str, Any]] = {}
    camera_classifications: list[dict[str, Any]] = []
    local_profile_ids: set[str] = set()

    for camera in rows["cameras"]:
        camera_id = _key(camera["camera_id"])
        owner_id = _key(camera["owner_id"])
        resolved, classification = _resolve_tenant(
            camera.get("customer_profile_id"),
            owner_id,
            users_by_id,
            profiles_by_owner,
        )
        user = users_by_id.get(owner_id)
        role = roles_by_id.get(_key(user["role_id"])) if user else None
        profile = profiles_by_id.get(resolved or "")
        status = _normalize_account_status(user.get("status")) if user else None
        profile_status = _normalize_account_status(profile.get("account_status")) if profile else None

        if not user:
            classification = "camera-owner-not-found"
            resolved = None
        elif not role or role.get("role_name") not in {"Admin", "Administrator", "Officer"}:
            classification = "camera-owner-role-not-projectable"
            resolved = None
        elif not profile or profile_status is None:
            classification = "camera-profile-not-projectable"
            resolved = None
        elif status is None:
            classification = "camera-owner-status-not-projectable"
            resolved = None

        camera_classifications.append(
            {
                "camera_id": camera_id,
                "owner_id": owner_id,
                "source_profile_id": _key(camera.get("customer_profile_id")) or None,
                "resolved_profile_id": resolved,
                "classification": classification,
            }
        )
        if resolved is None:
            _quarantine(quarantine, "cameras", camera, classification, "camera_id")
            continue
        camera_profiles[camera_id] = resolved
        camera_rows[camera_id] = camera
        local_profile_ids.add(resolved)

    local_rows: dict[str, dict[str, list[dict[str, Any]]]] = {
        profile_id: {name: [] for name in LOCAL_TABLES}
        for profile_id in sorted(local_profile_ids)
    }
    projected_user_ids: dict[str, set[str]] = {
        profile_id: set() for profile_id in local_profile_ids
    }
    profile_owner_ids: dict[str, str] = {}
    for profile_id in sorted(local_profile_ids):
        profile = profiles_by_id[profile_id]
        user_id = _key(profile["user_id"])
        user = users_by_id[user_id]
        role = roles_by_id[_key(user["role_id"])]["role_name"]
        account_status = _normalize_account_status(user.get("status"))
        profile_status = _normalize_account_status(profile.get("account_status"))
        if account_status is None or profile_status is None:
            raise ValueError(f"Profile {profile_id} has an unsupported account status.")
        if role not in {"Admin", "Administrator", "Officer"}:
            raise ValueError(f"Profile {profile_id} has an unsupported Local role.")
        profile_owner_ids[profile_id] = user_id
        projected_user_ids[profile_id].add(user_id)
        local_rows[profile_id]["local_customer_profiles"].append(
            {
                "customer_profile_id": profile["customer_profile_id"],
                "workflow_status": profile["workflow_status"],
                "account_status": profile_status,
                "max_camera_count": profile["max_camera_count"],
                "entitlement_version": 1,
                "entitlement_updated_at": profile.get("updated_at"),
                "entitlement_expires_at": None,
            }
        )
        local_rows[profile_id]["local_identity_users"].append(
            {
                "user_id": user["user_id"],
                "customer_profile_id": profile["customer_profile_id"],
                "local_role": role,
                "account_status": account_status,
                "is_verified": bool(user["is_verified"]),
                "created_at": user.get("created_at"),
                "updated_at": user.get("updated_at"),
            }
        )

    permissions: dict[str, dict[str, Mapping[str, Any]]] = defaultdict(dict)
    for permission in rows["customer_feature_permissions"]:
        permissions[_key(permission["customer_profile_id"])][_key(permission["feature_key"])] = permission
    if feature_keys is None:
        from ..core.customer_features import FEATURE_KEYS

        known_features = set(FEATURE_KEYS)
    else:
        known_features = set(feature_keys)
    for profile_id in sorted(local_profile_ids):
        profile = profiles_by_id[profile_id]
        unknown = set(permissions[profile_id]) - known_features
        if unknown:
            raise ValueError(
                f"Profile {profile_id} has feature permissions unsupported by Local."
            )
        all_features = bool(profile["all_features"])
        for feature_key in sorted(known_features):
            permission = permissions[profile_id].get(feature_key)
            allowed = all_features or bool(permission and permission["is_allowed"])
            local_rows[profile_id]["local_feature_entitlements"].append(
                {
                    "customer_profile_id": profile["customer_profile_id"],
                    "feature_key": feature_key,
                    "is_allowed": allowed,
                    "updated_at": (
                        permission.get("updated_at")
                        if permission
                        else profile.get("updated_at")
                    ),
                }
            )

    for camera in rows["cameras"]:
        camera_id = _key(camera["camera_id"])
        profile_id = camera_profiles.get(camera_id)
        if profile_id is None:
            continue
        mapped = dict(camera)
        mapped["customer_profile_id"] = profiles_by_id[profile_id]["customer_profile_id"]
        local_rows[profile_id]["cameras"].append(mapped)

    track_profiles: dict[str, str] = {}
    for table_name, id_column in (
        ("restricted_zones", "zone_id"),
        ("detections", "detection_id"),
        ("trackings", "track_id"),
        ("ai_events", "event_id"),
    ):
        for row in rows[table_name]:
            camera_id = _key(row.get("camera_id"))
            profile_id = camera_profiles.get(camera_id)
            camera = camera_rows.get(camera_id)
            if profile_id is None or camera is None:
                _quarantine(
                    quarantine,
                    table_name,
                    row,
                    "camera-owner-is-ambiguous-or-unmapped",
                    id_column,
                )
                continue
            owner_id = _key(camera["owner_id"])
            if row.get("owner_id") is not None and _key(row["owner_id"]) != owner_id:
                _quarantine(quarantine, table_name, row, "child-owner-conflicts-with-camera", id_column)
                continue
            if row.get("detected_by") is not None and _key(row["detected_by"]) != owner_id:
                _quarantine(quarantine, table_name, row, "event-creator-conflicts-with-camera", id_column)
                continue
            explicit_profile = row.get("customer_profile_id")
            if explicit_profile is not None and _key(explicit_profile) != profile_id:
                _quarantine(quarantine, table_name, row, "child-profile-conflicts-with-camera", id_column)
                continue
            if table_name == "ai_events" and row.get("track_id") is not None:
                if _key(row["track_id"]) not in track_profiles:
                    _quarantine(quarantine, table_name, row, "event-track-is-not-in-local-projection", id_column)
                    continue
                if track_profiles[_key(row["track_id"])] != profile_id:
                    _quarantine(quarantine, table_name, row, "event-track-profile-conflicts-with-camera", id_column)
                    continue
            mapped = dict(row)
            mapped["customer_profile_id"] = profiles_by_id[profile_id]["customer_profile_id"]
            local_rows[profile_id][table_name].append(mapped)
            if table_name == "trackings":
                track_profiles[_key(row["track_id"])] = profile_id

    for table_name, id_column in (("reports", "report_id"), ("user_settings", "settings_id")):
        for row in rows[table_name]:
            owner_id = _key(row.get("owner_id"))
            resolved, reason = _resolve_tenant(
                row.get("customer_profile_id"),
                owner_id,
                users_by_id,
                profiles_by_owner,
            )
            if resolved is None:
                _quarantine(quarantine, table_name, row, reason, id_column)
                continue
            if table_name == "reports":
                generated_by = _key(row.get("generated_by"))
                if generated_by != owner_id:
                    _quarantine(
                        quarantine,
                        table_name,
                        row,
                        "report-generator-is-not-the-owner",
                        id_column,
                    )
                    continue
            if (
                resolved not in local_rows
                or owner_id not in projected_user_ids.get(resolved, set())
            ):
                _quarantine(
                    quarantine,
                    table_name,
                    row,
                    "customer-has-no-local-target-or-projected-owner",
                    id_column,
                )
                continue
            mapped = dict(row)
            mapped["customer_profile_id"] = profiles_by_id[resolved]["customer_profile_id"]
            local_rows[resolved][table_name].append(mapped)

    for row in rows["system_settings"]:
        _quarantine(
            quarantine,
            "system_settings",
            row,
            "global-settings-have-no-unambiguous-customer-owner",
            "id",
        )

    central_rows = {
        name: [dict(row) for row in rows[name]]
        for name in CENTRAL_SOURCE_TABLES
        if name not in EXCLUDED_SECRET_TABLES
    }
    central_rows["email_verifications"] = []
    central_rows["refresh_tokens"] = []
    for profile in central_rows["customer_profiles"]:
        for column in PROFILE_COMPATIBILITY_COLUMNS:
            profile[column] = None

    return {
        "central_rows": central_rows,
        "local_rows": local_rows,
        "local_profile_ids": sorted(local_profile_ids),
        "profile_owner_ids": profile_owner_ids,
        "camera_classifications": camera_classifications,
        "quarantine": quarantine,
        "source_counts": dict(source_counts),
        "camera_profiles": camera_profiles,
    }


def _row_id_hash(rows: Sequence[Mapping[str, Any]], primary_key: Sequence[str]) -> str:
    values = sorted(
        "|".join(_key(row.get(column)) for column in primary_key)
        for row in rows
    )
    return hashlib.sha256("\n".join(values).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_local_media(
    plan: dict[str, Any],
    media_directory: Path,
    source_root: Path,
    project_root: Path,
) -> list[dict[str, Any]]:
    target_root = media_directory.resolve()
    if target_root == project_root or target_root.is_relative_to(project_root):
        raise ValueError("The Local media destination must be outside the repository.")
    if target_root == source_root or target_root.is_relative_to(source_root):
        raise ValueError("The Local media destination must not overlap source media.")
    if target_root.exists():
        raise FileExistsError("The Local media destination already exists; refusing overwrite.")
    media_directory.mkdir(parents=True, exist_ok=False)

    media_manifest: list[dict[str, Any]] = []
    profile_dirs = {
        profile_id: profile_id.replace("-", "")[-8:]
        for profile_id in plan["local_profile_ids"]
    }
    invalid_events: set[tuple[str, str]] = set()
    copies: dict[tuple[str, str], dict[str, Any]] = {}

    for profile_id, tables in plan["local_rows"].items():
        for event in tables["ai_events"]:
            raw_path = event.get("screenshot_path")
            if not raw_path:
                continue
            event_id = _key(event["event_id"])
            source_path = Path(str(raw_path))
            try:
                if not source_path.is_absolute() or source_path.is_symlink():
                    raise ValueError("media path is not a trusted absolute file path")
                resolved_source = source_path.resolve(strict=True)
                if not resolved_source.is_relative_to(source_root):
                    raise ValueError("media path is outside the configured source media root")
                if not resolved_source.is_file():
                    raise ValueError("media path is not a regular file")
                relative_source = resolved_source.relative_to(project_root).as_posix()
                content_hash = _file_sha256(resolved_source)
            except (OSError, RuntimeError, ValueError):
                invalid_events.add((profile_id, event_id))
                _quarantine(
                    plan["quarantine"],
                    "ai_events",
                    event,
                    "screenshot-path-is-missing-or-outside-approved-media-root",
                    "event_id",
                )
                continue

            key = (profile_id, str(resolved_source))
            media = copies.get(key)
            if media is None:
                suffix = resolved_source.suffix.lower() or ".bin"
                relative_target = Path(profile_dirs[profile_id]) / "ai_events" / f"{content_hash}{suffix}"
                target_path = target_root / relative_target
                target_path.parent.mkdir(parents=True, exist_ok=True)
                if target_path.exists():
                    if _file_sha256(target_path) != content_hash:
                        raise FileExistsError(
                            "A Local media destination exists with unexpected content."
                        )
                else:
                    shutil.copyfile(resolved_source, target_path)
                if _file_sha256(target_path) != content_hash:
                    raise IOError("Copied Local media failed SHA-256 verification.")
                media = {
                    "source_path": relative_source,
                    "target_path": relative_target.as_posix(),
                    "sha256": content_hash,
                    "size_bytes": target_path.stat().st_size,
                    "event_ids": [],
                    "absolute_target_path": str(target_path),
                }
                copies[key] = media
            media["event_ids"].append(event_id)
            event["screenshot_path"] = media["absolute_target_path"]

    for profile_id, event_id in invalid_events:
        plan["local_rows"][profile_id]["ai_events"] = [
            row
            for row in plan["local_rows"][profile_id]["ai_events"]
            if _key(row["event_id"]) != event_id
        ]
    for item in copies.values():
        media_manifest.append(
            {
                "source_path": item["source_path"],
                "target_path": item["target_path"],
                "sha256": item["sha256"],
                "size_bytes": item["size_bytes"],
                "event_ids": sorted(item["event_ids"]),
            }
        )
    return sorted(media_manifest, key=lambda item: item["target_path"])


def _media_document(
    media_manifest: Sequence[Mapping[str, Any]],
    media_directory: Path,
) -> dict[str, Any]:
    target_files: dict[str, tuple[str, int]] = {}
    for item in media_manifest:
        target_path = str(item["target_path"])
        details = (str(item["sha256"]), int(item["size_bytes"]))
        existing = target_files.setdefault(target_path, details)
        if existing != details:
            raise ValueError("A deduplicated media target has inconsistent metadata.")
    source_bytes = sum(int(item["size_bytes"]) for item in media_manifest)
    return {
        "destination_directory": str(media_directory.resolve()),
        "source_path_count": len(media_manifest),
        "file_count": len(target_files),
        "deduplicated_source_path_count": len(media_manifest) - len(target_files),
        "event_reference_count": sum(len(item["event_ids"]) for item in media_manifest),
        "source_bytes_before_deduplication": source_bytes,
        "total_bytes": sum(size for _, size in target_files.values()),
        "files": list(media_manifest),
    }


def _schema_columns(
    source_tables: Mapping[str, Table],
    target_metadata: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    report: dict[str, dict[str, Any]] = {}
    for source_name, target_names in SCHEMA_TARGETS.items():
        source_columns = set(source_tables[source_name].columns.keys())
        for target_name in target_names:
            target = target_metadata[target_name]
            target_columns = set(target.columns.keys())
            source_only = sorted(source_columns - target_columns)
            target_only = sorted(target_columns - source_columns)
            allowed_target_only = (
                PROFILE_COMPATIBILITY_COLUMNS
                if source_name == "customer_profiles" and target_name == "customer_profiles"
                else set()
            )
            if source_only or set(target_only) != allowed_target_only:
                raise ValueError(
                    f"Unapproved source/target schema difference for "
                    f"{source_name} -> {target_name}."
                )
            if any(not target.c[column].nullable for column in target_only):
                raise ValueError(
                    f"Target-only compatibility columns for {target_name} must be nullable."
                )
            report[f"{source_name}->{target_name}"] = {
                "source_only_columns": source_only,
                "target_only_columns": target_only,
                "target_only_values": {column: None for column in target_only},
            }
    return report


def _assert_manifests_absent(directory: Path) -> None:
    existing = [name for name in MANIFEST_NAMES if (directory / name).exists()]
    if existing:
        raise FileExistsError(
            "One or more partition manifests already exist; refusing to overwrite."
        )


def _insert_rows(
    engine: Engine,
    metadata: Mapping[str, Any],
    rows_by_table: Mapping[str, Sequence[Mapping[str, Any]]],
    table_order: Sequence[str],
) -> None:
    with engine.begin() as connection:
        for table_name in table_order:
            rows = list(rows_by_table.get(table_name, ()))
            if rows:
                if table_order == CENTRAL_TABLE_ORDER and table_name == "users":
                    rows = [
                        {**row, "customer_profile_id": None}
                        for row in rows
                    ]
                connection.execute(metadata[table_name].insert(), rows)
        if table_order == CENTRAL_TABLE_ORDER:
            users = list(rows_by_table.get("users", ()))
            for user in users:
                if user.get("customer_profile_id") is not None:
                    connection.execute(
                        update(metadata["users"])
                        .where(metadata["users"].c.user_id == user["user_id"])
                        .values(customer_profile_id=user["customer_profile_id"])
                    )


def _expected_id_hash(rows: Sequence[Mapping[str, Any]], table) -> str:
    primary_key = [column.name for column in table.primary_key.columns]
    return _row_id_hash(rows, primary_key)


def _validate_target_tables(
    engine: Engine,
    metadata: Mapping[str, Any],
    expected: Mapping[str, Sequence[Mapping[str, Any]]],
    table_names: Sequence[str],
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    with engine.connect() as connection:
        for table_name in table_names:
            table = metadata[table_name]
            primary_key = list(table.primary_key.columns)
            actual_rows = [
                dict(row._mapping)
                for row in connection.execute(select(*primary_key))
            ]
            expected_rows = list(expected.get(table_name, ()))
            target_hash = _row_id_hash(actual_rows, [column.name for column in primary_key])
            expected_hash = _expected_id_hash(expected_rows, table)
            if len(actual_rows) != len(expected_rows) or target_hash != expected_hash:
                raise RuntimeError(f"ID validation failed for target table {table_name}.")
            results[table_name] = {
                "source_or_projected_count": len(expected_rows),
                "target_count": len(actual_rows),
                "expected_id_sha256": expected_hash,
                "target_id_sha256": target_hash,
                "id_sets_match": True,
            }
    return results


def _source_snapshot(engine: Engine) -> tuple[dict[str, Any], dict[str, Any], dict[str, int]]:
    rows: dict[str, list[dict[str, Any]]] = {}
    counts: dict[str, int] = {}
    source_tables: dict[str, Table] = {}
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            connection.exec_driver_sql("SET LOCAL statement_timeout = '60000ms'")
            source_database = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()
            revision_rows = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all()
            if source_database != EXPECTED_SOURCE_DATABASE:
                raise ValueError("The configured source is not the expected Legacy development database.")
            if revision_rows != [EXPECTED_SOURCE_REVISION]:
                raise ValueError("The Legacy source revision does not match the reviewed partition plan.")
            metadata = MetaData()
            metadata.reflect(
                bind=connection,
                schema="public",
                only=list(SOURCE_TABLES),
            )
            source_tables = {name: metadata.tables[f"public.{name}"] for name in SOURCE_TABLES}
            target_metadata = {**CentralBase.metadata.tables, **LocalBase.metadata.tables}
            schema_report = _schema_columns(source_tables, target_metadata)
            for table_name, table in source_tables.items():
                if table_name in EXCLUDED_SECRET_TABLES:
                    counts[table_name] = int(
                        connection.execute(
                            select(func.count()).select_from(table)
                        ).scalar_one()
                    )
                    rows[table_name] = []
                    continue
                data = [
                    dict(row._mapping)
                    for row in connection.execute(select(table))
                ]
                rows[table_name] = data
                counts[table_name] = len(data)
            createdb = connection.execute(
                text("SELECT rolcreatedb FROM pg_roles WHERE rolname = current_user")
            ).scalar_one()
            if not createdb:
                raise PermissionError("The source PostgreSQL role cannot create isolated test databases.")
        finally:
            transaction.rollback()
    return (
        {
            "database": source_database,
            "revision": revision_rows[0],
            "role_can_create_database": bool(createdb),
            "schema": schema_report,
        },
        rows,
        counts,
    )


def _assert_targets_absent(engine: Engine, names: Sequence[str]) -> None:
    with engine.connect() as connection:
        existing = connection.execute(
            text("SELECT datname FROM pg_database WHERE datname = ANY(:names)"),
            {"names": list(names)},
        ).scalars().all()
    if existing:
        raise FileExistsError(
            "One or more requested target databases already exist; refusing to overwrite."
        )


def _verify_backup(backup_path: Path, expected_sha256: str) -> dict[str, Any]:
    resolved = backup_path.resolve(strict=True)
    actual_sha256 = _file_sha256(resolved)
    if actual_sha256.lower() != expected_sha256.lower():
        raise ValueError("The supplied backup checksum does not match the verified source backup.")
    restore_program = shutil.which("pg_restore")
    if restore_program is None:
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL" / "17" / "bin" / "pg_restore.exe"
        if candidate.is_file():
            restore_program = str(candidate)
    if restore_program is None:
        raise FileNotFoundError("pg_restore is required to verify the source backup archive.")
    result = subprocess.run(
        [restore_program, "--list", str(resolved)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError("pg_restore could not read the supplied source backup archive.")
    return {
        "path": str(resolved),
        "sha256": actual_sha256,
        "size_bytes": resolved.stat().st_size,
        "archive_list_verified": True,
    }


def _run_migration(profile: str, url: URL, repository_root: Path) -> None:
    env = os.environ.copy()
    env["AEROGUARD_RUNTIME_PROFILE"] = profile
    env.pop("DATABASE_URL", None)
    if profile == "central":
        env["AEROGUARD_CENTRAL_DATABASE_URL"] = url.render_as_string(hide_password=False)
        env.pop("AEROGUARD_LOCAL_DATABASE_URL", None)
        config_name = "alembic-central.ini"
    else:
        env["AEROGUARD_LOCAL_DATABASE_URL"] = url.render_as_string(hide_password=False)
        env.pop("AEROGUARD_CENTRAL_DATABASE_URL", None)
        config_name = "alembic-local.ini"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            config_name,
            "upgrade",
            "head",
        ],
        cwd=repository_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        output = f"{result.stdout}\n{result.stderr}"
        output = re.sub(
            r"(?i)postgres(?:ql)?(?:\+\w+)?://\S+",
            "<redacted database URL>",
            output,
        )
        raise RuntimeError(
            f"{profile.title()} Alembic baseline failed with exit code "
            f"{result.returncode}: {output[-4000:]}"
        )


def _create_database(admin_url: URL, name: str) -> None:
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError("Refusing to create a database with an unsafe identifier.")
    admin_engine = create_engine(admin_url)
    try:
        with admin_engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            existing = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": name},
            ).scalar()
            if existing:
                raise FileExistsError(
                    f"Target database {name} already exists; refusing to overwrite."
                )
            identifier = connection.dialect.identifier_preparer.quote(name)
            connection.exec_driver_sql(f"CREATE DATABASE {identifier}")
    finally:
        admin_engine.dispose()


def _assert_target_empty(engine: Engine, metadata: Mapping[str, Any], names: Sequence[str]) -> None:
    with engine.connect() as connection:
        for name in names:
            count = connection.execute(
                select(func.count()).select_from(metadata[name])
            ).scalar_one()
            if count:
                raise RuntimeError(
                    f"Target table {name} is not empty after baseline migration."
                )


def _write_manifest(directory: Path, name: str, content: Mapping[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / name
    if destination.exists():
        raise FileExistsError(
            f"Manifest {destination.name} already exists; refusing to overwrite."
        )
    destination.write_text(
        json.dumps(content, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def run_partition(
    source_engine: Engine,
    *,
    backup_path: Path,
    backup_sha256: str,
    media_directory: Path,
    manifest_directory: Path,
    repository_root: Path,
) -> dict[str, Any]:
    backup = _verify_backup(backup_path, backup_sha256)
    source, source_rows, source_counts = _source_snapshot(source_engine)
    plan = build_partition_plan(source_rows, source_counts)
    local_names = {
        profile_id: LOCAL_DATABASE_PREFIX + profile_id.replace("-", "")[-8:]
        for profile_id in plan["local_profile_ids"]
    }
    if len(set(local_names.values())) != len(local_names):
        raise ValueError("Customer profile suffix collision prevents safe Local database naming.")
    target_names = [CENTRAL_DATABASE, *local_names.values()]
    if source_engine.url.database in target_names:
        raise ValueError("A target database name collides with the protected Legacy source.")
    _assert_targets_absent(source_engine, target_names)
    _assert_manifests_absent(manifest_directory)

    source_media_root = (repository_root / "backend" / "uploads" / "ai_events").resolve(strict=True)
    media_manifest = _copy_local_media(
        plan,
        media_directory,
        source_media_root,
        repository_root.resolve(),
    )

    admin_url = source_engine.url.set(database="postgres")
    central_url = source_engine.url.set(database=CENTRAL_DATABASE)
    _create_database(admin_url, CENTRAL_DATABASE)
    _run_migration("central", central_url, repository_root)
    central_engine = create_engine(central_url)
    try:
        _assert_target_empty(
            central_engine,
            CentralBase.metadata.tables,
            tuple(CentralBase.metadata.tables),
        )
        _insert_rows(
            central_engine,
            CentralBase.metadata.tables,
            plan["central_rows"],
            CENTRAL_TABLE_ORDER,
        )
        central_validation = _validate_target_tables(
            central_engine,
            CentralBase.metadata.tables,
            plan["central_rows"],
            tuple(CentralBase.metadata.tables),
        )
    finally:
        central_engine.dispose()

    local_validation: dict[str, Any] = {}
    for profile_id, database_name in local_names.items():
        local_url = source_engine.url.set(database=database_name)
        _create_database(admin_url, database_name)
        _run_migration("local", local_url, repository_root)
        local_engine = create_engine(local_url)
        try:
            _assert_target_empty(
                local_engine,
                LocalBase.metadata.tables,
                LOCAL_TABLE_ORDER,
            )
            _insert_rows(
                local_engine,
                LocalBase.metadata.tables,
                plan["local_rows"][profile_id],
                LOCAL_TABLE_ORDER,
            )
            local_validation[profile_id] = _validate_target_tables(
                local_engine,
                LocalBase.metadata.tables,
                plan["local_rows"][profile_id],
                LOCAL_TABLE_ORDER,
            )
        finally:
            local_engine.dispose()

    post_source, _, post_counts = _source_snapshot(source_engine)
    if post_source["revision"] != source["revision"] or post_counts != source_counts:
        raise RuntimeError("Legacy source revision or row counts changed during partitioning.")

    profiles_by_id = {
        _key(row["customer_profile_id"]): row
        for row in source_rows["customer_profiles"]
    }
    customer_manifest = {
        "source_database": source["database"],
        "source_revision": source["revision"],
        "source_backup": backup,
        "central_target": CENTRAL_DATABASE,
        "local_targets": [
            {
                "customer_profile_id": profile_id,
                "database": database_name,
                "camera_count": sum(
                    1 for value in plan["camera_profiles"].values() if value == profile_id
                ),
                "identity_user_ids": [plan["profile_owner_ids"][profile_id]],
                "workflow_status": profiles_by_id[profile_id]["workflow_status"],
                "account_status": profiles_by_id[profile_id]["account_status"],
                "all_features": bool(profiles_by_id[profile_id]["all_features"]),
            }
            for profile_id, database_name in local_names.items()
        ],
        "customer_profiles_without_local_target": [
            {
                "customer_profile_id": profile_id,
                "database": None,
                "reason": "No camera with an unambiguous owner-to-profile mapping.",
            }
            for profile_id in sorted(set(profiles_by_id) - set(local_names))
        ],
        "camera_ownership": plan["camera_classifications"],
    }
    table_manifest = {
        "source_schema_differences": source["schema"],
        "source_counts": source_counts,
        "central": {
            "database": CENTRAL_DATABASE,
            "tables": central_validation,
            "excluded_secret_rows": {
                name: source_counts[name] for name in sorted(EXCLUDED_SECRET_TABLES)
            },
        },
        "local": {
            profile_id: {
                "database": local_names[profile_id],
                "tables": local_validation[profile_id],
            }
            for profile_id in local_names
        },
        "post_copy_source_counts_match": True,
        "source_read_only": True,
    }
    quarantine_manifest = {
        "records": plan["quarantine"],
        "counts_by_table": {
            name: sum(1 for item in plan["quarantine"] if item["table"] == name)
            for name in sorted({item["table"] for item in plan["quarantine"]})
        },
        "total": len(plan["quarantine"]),
    }
    media_document = _media_document(media_manifest, media_directory)
    for name, content in (
        ("customer_to_target.json", customer_manifest),
        ("table_validation.json", table_manifest),
        ("quarantine.json", quarantine_manifest),
        ("media_manifest.json", media_document),
    ):
        _write_manifest(manifest_directory, name, content)

    return {
        "central_database": CENTRAL_DATABASE,
        "local_databases": list(local_names.values()),
        "source_counts_unchanged": True,
        "quarantined_records": len(plan["quarantine"]),
        "media_files_copied": media_document["file_count"],
        "media_source_paths": media_document["source_path_count"],
        "manifests": list(MANIFEST_NAMES),
    }


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Safely partition a verified Legacy development database into test databases."
    )
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument("--backup-sha256", required=True)
    parser.add_argument("--media-dir", required=True, type=Path)
    parser.add_argument(
        "--manifest-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "partition_manifests",
    )
    parser.add_argument("--apply", action="store_true")
    return parser.parse_args()


def main() -> None:
    arguments = _arguments()
    if (os.getenv("AEROGUARD_RUNTIME_PROFILE") or "").strip().lower() != "legacy":
        raise RuntimeError("Set AEROGUARD_RUNTIME_PROFILE=legacy for the source read-only phase.")
    if os.getenv("AEROGUARD_ALLOW_LEGACY_PROFILE") != "1":
        raise RuntimeError("Set AEROGUARD_ALLOW_LEGACY_PROFILE=1 for the protected source profile.")

    from .session import engine as source_engine

    if source_engine is None:
        raise RuntimeError("DATABASE_URL is required for the Legacy source database.")
    if not arguments.apply:
        backup = _verify_backup(arguments.backup, arguments.backup_sha256)
        source, rows, counts = _source_snapshot(source_engine)
        plan = build_partition_plan(rows, counts)
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "source_database": source["database"],
                    "source_revision": source["revision"],
                    "backup_sha256": backup["sha256"],
                    "source_counts": counts,
                    "local_profile_ids": plan["local_profile_ids"],
                    "quarantine_count": len(plan["quarantine"]),
                    "camera_ownership": plan["camera_classifications"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return

    result = run_partition(
        source_engine,
        backup_path=arguments.backup,
        backup_sha256=arguments.backup_sha256,
        media_directory=arguments.media_dir,
        manifest_directory=arguments.manifest_dir,
        repository_root=Path(__file__).resolve().parents[3],
    )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
