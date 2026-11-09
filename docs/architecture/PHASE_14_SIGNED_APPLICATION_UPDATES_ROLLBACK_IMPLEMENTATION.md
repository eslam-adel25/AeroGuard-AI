# Phase 14 - Signed Application Updates and Rollback

## Status

**PARTIALLY IMPLEMENTED; PRODUCTION UPDATE ACTIVATION BLOCKED.**

Electron Main can validate signed release metadata, securely download and
stage an artifact, verify its hash, and on Windows check Authenticode status
and a pinned publisher thumbprint. It cannot install the staged artifact,
perform post-install health checks, or automatically roll back application
binaries. The installer action is deliberately disabled in code and UI.

The Phase 13 installer remains unsigned, the staged backend executable was
not rebuilt with PyInstaller, and production update trust has not been
provisioned. The implementation is validation infrastructure, not a production
updater.

## Existing architecture reused

- Electron Main remains the only update coordinator.
- Preload exposes narrow check/download/status/progress methods.
- Existing sender-origin checks protect privileged IPC.
- Update staging uses Electron's temporary path and does not use the Local
  customer data root.
- Existing NSIS still sets `deleteAppDataOnUninstall: false`; no update code
  modifies customer records or runs database migrations.

## Manifest trust and schema

`frontend/electron/update-manager.cjs` verifies an Ed25519 signature over a
canonical JSON representation before it uses product, version, URL, or other
release claims. Trust is selected by a known `keyId`; callers cannot provide a
key through Renderer IPC or environment variables. Production `main.cjs`
currently provisions no trusted update keys or origin, so checks fail closed.
Test fixtures inject ephemeral public keys only into the manager factory; no
test private key is in the application source/package.

Schema version 1 checks product identifier, platform, architecture, approved
channel, strict SemVer including prereleases, downgrade/minimum-version
policy, HTTPS URL and exact trusted origin, maximum artifact size, SHA-256,
release/expiry timestamps, Local runtime/schema compatibility declarations,
and bounded release notes. Key rotation is represented by accepting multiple
explicitly trusted key IDs; operational provisioning and key recovery are not
configured.

## Download and staging

The main-process-only manager downloads the URL from a verified manifest over
HTTPS, rejects redirects, bounds response and manifest sizes, checks disk
space, enforces exact byte count and SHA-256, verifies Authenticode on Windows
against a trusted certificate thumbprint, and atomically renames a verified
temporary file into the application-owned staging directory. Incomplete,
oversized, hash-mismatched, or publisher-rejected files are removed. Abandoned
`.part` files older than 24 hours are cleaned during staging. UI status does
not include private manifest data or filesystem paths.

The production Authenticode verifier and the real network transport are not
exercised by the test suite. Tests use generated Ed25519 keys, in-memory
artifact streams, and an injected Authenticode verifier. No signed Windows
installer fixture or approved publisher certificate is available.

## IPC and Settings UX

Main accepts only status, check, and download IPC from the current trusted UI
frame. Errors returned to the Renderer are sanitized state codes; progress is
limited to byte counts and percent. There is no update-install IPC handler and
no Renderer-supplied URL, path, key, or executable option. Shutdown aborts an
active request. English and Arabic Settings show the current version, update
state, release notes, download progress, and localized failure messages.

## Installation, health checks, and rollback

**Not implemented.** The current NSIS/electron-builder setup is an ordinary
per-user, interactive installer (`oneClick: false`, `perMachine: false`,
`allowToChangeInstallationDirectory: true`). There is no custom NSIS include,
update helper, rollback slot, or installer transaction callback. In
particular, launching this installer silently would not prove it targets the
user-selected existing install directory, and NSIS replacing the installation
does not preserve a recoverable prior binary tree by itself.

The existing Electron `before-quit` handler stops the app-owned Local backend
process tree and closes the packaged UI server. It does not expose a complete
update shutdown handshake or verified go2rtc-specific process ownership/
termination contract. No code captures the old install location, creates a
binary-only recovery copy, invokes NSIS with validated arguments, restarts the
new version, or runs the required bounded Electron/Local/go2rtc health checks.
The code therefore refuses `install()` with
`INSTALLATION_BLOCKED_ROLLBACK_NOT_IMPLEMENTED`; the Renderer has no way to
invoke it. Health-check states and rollback are not represented as completed
behavior. Binary rollback must not restore or overwrite Local database data.

No fresh install, upgrade, uninstall, Windows ACL, startup-health, or rollback
test was run. Data-preservation evidence is limited to a disposable unit test
that confirms the updater stages under a temporary root and leaves a separate
fixture database untouched; it is not an install/upgrade validation.

## Exact files

- `frontend/electron/update-manager.cjs`
- `frontend/electron/update-manager.test.cjs`
- `frontend/electron/preload.test.cjs`
- `frontend/electron/main.cjs`
- `frontend/electron/preload.cjs`
- `frontend/src/pages/Settings.tsx`
- `frontend/src/types/electron.d.ts`
- `frontend/src/i18n/translations/en.ts`
- `frontend/src/i18n/translations/ar.ts`
- `docs/architecture/PHASE_14_SIGNED_APPLICATION_UPDATES_ROLLBACK_IMPLEMENTATION.md`

## Validation results

- `node --check` for update manager, Electron Main, and preload: passed.
- `node --test frontend/electron/*.test.cjs`: 41 passed, 0 failed.
- `npm run lint`: passed with 3 existing warnings (two packaged matplotlib
  unused-disable warnings and one existing `Reports.tsx` hook dependency
  warning).
- `npm run build`: passed; existing large-chunk and ineffective dynamic-import
  warnings remain.
- `PYTHON_DOTENV_DISABLED=true PYTHONPATH=backend pytest -q backend/tests`:
  427 passed, 172 warnings.
- `git diff --check`: passed after implementation and report updates.
- Windows installer, production Authenticode, network publisher verification,
  real install/upgrade, health checks, and automatic rollback: not tested.

## Production blockers

1. Approved update signing public key(s), separately managed private signing
   authority, and pinned update origin must be provisioned by the release
   process.
2. Approved organization Authenticode signing certificate, timestamping, and
   verified publisher thumbprint are unavailable. Phase 13 artifact is
   unsigned and must not be trusted as a production update.
3. Phase 13 staged backend executable was not rebuilt from current source
   because PyInstaller was unavailable.
4. A rollback-capable Windows installer/helper and bounded application/Local
   runtime health-check integration are not implemented. A compatible
   integration must pin the current install directory, coordinate process
   shutdown, retain and restore binaries only, and recover interrupted
   transactions without touching Local data.
5. Disposable Windows install/upgrade/rollback, PostgreSQL provisioning,
   ACL, clean startup, and real-camera acceptance validation remain outstanding.

**Phase 14 result:** signature verification and safe artifact staging are
implemented and unit-tested; complete installation and automatic rollback
remain blocked. No production update activation is permitted.
