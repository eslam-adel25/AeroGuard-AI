# Phase 11 - Local Entitlement Enforcement

## Status

**IMPLEMENTED WITH A VALIDATION BLOCKER.** Local enforcement, accepted-snapshot
feature checks, camera quota checks, deterministic quota eligibility, camera
runtime startup checks, AI event protection, report-generation protection,
safe quota status exposure, and post-commit runtime stop notifications are
implemented. Feature-specific granularity remains limited by the actual
signed registry.

## Starting audit

The worktree was already intentionally dirty from Phases 7-10. Existing
changes were preserved; no files were reset, staged, committed, or deleted.
The existing Phase 8-10 reports, Local license state, policy evaluator,
customer-feature middleware, camera APIs/repository, AI processor/services,
report APIs/services, backup paths, migration graph, and regression tests were
audited before editing.

| Capability | Initial status |
|---|---|
| Signed Central entitlement snapshot | COMPLETE |
| Local policy decision and `operation_allowed` | COMPLETE |
| Local policy state validation | COMPLETE |
| Feature entitlement mapping | PARTIAL - six signed keys exist |
| Camera quota enforcement | PARTIAL - API checks existed, runtime gate missing |
| Concurrent camera quota protection | IMPLEMENTED - repository transaction boundary |
| Camera runtime entitlement enforcement | MISSING |
| AI feature enforcement | PARTIAL - UI/API feature guards existed |
| Report-generation enforcement | PARTIAL - router feature guard existed |
| Restricted-zone enforcement | PARTIAL - covered by camera entitlement only |
| Other feature-specific API enforcement | PARTIAL |
| Background task enforcement | MISSING |
| Runtime response to revocation/expiry | IMPLEMENTED - post-commit notification plus bounded fallback |
| Read-only/recovery access | COMPLETE |
| Settings entitlement status | COMPLETE |
| Regression coverage | PARTIAL |

## Authoritative entitlement inventory

The signed artifact and existing `FEATURE_KEYS` registry contain only:

`dashboard`, `cameras`, `analytics`, `alerts`, `profile`, and `settings`.

No separate signed keys for fire, smoke, abandoned-bag, loitering, wire,
restricted zones, or tripwire exist in this repository. Those capabilities are
not granted new invented keys. Reports and analytics use `analytics`; AI event
creation and alert access use `alerts`; camera creation, activation, zones,
and protected camera processing use `cameras`.

## Enforcement architecture

`backend/app/services/local_entitlement.py` is the single Local enforcement
component. It derives decisions from the Phase 10 policy evaluator and the
accepted `local_license_states.features` and `camera_quota` values. It returns
stable structured failures including `LICENSE_NOT_OPERATIONAL`,
`FEATURE_NOT_ENTITLED`, `CAMERA_QUOTA_EXCEEDED`, `ENTITLEMENT_UNAVAILABLE`,
and `POLICY_STORAGE_UNAVAILABLE`.

Existing RBAC and tenant checks remain independent gates. Localhost origin,
renderer state, request-supplied features, and Local feature-permission rows do
not override an accepted signed snapshot when one is present.

## Camera quota and preservation

The existing semantics count all registered cameras belonging to the customer,
including offline cameras. Camera creation checks the accepted signed quota
before persistence and the repository repeats the check at the persistence
boundary. The existing profile row lock is retained for database-backed
serialization; no long-running stream or AI work occurs inside that check.

If a quota is reduced below the number of stored cameras, records remain
intact. Eligibility is deterministic: cameras are ordered by `camera_id` and
the first `camera_quota` records are eligible. Later records are returned with
`quota_status=QUOTA_BLOCKED`, cannot start AI processing, and can still be
viewed, stopped, deactivated, or deleted for recovery.

## Runtime and service boundaries

- Camera start checks general policy, the `cameras` entitlement, and
  deterministic quota eligibility.
- Direct AI processor startup repeats the same checks before broadcasting a
  processing state.
- Active Local camera workers recheck the accepted policy at a bounded
  30-second processor boundary and stop only the affected worker when policy
  access is denied; no database query is made for every frame.
- Accepted Local revocation, policy transitions, and changed entitlement
  snapshots publish an in-process notification only after the database commit
  succeeds. The Local `AIProcessor` subscribes during application startup and
  sets existing graceful stop flags for revoked/expired workers or only the
  newly quota-blocked camera IDs. Notifications are monotonic and duplicate
  versions are ignored; shutdown unregisters the subscriber.
- Camera quota locking is performed at the repository persistence boundary in
  the same transaction as the insert. The API does not hold that lock while
  probing or configuring a stream.
- Direct AI event service calls require the `alerts` entitlement in Local.
- Report generation requires the `analytics` entitlement in Local.
- Existing report viewing/export and camera deletion remain data-preserving
  operations under their existing authorization paths.
- Phase 9 revocation and Phase 10 policy expiry are consumed through the same
  Local policy row; no second clock, license table, or subscription system was
  added.
- No per-frame database query was added. Runtime authorization occurs at
  processor startup; service-level event checks protect direct event paths.

## UI and API behavior

Camera responses now expose safe `quota_eligible` and `quota_status` fields.
The Cameras page identifies quota-blocked records and disables only their
start control while retaining deletion. English and Arabic translations were
extended without changing the existing layout.

Denied protected operations return HTTP 403 with a stable code. Trusted Local
state failures return HTTP 503. Synchronization, Settings, diagnostics, and
data-preservation paths remain available.

## Database and migration status

No migration was required. Phase 11 reuses `local_license_states`,
`local_feature_entitlements`, existing camera tables, and Phase 10 persistence.
No Central or Legacy metadata was changed, and no persistent database was
accessed.

## Modified files

- `backend/app/services/local_entitlement.py` - shared Local policy, feature,
  quota, and deterministic eligibility checks.
- `backend/app/core/customer_features.py` - routes Local feature dependencies
  through the signed snapshot gate.
- `backend/app/api/v1/cameras.py` - creation/start enforcement and quota status.
- `backend/app/repositories/camera_repository.py` - direct repository quota
  boundary.
- `backend/app/ai/processor.py` - direct runtime startup enforcement.
- `backend/app/services/ai_service.py` - direct AI event enforcement.
- `backend/app/services/report_service.py` - direct report-generation
  enforcement.
- `backend/app/services/local_runtime_notifications.py` - post-commit
  Local runtime notification bus.
- `backend/app/main.py` - Local processor subscription lifecycle.
- `backend/app/schemas/schemas.py`, `frontend/src/pages/Cameras.tsx`, and
  English/Arabic translations - safe quota status display.
- `backend/tests/test_local_entitlement.py` - signed snapshot and expiry tests.
- `backend/tests/test_local_runtime_notifications.py` - monotonic notification
  delivery and selective worker shutdown tests.

## Data preservation

No camera, stream configuration, credential, detection, tracking record,
event, report, screenshot, upload, recording, avatar, or audit record is
deleted or rewritten by entitlement enforcement. License expiry, revocation,
feature removal, and quota reduction only deny new protected work or stop
unauthorized runtime startup.

## Validation

Focused validation completed:

- Python compilation passed for all modified backend modules.
- Focused Phase 11, Phase 8-10, customer feature, AI, and report tests:
  23 passed.
- AI processor, multi-camera, and live-pipeline regression tests: 29 passed.
- Maintained backend suite: 412 passed, 168 warnings.
- Electron syntax check and suite: 30 passed.
- Frontend lint passed with three existing warnings.
- Frontend production build passed with existing chunk-size and dynamic-import
  warnings.
- `git diff --check` passed.
- Notification tests passed, including duplicate-version suppression and
  selective quota-blocked worker shutdown.

## Remaining blockers

The actual signed registry has no per-rule feature claims, so rule-level
entitlement enforcement cannot be more granular without a Central schema
change, which is outside this phase. SQLite cannot prove process-level
`SELECT ... FOR UPDATE` behavior, and no disposable PostgreSQL service was
available without connecting to a persistent or unknown database. PostgreSQL
process-level concurrency validation is therefore **BLOCKED**; the repository
transaction/row-lock design is retained and must be validated in a disposable
PostgreSQL environment before claiming that guarantee. The bounded worker
recheck remains the safe fallback if a notification is missed.

No Phase 12-15 work was implemented. Phase 11 is therefore **PARTIALLY
IMPLEMENTED**, not COMPLETE.
