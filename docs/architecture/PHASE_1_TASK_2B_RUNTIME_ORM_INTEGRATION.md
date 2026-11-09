# Phase 1 / Task 2B — Runtime ORM Integration

**Status:** Central, Local, and Legacy application construction now select profile-specific ORM mappings, and runtime-facing repositories/routes use the session-bound mapping bundle. Local identity activation remains intentionally fail-closed until a verified Central identity exchange is implemented.
**Safety:** No `.env` values were read by the test launchers; `dotenv.load_dotenv` was patched to a no-op before importing the application. Tests use isolated SQLite engines. No production database was contacted, migration was run, data was copied, or file was staged or committed.

## 1. Initial Git state and preservation

The repository was on branch `main` with a dirty worktree before this task. It contained substantial pre-existing backend, frontend, packaging, audit, migration, and architecture work, including untracked files. There was no clean baseline from which to attribute every current worktree change exclusively to Task 2B. All existing changes were preserved; no reset, cleanup, staging, or commit was performed.

## 2. Runtime selection and session binding

[`backend/app/models/runtime_models.py`](../../backend/app/models/runtime_models.py) defines immutable `RuntimeModels` bundles for `central`, `local`, and `legacy`. `bind_models` binds the selected bundle and profile to each app-created SQLAlchemy session through `Session.info`; consumers resolve models through `models_for_session`. Legacy sessions and untagged Legacy test doubles retain Legacy mappings. A Central or Local-tagged session without its expected binding raises an explicit error rather than falling back.

[`backend/app/main.py`](../../backend/app/main.py) builds distinct profile applications and binds a profile-specific session factory. Central mounts Central account, Owner, and portal routes without importing surveillance execution modules during router assembly. Local mounts surveillance routes and uses Local models. Legacy retains its combined router/model compatibility path. The historical session factory compatibility attributes are preserved.

## 3. Runtime wiring

- Auth middleware, tenant resolution, customer-feature checks, Central account and Owner APIs, and Owner CLI resolve mapped classes from the current session.
- Activity, token, user, camera, AI, detection, report, and settings repositories use the selected bundle. AI processing and camera/report/WebSocket paths likewise resolve runtime mappings from their sessions.
- Local tenant/profile, entitlement, feature, and camera quota checks query Local projection and surveillance mappings. Local sessions use `LocalSessionRepository`; Central refresh and email-verification tokens reject Local use.
- Central and Local use the independent mappings introduced in Task 2A; Legacy continues to use the combined mappings.

## 4. Local identity safety boundary

The internal `VerifiedCentralIdentity` contract and `resolve_local_identity_projection` validate an existing Local identity projection and active customer entitlement. The helper is not exposed as a public activation endpoint and is not yet invoked by a Central-to-Local exchange.

Local username/password authentication and dependent identity flows remain unavailable and return 503 until that approved verification exchange exists. This prevents Local authentication from silently treating a Central credential or refresh token as a Local identity. No credentials or identity data are synchronized by this task.

## 5. Files

Created:

- [`backend/app/models/runtime_models.py`](../../backend/app/models/runtime_models.py)
- [`backend/tests/test_runtime_orm_integration.py`](../../backend/tests/test_runtime_orm_integration.py)
- This report.

Runtime integration changes were made in:

- [`backend/app/main.py`](../../backend/app/main.py), [`backend/app/database/session.py`](../../backend/app/database/session.py), and [`backend/app/models/models.py`](../../backend/app/models/models.py)
- [`backend/app/core/auth_middleware.py`](../../backend/app/core/auth_middleware.py), [`backend/app/core/customer_features.py`](../../backend/app/core/customer_features.py), and [`backend/app/core/tenant.py`](../../backend/app/core/tenant.py)
- [`backend/app/api/v1/auth.py`](../../backend/app/api/v1/auth.py), [`backend/app/api/v1/owner.py`](../../backend/app/api/v1/owner.py), [`backend/app/api/v1/users.py`](../../backend/app/api/v1/users.py), [`backend/app/api/v1/portal.py`](../../backend/app/api/v1/portal.py), [`backend/app/api/v1/cameras.py`](../../backend/app/api/v1/cameras.py), [`backend/app/api/v1/ai.py`](../../backend/app/api/v1/ai.py), [`backend/app/api/v1/reports.py`](../../backend/app/api/v1/reports.py), [`backend/app/api/v1/settings.py`](../../backend/app/api/v1/settings.py), [`backend/app/api/v1/uploads.py`](../../backend/app/api/v1/uploads.py), and [`backend/app/api/v1/websocket_api.py`](../../backend/app/api/v1/websocket_api.py)
- [`backend/app/repositories/`](../../backend/app/repositories/), [`backend/app/services/ai_service.py`](../../backend/app/services/ai_service.py), [`backend/app/services/camera_service.py`](../../backend/app/services/camera_service.py), [`backend/app/services/camera_status.py`](../../backend/app/services/camera_status.py), [`backend/app/services/report_service.py`](../../backend/app/services/report_service.py), [`backend/app/ai/processor.py`](../../backend/app/ai/processor.py), and [`backend/app/cli/create_owner.py`](../../backend/app/cli/create_owner.py)
- [`backend/app/schemas/schemas.py`](../../backend/app/schemas/schemas.py) and the existing Owner workflow tests were updated alongside the already-present Owner API behavior.

The repository was already dirty, so the file list describes relevant integration surfaces, not a clean-branch attribution of every line in those files.

## 6. Tests and actual results

The following regression groups completed successfully with `dotenv.load_dotenv` patched to a no-op:

| Test group | Result |
|---|---:|
| `test_runtime_orm_integration.py` | 2 passed |
| `test_runtime_orm_integration.py`, `test_orm_metadata_separation.py`, `test_runtime_profiles.py` | 31 passed |
| `test_orm_metadata_separation.py`, `test_runtime_profiles.py`, `test_owner_cli.py`, `test_owner_customer_management.py`, `test_auth_lifecycle.py` | 58 passed |
| Customer feature enforcement, reports, camera ownership, tenant isolation, WebSocket authorization | 24 passed |
| AI event finalization, detection persistence, customer portal, report authorization, upload authorization, camera status | 37 passed |

Deprecation warnings were emitted by existing Pydantic/FastAPI and datetime call sites. No test failure remained in the targeted runs.

A broader combined invocation of these suites was stopped after more than three minutes without producing test output; it is not counted as a completed validation result. The focused runs above completed independently.

## 7. Remaining work and blockers

1. Implement and approve the authenticated Central-to-Local identity exchange before enabling Local login, `/me`, refresh, or logout.
2. Define projection synchronization, entitlement freshness/offline behavior, installation identity, and revocation semantics.
3. Create and review separate Central/Local migration environments and test-data partitioning. The existing Legacy Alembic history remains combined; no migration or schema deployment was performed.
4. Inspect existing Local data and resolve ambiguous tenant/resource ownership before any production transition. No database rows were inspected or reassigned.

## 8. Safety confirmation

No `.env` contents were read or modified. Test launchers disabled dotenv loading before importing application code. Only isolated SQLite test databases were used; no production or development database was contacted. No Alembic command, data copy, stage, or commit was performed. Pre-existing worktree changes remain untouched.
