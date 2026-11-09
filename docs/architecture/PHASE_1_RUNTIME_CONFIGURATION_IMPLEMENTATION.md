# Phase 1 — Runtime Database Configuration Implementation

**Date:** 2026-11-08  
**Scope:** Runtime profile and database connection selection only.  
**Status:** Implemented in the current worktree; review requested before the next task.  
**Safety:** No `.env` values were read for inspection, copied, logged, or included here. The existing `.env` files were not edited. No production/existing database was contacted, no migration was run, and no accounts or records were created or changed.

## 1. Initial Git working-tree state

Before editing, `git status --short` showed a dirty worktree on branch `main`. Existing Phase 1-3 changes were present; none were reverted, staged, or committed.

Pre-existing modified files included:

- Backend: `backend/app/ai/processor.py`; API auth, owner, uploads and WebSocket modules; Owner CLI; auth middleware; database session; main app; models and schemas; go2rtc; and Owner CLI/customer-management tests.
- Frontend: package manifests/lockfile, `App.tsx`, Arabic/English translations, auth and Owner pages, API/Owner services, TypeScript config, and Vite config.

Pre-existing untracked paths included:

- `AEROGUARD_AUDIT_REPORT.md`, migration `007_owner_rejection_metadata.py`, and `apply_aeroguard_electron_runtime_patch.cjs`.
- Backend portal/runtime paths/runtime profile/packaging and runtime/customer-portal tests.
- Existing `docs/architecture/` and `docs/audit/` materials.
- Electron runtime, installer/build configuration and resources, release output, portal configuration, frontend config/pages/types, and timestamped backup files.

The implementation was integrated with the pre-existing edits in the session, runtime, and Electron configuration files. No unrelated worktree changes were changed or cleaned.

## 2. Root cause of the `.env` configuration conflict

`backend/app/database/session.py` calls `load_dotenv()` for `backend/.env`. This correctly preserves the existing behavior for non-database settings, but it also places the legacy `DATABASE_URL` into `os.environ`.

The previous `resolve_database_url()` treated the presence of `DATABASE_URL` as a conflict for Central and Local, even when the profile's own URL was explicitly configured. In addition, the legacy engine initialization condition allowed engine creation when the profile was unset. That did not provide a safe guarantee that only an explicitly selected legacy runtime could initialize the legacy engine.

The conflict was in configuration selection, not a need to change the legacy `.env` file. The change keeps that file intact, makes profile URL selection explicit, and treats the legacy URL only as a protected target for comparison.

## 3. Exact implementation changes

### Python profile URL validation

In [backend/app/core/runtime_profile.py](../../backend/app/core/runtime_profile.py):

- Central requires `AEROGUARD_CENTRAL_DATABASE_URL`; Local requires `AEROGUARD_LOCAL_DATABASE_URL`; Legacy requires `DATABASE_URL`.
- Central/Local do not fall back to `DATABASE_URL`.
- A Central runtime rejects Local URL configuration, and a Local runtime rejects Central URL configuration. If both are present and their parsed targets match, the failure explicitly reports that the targets must differ; otherwise the conflicting profile setting is rejected.
- Database URL syntax is parsed with SQLAlchemy. Configuration errors identify only the variable name and do not include the URL or its credentials.
- For Central/Local, a configured URL is rejected if its normalized target matches the protected legacy URL. Target comparison does not use username, password, or query parameters. For PostgreSQL it compares backend, host, port (including the PostgreSQL default), and database; for SQLite it compares the normalized database path.
- If the legacy URL cannot be parsed, legacy-target comparison is skipped (“where possible”); the selected Central/Local URL must still parse and is never sourced from the legacy variable.
- Legacy's existing explicit selection and non-production opt-in requirement remain.

### Engine and session isolation

In [backend/app/database/session.py](../../backend/app/database/session.py):

- Existing dotenv loading remains in place for non-database settings.
- The legacy `DATABASE_URL` module setting and legacy engine are available only when `AEROGUARD_RUNTIME_PROFILE=legacy` is explicitly selected. An unset, Central, Local, or invalid profile does not initialize the legacy engine.
- `create_profile_engine()` resolves only the requested profile URL and uses the legacy URL captured at module initialization only as a protected-target comparison input.
- Profile app dependency overrides continue binding requests to the session factory created for that profile. The generic `get_db()` remains legacy-only and fails explicitly when the legacy engine is not configured.
- The mapped models and schema were not changed.

### Electron Local runtime

In [frontend/electron/runtime-config.cjs](../../frontend/electron/runtime-config.cjs):

- The spawned backend explicitly uses the Local runtime and must receive `AEROGUARD_LOCAL_DATABASE_URL`; missing or malformed Local configuration fails before spawning the backend.
- The Local URL is passed through explicitly. Inherited `DATABASE_URL`, `AEROGUARD_CENTRAL_DATABASE_URL`, and legacy-profile opt-in are removed from the child environment.
- Where URLs can be parsed, Electron rejects a Local target matching an inherited legacy or Central target. Error messages do not include connection credentials.
- No Local URL is invented, and PostgreSQL installation/provisioning was not added. The existing backend supervision and shutdown code in `main.cjs` was not changed.

## 4. Database selection behavior

| Runtime | Selected configuration | Legacy URL behavior | Other profile URL |
|---|---|---|---|
| Central | `AEROGUARD_CENTRAL_DATABASE_URL` only | Not selected; matching protected target is rejected where parseable | Any Local URL configuration is rejected |
| Local | `AEROGUARD_LOCAL_DATABASE_URL` only | Not selected; matching protected target is rejected where parseable | Any Central URL configuration is rejected |
| Legacy | `DATABASE_URL` only | Preserved for explicitly selected, non-production legacy runtime with opt-in | Not selected by profile engine creation |

`AEROGUARD_RUNTIME_PROFILE` remains explicit. Missing and unknown profiles fail safely. The existing legacy URL is not copied into either profile variable and its source file is untouched.

## 5. Tests executed and actual results

Commands were run from their relevant project directories:

1. `python -m pytest tests/test_runtime_profiles.py tests/test_owner_cli.py -q` — **23 passed**.
2. `node --test electron/runtime-config.test.cjs` — **9 passed**.
3. `python -m compileall -q app/core/runtime_profile.py app/database/session.py tests/test_runtime_profiles.py` — **passed**.

The tests cover missing/unknown profiles; required profile URLs and no legacy fallback; selecting explicit profile URLs with a legacy value in a temporary test `.env`; invalid URL errors without echoing URL text; protected-legacy-target detection; rejection of other-profile URL configuration and shared targets; profile-engine URL selection; app request session binding; explicit Legacy URL selection; Electron Local selection, stripping legacy/Central variables, and missing/invalid/shared-target failures.

The Owner CLI regression uses a temporary SQLite database created by the test. Profile-engine tests create SQLite engines but do not open database connections. No test contacted PostgreSQL or the protected existing database.

The backend tests emitted existing SQLAlchemy, Pydantic, and FastAPI deprecation warnings. No test failed.

## 6. Files modified for this task

- [backend/app/core/runtime_profile.py](../../backend/app/core/runtime_profile.py)
- [backend/app/database/session.py](../../backend/app/database/session.py)
- [backend/tests/test_runtime_profiles.py](../../backend/tests/test_runtime_profiles.py)
- [frontend/electron/runtime-config.cjs](../../frontend/electron/runtime-config.cjs)
- [frontend/electron/runtime-config.test.cjs](../../frontend/electron/runtime-config.test.cjs)
- [docs/architecture/CENTRAL_LOCAL_SEPARATION_AUDIT.md](./CENTRAL_LOCAL_SEPARATION_AUDIT.md) — corrected the prior audit's runtime-configuration statements to reflect this implementation.
- This report: `docs/architecture/PHASE_1_RUNTIME_CONFIGURATION_IMPLEMENTATION.md`.

Several listed source/test files already had uncommitted changes or were untracked before this task; the edits above preserve and extend that work rather than replacing it.

## 7. Remaining limitations and blockers

- The Desktop still requires an explicitly supplied Local database URL; no PostgreSQL installation, provisioning, upgrade, backup, or restore workflow was implemented.
- Database URL target comparison is configuration validation, not a connectivity check. It cannot prove that aliases, DNS, proxies, or server-side routing point to different physical databases.
- The runtime still has one shared SQLAlchemy model graph and Alembic history, and Local identity/authorization still uses models also owned by Central. These are separate approved tasks, not part of this configuration change.
- Existing Electron profile-marker checks do not authenticate the backend process. No process-authentication or entitlement functionality was introduced.
- No schema, API business logic, UI, account, customer data, or `.env` content was changed.
- A production deployment must provide independent Central and Local database targets and validate them through an approved deployment process before any database connection or migration.

## 8. Safety confirmation

The existing `.env` files and `DATABASE_URL` value were not modified. No `.env` contents were inspected for this implementation report or exposed in test output. No production/existing database was accessed, no migration or schema initialization was run, and no database records or accounts were changed. No branch change, staging, commit, reset, revert, or cleanup was performed.

**Next step:** Return this report for project-owner review. Do not start schema separation, data migration, identity projection, or Phase 4 without separate approval.
