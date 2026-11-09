# Phase 1 / Task 2A — ORM Metadata Separation Implementation

**Status:** ORM metadata foundation implemented; runtime repository/authentication integration is intentionally not included.  
**Review:** Project-owner review required before the next task.  
**Safety:** No database was contacted. The only database tests used isolated SQLite in-memory engines. No Alembic command, migration, `.env` read/write, account operation, data copy, stage, or commit was performed.

## 1. Initial Git state and preservation

At task start the repository was on branch `main` with a dirty worktree. Existing Phase 1–3 changes and Task 1 runtime isolation were preserved. Modified work already present included backend AI processing, auth/Owner/upload/WebSocket routes, CLI, middleware, session, main, models, schemas, go2rtc, and Owner tests; frontend manifests, translations, auth/Owner pages, services and build configuration were also modified.

Pre-existing untracked work included the Owner rejection migration, customer portal/runtime modules and tests, audit/architecture documents, Electron runtime/installer/release work, packaging, and frontend portal/installer files. These were not cleaned, staged, or committed. Files added for this task are listed in §10. Existing changes in `backend/app/database/session.py` and `backend/app/models/models.py` were read and integrated; the shared Base definition was extracted without changing their existing runtime-profile or Owner workflow behavior.

## 2. SQLAlchemy mapping strategy

The existing combined mapped classes remain the Legacy source of truth. Their table definitions are copied into new `MetaData` objects with `Table.to_metadata`; copied model classes are imperatively mapped in two new independent registries. This preserves existing Legacy class definitions and avoids a second hand-maintained declaration of the existing Central and surveillance columns, indexes, defaults, and constraints.

The existing `Base` declaration was moved to [backend/app/models/base.py](../../backend/app/models/base.py). Both the Legacy model module and database session module import that same `Base`, so the historical `app.database.session.Base` import remains available and Legacy mappings still use the same combined metadata.

`CentralBase` and `LocalBase` are generated from separate SQLAlchemy registries. Their mapped classes and `Table` objects are distinct from the Legacy classes and from each other. The Local table-copy step rewrites Central identity/profile FK targets to the Local projection tables. No Central or Local metadata is an allowlist view of the combined `Base.metadata`.

The schema-copy helper uses SQLAlchemy's memoized `Table.foreign_keys` collection when removing copied cross-domain FKs, then rebuilds that collection from the copied columns. This is necessary because `Table.to_metadata` initially materializes the source FK collection; the remapped constraints are subsequently checked for closure over their target metadata.

## 3. Central registry and metadata

[backend/app/models/central.py](../../backend/app/models/central.py) defines `central_registry`, `CentralBase`, and independent mapped Central classes for:

- `Role` / `roles`
- `User` / `users`
- `CustomerProfile` / `customer_profiles`
- `CustomerFeaturePermission` / `customer_feature_permissions`
- `EmailVerificationToken` / `email_verifications`
- `RefreshToken` / `refresh_tokens`
- Central `ActivityLog` / `activity_logs`

The existing Central internal relationships and foreign keys are preserved, including role/user relationships, customer profile primary account and member relationships, feature-permission ownership, user membership, verification tokens, refresh sessions, and audit actor references. Cross-boundary surveillance relationships are not included.

## 4. Local registry and metadata

[backend/app/models/local.py](../../backend/app/models/local.py) defines `local_registry`, `LocalBase`, and independent Local classes for:

- `SystemSettings`, `Camera`, `RestrictedZone`, `Detection`, `Tracking`, `AIEvent`, `Report`, `UserSettings`
- Local `ActivityLog` / `activity_logs`
- `LocalSession` / `local_sessions`
- Local projection models/tables: `LocalIdentityUser` / `local_identity_users`, `LocalCustomerProfile` / `local_customer_profiles`, and `LocalFeatureEntitlement` / `local_feature_entitlements`

Local surveillance relationships remain local: camera-to-zone/detection/event, tracking-to-camera, AI event-to-camera/tracking, report actor ownership, and tenant-scoped composite camera/tracking constraints. Former FKs to Central `users` and `customer_profiles` point to the Local projection tables instead.

`local_sessions` is a new, independent Local table based on the existing session column semantics but with its own Local user-projection FK. No session values are copied. The source `refresh_tokens` table remains in Central metadata.

## 5. Legacy compatibility

The original combined model declarations in [backend/app/models/models.py](../../backend/app/models/models.py) remain in place. Legacy model names and their tables are still mapped on the original `Base.metadata`; `database.session.Base` continues to refer to it. No Legacy import was redirected to a Central or Local mapped class.

Central and Local model packages are opt-in imports. Tests verified that importing these packages does not import `app.main`, the database session, AI processor, camera API module, or go2rtc service. Importing the ORM foundation does not initialize either application runtime or establish a database connection.

This is a metadata/mapping foundation only. Existing APIs and repositories still use Legacy models and the Legacy graph; that is intentional for Task 2A.

## 6. Full ownership and mapping list

| Existing model/table | New Central mapping | New Local mapping | Legacy mapping |
|---|---|---|---|
| `Role` / `roles` | `central.Role` | — | Retained |
| `User` / `users` | `central.User` | Minimal `LocalIdentityUser` projection, with stable `user_id` | Retained |
| `CustomerProfile` / `customer_profiles` | `central.CustomerProfile` | Minimal `LocalCustomerProfile` projection, with stable `customer_profile_id` | Retained |
| `CustomerFeaturePermission` / `customer_feature_permissions` | `central.CustomerFeaturePermission` | Effective `LocalFeatureEntitlement` projection | Retained |
| `SystemSettings` / `system_settings` | — | `local.SystemSettings` | Retained |
| `Camera` / `cameras` | — | `local.Camera` | Retained |
| `RestrictedZone` / `restricted_zones` | — | `local.RestrictedZone` | Retained |
| `Detection` / `detections` | — | `local.Detection` | Retained |
| `EmailVerificationToken` / `email_verifications` | `central.EmailVerificationToken` | — | Retained |
| `RefreshToken` / `refresh_tokens` | `central.RefreshToken` | Independent `local.LocalSession` / `local_sessions` | Retained |
| `ActivityLog` / `activity_logs` | Central account/administrative mapping | Independent Local operational mapping | Retained |
| `UserSettings` / `user_settings` | — | `local.UserSettings` | Retained |
| `Report` / `reports` | — | `local.Report` | Retained |
| `Tracking` / `trackings` | — | `local.Tracking` | Retained |
| `AIEvent` / `ai_events` | — | `local.AIEvent` | Retained |

Central and Local use separate databases, so identical table names for the independently owned `activity_logs` tables do not collide. The Local session table has a distinct name and schema object.

## 7. Local identity and tenant projections

The Local projections preserve the existing user and customer-profile UUID column types and primary-key semantics:

- `local_identity_users.user_id` is the stable Central-issued user UUID. It contains only Local role claim, account/verification state, membership UUID, and projection timestamps. It contains no password hash, email verification token, Central session token, or Owner privilege field.
- `local_customer_profiles.customer_profile_id` is the stable Central-issued customer-profile UUID. It contains workflow/account state, camera quota, entitlement version, and update/expiry timestamps. Owner notes and rejection actor metadata are excluded.
- `local_feature_entitlements` stores effective feature keys per profile rather than duplicating Owner permission-management records.
- `local_sessions` references `local_identity_users`; Local session secrets are independent and are not copied from Central.

The Local role constraint permits only `Admin`, `Administrator`, or `Officer` claims, or no local role. An Owner claim cannot be represented as Local authorization. Projection synchronization, entitlement signing, device identity, and refresh/revocation behavior are not implemented here.

## 8. ActivityLog and RefreshToken split

- Central metadata retains `activity_logs` for account and Owner administrative audit events, with its Central `users` FK.
- Local metadata has its own `activity_logs` with a Local identity-projection FK. There is no replication mechanism or event forwarding.
- Central `refresh_tokens` remains Central-owned.
- Local installation-scoped sessions use the separate `local_sessions` model/table and FK to the Local identity projection.
- Legacy combined `ActivityLog` and `RefreshToken` definitions and imports are unchanged.

Existing authentication routes and event writers/readers have not been rewired. They still use Legacy models, so the intended Central-vs-Local event ownership becomes active only in a separately authorized integration task.

## 9. Cross-domain FK removal and preservation

Central FKs are retained only when both endpoint tables are in Central metadata. Local FKs formerly targeting `users.user_id` now target `local_identity_users.user_id`; those formerly targeting `customer_profiles.customer_profile_id` now target `local_customer_profiles.customer_profile_id`.

The following Local constraints remain internal and are tested:

- `RestrictedZone`, `Detection`, `Tracking`, and `AIEvent` camera/tenant composite FKs target `cameras`.
- `AIEvent` track/tenant composite FK targets `trackings`.
- User settings, reports, audit rows, and Local sessions reference the Local user projection.
- Local users and feature entitlements reference the Local customer projection.

Existing camera IDs, event/report/tracking IDs, column definitions, and tenant composite constraints are copied from Legacy mappings. No records are copied or migrated. Camera-to-installation assignment and ownership reconciliation remain for a later approved task.

## 10. Files created and modified

Created:

- [backend/app/models/base.py](../../backend/app/models/base.py)
- [backend/app/models/profile_metadata.py](../../backend/app/models/profile_metadata.py)
- [backend/app/models/central.py](../../backend/app/models/central.py)
- [backend/app/models/local.py](../../backend/app/models/local.py)
- [backend/tests/test_orm_metadata_separation.py](../../backend/tests/test_orm_metadata_separation.py)
- [docs/architecture/PHASE_1_TASK_2A_ORM_METADATA_IMPLEMENTATION.md](./PHASE_1_TASK_2A_ORM_METADATA_IMPLEMENTATION.md)

Modified:

- [backend/app/database/session.py](../../backend/app/database/session.py): imports the shared Legacy `Base` from the extracted model-base module, preserving its public import.
- [backend/app/models/models.py](../../backend/app/models/models.py): imports Legacy `Base` from the extracted module; existing uncommitted Owner workflow model changes were preserved.

No frontend, API route, repository, Alembic, migration, or environment file was changed for this task.

## 11. Compatibility risks and unresolved dependencies

1. Central and Local new mappings are not yet used by runtime routes/repositories. Local auth middleware, tenant logic, feature/quota checks, Owner APIs, and surveillance repositories remain coupled to Legacy models.
2. No entitlement exchange, signed claim verification, device registration, update/revocation synchronization, or offline policy exists yet.
3. Existing `ActivityLog` writers span Central and Local login paths. Existing user activity/session APIs still query the Legacy database. Their endpoint ownership and event routing require a later integration change.
4. Existing Local rows with null, conflicting, or mismatched tenant ownership have not been inspected. No reassignment is attempted.
5. The Local projections establish schema and FK shape only. Their constraints do not populate or authorize users; no projection synchronization or account lifecycle logic is included.
6. The Legacy root Alembic history is unchanged and remains combined. No Central/Local Alembic environment or migration is created.
7. Table copies preserve the Legacy definitions as of the current worktree. Future model changes must continue to be reflected deliberately in the independent registries and ownership tests.

## 12. Tests and actual results

New focused tests:

```powershell
python -m pytest backend\tests\test_orm_metadata_separation.py -q
```

**Result:** 9 passed. Tests assert distinct registries/metadata, exact table ownership, Legacy table/import compatibility, Central and Local FK closure, absence of Local FKs to Central tables, UUID projection semantics, preserved copied columns/defaults/indexes/unique/check constraints and composite tenant keys, relationship mapper configuration, independent SQLite schema creation, and import side-effect isolation.

Existing Legacy regressions were run with `dotenv.load_dotenv` patched to a no-op in the test launcher, so the test process did not read `.env`. The test `conftest.py` supplied only a SQLite test URL. The exact command was:

```powershell
Set-Location D:\GP1\backend
@'
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
import pytest
raise SystemExit(pytest.main([
    "-q",
    "tests/test_abandoned_bag_workflow.py",
    "tests/test_ai_event_finalization.py",
    "tests/test_auth_lifecycle.py",
    "tests/test_camera_ownership.py",
    "tests/test_camera_status.py",
    "tests/test_customer_feature_enforcement.py",
    "tests/test_customer_profiles.py",
    "tests/test_customer_portal.py",
    "tests/test_owner_cli.py",
    "tests/test_owner_customer_management.py",
    "tests/test_report_authorization.py",
    "tests/test_report_service.py",
    "tests/test_tenant_isolation.py",
    "tests/test_tenant_isolation_containment.py",
    "tests/test_tripwire.py",
    "tests/test_upload_authorization.py",
]))
'@ | python -
```

**Result:** 113 passed, 85 existing Pydantic deprecation warnings. The Legacy mappings and tested customer, camera, authorization, AI-event, and reporting behavior remain compatible.

The existing runtime-profile regression was also run with `dotenv.load_dotenv` patched to a no-op using:

```powershell
Set-Location D:\GP1\backend
@'
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
import pytest
raise SystemExit(pytest.main(["-q", "tests/test_runtime_profiles.py"]))
'@ | python -
```

**Result:** 20 passed, 45 existing Pydantic/FastAPI deprecation warnings.

No PostgreSQL connection was made. Both profile metadata `create_all()` calls occurred only against SQLite in-memory engines created by the focused tests.

## 13. Remaining work before runtime integration

The next separately authorized task should wire Local authorization and repositories to these projection models, with tests for active/pending/inactive/rejected entitlements, tenant boundaries, quotas/features, and WebSocket reauthorization. Before that integration, project-owner approval is still needed for entitlement freshness/offline behavior, installation identity, and the handling of pre-existing ambiguous camera ownership.

Independent Central/Local migration environments, test-copy data partitioning, reconciliation tooling, media handling, and any production transition remain out of scope.

## 14. Stop and safety confirmation

This task stops at the ORM metadata foundation. Authentication/repository rewiring, Alembic separation, data partitioning, and Phase 4 were not started. The existing development/test database was not contacted or modified; no migration was run; `.env` files were not read or modified; and no files were staged or committed. Review and approval are required before the next implementation task.
