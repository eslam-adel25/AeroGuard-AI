# Phase 1 — ORM and Migration Separation Blueprint

**Status:** Original design proposal; implementation progress is recorded in the Task 2A, 2B, and 2C reports. Real target provisioning and data rehearsal still require project-owner review.  
**Scope:** ORM ownership, Central/Local database boundaries, migration histories, and a safe development-data rehearsal.  
**Data safety:** At proposal time, no environment-file values were read or changed and no database was contacted. Task 2C later applied only schema baselines to disposable SQLite test databases. No existing development database was contacted, no record was copied, and no account was modified. The existing `DATABASE_URL` database remains a protected development/test source baseline; its applied Alembic revision is unknown.

## 1. Executive summary

At the time this proposal was written, the ORM and migration layers were combined. Since then, Task 2A introduced independent Central and Local metadata and Task 2B bound profile-specific mappings to runtime sessions while retaining Legacy compatibility. Task 2C added independent Central and Local Alembic environments and schema-only baselines. Local authorization still requires a future verified Central-to-Local identity exchange, and no data partition or real-target deployment has been performed.

The proposed ownership is:

- **Central:** roles, authenticated users and customer profiles, feature permissions, email verification, and Owner/customer lifecycle records.
- **Local:** cameras, zones, detections, tracking, AI events, reports, and surveillance/system/user settings.
- **Split by runtime / decision required:** refresh-token sessions and activity/audit records. Current code writes these in both Central and Local login paths, while their API readers and event semantics differ.
- **Local identity/entitlement projection:** stable Central-issued UUIDs and the minimum current account, role, tenant, feature, and quota state required for local authorization. It is not a second password/account authority.

Preserve the current `DATABASE_URL` database unchanged. For the first rehearsal, take owner-approved, isolated copies of its development/test data, create distinct Central and Local targets from those copies, and test extraction/import only against those targets. Retain the current source UUIDs and valid relationships. Do not assign cameras with missing, conflicting, or otherwise ambiguous customer ownership automatically.

Do not split the ORM or run schema changes until the project owner approves (1) the two-history/legacy compatibility approach, (2) ActivityLog and RefreshToken ownership, (3) the signed entitlement and revocation contract, and (4) camera-to-installation mapping rules.

## 2. Current source architecture

### Runtime and sessions

- [backend/app/core/runtime_profile.py](../../backend/app/core/runtime_profile.py) resolves Central, Local, and gated Legacy profiles. Central and Local require their own explicit URL; they do not fall back to `DATABASE_URL` and reject the other profile URL. Detectable target matches with the protected legacy URL are rejected.
- [backend/app/database/session.py](../../backend/app/database/session.py) creates profile-bound engines and sessions but defines one declarative `Base`. Legacy engine initialization is limited to explicit Legacy profile selection.
- [backend/app/main.py](../../backend/app/main.py) has separate route allowlists. Central mounts auth, users, Owner, and portal routes; Local mounts local auth, cameras, reports, settings, WebSocket, AI, and uploads. The legacy app mounts both sets.
- The app module imports both route groups and the AI processor before profile selection. Route allowlisting therefore does not yet make module imports or their side effects profile-isolated.
- Local startup includes a committed update of tripwire-zone rows and starts go2rtc / AI services. It must not be used as a harmless schema check.

### ORM and migrations

- [backend/app/models/models.py](../../backend/app/models/models.py) maps every listed class on the same `Base`; it contains cross-domain relationships and foreign keys described below.
- Root [alembic/env.py](../../alembic/env.py) remains the Legacy migration environment and uses the combined Legacy metadata. Central and Local use [alembic_central/env.py](../../alembic_central/env.py) and [alembic_local/env.py](../../alembic_local/env.py), dedicated configurations, profile-owned metadata, independent versions directories, and separate version tables. See §11 for the command and URL requirements.
- The inspected history is `001` → `002_prod_schema_baseline` → `003_abandoned_bag_timeout` → `004_customer_profiles` → `005_restore_abandoned_bag` → `006_customer_tenant_membership` → `007_owner_rejection_metadata`. `007` is untracked in this worktree. The revision recorded in the existing development/test database is unknown.
- Current backend imports and database queries reinforce the coupling: `auth_middleware.py`, `tenant.py`, and `customer_features.py` resolve identity and permissions from ORM tables; `camera_repository.py` and `customer_features.py` apply quota checks against both profile and camera rows; surveillance repositories query local entities.

## 3. Ownership and runtime matrix

| Model / table | Proposed ownership | Current runtime use evidenced in source | Existing FK/relationship dependencies | Rehearsal treatment and risk |
|---|---|---|---|---|
| `Role` / `roles` | CENTRAL | User lookup, login, Owner/customer management, role-based authorization. Local login also joins the role in the shared code. | `User.role_id → roles.role_id`; `Role.users`. | Keep Central. Local projection carries only the role name/claims needed for local policy; do not replicate Owner management or role administration. |
| `User` / `users` | CENTRAL; minimal LOCAL projection | Central registration, verification, authentication, user/profile and Owner flows; Local auth middleware and camera/AI/report ownership currently query users. | `role_id → roles`; `created_by` and `updated_by → users`; `customer_profile_id → customer_profiles`; `User.customer_profile` and `customer_membership`; reverse relationships to local Camera, Detection, Report, AIEvent. | Keep authoritative identity, password hashes, verified state, and lifecycle Central. Create a non-authenticating local projection keyed by the existing `user_id`; it must not contain password hashes or central refresh credentials. Removing the cross-profile relationships is a high-risk behavior change until local authorization is refactored. |
| `CustomerProfile` / `customer_profiles` | CENTRAL; minimal LOCAL entitlement projection | Central signup/backfill, Owner approval/rejection/activation and permissions; Local tenant resolution, account checks, camera quota and WebSocket gates. | `user_id → users`; `rejected_by_user_id → users`; user/profile and member relationships; permissions; surveillance tables reference `customer_profile_id`. | Keep authoritative lifecycle, Owner notes, rejection metadata, quota and entitlements Central. Local projection contains only stable profile ID and effective access state required by Local. No direct Central table lookup. |
| `CustomerFeaturePermission` / `customer_feature_permissions` | CENTRAL | Owner-managed feature policy; `customer_features.py` reads it in Local feature gates and WebSocket authorization. | `customer_profile_id → customer_profiles`; profile relationship and cascade. | Keep policy Central; send effective allowed feature keys (or a safely versioned equivalent) in a signed entitlement update. Avoid copying Owner-editable permission rows unless required by an approved design. |
| `SystemSettings` / `system_settings` | LOCAL | Settings API and AI processor use the row for local system / AI settings; Local startup and processor operate on these settings. | No model FK. | Keep in Local and include only local configuration in the Local schema. Confirm any global-vs-per-installation settings behavior before moving values. |
| `Camera` / `cameras` | LOCAL | Local camera CRUD, RTSP/go2rtc registration, status, quota counting, WebSocket snapshots and AI processing. | `owner_id → users`; `customer_profile_id → customer_profiles`; child relationships to zones, detections, AI events; unique `(camera_id, customer_profile_id)` supports tenant FK. | Move to Local, preserve camera UUID and surveillance configuration. Replace Central FKs with local projection references or local UUID ownership columns. Require an explicit installation mapping and reviewed resolution of null/conflicting ownership. Stream URLs may contain sensitive credentials and must remain Local. |
| `RestrictedZone` / `restricted_zones` | LOCAL | Camera API and AI processor use restricted/tripwire zones; Local startup updates tripwire configuration. | `camera_id → cameras`; `owner_id → users`; `customer_profile_id → customer_profiles`; composite `(camera_id, customer_profile_id) → cameras`; `Camera.zones`. | Move with its camera, preserve IDs and polygon/configuration. Keep camera relationship Local; replace Central owner/profile FKs with local projection keys or validated IDs. Never move polygon/media data to Central. |
| `Detection` / `detections` | LOCAL | AI processor, detection/report repositories and report service. | `camera_id → cameras`; `owner_id → users`; `customer_profile_id → customer_profiles`; camera/user reverse relationships. | Move with its camera and preserve event IDs/ownership. Remove cross-database FKs only after equivalent local ownership validation exists. Report/dashboard queries must not assume a Central user join. |
| `EmailVerificationToken` / `email_verifications` | CENTRAL | Central registration and email/username change verification; Central auth routes create, consume and delete tokens. | `user_id → users`; unique token. | Keep Central-only. Do not copy tokens to Local. In test-copy rehearsals retain them only in the isolated Central copy if the source snapshot requires exact preservation; in a real cutover treat expired/active tokens according to an approved re-verification policy. |
| `RefreshToken` / `refresh_tokens` | NEEDS ARCHITECTURAL DECISION; runtime-scoped sessions | Central and Local login create refresh tokens; refresh/logout handlers query and revoke them; `/profile/sessions` and `/profile/logout-all` are in the user routes. | `user_id → users`. | Do not copy Central token secrets into Local. Decide whether Local issues installation-scoped sessions after Central entitlement validation or uses another existing session flow. Preserve session-list/logout behavior at the owning runtime and define Central revocation propagation. Cross-domain FK must be removed/replaced by local UUID projection reference. |
| `ActivityLog` / `activity_logs` | NEEDS ARCHITECTURAL DECISION; split by event owner | Central and Local login paths log `login`; Central auth/user flows log `email_verified`, `email_verified_otp`, `profile_updated`, `password_changed`, `user_revoked`, `logout_all`, and `email_change_requested`; Owner routes write `customer_rejected` and `customer_reconsidered`. `/profile/activity` reads only through the Central users router. | `user_id → users`; repository supports per-user and global reads. | Do not move all records to either side. Keep Owner/customer lifecycle and Central identity events Central. Decide whether local login/session events are Central security events, Local device audit events, or both through a defined event contract. Any Local user reference must use a local projection, not a Central FK. |
| `UserSettings` / `user_settings` | LOCAL | Settings repository accesses per-user configuration; migration history and model associate these settings with a user and customer. | `owner_id → users` (unique); `customer_profile_id → customer_profiles`. | Move with local settings and preserve settings UUIDs. Map owner/profile UUIDs to local identity projection; do not require Central DB access. Audit potentially global/security preferences before relocation. |
| `Report` / `reports` | LOCAL | Report API/repository/service stores generated surveillance reports and queries Detection, Camera and AIEvent data. | `owner_id → users`; `generated_by → users`; `customer_profile_id → customer_profiles`; `User.reports`. | Keep report content and export history Local. Preserve IDs and local foreign-key relationships; use local actor/tenant UUID projections in place of Central FKs. Reports may contain sensitive surveillance facts and must not be replicated to Central by default. |
| `Tracking` / `trackings` | LOCAL | AI repository creates and queries tracking records; AIEvent references tracks. | `camera_id → cameras`; `customer_profile_id → customer_profiles`; composite camera/tenant FK; unique `(track_id, customer_profile_id)`. | Move with its camera and events, preserve IDs. Replace Central tenant FK with local projection or validated tenant UUID; maintain camera/track composite integrity locally. |
| `AIEvent` / `ai_events` | LOCAL | AI repository/processor, alerts, event APIs and dashboard WebSocket snapshots. | `track_id → trackings`; `camera_id → cameras`; `detected_by → users`; `customer_profile_id → customer_profiles`; composite camera/tenant and track/tenant FKs; camera/user reverse relationships. | Move with camera/track data and preserve IDs. Keep screenshots/paths and event details Local. `detected_by` must resolve to a local projection or become a non-FK Central actor UUID under an explicit policy. |

### Activity and session ownership decision

The table names alone do not establish ownership. Current writers show that `ActivityLog` mixes Central account lifecycle events with login events from both profile routes, while its only inspected reader is Central `/profile/activity`. `RefreshToken` is likewise runtime-mixed: login creates a row in whichever database backs the current app, and Central profile routes list/revoke rows. Therefore neither whole table should be copied blindly.

Recommended decision for approval:

1. Central owns administrative audit events, account lifecycle, email/password changes, customer approval/rejection, and Central portal sessions.
2. Local owns device-local session records and Local operational audit events, if those are needed. Keep this log distinct from Central owner/audit records; a redacted security event may be sent through an explicit API if product requirements demand it.
3. Give Local refresh/session rows a local-only foreign key to the identity projection, or retain the stable `user_id` as a UUID without a cross-database FK. Central entitlement revocation must be delivered through an authenticated, signed, versioned mechanism and must not depend on querying Local tables.
4. Preserve current `/profile/activity` and `/profile/sessions` semantics by assigning each endpoint to its authoritative runtime and defining any cross-runtime presentation explicitly before implementation.

## 4. Physical foreign-key and ORM boundary inventory

| Existing reference | Current relationship | Boundary consequence | Required disposition |
|---|---|---|---|
| `users.role_id → roles.role_id` | User/Role | Both Central identity tables. | Retain as Central FK. Local consumes role claim/projection, not Central role table. |
| `users.created_by`, `users.updated_by → users.user_id` | User self-reference | Central identity/account audit fields. | Retain Central; no local counterpart needed unless a local operational actor is explicitly modeled. |
| `users.customer_profile_id → customer_profiles.customer_profile_id` | User member membership | Central user/profile ownership. | Retain Central. Publish validated tenant membership into Local entitlement projection. |
| `customer_profiles.user_id → users.user_id` | Customer primary account | Central lifecycle. | Retain Central. |
| `customer_profiles.rejected_by_user_id → users.user_id` | Owner/admin rejection actor | Central lifecycle and audit. | Retain Central. |
| `customer_feature_permissions.customer_profile_id → customer_profiles.customer_profile_id` | Profile permission cascade | Central policy. | Retain Central. |
| `email_verifications.user_id → users.user_id` | User verification token | Central authentication. | Retain Central. |
| `refresh_tokens.user_id → users.user_id` | Authentication session | Runtime-mixed. | Separate Central and Local session ownership; Local reference resolves to local projection or UUID only. |
| `activity_logs.user_id → users.user_id` | Audit actor | Mixed Central/Local event sources. | Decide event ownership; no FK from Local audit to Central users. |
| `cameras.owner_id → users.user_id`; `cameras.customer_profile_id → customer_profiles.customer_profile_id` | Camera owner and tenant | Local data references Central tables; camera has unique `(camera_id, customer_profile_id)` for composite child constraints. | Keep camera and ownership on Local; use local projection or validated UUID references. |
| `restricted_zones.camera_id → cameras.camera_id`; owner/profile FKs; `(camera_id, customer_profile_id) → cameras(camera_id, customer_profile_id)` | Zone-to-camera and tenant integrity | Local child entity has two Central FKs and one Local FK. | Keep local camera/zone FKs. Replace Central references; preserve equivalent tenant consistency locally. |
| `detections.camera_id → cameras.camera_id`; owner/profile FKs | Detection owner/tenant and camera | Local event references Central identity. | Keep camera FK local; replace owner/profile with local projection or constrained local tenant key. |
| `trackings.camera_id → cameras.camera_id`; profile FK; `(camera_id, customer_profile_id) → cameras(...)` | Tracking-to-camera and tenant | Local track depends on Central profile FK. | Keep local camera/composite FK; replace profile FK locally. |
| `ai_events.track_id → trackings.track_id`; `camera_id → cameras.camera_id`; `detected_by → users.user_id`; profile FK; composite track/profile and camera/profile FKs | AI event/camera/track/actor | Local event joins both Local and Central domains. | Keep local camera/track relationships; resolve actor and tenant locally or via validated UUIDs. |
| `user_settings.owner_id → users.user_id`; `customer_profile_id → customer_profiles.customer_profile_id` | Local preferences by Central user and tenant | Local preferences require Central identity schema. | Replace with Local projection references/UUIDs. |
| `reports.owner_id`, `generated_by → users.user_id`; `customer_profile_id → customer_profiles.customer_profile_id` | Surveillance report ownership and actor | Local report has Central identity and tenant FKs. | Preserve report data locally; replace these references with local projection or validated UUIDs. |

Across independent PostgreSQL databases, an ordinary FK cannot enforce the cross-database references shown above. A Local projection can provide local referential integrity without duplicating authentication; alternatively, Local can retain stable UUIDs without a physical FK and validate membership at the signed-entitlement boundary. The project owner must choose the desired Local integrity model.

## 5. Migration history disposition

Do not run the existing root Alembic history against the current source database or assume that a revision number in source code matches the source database. The source DB's applied revision is unknown and the chain is not safe to split by merely changing a URL.

| Revision | Inspected behavior | Separation impact / required treatment |
|---|---|---|
| `001` | Creates the original combined schema, including identity, surveillance, reports, settings, tokens, and audit tables. | Historical combined baseline only; retain for Legacy compatibility and evidence. Do not use as a live profile migration without an owner-reviewed adoption plan. |
| `002_prod_schema_baseline` | Converts several JSON columns to JSONB, adjusts defaults, and replaces selected unique constraints with unique indexes. Schema-only per file description. | Applies to many tables across both future profiles. Must be reflected in profile-owned baselines, not blindly rerun. |
| `003_abandoned_bag_timeout` | Updates `system_settings` and `user_settings` rows to 60 seconds. | Data migration over Local-owned settings; do not replay against the preserved source. Define how values are preserved in copied test data. |
| `004_customer_profiles` | Creates profile/permission tables; seeds Owner role if absent; enforces single Owner; backfills profiles for eligible legacy users. | Central schema/data semantics. Contains inserts and conditional backfill; preserve current IDs and do not rerun or assume idempotent meaning on a split target. |
| `005_restore_abandoned_bag` | Validates adoption snapshot tables and rows, restores saved settings values, then drops both snapshot tables. | Data restoration and destructive snapshot cleanup. Must never be used on source or without validated test-copy snapshots and a rollback plan. |
| `006_customer_tenant_membership` | Adds nullable profile IDs to users and surveillance/settings/report tables; adds indexes, unique constraints and composite camera/tenant FKs; does not backfill ownership. | Mixed Central/Local schema update. Nullable fields mean existing resource tenant assignments are not proven. Split into Central user-membership and Local resource ownership schema only after mapping design. |
| `007_owner_rejection_metadata` | Adds rejection fields/FK/check constraints on Central customer profiles; extends workflow status. | Central-only in target ownership. This file is currently untracked in the worktree; reconcile with repository/branch history under project-owner direction before establishing a released baseline. |

### Proposed migration architecture

1. Keep the existing root migration environment as a clearly labeled Legacy history while it is needed for backward compatibility. Do not silently repoint it to a profile URL.
2. Add independent Central and Local Alembic environments, each bound to only its own metadata and explicit profile URL. Use separate version tables/schemas (for example `alembic_version_central` and `alembic_version_local`) so histories cannot be mistaken for each other.
3. Create profile-specific baseline/adoption revisions from reviewed schema manifests. They must document their exact predecessor state and not call `Base.metadata.create_all()` as a migration substitute.
4. Ensure Central revisions cannot create Local tables and Local revisions cannot create Central-owned tables. Local migrations may create the explicitly approved identity/entitlement projection and local audit/session tables, but no Central password/token or Owner-management schema.
5. Before any release, prove each environment refuses a wrong profile URL and refuses the protected legacy target. Add offline/scripted migration plan checks and apply/upgrade/downgrade tests against disposable databases only.
6. Preserve old revisions for the Legacy compatibility path until an approved deprecation plan ends it. Never rewrite a released revision to manufacture a split history.

## 6. Safe development/test data rehearsal strategy

This is a proposal only. No database connection, dump, copy, migration, or validation query was performed.

### Preserve source and isolate all experiments

1. Treat the current `DATABASE_URL` target as the project owner's development/test baseline containing test Owner/customer accounts and surveillance data. Do not edit that URL, copy its value to either profile setting, or use it for Central/Local runtime.
2. Before rehearsal, require project-owner approval, identify and protect the source using the owner's approved backup procedure, and record its schema/revision state without changing it. The current report does not know the applied revision.
3. Create two separately named, access-controlled disposable database copies from the approved test baseline: one Central rehearsal target and one Local rehearsal target. Verify that neither target is the source, the other target, or a production destination before any schema/data operation. This check is an implementation-time task, not performed here.
4. Keep a recoverable immutable copy of the pre-rehearsal source and do not rely on reverse migrations as rollback.

### Partition without changing stable IDs

- Central copy retains existing `roles`, `users`, `customer_profiles`, `customer_feature_permissions`, and `email_verifications`, plus the Central-owned portion of audit/session data after the approved decision. Preserve `user_id`, `role_id`, `customer_profile_id`, and permission IDs exactly.
- Local copy retains `system_settings`, `user_settings`, `cameras`, `restricted_zones`, `detections`, `trackings`, `ai_events`, and `reports`, plus approved local session/audit data. Preserve their existing primary UUIDs and all Local-to-Local references.
- Local identity/entitlement projection uses the same stable `user_id` and `customer_profile_id` UUID values; it does not mint substitute users or profiles. Populate only the minimum identity, role, membership, account/verification state, feature, quota, installation, and entitlement-version data required by Local.
- Do not transfer Central password hashes, email-verification tokens, Owner notes, administrative credential material, or Central refresh-token secrets to Local. Decide explicit handling of Central-owned session tokens and verification tokens; test copies can preserve an untouched Central copy of source rows if exact baseline comparison requires it.
- Before import, classify every camera and child row by current owner/profile IDs, user/profile membership, camera parent, and any relevant Local paths. Cases include null profile IDs, profile/user mismatch, Owner-owned/shared cameras, missing identity rows, orphaned child records, and conflicting tenants. Quarantine these rows for manual review; never infer or silently assign customer ownership.
- A new installation/device identifier and customer-to-installation mapping are not present in the current ownership data. The owner must approve whether one test installation is assigned per customer or another deployment model. Keep a mapping table with provenance and reviewer approval before assigning existing cameras.

### Integrity checks, cutover rehearsal, and rollback

Against isolated targets only, compare before/after counts by table, stable primary-key sets, non-secret column values, and all Local-local FK/composite tenant relationships. Check every Local identity/profile reference resolves to a projection or is deliberately represented as an unbound UUID. Compare Central lifecycle states and permission outcomes; exercise quota and feature decisions against the same source test cases. Validate camera IDs, child counts, local paths and settings without exporting media or RTSP credentials.

Record per-table row counts, primary-key hashes, unresolved-reference counts, manual assignment decisions and validation results in the rehearsal output. Re-run checks after import and application integration. For any mismatch, stop and restore disposable targets from their baseline copies; do not roll changes backward on the preserved source. Production transition, if later applicable, requires separate approval, backup/recovery rehearsal, freeze/dual-read or controlled cutover policy, and a defined reconciliation window. No such production transition is authorized by this blueprint.

## 7. Phase 1 completion status

| Requirement | Status | Evidence and remaining work |
|---|---|---|
| Explicit Central/Local/Legacy runtime database selection | PARTIALLY IMPLEMENTED | Runtime URL selection and tests are described in [PHASE_1_RUNTIME_CONFIGURATION_IMPLEMENTATION.md](./PHASE_1_RUNTIME_CONFIGURATION_IMPLEMENTATION.md). Configuration isolation is present; schemas and migration ownership are not. |
| Separate Central and Local SQLAlchemy metadata/model ownership | IMPLEMENTED | Task 2A defines independent metadata and Task 2B binds runtime sessions to those mappings while preserving Legacy compatibility. |
| Cross-database FK/relationship removal or local projection | IMPLEMENTED IN METADATA | Local mappings use Local identity/profile projections and locally closed FK graphs. Projection synchronization and the verified identity exchange remain future work. |
| Independent Central and Local Alembic histories | IMPLEMENTED; REAL TARGETS UNTOUCHED | Task 2C adds isolated migration environments, baseline revisions, URL guards, and disposable SQLite tests. No Central/Local database provisioning or real-target migration has occurred. |
| Central-owned identity/customer management | PARTIALLY IMPLEMENTED | User/profile/permission and Owner flows exist, but Local imports and queries those models. Keep workflows Central and publish only authorized entitlements. |
| Local surveillance persistence | PARTIALLY IMPLEMENTED | Camera/AI/report/settings code exists, but tables share metadata and reference Central identity tables. Separate the schema and remove runtime DB dependencies. |
| Local identity and entitlement projection | MISSING | No Local projection or Central-signed entitlement contract was found. Implement only after contract and authorization/revocation decisions. |
| Safe source data partition rehearsal | BLOCKED | No rehearsal is permitted until owner approves targets and camera mapping rules. This blueprint did not access the database. |
| ActivityLog and RefreshToken ownership | NEEDS DECISION | Writers/readers span Central and Local auth paths, while semantics and endpoint ownership differ. Approve the split described in §3 before schema work. |

**Overall Phase 1:** Runtime mapping and migration-history separation are implemented. Data partition/rehearsal, verified Central-to-Local identity/entitlement synchronization, and deployment readiness remain blocked on review and approved target procedures. Phase 4 must remain blocked.

## 8. Required implementation sequence

Every step below is future work and requires project-owner approval. Dependencies are explicit; no implementation is performed in this blueprint.

| Step | Required code changes and likely files | Database impact | API / compatibility impact | Required tests | Dependencies / blockers |
|---|---|---|---|---|---|
| 0. Approve boundary decisions and baseline | Confirm ActivityLog/RefreshToken split, local FK/projection model, Central-signed entitlement claims and expiry/revocation policy, device/install identity, camera mapping, Legacy support/deprecation. Record the approved source baseline/revision and isolated-target procedures. | None. | None. | Decision tests/acceptance criteria; ensure no source DB connection in design checks. | Project-owner approval; must precede all schema work. |
| 1. Define schema ownership manifests and metadata | Add Central/Local model registries or metadata definitions; isolate model imports and remove cross-domain SQLAlchemy relationships. Preserve existing mappings for Legacy until explicitly retired. Likely `backend/app/database/`, `backend/app/models/`, and ORM-import call sites. | No source DB impact. Declarative metadata only. | Internal import compatibility; APIs should remain unchanged. | Metadata ownership assertions (table allowlists, no cross-domain FK), mapper/configuration tests, Legacy model regression tests. | Step 0; determine whether maintaining third Legacy metadata requires duplicate table mappings or a compatibility-only model package. |
| 2. Replace Local central-table authorization dependencies | Refactor `auth_middleware.py`, `tenant.py`, `customer_features.py`, `camera_repository.py`, `api/v1/auth.py`, `api/v1/websocket_api.py`, and camera/report APIs to use an explicit local identity/entitlement interface. Keep Central Owner/customer business logic in existing services/routes. | Local projection/session schema designed, not migrated yet. | Local login, refresh, feature denial and WebSocket reauthorization behavior must preserve UX while switching data authority. | Unit/API tests for active, pending, inactive, rejected, missing/expired entitlement; tenant boundaries; quota checks; feature gates; WebSocket reauthorization. | Step 0 decision on auth/session model; before Local migrations are deployed. |
| 3. Implement signed entitlement and device-registration contract | Extend existing Central service/API surfaces rather than duplicate customer lifecycle logic. Add device registration/authorization and versioned signed entitlement issuance/update; Local validates signature, audience/device, expiry, status, feature set and quota, then atomically refreshes its projection. Likely `backend/app/api/v1/owner.py`, `portal.py` or a reviewed Central router, `backend/app/core/`, and Electron/backend Local config. | Central device/entitlement records may be needed after schema review; Local projection and synchronization state. | New authenticated Central↔Local API; define retry, expiry, revocation and offline behavior. No camera/media upload. | Signature/key rotation, tamper, stale/replay, wrong-device, expired/revoked, feature/quota update, network outage and no-central-DB Local tests. | Step 0; agree on key management and offline grace/revocation freshness. |
| 4. Create separate Alembic environments and baselines | Add Central/Local migration configuration, script locations, metadata targets, explicit URL selection, separate version tables, and profile migration commands. Retain root Legacy history without reinterpreting old revisions. Review untracked `007` history through normal project process. | New histories and schema baselines only on disposable targets initially. | Deployment/operations commands change; never run migration on source implicitly. | Wrong-profile URL rejection; protected source target refusal; offline SQL review; upgrade/downgrade tests on disposable databases; migration ownership tests. | Steps 0–1; independent metadata required. |
| 5. Add profile-owned tables and remove cross-domain constraints | Author additive Central schema revisions and Local revisions for surveillance plus approved Local projections/session/audit. Central keeps auth/customer relations. Local retains camera-child relationships and uses local identity projection or UUID fields without cross-database FKs. | Schema creation/alteration on test-only targets. No source migration. | Preserve API response fields and report/camera ownership behavior. | FK graph assertions; preservation of current schema invariants; quota/tenant tests; Local CRUD/report/AI persistence on an isolated local DB. | Steps 1–4; owner-approved projection and table split. |
| 6. Build a deterministic, reviewed test-copy partition tool | Add an explicitly invoked offline/test-only extraction/import utility with source/target safeguards, ID preservation, mapping manifest, unresolved-record quarantine, row/key counts and validation output. Do not make it an application startup hook. | Reads only an owner-approved source copy; writes only disposable distinct targets. | No production API change. | Fixture-based tests covering null/mismatched owner/profile, Owner/shared camera, orphan child, duplicate IDs, preserved UUIDs, rollback of target import and secret exclusion. | Steps 0, 4–5; camera-to-installation mapping and reconciliation rules approved. |
| 7. Separate process imports and local side effects | Refactor `backend/app/main.py` so profile startup imports only required service modules; keep Local AI/go2rtc/uploads startup in Local. Move Local startup row updates into an explicit reviewed migration/configuration path where appropriate. Audit `api/v1/cameras.py`, `ai/processor.py`, upload roots and Electron launch wiring. | No data changes apart from approved profile migration/startup policy. | Central process must not import or start surveillance services; Local behavior remains unchanged. | Import-side-effect tests, Central startup with no Local packages/devices/media directories, Local startup/shutdown, Electron supervision tests. | Steps 2, 4–5; ensure no feature regressions. |
| 8. Validate end-to-end flows and cutover readiness | Run both apps against isolated Central/Local targets; validate existing Owner/customer UX, local camera and AI flows, signed entitlement changes, reporting, media locality, audit/session semantics, backups and reconciliation. | Test-only migration rehearsal and repeatable recovery. | Contract-level integration, failure-mode and backward compatibility validation. | End-to-end owner registration/verification/approval/rejection, activation/device authorization, camera quota and permissions update, local processing/events/reports, entitlement revocation, offline/expiry and restore drill. | Steps 0–7 complete; no unresolved ownership rows; project-owner signoff before any external/customer data transition. |

## 9. Critical blockers and decisions for project-owner approval

1. **Profile metadata strategy:** Should Legacy remain supported with a compatibility-only combined model registry, and for how long? Separate metadata cannot be achieved safely by merely filtering `Base.metadata` at migration time while current model relationships still connect the domains.
2. **Local authorization contract:** Which signed claims and freshness window are required? What is the approved offline grace period and fail-closed behavior after entitlement expiry or Central unavailability?
3. **Device/install model:** Is each customer assigned one Local installation, multiple installations, or a shared deployment? Existing cameras do not identify their correct future installation by themselves.
4. **Camera ownership reconciliation:** How should Owner-owned, shared, null-profile, mismatched-profile, or orphaned camera/resource rows be resolved? No automatic assignment is recommended.
5. **Session and audit semantics:** Which runtime owns Central vs Local refresh sessions, `/profile/sessions`, `/profile/logout-all`, login events, and `/profile/activity`? How does Central revocation reach an offline Local machine?
6. **Cross-database referential integrity:** Should Local projections have local FK constraints, or should Local store validated Central UUIDs without FKs? Either approach must reject unauthorized/mismatched tenant data.
7. **Migration history:** Confirm that root migrations remain Legacy-only and approve separate version tables/baselines. Establish the exact source baseline revision only through approved metadata inspection; it is unknown here.
8. **Data and media policy:** Confirm which development/test media and settings are included in isolated rehearsal copies and how secret-bearing RTSP URLs, screenshots, recordings, and file paths are protected.
9. **Compatibility and transition window:** Decide whether Central/Local APIs must support the current combined Legacy app during rollout and when old desktop clients or old local schemas may be retired.

## 10. Recommendation

The next task should obtain project-owner decisions and approve an isolated-copy rehearsal protocol before provisioning Central/Local targets, migrating any non-disposable target, partitioning data, or starting Phase 4. The existing development/test `DATABASE_URL` remains untouched and is not a Central or Local target.

## 11. Task 2C migration commands and safeguards

The Task 2C implementation report is [PHASE_1_TASK_2C_ALEMBIC_SEPARATION_IMPLEMENTATION.md](./PHASE_1_TASK_2C_ALEMBIC_SEPARATION_IMPLEMENTATION.md). The runtime profile and the matching database URL must be supplied through the approved deployment environment; the configuration files contain no database URL defaults. Do not set the other profile URL for a profile migration.

```powershell
# Central; AEROGUARD_CENTRAL_DATABASE_URL must already be securely configured.
$env:AEROGUARD_RUNTIME_PROFILE = "central"
alembic -c alembic-central.ini upgrade head

# Local; AEROGUARD_LOCAL_DATABASE_URL must already be securely configured.
$env:AEROGUARD_RUNTIME_PROFILE = "local"
alembic -c alembic-local.ini upgrade head

# Legacy only; not part of Task 2C validation.
alembic -c alembic.ini upgrade head
```

Inspect a script history without loading an environment or connecting to a database:

```powershell
alembic -c alembic-central.ini history
alembic -c alembic-central.ini heads
alembic -c alembic-local.ini history
alembic -c alembic-local.ini heads
```

Central uses `CentralBase.metadata`, `alembic_central/versions/`, and `alembic_version_central`; Local uses `LocalBase.metadata`, `alembic_local/versions/`, and `alembic_version_local`. Migration commands require a matching explicit runtime profile and the corresponding profile URL, reject the other profile URL and detectable Legacy-target matches, and never fall back to `DATABASE_URL`. Target comparison cannot establish endpoint identity through aliases, proxies, or DNS; deployment-level verification is still required. Root `alembic.ini`, `alembic/env.py`, and Legacy revisions remain the Legacy history.
