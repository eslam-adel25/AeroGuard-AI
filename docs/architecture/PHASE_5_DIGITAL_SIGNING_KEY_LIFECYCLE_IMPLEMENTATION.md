# Phase 5 — Digital Signing and Key Lifecycle

**Status: IMPLEMENTED IN CODE — Central deployment remains blocked pending safe migration and key-provider provisioning.**

## Initial audit matrix

| Capability | Initial status | Evidence and interpretation |
|---|---|---|
| Ed25519 key generation | MISSING | `cryptography` is installed and includes Ed25519 primitives, but no project code generates signing keys. |
| Private-key protection | MISSING | No signing-key provider or protected key storage exists. Existing `SECRET_KEY`/`JWT_SECRET` are HMAC authentication settings, not license signing keys. |
| Public-key storage and distribution | MISSING | No key registry, JWKS endpoint, or public signing-key publication code exists. |
| JWS signing | MISSING | Existing authentication tokens use `python-jose` and the configured symmetric JWT algorithm; there is no EdDSA license-artifact signer. |
| JWS verification | MISSING | No license-artifact verifier exists in Central, Local, or Desktop code. |
| Key identification (`kid`) | MISSING | No signing-key identifier or JOSE `kid` handling exists. |
| Key lifecycle and rotation | MISSING | No pending/active/retired/revoked key state machine or rotation workflow exists. |
| Key revocation | MISSING | No signing-key revocation mechanism exists. |
| Cryptographic audit logging | PARTIAL | Central `ActivityLog` is already available and is suitable for lifecycle audit events, but no signing-key operations are audited. |
| Central/Local key separation | PARTIAL | Existing runtime engines, ORM metadata, and migration environments isolate Central from Local and Legacy. No key system exists yet to enforce Central-only private-key access. |

This matrix describes the implementation state before Phase 5 changes. The
Phase 4 report records that its Central migration was not applied to a
persistent database.

## Existing cryptographic and key infrastructure found

- `backend/app/core/security.py` uses `python-jose` for application
  authentication JWTs, with an HMAC algorithm selected from configuration.
  This is not a license signer and will not be reused to sign license
  artifacts.
- `backend/requirements.txt` already declares `python-jose[cryptography]`;
  the packaged backend lock includes `cryptography`. Ed25519 key generation
  and operations are available through the installed `cryptography` library.
- Repository searches found no existing Ed25519, EdDSA, license JWS/JWKS,
  PEM/JWK key-management, KMS/secret-manager provider, or key-rotation code.
- `docs/Security.md` recommends a managed secret store for existing
  application secrets, but the codebase has no configured KMS or secret
  provider to reuse.
- Frontend/Electron and Local source contain no license signature verifier or
  public-key synchronization. Desktop packaging includes a Local backend, but
  Phase 5 will not add signing keys or activation behavior to it.

## Existing components to reuse

- Phase 4 Central license/subscription models and
  `license_authority.effective_license` / `central_feature_keys` provide the
  authoritative state for future signed snapshots.
- `CentralBase`, `models_for_session`, and `alembic_central` provide the
  Central-only persistence boundary.
- `owner.require_owner` and the existing `ActivityLog` support platform-Owner
  administration and audit records.
- `create_central_app` is the appropriate public-key distribution boundary.
  Local and Legacy app router sets remain separate.

## Migration baseline and deployment state

The Central migration chain currently contains the baseline revision
`bfd7afb97a2f` followed by Phase 4 revision `c081fac4b37a`. The Phase 4 report
states that `c081fac4b37a` was not applied to a persistent database because
the exact Central test database identity and a validated backup could not be
confirmed. Phase 5 schema changes, if needed, must depend on `c081fac4b37a`;
historical migrations will not be rewritten. No persistent database migration
will be attempted without the database-identity and backup checks required by
the task.

## Implemented components

- Added the Central-only `CentralSigningKey` registry with EdDSA algorithm
  constraint, key lifecycle timestamps/actors, replacement linkage, public JWK
  and thumbprint, provider reference, and a partial unique index allowing at
  most one active key per issuer.
- Added `license_signing` for Ed25519 key generation, protected storage,
  key-pair/self-test checks, strict JWS compact signing and verification,
  lifecycle transitions, JWKS publication, and entitlement-derived artifact
  issuance. Claims are generated from the effective Central license and
  subscription; callers cannot supply arbitrary claim payloads.
- Claims pin schema version, issuer and audience and include license,
  customer, and subscription IDs; independent license/subscription states;
  `iat`, `nbf`, and short `exp`; `jti`; separate camera/device quotas; effective
  features; and entitlement version. TTL defaults to one hour and is capped at
  one day.
- Verification pins `EdDSA`, requires `kid` and `typ: JWT`, rejects malformed
  or duplicate JSON members, checks the registered key state and signature,
  and validates claims, issuer/audience, and time bounds.
- Key states are `pending`, `active`, `retired`, and `revoked`. Rotation
  self-tests a pending key, retires the previous key before activating its
  replacement, and records the relationship and audit events transactionally.
  Retired public keys remain available to verify unexpired artifacts; revoked
  keys are excluded from JWKS and rejected by Central verification.
- Added Owner-only Central API operations to list, rotate, activate, and revoke
  keys. Failed lifecycle operations are audited. Public verification keys are
  available at `/api/v1/.well-known/jwks.json`; the response contains only
  active/retired public JWKs and sets a 60-second cache lifetime.
- Existing Central feature-permission changes now advance the active license
  entitlement version so future snapshots can identify entitlement changes.
  This does not invalidate already-issued offline snapshots.

## Private-key handling and security boundaries

- The protected-file provider requires an absolute storage directory outside
  the repository. POSIX storage is restricted to service ownership, directory
  mode `0700`, and key-file mode `0600`. Windows key files are encrypted with
  current-user DPAPI. The provider fails closed if it is not configured or
  storage protections cannot be validated.
- Private key bytes are not stored in the database, source tree, frontend, or
  API responses. The Central registry stores only public key metadata and a
  provider reference. The configured provider directory was not provisioned
  or tested as a deployment resource in this task.
- No KMS/secret-manager integration exists in the repository; the provider
  abstraction leaves room for a managed provider later. No local activation,
  local key synchronization, Desktop verifier, payment processing, or later
  phase signing-token work was added.
- Artifacts are immutable, short-lived snapshots. A valid signature does not
  establish current subscription status. Revocation is reflected by Central
  immediately and by cached public-key consumers after cache expiry; it cannot
  instantly reach disconnected/offline consumers.
- Key lifecycle controls are exposed through Owner-authorized APIs. No
  dedicated frontend signing-key management panel was added.

## Existing components reused

- `CentralBase`, `models_for_session`, and the Central Alembic environment
  provide Central-only ORM and schema isolation.
- `license_authority.effective_license` and `central_feature_keys` provide
  authoritative subscription/license/feature/quota values.
- Existing `CustomerFeaturePermission` and `FEATURE_KEYS` remain the feature
  source; no duplicate entitlement system was introduced.
- `owner.require_owner` authorizes lifecycle endpoints, and Central
  `ActivityLog` records successful and failed operations.
- `create_central_app` is the only runtime mounting the signing router.
  Local and Legacy routes/models do not expose signing operations or key
  registry metadata.

## Files changed and reasons

| File | Reason |
|---|---|
| `backend/app/models/central.py` | Add the Central signing-key registry model and lifecycle constraints. |
| `backend/app/models/runtime_models.py` | Bind the key model only to the Central runtime. |
| `alembic_central/versions/f5d1a2c9b473_central_signing_key_registry.py` | Create the Central-only registry table and active-key uniqueness constraint after the Phase 4 revision. |
| `backend/app/services/license_signing.py` | Implement protected key storage, Ed25519/JWS operations, claims validation, lifecycle, JWKS, and artifact derivation. |
| `backend/app/api/v1/signing.py` | Add public JWKS and Owner-only key lifecycle endpoints with audit/error handling. |
| `backend/app/main.py` | Mount signing endpoints only in Central app construction. |
| `backend/app/schemas/schemas.py` | Define Owner key lifecycle request/response shapes without private-key fields. |
| `backend/app/api/v1/owner.py` | Advance signed-entitlement version when Central feature permissions change. |
| `backend/app/services/license_authority.py` | Provide licensed feature keys independently from the currently granted subset, enabling safe feature permission edits; retain effective entitlement calculation. |
| `backend/tests/test_digital_signing.py` | Cover provider protection, signing/verification, malformed and invalid artifacts, lifecycle, API authorization, JWKS secrecy, audit, entitlements, and runtime isolation. |
| `backend/tests/test_profile_alembic.py` | Assert the Phase 5 revision is in the Central migration chain and validate disposable migration behavior. |
| `backend/tests/test_runtime_profiles.py` | Assert signing endpoints remain isolated to the Central app. |
| `docs/Security.md` | Document key storage requirements, JWKS, artifact snapshot semantics, and offline revocation limits. |
| `docs/architecture/PHASE_5_DIGITAL_SIGNING_KEY_LIFECYCLE_IMPLEMENTATION.md` | Record the initial audit, implementation, validation, deployment status, and remaining blockers. |

No Local ORM schema, Legacy schema/migration, Electron packaging, or frontend
file was modified for Phase 5.

## Database migration and backup status

- Added migration `f5d1a2c9b473`, dependent on Phase 4 revision
  `c081fac4b37a`. The migration chain was exercised using disposable SQLite
  databases, and PostgreSQL migration SQL was compiled offline.
- **No persistent database was connected to or migrated.** The prerequisite
  Phase 4 migration is also not applied to a persistent database. A safe
  Central target could not be established; therefore
  `SELECT current_database()` was not run, no backup was taken or validated,
  and the migration was left unapplied.
- The Legacy database was not contacted or modified. No Local schema or
  migration was changed.
- Before deployment, provision the exact Central test database, verify its
  identity is exactly `aeroguard_central_test` and distinct from Legacy, take
  and validate a backup, then apply the Central migration chain. Do not use an
  unidentified or production database.

## API and UI changes

- Owner lifecycle APIs: `GET /api/v1/owner/signing-keys`,
  `POST /api/v1/owner/signing-keys/rotate`,
  `POST /api/v1/owner/signing-keys/{kid}/activate`, and
  `POST /api/v1/owner/signing-keys/{kid}/revoke`.
- Public key publication: `GET /api/v1/.well-known/jwks.json`.
- No frontend controls were added; lifecycle operations are currently
  available only through the authenticated Owner API.
- No Local/Legacy route exposure, local activation, or consumer-side license
  verifier was introduced.

## Tests and validation

- Focused Phase 5 and Central/runtime regression selection:
  `python -m pytest tests/test_digital_signing.py tests/test_profile_alembic.py tests/test_orm_metadata_separation.py tests/test_license_authority.py tests/test_owner_customer_management.py tests/test_runtime_profiles.py -q`
  (from `backend/`) — **105 passed, 86 warnings**.
- Full backend test directory:
  `python -m pytest tests -q --tb=short` (from `backend/`) —
  **374 passed, 160 warnings**.
- Migration-specific focused tests:
  `python -m pytest tests/test_profile_alembic.py::test_disposable_sqlite_baselines_upgrade_downgrade_and_isolate tests/test_profile_alembic.py::test_postgresql_offline_sql_compiles_without_connecting -q`
  — **4 passed**.
- A repository-root `python -m pytest -q` attempt did not collect because
  `backend/tmp_register_test.py` makes an HTTP request to localhost at import
  time. That script was left untouched; running the complete maintained
  `tests/` suite succeeded as recorded above.
- Frontend build was not rerun because Phase 5 changed no frontend files.
  Existing Pydantic/FastAPI deprecation warnings remain.

## Remaining blockers and completion status

1. The Central migration is not deployed; the database identity and validated
   backup prerequisites have not been satisfied.
2. `AEROGUARD_CENTRAL_SIGNING_KEY_DIR` must be provisioned for the Central
   service identity and validated in the deployment environment before key
   rotation can operate.
3. There is no dedicated Owner UI for key administration and no Local/Desktop
   verifier or key synchronization. Offline revocation is therefore bounded
   by cached JWKS and artifact expiry.
4. Phase 4 remains partially implemented as recorded in
   `PHASE_4_LICENSE_AUTHORITY_IMPLEMENTATION.md`; its device quota enforcement
   and safe persistent migration remain outstanding. Phase 5 did not start
   Phase 6 or later work.

**Phase 5 status: IMPLEMENTED AND REGRESSION-TESTED IN CODE; NOT DEPLOYED.**
The Central Ed25519 signer, lifecycle controls, public-key publication,
security checks, and focused/full backend tests are implemented. Operational
use remains blocked until the Central migration and protected key storage are
provisioned under the required safety checks. This status does not imply a
persistent database migration or production key deployment.
