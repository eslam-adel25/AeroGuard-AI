# Phase 1 / Task 2C — Alembic Separation Implementation

**Status:** Central and Local have independent Alembic environments and schema-only baseline revisions. The root Alembic history remains Legacy-only. No application database was migrated.
**Safety:** No `.env` values were read or changed. Migration validation used only temporary or in-memory SQLite databases; PostgreSQL checks generated offline SQL without connecting. No data was copied, and nothing was staged or committed.

## 1. Initial Git state and preservation

The branch was `main`. The worktree was already substantially dirty from earlier Phase 1–3 and Tasks 1, 2A, and 2B work, including unrelated backend, frontend, packaging, audit, and migration files. The existing untracked root revision `alembic/versions/007_owner_rejection_metadata.py` was present before Task 2C. All that work was preserved. No branch change, reset, cleanup, staging, or commit was performed.

The root `alembic.ini`, `alembic/env.py`, and root revisions 001–007 were not modified. The Legacy root configuration continues to point to `alembic/` and its combined Legacy metadata.

## 2. Migration structures

Central:

- Configuration: [`alembic-central.ini`](../../alembic-central.ini)
- Environment: [`alembic_central/env.py`](../../alembic_central/env.py)
- Revisions: [`alembic_central/versions/`](../../alembic_central/versions)
- Metadata: `CentralBase.metadata` only
- Version table: `alembic_version_central`
- Baseline: [`bfd7afb97a2f_central_schema_baseline.py`](../../alembic_central/versions/bfd7afb97a2f_central_schema_baseline.py)

Local:

- Configuration: [`alembic-local.ini`](../../alembic-local.ini)
- Environment: [`alembic_local/env.py`](../../alembic_local/env.py)
- Revisions: [`alembic_local/versions/`](../../alembic_local/versions)
- Metadata: `LocalBase.metadata` only
- Version table: `alembic_version_local`
- Baseline: [`47edb328c859_local_schema_baseline.py`](../../alembic_local/versions/47edb328c859_local_schema_baseline.py)

Each environment imports only its own profile registry/metadata and shared profile URL validation. Neither imports FastAPI startup, the session module, AI processing, camera services, or go2rtc. The separate configs contain no database URL default. Migrations are not invoked by application startup.

## 3. Baseline inventory and schema behavior

Central baseline creates exactly these seven metadata-owned tables:

`roles`, `users`, `customer_profiles`, `customer_feature_permissions`, `email_verifications`, `refresh_tokens`, `activity_logs`.

Local baseline creates exactly these thirteen metadata-owned tables:

`system_settings`, `cameras`, `restricted_zones`, `detections`, `trackings`, `ai_events`, `reports`, `user_settings`, `activity_logs`, `local_sessions`, `local_identity_users`, `local_customer_profiles`, `local_feature_entitlements`.

Both baselines are generated from the current approved metadata and create only tables, indexes, constraints, and foreign keys. They contain no data inserts, updates, default-setting rewrites, adoption-snapshot operations, or references to the other profile’s owned tables. UUIDs retain the project’s GUID behavior via [`backend/app/models/types.py`](../../backend/app/models/types.py), shared with the existing Legacy model import surface.

Local camera, zone, detection, tracking, AI-event, and report relationships remain inside Local metadata. Central’s cyclic user/profile relationship is created explicitly after both tables exist; SQLite uses a batch table alteration to preserve the same FK, while PostgreSQL emits the FK after table creation.

Upgrade paths are non-destructive and schema-only. An explicit downgrade removes only the objects created by that profile baseline; it was tested only against disposable SQLite databases. No Legacy or existing target was downgraded.

## 4. Target URL and profile safeguards

[`backend/app/migrations/profile_config.py`](../../backend/app/migrations/profile_config.py) validates migration configuration before an online connection or offline SQL generation:

- `AEROGUARD_RUNTIME_PROFILE` must explicitly match `central` or `local`.
- Central requires `AEROGUARD_CENTRAL_DATABASE_URL`; Local requires `AEROGUARD_LOCAL_DATABASE_URL`.
- Missing, malformed, unsupported, or wrong-profile URLs fail explicitly. `DATABASE_URL` is never a fallback.
- The other profile URL must not be configured for a migration command. Matching Central/Local targets and cross-profile configuration are rejected.
- A detectable match with the process-provided protected `DATABASE_URL` target is rejected.
- Any non-empty `sqlalchemy.url` in the profile Alembic config is rejected. Passwords and connection strings are not included in validation errors.

Target comparison is a configuration guard, not endpoint identity proof. DNS aliases, proxies, and deployment routing require separate operational verification. Because `.env` files are intentionally not read, a Legacy URL available only in an `.env` file cannot be compared here; the explicit profile URL is still required and is never sourced from that file.

## 5. Commands

Set the matching runtime profile and securely provision the corresponding profile URL in the process environment before running a migration. Do not configure the other profile URL for the same migration.

```powershell
# Central
$env:AEROGUARD_RUNTIME_PROFILE = "central"
alembic -c alembic-central.ini upgrade head

# Local
$env:AEROGUARD_RUNTIME_PROFILE = "local"
alembic -c alembic-local.ini upgrade head

# Legacy history; not run as part of Task 2C
alembic -c alembic.ini upgrade head
```

Inspect revisions without loading an environment or connecting to a database:

```powershell
alembic -c alembic-central.ini history
alembic -c alembic-central.ini heads
alembic -c alembic-local.ini history
alembic -c alembic-local.ini heads
```

## 6. Tests and actual results

All test launchers patched `dotenv.load_dotenv` to a no-op before importing application code.

| Validation | Result |
|---|---:|
| `tests/test_profile_alembic.py` | 16 passed |
| ORM metadata, runtime ORM/profile, auth lifecycle, Owner CLI/customer lifecycle group | 74 passed |
| Customer portal, feature enforcement, camera ownership, tenant isolation, WebSocket authorization | 25 passed |
| AI event finalization, detection persistence, report authorization/service, upload authorization, camera status | 36 passed |
| Python AST syntax check for the new/changed migration and model modules | 9 files parsed |
| `git diff --check` on the implementation paths | Passed |

The migration tests verify URL/profile rejection and credential redaction, no Legacy or `.ini` URL fallback, Legacy root history preservation, metadata ownership and FK closure, exact table inventory, columns/nullability/server-default presence/PKs/indexes/unique/check constraints, version-table separation, Local tenant-composite FKs, no data-changing upgrade operations, independent SQLite upgrade/downgrade/re-upgrade, and profile isolation.

The documented Central and Local CLI `upgrade head` commands also exited successfully against disposable SQLite files in the repository’s test directory; those two specifically named temporary files were removed after the command runs.

PostgreSQL offline SQL generation was tested for both profiles using placeholder URLs and no connection. It compiled the UUID columns and owned table DDL, and confirmed the deferred Central user/profile FK is present. No PostgreSQL server was contacted. PostgreSQL execution, dialect-specific constraint behavior, and deployment-target verification still require a separately approved disposable PostgreSQL environment.

A single combined invocation of the portal, feature, camera, tenant, AI, report, upload, and WebSocket suites was stopped after more than two minutes without output and is incomplete. The same test files were then run as two smaller focused groups; both completed successfully as shown above.

## 7. Files created or modified

Created:

- [`alembic-central.ini`](../../alembic-central.ini), [`alembic-local.ini`](../../alembic-local.ini)
- [`alembic_central/env.py`](../../alembic_central/env.py), [`alembic_central/script.py.mako`](../../alembic_central/script.py.mako), [`alembic_central/versions/`](../../alembic_central/versions)
- [`alembic_local/env.py`](../../alembic_local/env.py), [`alembic_local/script.py.mako`](../../alembic_local/script.py.mako), [`alembic_local/versions/`](../../alembic_local/versions)
- [`backend/app/migrations/profile_config.py`](../../backend/app/migrations/profile_config.py)
- [`backend/app/models/types.py`](../../backend/app/models/types.py)
- [`backend/tests/test_profile_alembic.py`](../../backend/tests/test_profile_alembic.py)
- This report.

Modified:

- [`backend/app/models/models.py`](../../backend/app/models/models.py) now imports/re-exports the shared GUID type while retaining its Legacy mappings and existing changes.
- [`docs/architecture/PHASE_1_ORM_AND_MIGRATION_SEPARATION_BLUEPRINT.md`](./PHASE_1_ORM_AND_MIGRATION_SEPARATION_BLUEPRINT.md) now records the Task 2C status, paths, safeguards, and commands.

The pre-existing dirty changes in shared model/runtime files were preserved and not attributed wholesale to Task 2C.

## 8. Remaining blockers before data partition

1. Obtain project-owner approval for the test-copy source, target topology, backup/recovery plan, and camera/resource ownership reconciliation.
2. Provision distinct disposable PostgreSQL Central and Local databases and validate actual PostgreSQL execution before any non-test migration.
3. Decide and implement the verified Central-to-Local identity/entitlement exchange and projection synchronization policy.
4. Review the pre-existing untracked Legacy revision 007 through the normal project process; Task 2C did not edit or reconcile it.
5. Only after approvals, design a test-data partition/reconciliation rehearsal. Task 2C includes no copying, provisioning, or partitioning utility.

## 9. Stop and safety confirmation

No `.env` file was read or modified. No existing development or production database was contacted. No root Legacy migration was run. The only online migration executions used disposable SQLite files, which were removed; SQLite integration tests used temporary databases. PostgreSQL verification was offline compilation only. No records, Owner/customer accounts, or settings were changed. No branch switch, stage, or commit was performed.
