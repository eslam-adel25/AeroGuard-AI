# Phase 7 — Local PostgreSQL, Backup, and Restore

**Status: INITIAL AUDIT RECORDED — implementation has not started.**

This baseline reflects the repository worktree before Phase 7 implementation.
Keep this initial matrix unchanged and record implementation results and final
statuses in separate sections.

## 1. Initial feature audit matrix

| Capability | Initial status | Audit finding |
|---|---|---|
| Local PostgreSQL discovery | MISSING | No approved PostgreSQL binary discovery or executable/version validation exists in Electron or the backend. |
| PostgreSQL runtime provisioning | MISSING | No PostgreSQL cluster initialization or runtime lifecycle manager exists. |
| Local cluster initialization | MISSING | No `initdb` orchestration, secure initial role, or idempotent provisioning state exists. |
| Customer-local database creation | MISSING | Main requires an externally supplied `AEROGUARD_LOCAL_DATABASE_URL`; it does not create a database. |
| Secure database credentials | PARTIALLY IMPLEMENTED | Electron `safeStorage` protects Desktop credentials, but no database credentials are generated or stored through it. |
| Local-only database connection | PARTIALLY IMPLEMENTED | Runtime profile resolution requires `AEROGUARD_LOCAL_DATABASE_URL`, strips Central and Legacy variables from the child, and rejects matching protected targets. Main does not produce a Local URL. |
| Electron PostgreSQL supervision | MISSING | Electron supervises the Local FastAPI child; no PostgreSQL child is managed. |
| Backend readiness integration | PARTIALLY IMPLEMENTED | Main probes FastAPI OpenAPI and requires the Local profile, but has no PostgreSQL health/readiness dependency or database identity check. |
| Local Alembic initialization | PARTIALLY IMPLEMENTED | A separate Local Alembic config/environment and migrations exist, but Main does not invoke them as part of provisioning or startup. |
| Startup schema verification | MISSING | Local startup has no expected Local Alembic revision/table check; it runs runtime services after opening the configured engine. |
| Database backup | MISSING | No Local database backup manager exists. |
| Media backup | MISSING | Files live outside PostgreSQL; no media inventory/capture or backup implementation exists. |
| Backup integrity verification | MISSING | No backup manifest, checksum verification, or PostgreSQL archive validation exists. |
| Backup encryption | MISSING | Existing Electron credential encryption is not a customer backup encryption mechanism. |
| Restore preflight | MISSING | No manifest/archive/media preflight exists. |
| Safe restore/recovery | MISSING | No staged restore, recovery copy, rollback, or restore authorization exists. |
| Backup/restore tests | MISSING | No Local backup or restore tests exist. |
| Uninstall data preservation | PARTIALLY IMPLEMENTED | NSIS sets `deleteAppDataOnUninstall: false`; no installed/uninstalled behavior test or backup retention verification exists. |

## 2. Initial repository audit

### Electron and packaging

- `frontend/electron/main.cjs` owns startup of a single Local FastAPI child,
  verifies its OpenAPI title/profile, and stops its Windows process tree using
  `taskkill.exe /PID ... /T /F`. There is no PostgreSQL child, Job Object
  integration, database-ready probe, Alembic invocation, or ordered database
  shutdown. `before-quit` currently initiates process termination without
  awaiting FastAPI or database shutdown.
- `frontend/electron/runtime-config.cjs` provides the canonical Windows data
  root (`%LOCALAPPDATA%\\AeroGuard`, unless `AEROGUARD_DATA_DIR` overrides it)
  and constructs the Local child environment. The Local database URL is
  mandatory and Central/Legacy variables are stripped; no Local URL is
  generated.
- `frontend/electron/preload.cjs` exposes narrow connect/disconnect account
  IPC only. The existing Electron `safeStorage`-backed store protects Desktop
  OAuth credentials but not database or backup keys.
- `frontend/electron-builder.config.cjs` packages the Electron app and
  `installer-resources/AeroGuardBackend`; that resource folder currently has no
  tracked runtime binaries. NSIS uses per-user installation and explicitly
  sets `deleteAppDataOnUninstall: false`.
- No PostgreSQL version or distribution is currently pinned in source. No
  `postgres.exe`, `initdb.exe`, `pg_ctl.exe`, `pg_dump.exe`, or `pg_restore.exe`
  is defined as an approved packaged runtime. No distribution or artifact
  authenticity decision has been verified; provisioning must remain blocked
  until that is resolved.

### Local database and migration architecture

- `backend/app/core/runtime_profile.py` requires an explicit Local database
  URL and rejects conflicting Central/Legacy targets. `backend/app/main.py`
  constructs profile-specific engines without implicit schema creation.
- `backend/app/database/session.py` preserves the Legacy-only
  `DATABASE_URL` path and delegates Central/Local URL selection to the explicit
  profile resolver. Do not change these profile-selection rules.
- `backend/app/core/runtime_paths.py` resolves uploads/logs beneath
  `AEROGUARD_DATA_DIR`; without an override, its backend fallback is the
  backend directory. Electron sets the approved Local data-root environment
  for its child.
- `alembic-local.ini`, `alembic_local/env.py`, and
  `backend/app/migrations/profile_config.py` form a distinct Local migration
  environment. The source graph is `47edb328c859` ->
  `c9317d50a6e2`; the environment requires the explicit Local profile and
  `AEROGUARD_LOCAL_DATABASE_URL`.
- Local ORM metadata is separate from Central and Legacy metadata. Existing
  Local models include customer/user projections and surveillance/configuration
  tables. Phase 7 must use only these models and this migration environment.

### Customer data and media locations

- Uploaded assets use the runtime upload root. The current file API has
  `avatars/`, `ai_events/`, and `videos/` path handling; screenshots are
  referenced by `AIEvent.screenshot_path`, uploaded videos by
  `Camera.stream_url`, and avatars by the user profile URL.
- Reports and configuration records are in the database; report export files
  are generated on demand and are not linked to persistent report rows.
- No complete database-referenced media enumerator, backup manifest, media
  checksum inventory, or safe restore mapping exists.

### Backups, restore, and database health

- No application Local backup/restore service, schedule, status API/UI, media
  consistency barrier, or database health/readiness endpoint was found.
- No trusted PostgreSQL executable discovery, runtime version check, runtime
  distribution verification, cluster security configuration, credential
  provisioning, or archive validation is present.
- No persistent database was connected during this audit. No `.env` file was
  opened. The Legacy database was not contacted.

## 3. Safety constraints for implementation

- Preserve the existing Electron Main process boundary and runtime supervisor;
  extend it rather than introducing a competing supervisor.
- Keep all PostgreSQL operations Local-only and use
  `AEROGUARD_LOCAL_DATABASE_URL` with the Local Alembic environment. Never use
  `DATABASE_URL` as a Local fallback.
- Do not choose or download a PostgreSQL distribution until supported-version,
  Windows x64, license, source authenticity, and checksum/signature evidence
  have been verified.
- Do not connect to a persistent database or apply migrations unless its
  Local test identity and independently validated backup meet the task's
  requirements. Do not read backend `.env` files.
- Preserve all customer data; no restore or provisioning failure may delete or
  reset an existing data directory.

## 4. PostgreSQL runtime and distribution decision

The official PostgreSQL Windows download page identifies EDB's Windows x64
installer and binary archive as supported Windows distribution routes. The EDB
archive page describes its binaries as suitable for expert embedding. The
official PostgreSQL support table lists PostgreSQL 17.11 as supported through
November 8, 2029, and the PostgreSQL license page grants permissive use and
redistribution subject to its notice requirements:

- [PostgreSQL Windows downloads](https://www.postgresql.org/download/windows/)
- [EDB PostgreSQL binary archives](https://www.enterprisedb.com/download-postgresql-binaries)
- [PostgreSQL support/versioning](https://www.postgresql.org/support/versioning/)
- [PostgreSQL license](https://www.postgresql.org/about/licence/)

PostgreSQL 17.11 is therefore an evaluated candidate, **not an approved or
selected runtime**. A PostgreSQL 17.10 installation was discovered at
`C:\\Program Files\\PostgreSQL\\17\\bin`; its `postgres`, `initdb`, `pg_ctl`,
`pg_dump`, and `pg_restore` tools report version 17.10, and the executable
metadata names the PostgreSQL Global Development Group. The binaries were not
started and no database was contacted. The installation is not packaged with
AeroGuard, and its publisher signature/provenance was not verified. The
installed 17.10 minor is behind the official 17.11 maintenance release.
The official EDB archive listing does not publish an artifact checksum or
signature in the material inspected, and the repository contains no verified
artifact, provenance lock, or bundled PostgreSQL tools. In accordance with
the requirement to verify artifact authenticity, no runtime was downloaded,
installed, or added to packaging. Provisioning and actual database
backup/restore remain blocked until an approved artifact and verifiable
signature/checksum are supplied or established.

## 5. Implementation results

### 5.1 Final feature matrix

| Capability | Final status | Current result |
|---|---|---|
| Local PostgreSQL discovery | PARTIALLY IMPLEMENTED / BLOCKED | A pinned-manifest validator checks the required tool set, hashes, PE x64 architecture, and versions; no approved artifact exists and the validator is not wired into Main. |
| PostgreSQL runtime provisioning | BLOCKED | No trusted binaries are available to initialize or supervise. |
| Local cluster initialization | BLOCKED | No approved `initdb` or cluster configuration is available. |
| Customer-local database creation | BLOCKED | Main still requires an externally supplied Local URL; no database/role is created. |
| Secure database credentials | MISSING | Desktop OAuth secrets use Electron `safeStorage`, but database credentials are not generated or sealed in Main. |
| Local-only database connection | PARTIALLY IMPLEMENTED | Electron rejects non-PostgreSQL and non-loopback Local URLs; URL generation and a local PostgreSQL listener are not implemented. |
| Electron PostgreSQL supervision | MISSING | The existing Local FastAPI supervisor remains unchanged; manifest validation is not integrated and there is no PostgreSQL child lifecycle. |
| Backend readiness integration | PARTIALLY IMPLEMENTED | Existing FastAPI Local-profile readiness remains; PostgreSQL process/database/schema readiness is not checked. |
| Local Alembic initialization | PARTIALLY IMPLEMENTED | Local migration files/config remain available, but provisioning/startup does not invoke them. |
| Startup schema verification | MISSING | No startup revision/table verification was added. |
| Database backup | PARTIALLY IMPLEMENTED | A package builder accepts archive and media factories inside a caller-provided quiescence context; actual `pg_dump`, identity checks, and archive creation are not wired or tested against PostgreSQL. |
| Media backup | PARTIALLY IMPLEMENTED | Local references can be enumerated and copied/verified, with an encrypted package format; database-reference consistency is not guaranteed by an application barrier. |
| Backup integrity verification | PARTIALLY IMPLEMENTED | AES-GCM authentication, ZIP path/manifest/media/database SHA-256 checks, and `pg_restore --list` preflight exist; PostgreSQL validation was mocked. |
| Backup encryption | PARTIALLY IMPLEMENTED | AES-256-GCM and Windows DPAPI current-user key wrapping are implemented and unit-tested; package operations are not integrated with the app. |
| Restore preflight | PARTIALLY IMPLEMENTED | Encrypted package decryption, staging, manifest/path/checksum checks, and archive-list preflight exist; there is no target database identity check. |
| Safe restore/recovery | MISSING | No staging database, rollback, or active-state switch exists. |
| Backup/restore tests | PARTIALLY IMPLEMENTED | Package, AES-GCM tamper rejection, DPAPI, mocked archive validation, media checks, and manifest tests exist; no real PostgreSQL integration tests exist. |
| Uninstall data preservation | PARTIALLY IMPLEMENTED | Existing installer config preserves app data, but actual Windows install/uninstall/reinstall was not exercised. |

### 5.2 Existing Electron/runtime components reused

- Main still owns the existing Local FastAPI process and Local application
  lifecycle. No competing PostgreSQL process supervisor was introduced.
- `runtime-config.cjs` remains responsible for the Local child environment and
  canonical data root. It now requires a loopback PostgreSQL URL and rejects
  SQLite or non-loopback database URLs for the Windows Desktop child.
- Existing exact Central/Legacy URL separation remains intact: the Local
  database URL is still explicit, and Central/Legacy variables are removed
  from the Local child environment.
- Existing Electron `safeStorage` remains dedicated to Desktop OAuth
  credentials; it was not repurposed as an unreviewed backup-encryption
  mechanism.
- Existing NSIS per-user install continues to set
  `deleteAppDataOnUninstall: false`.

### 5.3 Local data directory and media path changes

The canonical root remains `%LOCALAPPDATA%\\AeroGuard` by default, with the
existing explicit `AEROGUARD_DATA_DIR` override. The following media writers
now use the shared runtime upload-root resolver and its `avatars`, `ai_events`,
and `videos` subdirectories:

- AI event screenshots.
- Uploaded camera video files.
- Profile avatars.

When no override is set, the resolver retains the backend-root fallback,
preserving the pre-existing non-Desktop development/Legacy default. The
changes do not move existing files. Existing database records can contain
absolute paths into the former backend/application directory; those files are
not migrated automatically and may require an explicit, validated data
transition before upgrades/reinstall can be considered safe.

### 5.4 Provisioning, startup, and security behavior

- No PostgreSQL startup/provisioning sequence was added because the approved
  runtime artifact is unresolved. The current Main process still starts the
  Local backend directly, which requires an explicit
  `AEROGUARD_LOCAL_DATABASE_URL`.
- Electron now rejects a Desktop database URL that is not PostgreSQL or does
  not use `localhost`, `127.0.0.1`, or `::1`. This enforces a loopback client
  target but does **not** configure or verify the server's bind address.
- No database credentials are generated, placed into `safeStorage`, or
  dynamically supplied by a PostgreSQL manager. The explicit URL remains in
  the Local child environment; no database password was added to command-line
  arguments, renderer state, manifests, or logs by this work.
- No Windows ACL provisioning, SCRAM initialization, dedicated PostgreSQL
  roles, graceful PostgreSQL shutdown, process health monitor, or Job Object
  integration was implemented.
- `alembic_local/env.py` remains the only Local migration environment. The
  verified source graph remains `47edb328c859` ->
  `c9317d50a6e2`. No migration was created and no `create_all()` path was
  added.

### 5.5 Media snapshot behavior and guarantees

`backend/app/services/local_backup.py` is a Local-only media snapshot
foundation. It enumerates `AIEvent.screenshot_path`, the
`event_metadata.screenshot_paths` list, and `Camera.stream_url` for uploaded
videos using the Local ORM models. It rejects non-Local sessions, missing or
outside-root references, traversal, invalid metadata, and unsafe destination
paths. It copies into non-overwriting paths, compares source size/time/hash
around capture, and verifies copied files against path/size/SHA-256 entries.

This helper does **not** dump PostgreSQL, coordinate an application-level
database/media maintenance window, detect database-reference changes during
capture, set filesystem ACLs, or restore data. It is not exposed as a user
backup action and must not be presented as a complete or point-in-time-
consistent backup.

### 5.6 Encryption, restore, and data preservation

- `backend/app/services/local_backup_package.py` implements a versioned
  envelope using a unique random 256-bit AES-GCM key and 96-bit nonce per
  package. Windows DPAPI protects the key for the current Windows user.
  Backups are expected to be restorable only under the same Windows user
  profile; cross-user and cross-device recovery are not implemented.
- The package builder requires database-archive and media-inventory factories
  to run while a caller-provided barrier yields an affirmative quiescence
  result. No application-wide barrier exists or is wired, so this is a tested
  interface contract—not an operational consistency guarantee.
- Preflight decrypts to staging, rejects traversal/symlink ZIP entries,
  verifies database and media hashes, and invokes `pg_restore --list`. The
  PostgreSQL command was mocked in tests. No staged database restore, media
  promotion, rollback, database identity check, or post-restore health check
  was added.
- No backup/restore IPC, status/progress API, Settings UI, or authorization
  flow was added.
- No periodic schedule was added.
- Uninstall configuration preserves app data at the configuration level, but
  managed PostgreSQL data-directory and upgrade/reinstall preservation
  behavior remain unverified because AeroGuard has no provisioned Local cluster.
- Local media paths newly written use `AEROGUARD_DATA_DIR`; existing media
  referenced from previous install/backend paths are not copied, rewritten, or
  deleted. No account deactivation, subscription expiry, device revocation, or
  logout path in this task deletes Local data.

### 5.7 Modified and newly created files

- `backend/app/core/runtime_paths.py`: added a validated single-component
  upload subdirectory resolver beneath the canonical root.
- `backend/app/services/ai_service.py`: route AI screenshot writes through the
  canonical Local upload tree.
- `backend/app/api/v1/cameras.py`: route uploaded video writes through the
  canonical Local upload tree.
- `backend/app/api/v1/users.py`: route avatar writes through the canonical
  upload tree.
- `backend/app/services/local_backup.py`: add Local-only referenced-media
  enumeration, path-safe copy, change detection, and checksum verification.
- `backend/tests/test_runtime_paths.py` and
  `backend/tests/test_local_backup_media.py`: cover data-root paths,
  traversal rejection, Local profile restriction, media inventory, copy,
  checksums, source mutation, and non-overwrite behavior.
- `frontend/electron/runtime-config.cjs` and
  `frontend/electron/runtime-config.test.cjs`: require a loopback PostgreSQL
  target for Desktop Local runtime configuration.
- `frontend/electron/postgres-runtime.cjs` and
  `frontend/electron/postgres-runtime.test.cjs`: validate an explicitly pinned
  manifest and PostgreSQL tool hashes/version/architecture. No approved
  manifest exists and the validator is not wired into Main startup.
- `backend/app/services/local_backup_package.py`: add AES-256-GCM package
  encryption, Windows DPAPI current-user key protection, manifest/checksum
  validation, safe staging extraction, and `pg_restore --list` preflight. This
  is a foundation, not a production backup or restore manager.
- `backend/tests/test_local_backup_package.py`: cover encryption/decryption,
  tampering, malformed manifests, mocked archive validation, quiescence
  contract, Windows DPAPI round-trip, and package/media integrity.
- `docs/EnvVars.md`: document the Desktop Local loopback requirement and
  canonical customer-data root.
- This report records the initial audit and the final outcome.

### 5.8 Migration and database status

No schema migration was created or applied. No persistent database was
connected. Local schema/migration tests use isolated test fixtures; the Phase
7 media tests use temporary files and a fake Local session. No `.env` file was
read: Python test commands set `PYTHON_DOTENV_DISABLED=true`. No persistent
Central or Legacy database was accessed.

### 5.9 Tests executed

| Command | Result |
|---|---|
| `$env:PYTHON_DOTENV_DISABLED='true'; $env:PYTHONPATH='backend'; pytest -q backend/tests/test_local_backup_media.py backend/tests/test_runtime_paths.py` | PASS — 15 tests |
| `$env:PYTHON_DOTENV_DISABLED='true'; $env:PYTHONPATH='backend'; pytest -q backend/tests/test_local_backup_media.py backend/tests/test_runtime_paths.py backend/tests/test_profile_alembic.py backend/tests/test_runtime_profiles.py` | PASS — 51 tests |
| `$env:PYTHON_DOTENV_DISABLED='true'; $env:PYTHONPATH='backend'; pytest -q backend/tests/test_local_backup_package.py backend/tests/test_local_backup_media.py` | PASS — 16 tests; PostgreSQL archive validator mocked |
| `node --check frontend/electron/postgres-runtime.cjs; node --test frontend/electron/*.test.cjs` | PASS — 28 tests |
| `$env:PYTHON_DOTENV_DISABLED='true'; $env:PYTHONPATH='backend'; pytest -q backend/tests` | PASS — 396 tests, 168 warnings, 61.78 seconds |
| `Set-Location frontend; npm run build` | PASS — TypeScript and production build; Vite reports large-chunk and ineffective dynamic-import warnings |
| `Set-Location frontend; npm run lint` | PASS — 0 errors, 3 warnings (two packaged matplotlib warnings; one existing `Reports.tsx` hook-dependency warning) |
| `Set-Location frontend; npm run dist:win:dir` | PASS — Windows x64 unpacked packaging; code signing skipped, no installer install/uninstall exercise |
| `git diff --check` | PASS — no whitespace errors |
| `$env:PYTHONPATH='backend'; python -m compileall -q backend/app/services/local_backup_package.py backend/tests/test_local_backup_package.py` | PASS |

The focused Electron test run initially found one stale expected test URL after
the loopback-only guard was added; the expectation was updated to
`127.0.0.1`, and the final Electron suite passed.

### 5.10 Windows-specific validation and operational blockers

Tests ran in the Windows development environment. The DPAPI current-user key
protect/unprotect round-trip test passed on Windows. The Electron URL guard
accepts IPv4/IPv6 loopback and rejects remote PostgreSQL and SQLite URLs.
PostgreSQL manifest tests validate mocked binaries; database dump and restore
commands were not run against real PostgreSQL.
The installed PostgreSQL 17.10 utility versions and file metadata were
inspected without starting the server or connecting to a database. The
installation's authenticity was not verified, so it was not used for
provisioning or backup/restore. An unpacked Windows x64 package was built,
but no installer was installed or uninstalled. PostgreSQL process
startup/shutdown, cluster permissions, Windows ACLs, credential storage,
actual `pg_dump`/`pg_restore` operations, staged restore, and rollback were
not tested. No packaged runtime or authenticated PostgreSQL binary
distribution was added.

Remaining prerequisites for a safe complete implementation:

1. Approve an exact PostgreSQL Windows x64 artifact and version with licensing
   notices and independently verifiable publisher signature/checksum; record
   its provenance and package hash.
2. Package and test the approved runtime, then implement the single Main-owned
   Local PostgreSQL manager, credentials, cluster provisioning, loopback
   server configuration, health checks, graceful shutdown, and Local Alembic
   flow.
3. Implement and wire an application maintenance barrier, `pg_dump`
   orchestration, verified database identity/schema metadata, authenticated
   backup/restore authorization and UI, staged restore, rollback, and
   post-restore checks using disposable PostgreSQL databases.
4. Define and test the safe transition for existing absolute media paths and
   external customer data across upgrade, uninstall, and reinstall.
5. Exercise the resulting lifecycle using disposable Windows PostgreSQL
   instances and test the actual installer preservation behavior.

Local PostgreSQL is **not yet confirmed loopback-only**: only the client URL is
restricted. No PostgreSQL server was provisioned or bound. New code does not
send media to Central; media inventory and copying are local filesystem
operations. Database credential generation and OS-backed credential storage
are unimplemented. Backup AES-GCM and same-user DPAPI key protection exist in
an unintegrated package foundation; no database password or backup key is
placed in the renderer, command-line arguments, or manifest.

### 5.11 Phase 7 completion status

**Phase 7 is NOT COMPLETE.** Canonical media-path resolution, loopback-target
validation, pinned-runtime validation helpers, Local media snapshot
primitives, and an encrypted package/preflight foundation are implemented.
Verified PostgreSQL provisioning/supervision, secure database credentials,
real database backup, an operational consistency barrier, restore, rollback,
UI, and verified data preservation remain incomplete or blocked.
No later phase was started. No migration or persistent database change was
made, and no Git changes were staged or committed.
