from datetime import timedelta, timezone

from app.services import local_license
from test_local_license_manager import (
    _artifact,
    local_context,
)


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def test_policy_due_enters_grace_without_extending_signed_expiry(local_context):
    db, _models, identity, key, kid, jwks = local_context
    from datetime import datetime

    start = datetime.now(timezone.utc)
    artifact = _artifact(
        key,
        kid,
        identity["customer_profile_id"],
        identity["_local_session"].central_device_id,
        now=start,
        claims_changes={"exp": int((start + timedelta(hours=20)).timestamp())},
    )
    local_license.synchronize_license(
        db, artifact, identity, jwks_client=type("Client", (), {"get": lambda self, **_: jwks})(), now=start
    )
    due = start + timedelta(seconds=local_license.SYNC_INTERVAL_SECONDS)
    status = local_license.mark_central_unavailable(db, identity, now=due)
    assert status["policy_status"] == local_license.POLICY_OFFLINE_GRACE
    assert status["operation_allowed"] is True
    assert _utc(db.query(_models.LocalLicenseState).one().grace_deadline_at) == due + timedelta(
        seconds=local_license.OFFLINE_GRACE_SECONDS
    )
    expired = local_license.evaluate_policy(
        db,
        identity,
        now=start + timedelta(hours=20),
        central_available=False,
    )
    assert expired["policy_status"] == local_license.POLICY_LICENSE_EXPIRED
    assert expired["operation_allowed"] is False


def test_policy_deadline_and_clock_rollback_fail_closed(local_context):
    db, models, identity, key, kid, jwks = local_context
    from datetime import datetime

    start = datetime.now(timezone.utc)
    local_license.synchronize_license(
        db,
        _artifact(key, kid, identity["customer_profile_id"], identity["_local_session"].central_device_id, now=start),
        identity,
        jwks_client=type("Client", (), {"get": lambda self, **_: jwks})(),
        now=start,
    )
    rollback = local_license.evaluate_policy(
        db,
        identity,
        now=start - timedelta(minutes=local_license.CLOCK_SKEW_TOLERANCE_SECONDS + 1),
    )
    assert rollback["policy_status"] == local_license.POLICY_CLOCK_ROLLBACK
    assert rollback["operation_allowed"] is False
    row = db.query(models.LocalLicenseState).one()
    assert row.policy_status == local_license.POLICY_CLOCK_ROLLBACK
