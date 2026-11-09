import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.database.partition_test_data import (
    MANIFEST_NAMES,
    _assert_manifests_absent,
    _media_document,
    _normalize_account_status,
    _row_id_hash,
    build_partition_plan,
)
from app.models.local import Camera, LocalBase


PROFILE_A = "2659ae7c-fa7b-4ce1-a95f-435165a12a29"
PROFILE_B = "8167abe2-75a7-408b-9193-70936f93cf97"
USER_A = "1d7a0314-b5b7-4576-857d-dd9b9806ea4c"
USER_B = "0c3923b2-6e88-4c31-b2ab-a621613a08e3"
CAMERA_A = "c97659a4-a9de-4ee9-a6de-7c93257257aa"


def _source_rows():
    return {
        "roles": [
            {"role_id": "role-admin", "role_name": "Admin"},
            {"role_id": "role-officer", "role_name": "Officer"},
        ],
        "users": [
            {
                "user_id": USER_A,
                "role_id": "role-admin",
                "customer_profile_id": None,
                "status": "Active",
                "is_verified": True,
                "created_at": None,
                "updated_at": None,
            },
            {
                "user_id": USER_B,
                "role_id": "role-officer",
                "customer_profile_id": None,
                "status": "Active",
                "is_verified": True,
                "created_at": None,
                "updated_at": None,
            },
        ],
        "customer_profiles": [
            {
                "customer_profile_id": PROFILE_A,
                "user_id": USER_A,
                "workflow_status": "PLATFORM_CUSTOMER",
                "account_status": "ACTIVE",
                "max_camera_count": None,
                "all_features": True,
                "updated_at": None,
            },
            {
                "customer_profile_id": PROFILE_B,
                "user_id": USER_B,
                "workflow_status": "PLATFORM_CUSTOMER",
                "account_status": "ACTIVE",
                "max_camera_count": 1,
                "all_features": False,
                "updated_at": None,
            },
        ],
        "customer_feature_permissions": [],
        "email_verifications": [{"token": "must-not-be-projected"}],
        "refresh_tokens": [{"token": "must-not-be-projected"}],
        "activity_logs": [{"id": "central-log", "user_id": USER_A}],
        "system_settings": [],
        "cameras": [
            {
                "camera_id": CAMERA_A,
                "owner_id": USER_A,
                "customer_profile_id": None,
                "crowd_density_threshold": None,
                "stream_url": "must-remain-local",
            }
        ],
        "restricted_zones": [],
        "detections": [
            {
                "detection_id": "detection-a",
                "camera_id": CAMERA_A,
                "owner_id": USER_A,
                "customer_profile_id": None,
            }
        ],
        "trackings": [],
        "ai_events": [
            {
                "event_id": "event-a",
                "camera_id": CAMERA_A,
                "detected_by": USER_A,
                "customer_profile_id": None,
                "track_id": None,
                "screenshot_path": None,
            }
        ],
        "reports": [
            {
                "report_id": "report-a",
                "owner_id": USER_A,
                "generated_by": USER_A,
                "customer_profile_id": None,
            },
            {
                "report_id": "report-b",
                "owner_id": USER_B,
                "generated_by": USER_B,
                "customer_profile_id": None,
            },
        ],
        "user_settings": [
            {
                "settings_id": "settings-a",
                "owner_id": USER_A,
                "customer_profile_id": None,
            },
            {
                "settings_id": "settings-b",
                "owner_id": USER_B,
                "customer_profile_id": None,
            },
        ],
    }


def test_partition_plan_infers_only_unique_owner_profile_and_preserves_ids():
    plan = build_partition_plan(
        _source_rows(),
        {"email_verifications": 1, "refresh_tokens": 1},
        feature_keys=("dashboard", "cameras", "analytics", "alerts", "profile", "settings"),
    )

    assert plan["local_profile_ids"] == [PROFILE_A]
    assert plan["camera_classifications"] == [
        {
            "camera_id": CAMERA_A,
            "owner_id": USER_A,
            "source_profile_id": None,
            "resolved_profile_id": PROFILE_A,
            "classification": "unique-owner-profile-inference",
        }
    ]
    local = plan["local_rows"][PROFILE_A]
    assert local["cameras"][0]["camera_id"] == CAMERA_A
    assert local["cameras"][0]["customer_profile_id"] == PROFILE_A
    assert local["detections"][0]["detection_id"] == "detection-a"
    assert local["detections"][0]["customer_profile_id"] == PROFILE_A
    assert local["ai_events"][0]["event_id"] == "event-a"
    assert local["reports"][0]["report_id"] == "report-a"
    assert local["user_settings"][0]["settings_id"] == "settings-a"
    assert local["local_identity_users"][0]["user_id"] == USER_A
    assert {row["feature_key"] for row in local["local_feature_entitlements"]} == {
        "dashboard",
        "cameras",
        "analytics",
        "alerts",
        "profile",
        "settings",
    }
    assert all(row["is_allowed"] for row in local["local_feature_entitlements"])
    assert plan["central_rows"]["email_verifications"] == []
    assert plan["central_rows"]["refresh_tokens"] == []
    assert plan["central_rows"]["activity_logs"][0]["id"] == "central-log"
    assert all(
        plan["central_rows"]["customer_profiles"][0][column] is None
        for column in ("rejection_message", "rejected_at", "rejected_by_user_id")
    )
    assert {
        (item["table"], item["record_id"], item["reason"])
        for item in plan["quarantine"]
    } == {
        (
            "reports",
            "report-b",
            "customer-has-no-local-target-or-projected-owner",
        ),
        (
            "user_settings",
            "settings-b",
            "customer-has-no-local-target-or-projected-owner",
        ),
    }


def test_partition_plan_quarantines_conflicting_children_and_report_creators():
    rows = _source_rows()
    rows["detections"].append(
        {
            "detection_id": "detection-conflict",
            "camera_id": CAMERA_A,
            "owner_id": USER_A,
            "customer_profile_id": PROFILE_B,
        }
    )
    rows["reports"].append(
        {
            "report_id": "report-generator-conflict",
            "owner_id": USER_A,
            "generated_by": USER_B,
            "customer_profile_id": PROFILE_A,
        }
    )

    plan = build_partition_plan(
        rows,
        {},
        feature_keys=("dashboard", "cameras", "analytics", "alerts", "profile", "settings"),
    )

    assert [row["detection_id"] for row in plan["local_rows"][PROFILE_A]["detections"]] == [
        "detection-a"
    ]
    assert {
        (item["table"], item["record_id"], item["reason"])
        for item in plan["quarantine"]
    } >= {
        ("detections", "detection-conflict", "child-profile-conflicts-with-camera"),
        ("reports", "report-generator-conflict", "report-generator-is-not-the-owner"),
    }


def test_partition_plan_does_not_infer_when_owner_has_no_unique_profile():
    rows = _source_rows()
    rows["cameras"][0]["owner_id"] = "missing-user"

    plan = build_partition_plan(
        rows,
        {},
        feature_keys=("dashboard", "cameras", "analytics", "alerts", "profile", "settings"),
    )

    assert plan["local_profile_ids"] == []
    assert plan["local_rows"] == {}
    assert plan["camera_classifications"][0]["classification"] == "camera-owner-not-found"
    assert plan["quarantine"][0]["table"] == "cameras"


def test_local_camera_schema_preserves_untracked_nullable_source_field():
    camera = LocalBase.metadata.tables["cameras"]
    assert "crowd_density_threshold" in camera.c
    assert camera.c.crowd_density_threshold.nullable
    assert hasattr(Camera, "crowd_density_threshold")


def test_id_hash_is_order_independent_and_status_mapping_is_strict():
    rows = [{"id": "b"}, {"id": "a"}]
    assert _row_id_hash(rows, ("id",)) == _row_id_hash(list(reversed(rows)), ("id",))
    assert _normalize_account_status("Active") == "ACTIVE"
    assert _normalize_account_status("suspended") is None


def test_manifest_preflight_refuses_to_overwrite_existing_files(tmp_path):
    _assert_manifests_absent(tmp_path)
    (tmp_path / MANIFEST_NAMES[0]).write_text("existing", encoding="utf-8")

    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        _assert_manifests_absent(tmp_path)


def test_media_manifest_counts_content_deduplication_without_losing_source_paths(tmp_path):
    duplicate_hash = "abc123"
    media = [
        {
            "source_path": "one.jpg",
            "target_path": "profile/ai_events/abc123.jpg",
            "sha256": duplicate_hash,
            "size_bytes": 10,
            "event_ids": ["event-one"],
        },
        {
            "source_path": "two.jpg",
            "target_path": "profile/ai_events/abc123.jpg",
            "sha256": duplicate_hash,
            "size_bytes": 10,
            "event_ids": ["event-two"],
        },
    ]

    document = _media_document(media, tmp_path)

    assert document["source_path_count"] == 2
    assert document["file_count"] == 1
    assert document["deduplicated_source_path_count"] == 1
    assert document["event_reference_count"] == 2
    assert document["source_bytes_before_deduplication"] == 20
    assert document["total_bytes"] == 10
    assert len(document["files"]) == 2
