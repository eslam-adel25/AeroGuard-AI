# Phase 6 — Desktop OAuth and Device Binding

**Status: AUDIT RECORDED — implementation has not started.**

This initial matrix and inventory were recorded after examining the current
worktree and before changing implementation files. It reflects the state at
the start of Phase 6; statuses must be updated in the final implementation
section without rewriting this baseline.

## 1. Initial audit matrix

| Capability | Initial status | Existing implementation and audit finding |
|---|---|---|
| Electron Main authentication integration | MISSING | `frontend/electron/main.cjs` owns Local backend startup/shutdown and BrowserWindow creation, but has no authentication state, IPC handlers, OAuth orchestration, credential storage, or device-key handling. |
| External browser authentication | PARTIAL | `electron/portal-config.cjs` allows selected Central portal URLs through `shell.openExternal`; no account-connect flow opens a browser. |
| Loopback/deep-link callback | MISSING | Electron imports HTTP/network modules for its Local UI server and backend checks. There is no OAuth callback listener, custom protocol registration, or authorization callback validation. |
| OAuth Authorization Code | MISSING | Central `backend/app/api/v1/auth.py` exposes username/password login and refresh/logout only; it has no OAuth authorization, code, client, or token endpoint. |
| PKCE S256 | MISSING | No challenge/verifier generation or validation was found in the Electron or backend code. |
| Central authorization code storage/exchange | MISSING | No one-use authorization-code record or exchange endpoint exists. |
| Refresh-token rotation | PARTIAL | Central login stores a raw random refresh token in `refresh_tokens`; `/auth/refresh` returns only a new access token, does not rotate/revoke the refresh token, and does not bind it to a device. |
| Device identity/key storage | MISSING | No installation identity, key pair, `safeStorage`, Windows Credential Manager, or device-key code exists. |
| Central device registry | MISSING | Central models have subscriptions, licenses, and signing keys, but no customer device table. |
| Device quota enforcement | PARTIAL | Phase 4 plan/subscription/license snapshots include `max_device_count`, and `license_authority.central_device_quota` reads the effective value. No device registry/count enforcement exists. |
| Device revocation | MISSING | No Central device lifecycle or linked token-family revocation exists. |
| Customer device management | MISSING | Customer Portal exposes account/subscription/payment details but no devices. |
| Owner device management | MISSING | Owner Customer Details has subscription and feature controls, but no device records or controls. |
| Central-to-Local identity exchange | BLOCKED | `VerifiedCentralIdentity` and `resolve_local_identity_projection` exist in `core/auth_middleware.py`; however, no signed/one-use handoff, Central exchange endpoint, or trusted Electron-to-Local delivery exists. Local authentication explicitly returns 503 pending Central verification. |
| Local session creation | BLOCKED | `LocalSession` is mapped to the Local `local_sessions` table (renamed from Legacy `refresh_tokens`); `LocalSessionRepository` can create/revoke records, but Local auth routes fail closed and no trusted identity path creates a session. |

Related security capabilities also absent at baseline:

| Capability | Initial status | Finding |
|---|---|---|
| DPoP proof validation and replay protection | MISSING | `cryptography` and `python-jose` are present, but no DPoP implementation or DPoP-specific database state exists. |
| Central-issued desktop-scoped token | MISSING | Existing access JWTs are ordinary application tokens using the configured symmetric algorithm; there is no Desktop scope or DPoP confirmation claim. |
| Protected Electron token/device-key store | MISSING | Electron has no credential store integration. Renderer API code stores Local bearer token in `localStorage`; that is not suitable for Central/Desktop secrets. |
| Central/Local/Legacy schema isolation | COMPLETE | `CentralBase`, `LocalBase`, runtime model binding, and distinct Central/Local Alembic environments exist. |

## 2. Existing components found and intended reuse

### Electron Desktop

- `frontend/electron/main.cjs` is the trusted process boundary and owns
  BrowserWindow creation, Local FastAPI process supervision, packaged UI
  hosting, and application shutdown. Its existing Local runtime lifecycle must
  remain intact.
- `frontend/electron/preload.cjs` exposes only the boolean `isDesktop` and
  currently defines no IPC API. A future authentication bridge must add only
  narrow, sender-validated methods.
- `frontend/electron/portal-config.cjs` provides HTTPS portal-origin validation,
  route allowlisting, external navigation interception, and
  `shell.openExternal`. It can be extended for the authorization route without
  allowing arbitrary URLs.
- `frontend/electron/runtime-config.cjs` constrains the child backend to the
  Local profile and strips Central and Legacy database URLs. It must not be
  used to pass credentials.
- `frontend/electron-builder.config.cjs` packages the Electron source and
  Local backend as a Windows NSIS installer. It has no OAuth/device-key
  resources or authentication-specific packaging behavior.
- Existing Electron tests cover portal URL allowlisting and Local runtime
  configuration only; there are no Main/preload authentication tests.

### Central authentication and Phase 4/5

- Central authentication routes reuse `User`, `Role`, `CustomerProfile`,
  existing registration, email verification, login, and Owner/customer account
  state. No second password system is needed.
- `TokenRepository` and the Central `RefreshToken` mapping reuse the existing
  `refresh_tokens` table, but its current raw-token/non-rotating behavior is
  insufficient for device-bound Desktop sessions.
- `get_authenticated_user`, `user_access_metadata`, `customer_profile_for_user`,
  and `require_owner` provide database-resolved roles and tenant identity.
- `license_authority.effective_license` and `central_device_quota` provide the
  effective subscription/license device-quota source. Device count must be
  enforced against this value.
- Phase 5 `license_signing` and `CentralSigningKey` provide Central-only
  Ed25519 JWS and public-key infrastructure. They must not be reused as a
  device private key or mistaken for OAuth token signing.
- Central Owner APIs mount through `create_central_app`; Local and Legacy
  router sets are distinct.

### Local identity and sessions

- `LocalIdentityUser`, `LocalCustomerProfile`, `LocalFeatureEntitlement`, and
  `LocalSession` are bound only by `models_for_profile("local")`.
- `resolve_local_identity_projection` validates a `VerifiedCentralIdentity`
  supplied by trusted server-side code, then looks up the matching active
  tenant projection. The transport that constructs this verified object does
  not exist yet.
- `LocalSessionRepository` can persist/revoke Local session records, but no
  authenticated Local login/session issuance flow is enabled.
- `tenant.py` resolves Local customer tenant membership from Local projections.
  Central DB credentials/models are not passed to Local; this separation must
  remain.

## 3. Migration and database baseline

The inspected Central migration chain is:

`bfd7afb97a2f` -> `c081fac4b37a` -> `f5d1a2c9b473`

The Local migration chain is:

`47edb328c859` -> `c9317d50a6e2`

Phase 4 and Phase 5 reports state that their Central migrations have not been
applied to persistent databases. No database was connected during this audit.
No `.env` file was read. The Legacy database was not contacted.

Before any persistent migration, the Central URL must be explicitly supplied,
the target must report exactly `aeroguard_central_test`, the target must be
verified distinct from Legacy, and a backup must be taken and validated. If
those checks cannot be completed, migrations will only be tested against
disposable databases and left unapplied.

## 4. Implementation and validation results

The initial audit matrix above is preserved as the pre-implementation
baseline. The following statuses describe the current worktree.

### 4.1 Final feature audit

| Capability | Final status | Result |
|---|---|---|
| Electron Main authentication integration | COMPLETE | Main owns Central OAuth, credential refresh, Local session exchange, and Local API/WebSocket token injection. |
| External browser authentication | COMPLETE | Desktop opens the allowlisted Central authorization page in the system browser. |
| Loopback callback | COMPLETE | An ephemeral loopback listener validates state, issuer, callback path, and response shape. |
| OAuth Authorization Code and PKCE S256 | COMPLETE | Central issues one-use codes; Main exchanges them with the verifier and the registered redirect URI. |
| Refresh-token rotation and reuse detection | COMPLETE | Refresh tokens are device-bound, rotated, and token-family reuse is rejected. |
| Device identity and protected storage | COMPLETE | Main generates a P-256 installation key and encrypts the private key and credentials through Electron `safeStorage`. |
| Central device registry and quota | COMPLETE | Central registers devices and enforces the effective subscription device quota. |
| DPoP binding and replay prevention | PARTIALLY IMPLEMENTED | ES256 proof verification, request/token binding, and replay storage are implemented and covered by focused tests. The custom protocol implementation has not received an independent security review. |
| Device revocation | COMPLETE | Customer and Owner APIs revoke devices; Central device status prevents continued authorization. |
| Customer device management | COMPLETE | Customer device list and revocation are tenant-scoped to the authenticated customer. |
| Owner device management | COMPLETE | Owner APIs expose device records, audit events, and revocation controls. |
| Central-to-Local identity exchange | COMPLETE | Central consumes a one-use, device-bound ticket and returns a Phase 5 signed identity assertion. Local verifies that assertion against Central JWKS. |
| Local session creation and renewal | COMPLETE | Local issues short-lived sessions; Main renews Central credentials and re-exchanges the Local session before expiry. |
| Packaged Windows and deployed Central end-to-end flow | BLOCKED | No packaged Windows build was exercised against a deployed Central issuer/API and portal configuration. |

### 4.2 Existing components reused

- Electron Main's existing BrowserWindow, Local backend lifecycle, URL
  allowlisting, and child-process environment filtering remain the trusted
  application boundary.
- Existing Central `User`, `CustomerProfile`, role/account checks, runtime
  model selection, and Central-only API mounting provide identity and tenant
  authorization; no parallel account system was added.
- Phase 4's effective license/device-quota calculation supplies the Central
  device limit.
- Phase 5 `license_signing` and Central JWKS sign and verify the
  Central-to-Local identity assertion. No unsigned token or device key is used
  as an identity assertion.
- Existing Local identity projections and `LocalSession` storage create
  Local-only sessions. Local does not connect to Central or Legacy databases.
- Existing portal URL validation and runtime configuration were extended
  rather than replaced.

### 4.3 Newly implemented components

- Central Desktop authorization-code, token, refresh, Local-ticket, and
  Local-exchange endpoints and their one-use records.
- Central device registry, device-bound refresh-token families, DPoP replay
  records, lifecycle/revocation operations, and device audit records.
- Main-process PKCE/DPoP helpers, secure credential/key store, strict loopback
  callback listener, IPC bridge, Central refresh scheduler, and Local token
  forwarding.
- Browser consent/authorization page, Desktop connect flow, customer device
  list/revocation UI, and Owner device/audit UI.
- Local assertion verification and short-lived Local session creation.

### 4.4 Modified and added files

Files are grouped by reason; other pre-existing worktree changes are not
attributed to this phase.

- Central API and OAuth/device authority:
  `backend/app/api/v1/desktop.py`, `backend/app/api/v1/auth.py`,
  `backend/app/services/desktop_authority.py`, `backend/app/services/dpop.py`,
  `backend/app/core/security.py`, and `backend/app/core/auth_middleware.py`.
  These add Central authorization, DPoP validation, token restrictions,
  tenant-scoped device operations, and Local session exchange entry points.
- Runtime models and migration:
  `backend/app/models/central.py`, `backend/app/models/local.py`,
  `backend/app/models/runtime_models.py`, `backend/app/services/desktop_local.py`,
  `backend/app/main.py`, and
  `alembic_central/versions/a6d9e2f41730_desktop_oauth_device_binding.py`.
  These add Central-only OAuth/device records and Local identity/session
  handling while preserving runtime-profile separation.
- Electron Main and support:
  `frontend/electron/main.cjs`, `preload.cjs`, `device-identity.cjs`,
  `secure-store.cjs`, `dpop.cjs`, `oauth-callback.cjs`,
  `runtime-config.cjs`, and their Electron tests. These keep secrets and
  signing keys out of the renderer, bind requests to the installation key,
  renew sessions, and restrict the Local child environment.
- Frontend:
  `frontend/src/pages/auth/DesktopAuthorization.tsx`,
  `frontend/src/pages/auth/Login.tsx`, `frontend/src/App.tsx`,
  `frontend/src/services/api.ts`, `frontend/src/types/electron.d.ts`,
  `frontend/src/pages/CustomerPortal.tsx`,
  `frontend/src/pages/owner/CustomerSubscriptionsPanel.tsx`,
  `frontend/src/services/ownerService.ts`, and English/Arabic translations.
  These add authorization, connect, customer device, and Owner device
  experiences. `App.tsx` also updates an async user-identity reference in an
  effect rather than during render.
- Tests and configuration/docs:
  `backend/tests/test_desktop_oauth.py`,
  `backend/tests/test_orm_metadata_separation.py`,
  `frontend/electron/desktop-auth.test.cjs`,
  `frontend/electron/runtime-config.test.cjs`, `README.md`, and
  `docs/EnvVars.md`. The ORM regression test now explicitly permits only the
  Central refresh-token columns required for device binding while continuing
  to assert Local schema isolation.

### 4.5 Database and migration status

The Central migration
`alembic_central/versions/a6d9e2f41730_desktop_oauth_device_binding.py` was
created but **not applied**. Validation used disposable in-memory SQLite
databases and did not connect to a persistent database. The required
`SELECT current_database()` check, Legacy-database distinction check, and
validated backup were therefore not performed. No Central, Local, or Legacy
persistent schema was changed.

### 4.6 API and UI changes

- Central now exposes Desktop authorization/code exchange, refresh, one-use
  Local ticket/exchange, and customer/Owner device management endpoints.
- Local accepts a Desktop exchange request, asks Central to consume the
  ticket, validates the signed identity assertion using Central JWKS, and
  issues a short-lived Local session. It does not accept a Central access
  token as a Local session.
- The customer portal displays only the signed-in customer's devices and
  allows revocation. Owner customer details display device status, audit
  events, and revocation controls.
- Desktop login no longer asks for a password in the app; the system browser
  handles Central authentication and consent.

### 4.7 Tests executed

| Command | Result |
|---|---|
| `node --check frontend/electron/main.cjs` and `node --test frontend/electron/*.test.cjs` | PASS — 21 tests |
| `PYTHONPATH=backend pytest -q backend/tests/test_desktop_oauth.py` | PASS — 5 tests |
| `PYTHONPATH=backend pytest -q backend/tests/test_orm_metadata_separation.py backend/tests/test_runtime_paths.py backend/tests/test_runtime_profiles.py backend/tests/test_profile_alembic.py backend/tests/test_runtime_orm_integration.py backend/tests/test_partition_test_data.py` | PASS — 59 tests |
| `Set-Location frontend; npm run build` | PASS — TypeScript and production build; Vite reported existing large-chunk/dynamic-import warnings |
| `Set-Location frontend; npm run lint` | PASS — 0 errors, 3 warnings (two packaged matplotlib warnings and one existing `Reports.tsx` hook-dependency warning) |
| `PYTHONPATH=backend pytest -q backend/tests` | PASS — 379 tests, 168 warnings, 42.31 seconds |
| `git diff --check` | PASS — no whitespace errors |

### 4.8 Remaining blockers and incomplete requirements

- An independent security review of the custom DPoP verifier and the complete
  OAuth/device lifecycle is required before production deployment.
- The Windows installer and a real deployed Central origin, portal, API route,
  issuer, and JWKS configuration were not exercised end-to-end.
- Persistent migration safety checks and a validated backup remain outstanding;
  the migration must stay unapplied until all required checks are completed
  against the specifically approved Central test database.
- The test suite verifies isolated Central/Local behavior, but it does not
  establish production deployment readiness, Windows credential-store behavior
  on a release build, or network/proxy compatibility for a real deployment.

### 4.9 Phase 6 completion status

**Phase 6 is NOT COMPLETE.** The core implementation and automated tests are
present, but production readiness is blocked on independent security review,
deployed Central configuration verification, and packaged Windows end-to-end
validation. No later phase was started, no persistent migration was applied,
and no changes were staged or committed.
