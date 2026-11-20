# AeroGuard Central/Local Runtime and Database Inventory

**Phase:** 1 — Central/Local boundaries and migration inventory  
**Evidence date:** 2026-11-08  
**Status:** Phase 1 inventory remains complete; Phase 2 adds a Central-only customer account summary and customer-facing portal pages. Production data transition remains unauthorized and production readiness is blocked by GAP-01–08.

This inventory describes repository code and migration files only. No production/customer database was contacted. Route security labels describe current dependencies, not a substitute for endpoint-level security review.

## 1. Runtime profile implementation

`backend/app/main.py` now exposes `create_central_app()` and `create_local_app()` with explicit router allowlists. `app.main:app` requires `AEROGUARD_RUNTIME_PROFILE`; missing or unknown values fail fast. Central requires `AEROGUARD_CENTRAL_DATABASE_URL`; Local requires `AEROGUARD_LOCAL_DATABASE_URL`. Either profile rejects generic `DATABASE_URL` and the other profile's URL. Profile engines are created without connecting, and Central/Local startup does not call `Base.metadata.create_all()` or the schema-compatibility `ALTER TABLE` routine.

The former combined assembly is retained only as an explicitly named `legacy` compatibility profile. It requires `AEROGUARD_RUNTIME_PROFILE=legacy`, `AEROGUARD_ALLOW_LEGACY_PROFILE=1`, a generic `DATABASE_URL`, and a non-production environment. It preserves old startup behavior, including schema creation, and is not suitable for packaged or production deployment. Remove it after all callers and tests use explicit profiles and the split schemas have approved migration histories.

The Local Electron launcher now injects `AEROGUARD_RUNTIME_PROFILE=local` and omits inherited generic/Central database URLs. It preserves an explicitly supplied Local URL. No Local database URL is provisioned by this phase; a packaged deployment without one fails closed.

The shared `get_db` dependency is overridden per profile. The Local dashboard WebSocket previously opened the process-global `SessionLocal` directly; it now uses `get_db` for the connection and the profile session factory for authorization rechecks. AI workers likewise receive the Local profile's session factory before Local runtime startup. The ORM model metadata remains shared and is not yet a Central-only or Local-only migration target.

Phase 2 adds a Central-only `GET /api/v1/portal/account` endpoint and customer portal, installation, and download-status pages. The endpoint derives the customer profile from the authenticated identity and returns only the account name, email, verification flag, workflow state, and account state. The Electron login's Create Account links target the configured portal registration route; `frontend/portal-config.json` carries the release origin and exact-origin allowlist, and Electron opens only allowlisted HTTPS portal routes. Development overrides are explicit. No signed installer or trusted release metadata is present, so the customer download remains unavailable.

## 2. Route inventory and ownership matrix

Security labels:

- **A0 — No authentication dependency in the route:** public registration/login/verification/refresh/logout operations or the current unprotected role-list route. Endpoint-specific token validation is noted below where applicable.
- **A1 — Authenticated self-service:** `get_authenticated_user`, `get_self_service_user`, or profile-feature access; tenant ownership varies by operation as noted.
- **A2 — Owner:** `require_owner` checks authenticated platform Owner identity and active status; no customer-tenant filter because the Owner operates centrally.
- **A3 — Tenant administrator:** Admin/Owner role dependency plus `require_tenant_isolation`; resource queries are tenant-scoped.
- **A4 — Local resource:** router-level customer feature and tenant isolation, with per-handler resource-user authorization and ownership checks.
- **A5 — Local AI/report/settings:** router-level feature and tenant isolation, plus handler user/resource dependencies.
- **A6 — Protected local file:** authenticated active identity; path allowlisting and file ownership/tenant/feature checks for protected content.
- **A7 — Local WebSocket:** bearer token in query, active-account and tenant checks, feature check, plus authorization rechecks during the socket session.
- **DB — Database session:** current handlers use `Depends(get_db)`, except where specifically identified. Central/Local app assemblies bind this dependency to their own engine.

| Effective path | Method | Router/module | Required dependency / authentication | Tenant scope | Classification and reason |
|---|---|---|---|---|---|
| `/api/v1/auth/register` | POST | `auth.py` | DB; A0; registration rate limit | Creates canonical central customer/profile | CENTRAL — account registration |
| `/api/v1/auth/login` | POST | `auth.py` | DB; A0; IP/user rate limits; verifies local database credentials | User/profile lookup in the selected database | CENTRAL and LOCAL — same handler is mounted separately in each build; Local identity projection is a blocker (see GAP-01) |
| `/api/v1/auth/me` | GET | `auth.py` | DB; A1 `get_authenticated_user` | Uses current user's customer feature state | CENTRAL and LOCAL — separate runtime instances; Local feature/identity projection is a blocker (GAP-01) |
| `/api/v1/portal/account` | GET | `portal.py` | DB; authenticated customer role and resolved membership | Current authenticated customer's own profile only; pending/inactive states may be read | CENTRAL — safe self-service portal summary; Owner and Local profiles are excluded |
| `/api/v1/auth/refresh` | POST | `auth.py` | DB; A0; validates refresh-token record and account state | User/profile lookup in selected database | CENTRAL and LOCAL — refresh-token store must be separately owned (GAP-01) |
| `/api/v1/auth/verify` | GET | `auth.py` | DB; A0; possession of one-time email token | Central user/profile | CENTRAL — email verification |
| `/api/v1/auth/verify-otp` | POST | `auth.py` | DB; A0; email/OTP lookup | Central user/profile | CENTRAL — email verification |
| `/api/v1/auth/resend-verification` | POST | `auth.py` | DB; A0; registration/auth throttling | Central user/profile | CENTRAL — email verification |
| `/api/v1/auth/logout` | POST | `auth.py` | DB; A0; revokes supplied refresh token | User/token record in selected database | CENTRAL and LOCAL — same handler, separate token stores |
| `/api/v1/owner/features` | GET | `owner.py` | DB not required by handler; A2 | Platform-wide | CENTRAL — Owner feature administration |
| `/api/v1/owner/requests/unread` | GET | `owner.py` | DB; A2 | Platform-wide customer queue | CENTRAL — Owner customer management |
| `/api/v1/owner/requests/under-review` | GET | `owner.py` | DB; A2 | Platform-wide customer queue | CENTRAL — Owner customer management |
| `/api/v1/owner/customers` | GET | `owner.py` | DB; A2 | Platform-wide customer list | CENTRAL — Owner customer management |
| `/api/v1/owner/customers/{customer_profile_id}` | GET | `owner.py` | DB; A2 | Platform-wide customer record | CENTRAL — Owner customer management |
| `/api/v1/owner/customers/{customer_profile_id}/configuration` | PATCH | `owner.py` | DB; A2 | Central customer profile | CENTRAL — account/quota mutation |
| `/api/v1/owner/customers/{customer_profile_id}/under-review` | POST | `owner.py` | DB; A2 | Central customer profile | CENTRAL — approval workflow |
| `/api/v1/owner/customers/{customer_profile_id}/activate` | POST | `owner.py` | DB; A2 | Central customer profile | CENTRAL — account activation |
| `/api/v1/owner/customers/{customer_profile_id}/deactivate` | POST | `owner.py` | DB; A2 | Central customer profile | CENTRAL — account deactivation |
| `/api/v1/owner/customers/{customer_profile_id}/reactivate` | POST | `owner.py` | DB; A2 | Central customer profile | CENTRAL — account reactivation |
| `/api/v1/users/profile` | GET | `users.py` | DB; A1 `require_profile_access` (self-service identity and profile feature unless Owner) | Current user only | CENTRAL — canonical user profile |
| `/api/v1/users/profile/avatar` | GET | `users.py` | DB; A1 self-service identity and profile feature | Own avatar, with Owner-specific access rule | CENTRAL — account profile media; currently coupled to the shared filesystem (GAP-05) |
| `/api/v1/users/profile` | PUT | `users.py` | DB; A1 `require_profile_access` | Current user only | CENTRAL — canonical user profile |
| `/api/v1/users/profile/password` | PUT, POST | `users.py` | DB; A1 `get_self_service_user` | Current user only | CENTRAL — central credential mutation |
| `/api/v1/users/profile/avatar` | POST | `users.py` | DB; A1 `require_profile_access` | Current user only | CENTRAL — account profile media; currently writes under shared backend uploads (GAP-05) |
| `/api/v1/users/roles` | GET | `users.py` | DB; no authentication dependency in current handler | Role catalog | CENTRAL — used by account/user administration; existing unauthenticated exposure is a known gap |
| `/api/v1/users/` | GET, POST | `users.py` | DB; A3 role check and tenant isolation | Customer membership | CENTRAL — customer user administration; Owner behavior is implemented in this router |
| `/api/v1/users/{user_id}` | DELETE | `users.py` | DB; A3 role check and tenant isolation | Customer membership | CENTRAL — customer user administration |
| `/api/v1/users/profile/activity` | GET | `users.py` | DB; A1 `require_profile_access` | Current user only | CENTRAL — account activity history |
| `/api/v1/users/profile/sessions` | GET | `users.py` | DB; A1 `get_self_service_user` | Current user only | CENTRAL — central refresh-token sessions |
| `/api/v1/users/profile/logout-all` | POST | `users.py` | DB; A1 `get_self_service_user` | Current user only | CENTRAL — central refresh-token revocation |
| `/api/v1/users/profile/change-email` | POST | `users.py` | DB; A1 `get_self_service_user` | Current user only | CENTRAL — canonical email change |
| `/api/v1/cameras/` | POST, GET | `cameras.py` | DB; A4 `require_customer_feature("cameras")`, `require_tenant_isolation`, handler resource-user dependency | Customer/camera owner | LOCAL — camera configuration and list |
| `/api/v1/cameras/{camera_id}/zones` | POST, GET | `cameras.py` | DB; A4 plus camera ownership | Customer/camera | LOCAL — restricted-zone data |
| `/api/v1/cameras/{camera_id}/zones/{zone_id}` | DELETE | `cameras.py` | DB; A4 plus camera/zone ownership | Customer/camera | LOCAL — restricted-zone data |
| `/api/v1/cameras/{camera_id}/zones/{zone_id}/tripwire/confirm` | POST | `cameras.py` | DB; A4 plus camera/zone ownership | Customer/camera | LOCAL — local tripwire operation |
| `/api/v1/cameras/{camera_id}/start` | POST | `cameras.py` | DB; A4 plus camera ownership and runtime controls | Customer/camera | LOCAL — starts local capture/processing |
| `/api/v1/cameras/{camera_id}/stop` | POST | `cameras.py` | DB; A4 plus camera ownership and runtime controls | Customer/camera | LOCAL — stops local capture/processing |
| `/api/v1/cameras/{camera_id}` | DELETE | `cameras.py` | DB; A4 plus camera ownership | Customer/camera | LOCAL — camera configuration lifecycle |
| `/api/v1/cameras/{camera_id}/stream` | GET | `cameras.py` | DB; A4 plus camera ownership | Customer/camera | LOCAL — local stream access |
| `/api/v1/ai/events` | GET | `ai.py` | DB; A4 tenant isolation; handler feature/resource checks | Customer/camera | LOCAL — AI event history |
| `/api/v1/ai/events/{event_id}/read` | PATCH | `ai.py` | DB; A4 and alerts feature/resource checks | Customer/camera | LOCAL — AI event state |
| `/api/v1/ai/events/read-all` | POST | `ai.py` | DB; A4 and alerts feature/resource checks | Customer/camera | LOCAL — AI event state |
| `/api/v1/ai/events/{event_id}` | GET | `ai.py` | DB; A4 and alert/analytics feature/resource checks | Customer/camera | LOCAL — AI event details |
| `/api/v1/ai/events/manual` | POST | `ai.py` | DB; A4 and alert/camera feature/resource checks | Customer/camera | LOCAL — local event processing |
| `/api/v1/ai/events/{event_id}/screenshot` | GET | `ai.py` | DB; A4 and alert/analytics feature/resource checks | Customer/camera | LOCAL — screenshot media |
| `/api/v1/reports/summary` | GET | `reports.py` | DB; A5 analytics feature, tenant isolation, resource user | Customer/camera | LOCAL — reports use local detections/events |
| `/api/v1/reports/dashboard` | GET | `reports.py` | DB; A5 | Customer/camera | LOCAL — local analytics |
| `/api/v1/reports/generate` | POST | `reports.py` | DB; A5 | Customer/camera | LOCAL — local report generation |
| `/api/v1/reports/` | GET | `reports.py` | DB; A5 | Customer/camera | LOCAL — local report records |
| `/api/v1/reports/{report_id}` | GET, DELETE | `reports.py` | DB; A5 plus report ownership | Customer/camera | LOCAL — local report records |
| `/api/v1/reports/export/csv` | GET | `reports.py` | DB; A5 plus report ownership | Customer/camera | LOCAL — local report export |
| `/api/v1/reports/export/excel` | GET | `reports.py` | DB; A5 plus report ownership | Customer/camera | LOCAL — local report export |
| `/api/v1/reports/export/pdf` | GET | `reports.py` | DB; A5 plus report ownership | Customer/camera | LOCAL — local report export |
| `/api/v1/settings/` | GET, PUT | `settings.py` | DB; A5 settings feature, tenant isolation, resource user | Customer/user | LOCAL — processing/runtime settings |
| `/api/v1/settings/reset` | POST | `settings.py` | DB; A5 | Customer/user | LOCAL — processing/runtime settings |
| `/uploads/{file_path:path}` | GET | `uploads.py` | DB; A6 authenticated active user, path containment, ownership/tenant/feature checks | Customer/camera for surveillance files | LOCAL — serves screenshots and uploaded media; central avatar handling must be separated |
| `/ws/dashboard` | WEBSOCKET | `websocket_api.py` | DB; A7 signed token, current account/tenant/feature checks and periodic authorization | Customer/camera or platform Owner in legacy assembly | LOCAL — dashboard and local monitoring events; the Local profile does not mount Owner routes |

FastAPI's `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, and `/redoc` are framework-generated in each build; they are not business routes. Central and Local do not currently implement license-signing, subscription-mutation, or device-quota routes; no placeholders were added.

### Route classification notes

- The same four authentication paths (`login`, `me`, `refresh`, `logout`) are built independently in Central and Local from shared handler implementations. They do not share an engine or process. Local operation remains blocked on a defined local identity/role/feature projection and its storage/migration plan.
- `/users/roles` currently has no authentication dependency. It is included only in Central; authorization hardening is a separate gap, not silently compensated for by profile registration.
- The `users` router contains canonical identity, email, password, user-administration, avatar, and session operations; it is Central-only. The Local allowlist does not include that router.
- Database dependency injection does not by itself separate model metadata or fix cross-database foreign keys. A separate schema/migration design is still required before either profile is a deployable separated database.

## 3. SQLAlchemy model and table ownership

All rows below are from `backend/app/models/models.py`. Primary keys and foreign-key dependencies reflect the current model definitions. “Stable ID” means preserve the existing PK and customer/tenant UUID during any future transition; do not remap IDs.

| Model / table | Primary key | Current foreign keys and relationships | Proposed ownership | Migration implications / stable-ID requirement |
|---|---|---|---|---|
| `Role` / `roles` | `role_id` UUID | `User.role_id`; relationship to users | CENTRAL; Local role values are contract/reference data only | Define a local role/claim projection; do not copy central Owner authority into Local |
| `User` / `users` | `user_id` UUID | `role_id -> roles`; `customer_profile_id -> customer_profiles`; self-references `created_by`, `updated_by`; ORM relationships also point to customer profiles and surveillance rows | CENTRAL canonical identity; Local operator identity projection unresolved | Preserve `user_id`; local surveillance currently has direct FKs to users; passwords and central credentials must not be copied as an implicit migration |
| `CustomerProfile` / `customer_profiles` | `customer_profile_id` UUID | `user_id -> users`; relationships to members and feature permissions | CENTRAL canonical tenant identity | Preserve profile UUID; Local tenant anchor should reference the UUID as data, not a cross-database FK |
| `CustomerFeaturePermission` / `customer_feature_permissions` | `permission_id` UUID | `customer_profile_id -> customer_profiles` | CENTRAL; Local signed/local policy projection not yet implemented | Preserve permission identity and unique `(customer_profile_id, feature_key)` semantics |
| `EmailVerificationToken` / `email_verifications` | `token_id` UUID | `user_id -> users` | CENTRAL | Central-only email workflow; local auth must not depend on central verification-token tables |
| `RefreshToken` / `refresh_tokens` | `id` UUID | `user_id -> users` | CENTRAL; Local token ownership unresolved | Current Local auth handler needs a Local token store; do not share central refresh-token database |
| `ActivityLog` / `activity_logs` | `id` UUID | `user_id -> users` | UNRESOLVED / split by event class | Existing shared activity repository logs both account/security events and local operations; define Central audit vs Local operational audit before splitting |
| `SystemSettings` / `system_settings` | `id` integer | No declared FK | LOCAL | Preserve settings rows and abandoned-bag values; migration 003 modifies these values and must not be run without approval |
| `Camera` / `cameras` | `camera_id` UUID | `owner_id -> users`; `customer_profile_id -> customer_profiles`; parent of zones/detections/events | LOCAL surveillance data | Preserve camera UUID and tenant UUID; remove cross-DB FKs only via a reviewed migration; preserve stream/configuration data |
| `RestrictedZone` / `restricted_zones` | `zone_id` UUID | `camera_id -> cameras`; `owner_id -> users`; `customer_profile_id -> customer_profiles`; composite `(camera_id, customer_profile_id) -> cameras` | LOCAL surveillance configuration | Preserve zone and camera UUIDs, polygon, tenant association; cross-DB identity reference requires a Local mapping |
| `Detection` / `detections` | `detection_id` UUID | `camera_id -> cameras`; `owner_id -> users`; `customer_profile_id -> customer_profiles`; composite camera/tenant FK | LOCAL surveillance history | Preserve all detection IDs, camera links, timestamps, tenant IDs |
| `Tracking` / `trackings` | `track_id` UUID | `camera_id -> cameras`; `customer_profile_id -> customer_profiles`; composite camera/tenant FK; unique `(track_id, customer_profile_id)` | LOCAL surveillance history | Preserve track and camera/tenant IDs; downstream `AIEvent` has composite reference |
| `AIEvent` / `ai_events` | `event_id` UUID | `track_id -> trackings`; `camera_id -> cameras`; `detected_by -> users`; `customer_profile_id -> customer_profiles`; composite track/tenant and camera/tenant FKs | LOCAL surveillance/AI history | Preserve event, track, camera, and tenant IDs; retain screenshot paths and metadata |
| `UserSettings` / `user_settings` | `settings_id` UUID | `owner_id -> users`; `customer_profile_id -> customer_profiles` | LOCAL processing/user settings | Preserve settings and tenant IDs; identity ownership needs a Local operator mapping |
| `Report` / `reports` | `report_id` UUID | `owner_id`, `generated_by -> users`; `customer_profile_id -> customer_profiles` | LOCAL reports/history | Preserve report IDs, ownership/tenant IDs, JSON payloads and export history |

There is no distinct upload/media table. File state is represented by filesystem content and paths/metadata such as `User.profile_picture`, `AIEvent.screenshot_path`, camera source URLs, and report/event fields. Avatar storage is currently coupled to the shared backend upload root; surveillance screenshots/uploads are Local-only.

### Cross-database relationship map

The current deployment assumes one relational database. In a split deployment, the following direct FKs cannot remain cross-database:

1. Central `users`/`customer_profiles`/`roles` ↔ Local `cameras`, `restricted_zones`, `detections`, `trackings`, `ai_events`, `reports`, and `user_settings`.
2. `Camera.owner_id` and `customer_profile_id` in Local records point at central identity/profile tables today.
3. `RestrictedZone`, `Detection`, `Tracking`, and `AIEvent` have tenant-composite FKs to camera/tracking tables, in addition to the direct central profile FK.
4. `AIEvent.detected_by`, report creator/owner, settings owner, and local auth/token/audit operations depend on `users`.
5. Central `User` ORM relationships name Local entities. These relationships do not create an inter-service API and must be separated alongside the FK/schema design.

Candidate approach for a later approved transition: preserve canonical UUIDs centrally; create a minimal Local tenant anchor keyed by the existing `customer_profile_id` and a Local principal mapping keyed to the existing `user_id`; use Local-only FK constraints for Local resources and retain Central IDs as indexed UUID reference fields. Never synchronize profile/customer records as a second authority. This is a proposal only, not a migration plan.

## 4. Database and Alembic inventory

- `backend/app/database/session.py` loads `backend/.env` with `python-dotenv` (default behavior does not override existing process environment), then reads generic `DATABASE_URL` for the legacy engine. The configured URL is not evidence of production ownership or topology.
- Alembic is configured in root `alembic.ini`; `sqlalchemy.url` is blank. Root `alembic/env.py` reads generic `DATABASE_URL` and imports the complete `Base.metadata`. There are no Central/Local migration directories, profile selection, or separate metadata registries.
- Revision graph is a single linear chain: `001` → `002_prod_schema_baseline` → `003_abandoned_bag_timeout` → `004_customer_profiles` → `005_restore_abandoned_bag` → `006_customer_tenant_membership`.
- `001` creates a combined identity, settings, camera, media-event, report, and tracking schema.
- `002_prod_schema_baseline` changes the schema to align with a claimed baseline and drops defaults/type-converts columns, including settings columns. It is not a no-op.
- `003_abandoned_bag_timeout` updates `abandoned_bag_seconds` in both settings tables. This inventory phase did not run it or alter those values.
- `004_customer_profiles` adds central customer profile/permission tables and constraints.
- `005_restore_abandoned_bag` conditionally restores values from adoption snapshots, validates row identities, and drops snapshot tables. It can fail or mutate data and must be handled only through an approved, copied-data dry run.
- `006_customer_tenant_membership` adds `customer_profile_id` to users and local resource tables, adds indexes/composite constraints, and expects a single database with `customer_profiles`. It explicitly leaves ambiguous legacy ownership for separate review.
- Existing tests use isolated SQLite engines and/or test-level `DATABASE_URL` values. Phase 1 tests inject isolated engines; no test in this task connects to a configured production database.
- Current startup called `Base.metadata.create_all()` and `_ensure_schema_compatibility()` (including `ALTER TABLE`). These are retained only in the non-production, explicit `legacy` compatibility path. Central/Local startup does not create schemas or run migrations. Applying production migrations remains explicitly out of scope.

Before any later data transition, owner review must approve the database inventory and ownership, cross-database FK plan, migration sequencing, backups, copied-data dry run, stable-ID checksums/row-count reconciliation, rollback, and actual production database ownership. No row counts or checksums can be truthfully reported without an authorized source snapshot.

## 5. Runtime and process inventory

| Component | Current worktree behavior | Central/Local target and Phase 1 implication |
|---|---|---|
| Central customer portal | Phase 2 adds `/portal`, `/install`, and `/download` pages, with the account summary loaded from the Central-only portal endpoint. The installer page is explicitly unavailable until a signed, trusted release exists. | Registration, verification, login, and existing Owner workflows remain reused. The Local profile does not mount the portal account endpoint. |
| FastAPI startup | One `app.main:app` combined app; startup creates tables, runs compatibility ALTERs, reconciles processing status, updates tripwire confirmation, starts go2rtc, and registers stored streams. Shutdown closes AI and stops go2rtc. | Explicit profile assemblies now select route groups and DB dependencies. Central performs no Local startup work. Local does not alter schema, but existing Local data reconciliation and go2rtc startup remain; see GAP-04 for lifecycle hardening. |
| Database | One `DATABASE_URL`, one global engine/session factory, one `Base.metadata`; WebSocket previously opened global sessions directly. | Central/Local use separate required env names, profile-specific engines, and injected `get_db`. WebSocket now uses that dependency. Model metadata and migration ownership remain combined. |
| Electron Main | Current Electron worktree starts or reuses the FastAPI API on loopback; owns/stops a spawned backend child on quit. If a matching API already occupies the port it can reuse it. The Create Account link opens the configured Central registration page in the system browser. | Electron forces `AEROGUARD_RUNTIME_PROFILE=local`, removes generic/Central DB variables, and checks the Local OpenAPI marker before reuse. External renderer navigation is restricted to exact HTTPS origins/routes in `frontend/portal-config.json`. The Local process marker is not an authenticated process challenge; reuse is not production-safe (GAP-04). |
| Customer installer release | `frontend/release/` contains builder configuration and a `win-unpacked` build, but no verified signed customer installer or trusted release metadata. | Customer download remains disabled; do not present unpacked development output as an approved release. |
| go2rtc | Started/stopped by the Local FastAPI service; its process is a backend child, and therefore currently a descendant of Electron when Electron spawned that backend. | No independent Windows Service is introduced. Main process should ultimately own and verify all descendants directly; current reuse/ownership behavior needs a later hardening gate. |
| AI/camera workers | AI engine and camera/RTSP operations are imported/controlled by Local API modules; camera streams are registered during Local API startup. | Not imported as Central routes or started by Central profile. No actual camera/AI start was performed during this implementation. |
| PostgreSQL provisioner | No verified local PostgreSQL provisioning or schema-specific package configuration was found in the inspected source. | Database URL can be independently configured, but Local PostgreSQL provisioning and versioned Local schema remain unresolved and out of scope for this Phase 1 implementation. |
| Data paths | Existing Electron/runtime changes configure persistent data paths; upload and go2rtc log helpers use the configured root. User avatar code has separate shared-path assumptions. | Local database/files remain local. Central avatar storage must be decoupled from Local uploads before production Central use. |

## 6. Gaps and migration blockers

| Gap | Evidence / current behavior | Approved target | Required action | Dependency / status |
|---|---|---|---|---|
| GAP-01 Local identity projection | Local auth routes reuse handlers over `User`, `Role`, `CustomerProfile`, permissions, and refresh-token models. These tables are currently central-owned and have no separate Local mapping schema. | Central identity stays canonical; Local auth uses an explicitly scoped local principal/mapping and never reads Central DB directly. | Define activation-to-local identity provisioning, role/feature projection, password/token ownership, revocation behavior, and stable UUID references; add Local models/migrations only after schema ownership approval. | Blocks operational Local auth; IN PROGRESS/BLOCKED pending schema design |
| GAP-02 Combined schema and migration graph | Single `Base.metadata`; one Alembic history with cross-domain revisions 001-006; no Central/Local migration branches. | Independent database ownership and safe, versioned schema deployment. | Design separate metadata and migration histories, including removal/replacement of cross-DB FKs; do not autogenerate or run migrations against existing DBs before review. | Blocks production Central/Local database split; BLOCKED pending owner review |
| GAP-03 Production database ownership | Only generic `DATABASE_URL` is referenced by current configuration/Alembic; no confirmed deployment mapping. | Central DB owns identity/control plane; Local DB owns surveillance data. | Obtain deployment owner and authoritative current DB/data-root inventory; never infer from a URL or connect during Phase 1. | BLOCKED pending owner/deployment evidence |
| GAP-04 Runtime ownership and identity | Electron checks the OpenAPI title and Local profile marker, but the marker is unauthenticated. FastAPI starts go2rtc and manages startup data tasks. | Electron owns the complete Local process tree; no Central process is reused by Desktop; shutdown stops all Local runtime processes. | Add an authenticated per-launch backend identity/ownership challenge and explicitly validate child-process ancestry; align go2rtc lifecycle after review. | Production process-ownership hardening not completed in Phase 1 |
| GAP-05 Avatar/media path split | `users.py` imports `resolve_upload_file` and writes avatar files under a backend-local uploads directory; protected upload API also serves surveillance media. | Central account media and Local surveillance media have distinct storage and routes. | Define Central avatar storage/serving path, and ensure the Local-only protected-media router cannot be reached by Central. | Blocks production Central avatar operation; future implementation |
| GAP-06 Legacy compatibility app | Explicit `legacy` assembly still mounts all groups and retains create_all/schema compatibility startup. | No combined app in production or packaged deployment. | Remove after callers/tests use Central/Local and separate approved schemas are available; production guard and Electron Local selection are implemented. | Temporary non-production compatibility path; removal criterion documented |
| GAP-07 Unauthenticated role list | `GET /api/v1/users/roles` has only a DB dependency. | Central administration APIs require suitable authorization. | Review intended access and add/verify authorization without changing current behavior until owner/API compatibility review. | Security follow-up; not a profile-route overlap |
| GAP-08 Local schema provisioning | Local profile requires a dedicated Local database URL but no local PostgreSQL provisioner or Local migration history exists. | Electron-managed PostgreSQL starts with existing persistent data and explicit migrations. | Confirm package/runtime and Local schema plan in the authorized phase; no schema is created by profile startup. | Blocks first-time separated Local deployment |

## 7. Data safety statement

Phase 1 did not connect to a production/customer database, inspect credentials, run Alembic, create or alter any production schema, copy/delete customer data, change customer/tenant IDs, or modify `abandoned_bag_seconds`. Camera configurations, zones, recordings, screenshots, detections, alerts, reports, and history were not changed. Migration row counts, checksums, and dry-run results are not available because no authorized copy of production data was provided.
