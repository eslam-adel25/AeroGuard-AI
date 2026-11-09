# Phase 15 — Final Security, Data Transition, and Release Readiness

**Audit snapshot:** 2026-11-09  
**Repository:** `D:\GP1`  
**Decision: NOT READY FOR RELEASE**

## Executive decision

The source contains substantial Central/Local separation, device-bound Desktop
authorization, signed licensing, revocation, offline policy, Local entitlement
enforcement, and update-validation work. The maintained backend and Electron
tests pass, and the frontend lint/build pass. These results establish source
and test behavior, not a production deployment.

Release is blocked by the unsigned/unproven installer, missing Local
PostgreSQL provisioning and real backup/restore, missing update installation
and rollback, absent production key/trust provisioning, and uncompleted
Windows/ACL/camera acceptance. A further Phase 15 finding is that the
pre-existing go2rtc process currently has network-facing TCP/UDP listeners on
port 8555. Sprint 1 rebuilt the Windows x64 package from the current source
and synchronized loopback-only configuration, and verified the bundled
go2rtc binary's TCP and UDP listeners on isolated ports. The pre-existing
process remains active because a producer was reported and camera/WebRTC use
could not be safely ruled out. The host observation still requires an
owner-approved maintenance action and clean packaged launch verification.

No production database was contacted, `.env` values were not opened, no
migration was applied, no installer was installed or deployed, no customer
data was changed, and no pre-existing process, firewall rule, or camera
stream was altered. The requested installer build was run and recorded below.

At the start of this audit, `git status --short` showed 134 entries (58
modified tracked paths and 76 untracked entries). The existing dirty worktree
was preserved; no files were reset, staged, or committed.

## Scope and evidence

This review examined the runtime profile and ORM/migration boundaries,
Central/Desktop OAuth and DPoP, license signing and verification, revocation,
offline policy, entitlement enforcement, Local backup/media handling,
RTSP/go2rtc startup and network boundaries, Electron runtime configuration,
NSIS packaging, and signed-update behavior. Existing Phase reports and
automated tests were used as evidence; older baseline reports were not treated
as current implementation facts where later code or reports supersede them.

Phases 0, 2, and 3 do not have dedicated final implementation reports in
`docs/architecture`; their status below is therefore source/test evidence, not
historical owner acceptance. No independent third-party security audit or
production acceptance sign-off was found.

## Confirmed security finding and Phase 15 correction

| Severity | Finding | Evidence and disposition |
|---|---|---|
| HIGH — release blocker | go2rtc 1.9.15 starts a default WebRTC listener on `:8555` when the `webrtc` section is omitted. On this host, PID `2708` (`backend\tools\go2rtc.exe`) was an orphan (recorded parent PID `22340` no longer existed). It had TCP listeners on `[::]:8555` and UDP on `10.0.0.21:8555`; its API and RTSP listeners were on `127.0.0.1:1984` and `127.0.0.1:8556`. This is an unexpected network interface exposure; no external connection or unauthorized stream access was tested. | The pinned upstream [go2rtc v1.9.15 defaults](https://github.com/AlexxIT/go2rtc/blob/v1.9.15/internal/app/README.md#defaults) specify `webrtc.listen: ":8555"` (TCP/UDP). The previous Phase 12 check inspected UDP only and incorrectly inferred that omitting the section disabled the listener. `backend/config/go2rtc.yaml` now explicitly sets `webrtc.listen: 127.0.0.1:8555`. `Go2RTCService.start()` now refuses to attach to an unmanaged service, avoiding implicit reuse of an unknown process. Sprint 1 rebuilt the installer and verified the packaged configuration; the pre-existing live process remains active, pending safe maintenance. |

This fix preserves the renderer's existing WebRTC-first/MSE-fallback behavior.
The source-level tests assert the loopback setting and managed-process
behavior. They do **not** substitute for checking every TCP and UDP listener
after a clean packaged launch. The existing process remains a live host-level
blocker until its owner approves cleanup and verifies the result.

## Cross-phase status

| Phase | Evidence-based status | Remaining release implication |
|---|---|---|
| 0 — Architecture and product baseline | Historical architecture documents exist; no final acceptance record found. | Owner acceptance and deployment topology are not evidenced. |
| 1 — Runtime, ORM, and migration separation | Central, Local, and Legacy runtime/model boundaries and independent Central/Local Alembic environments exist in source. Current heads: Central `c7f1a9d2e4b6`; Local `d8f4a1b2c3e4`. | No production databases were provisioned or migrated; data partition/rehearsal and destination identity remain release gates. |
| 2 — Central account, Owner, and portal foundations | APIs, UI, and regression coverage exist in the current worktree. | No production Central deployment, configuration, or acceptance evidence. |
| 3 — Local surveillance and AI foundations | Camera, AI, report, media, and tenant authorization code/tests exist. | Packaged runtime, Local PostgreSQL, ACL, and authorized real-camera acceptance remain unverified. |
| 4 — Central license authority | **Partially implemented.** Plan/subscription/payment/license slices are tested. | Device quota enforcement, Local consumption of Central camera entitlements, and safe persistent migration are incomplete. |
| 5 — Digital signing/key lifecycle | Signing and public-key/JWS code is implemented and regression-tested. | Central signing-key provider, migration, key operations, and deployment are not provisioned. |
| 6 — Desktop OAuth/device binding | PKCE, Main-owned device identity, DPoP, refresh rotation, and device binding are implemented and tested. | Independent review of the custom DPoP/OAuth lifecycle and packaged Windows/Central-origin validation remain outstanding. |
| 7 — Local PostgreSQL/backup/restore | **Not complete.** Encrypted backup-package and media-snapshot foundations exist. | No approved PostgreSQL runtime/provisioner, generated DB credentials, real `pg_dump`/restore, consistency barrier, staged restore, or rollback. |
| 8 — Local license manager | Signed artifacts, Local validation/persistence, Main handoff, and Settings status are implemented/tested. | Production Central origin, signing-key provider, packaged JWKS, and deployment configuration are not provisioned. |
| 9 — WSS revocation | Durable event/ticket, verification, Main client, Local persistence, and retry logic are implemented/tested. | Real multi-process/WSS deployment, production proxy/TLS, and process-level delivery acceptance are incomplete. |
| 10 — Offline policy | Policy evaluator, bounded grace, persisted timing, clock rollback detection, scheduler, and status UI are implemented/tested. | OS wall-clock checks are not trusted time; production operations and monitoring remain unvalidated. |
| 11 — Local entitlements | Feature/quota enforcement, deterministic eligibility, runtime notifications, and recovery access are implemented/tested. | Registry has six signed feature keys; no additional unprovisioned features are implied. Packaged acceptance remains open. |
| 12 — Local network/go2rtc | **Partial; Sprint 1 synchronized and packaged the explicit loopback listener config and validated the binary on isolated ports.** RTSP validation, DPAPI, and proxy authorization remain. | Existing wildcard-bound process remains active pending owner-approved maintenance; DNS socket pinning, ACLs, and clean packaged application listener checks remain open. |
| 13 — Shared Windows installer | **Partial; not production-ready.** Customer-neutral NSIS configuration exists. | Artifact is unsigned; backend executable was not rebuilt from current source; fresh install/upgrade/uninstall, ACL, and data-preservation tests are absent. |
| 14 — Signed application updates/rollback | **Partial; production activation disabled.** Signed manifest verification and hash/AuthentiCode download-and-stage code are tested. | No trusted production update key/origin/publisher; no installer execution, health-check integration, or automatic binary rollback. |
| 15 — Final readiness | **NOT READY FOR RELEASE.** | Do not release until every applicable gate below is evidenced and signed off. |

## Central/Local data and transition assessment

- Central and Local use distinct runtime profiles, ORM registries, database
  URLs, and migration histories. The Local Electron child strips Central and
  Legacy database configuration. The profile and migration tests use
  disposable test databases; this review did not connect to either persistent
  destination.
- The intended Central-to-Local exchanges carry Desktop identity/session,
  signed license/entitlement, and device-targeted revocation data. The
  reviewed update/revocation paths do not add camera URLs, passwords, frames,
  screenshots, recordings, or surveillance events to Central requests. This
  is a source review, not a production network capture.
- Local media paths can include historical absolute paths. Backup media
  inventory and encrypted package preflight exist, but the package builder is
  not wired to real PostgreSQL quiescence/dump/restore. Existing-path
  migration and database/media consistency are not proven.
- Local runtime configuration requires an explicit loopback PostgreSQL URL,
  but the application does not provision or supervise PostgreSQL or generate
  and protect its database credentials. Installer data-preservation settings
  are not a substitute for tested upgrade, uninstall, restore, or rollback.
- No binary rollback implementation exists. If one is later added, it must
  restore application binaries only and must never roll back customer
  databases or media.

## Authentication, authorization, and signing

The reviewed DPoP verifier restricts proofs to P-256/ES256, validates public
JWK shape and thumbprint binding, checks signature, method, target URL,
access-token hash when applicable, timestamp window, and persists JTI replay
state with a uniqueness check. Device private keys and Central refresh
credentials are Main-owned/OS-protected rather than renderer-supplied. Test
coverage includes OAuth/device binding and replay. This does not constitute
an independent security review, production TLS/proxy validation, or
Windows-release credential-store acceptance. DPoP nonce challenge behavior
is not implemented; deployment must not claim nonce enforcement.

Central license signing code exists, but its production key provider is not
configured. Phase 14 production update trust is also intentionally fail-closed:
no trusted update public key/origin is provisioned in the application. No
signing private key was found in the application package source.

## Installer, updates, and signing facts

- Current Sprint 1 Windows installer: `frontend/release/AeroGuard-AI-0.0.0-Windows-x64-Setup.exe`.
- Current installer size: **387,722,821 bytes**; SHA-256:
  `4BDA8078922BFEC3A5A5CD027F2267864470B85DB450F93F2A914C4D3A8BD0A1`.
- Authenticode result: **NotSigned**. No approved publisher
  certificate, signing configuration, or signature verification evidence is
  available.
- The staged backend executable was not rebuilt with PyInstaller from the
  current source.
- NSIS remains an interactive, per-user installer with a selectable directory
  and `deleteAppDataOnUninstall: false`; disposable install/upgrade/uninstall
  behavior was not tested.
- Phase 14 can verify a signed manifest and download, hash-check, and stage an
  artifact. Installer execution is blocked. Actual installation, health
  checks, and automatic rollback are **not implemented**.
- Production update activation is **disabled**. Staging an artifact is not
  installation.

## Validation evidence

| Validation | Result |
|---|---|
| Full backend suite (previous Phase 15 run) | **430 passed, 172 warnings** (42.90s). |
| Sprint 1 `test_go2rtc.py`, `test_rtsp_security.py`, `test_multi_camera_runtime.py` | **33 passed, 5 warnings**. |
| Python compile of changed service/tests | Passed. |
| Central/Local migration-head inspection | Central `c7f1a9d2e4b6`; Local `d8f4a1b2c3e4`; no migration applied. |
| Electron Main syntax check and full test suite | **41 passed, 0 failed**. |
| Frontend `npm run lint` | Passed, 0 errors; 3 existing warnings (two packaged matplotlib unused-disable warnings and one `Reports.tsx` hook dependency warning). |
| Frontend `npm run build` | Passed; existing large-chunk and ineffective dynamic-import warnings. |
| `git diff --check` | Passed after Phase 15 code and report changes. |
| Sprint 1 `npm run dist:win` | Passed; rebuilt Windows x64 NSIS installer; signing skipped because no certificate was configured. |
| Sprint 1 controlled go2rtc binary listener tests | Two isolated-port runs verified loopback API/RTSP/WebRTC TCP and WebRTC UDP endpoints; shutdown removed listeners and restart created no duplicate process. |
| Packaged configuration synchronization | Source, staging, and generated package SHA-256 `4850F1F306609CF26D2EF4D14889A8724502D0FDA561A740BF5B58579CF972FA`; explicit loopback listeners and no static streams/URLs. |
| Windows installer install/upgrade/rollback, signed Authenticode, packaged PostgreSQL, ACL, clean packaged-app go2rtc listener, and real-camera acceptance | **Not run**. |

Backend tests use the repository's isolated test fixtures; they are not a
production-database test. The changed camera concurrency tests now stub stream
registration so they do not depend on whatever go2rtc happens to be running
on the developer host.

## Phase 15 changes

The following changes were made for this phase; all unrelated pre-existing
worktree changes were preserved:

- [go2rtc service](../../backend/app/services/go2rtc.py) refuses to attach to
  an unmanaged process and reconciles streams when its managed process becomes
  available.
- [go2rtc configuration](../../backend/config/go2rtc.yaml) explicitly binds
  the WebRTC listener to loopback.
- Sprint 1 synchronized the electron-builder staging configuration, rebuilt
  the unpacked package and Windows x64 installer, and verified the actual
  packaged go2rtc configuration. PyInstaller was unavailable, so the backend
  executable remains a prebuilt artifact and does not include verified Sprint
  1 backend-source changes.
- The old go2rtc process was re-inspected and intentionally not stopped:
  PID 2708 still has TCP `[::]:8555`, UDP `10.0.0.21:8555`, and one producer
  reported by its read-only API; active camera/WebRTC use could not be ruled
  out. The owner must schedule safe maintenance.
- [go2rtc tests](../../backend/tests/test_go2rtc.py) cover loopback config and
  managed/unmanaged process handling.
- [multi-camera tests](../../backend/tests/test_multi_camera_runtime.py)
  isolate camera-start tests from host-level go2rtc processes.
- [Phase 12 report](./PHASE_12_LOCAL_NETWORK_GO2RTC_SECURITY_IMPLEMENTATION.md)
  corrects the false assumption that omitting `webrtc` disables its default
  listener and records the live-process/package blockers.
- This report and the [final release checklist](../FINAL_RELEASE_CHECKLIST.md)
  are the requested Phase 15 deliverables.

## Release blockers and final classification

1. Owner-approved assessment and cleanup of the observed go2rtc process;
   verify TCP **and** UDP listeners after a clean packaged-app launch and
   confirm that all listeners are loopback-only.
2. Rebuild the backend executable with the approved PyInstaller environment,
   establish binary provenance, sign the installer with the approved
   Authenticode certificate, and verify the resulting signature and publisher
   chain. Sprint 1 rebuilt the installer but packaged the existing staged
   backend executable.
3. Provision and protect Central license-signing keys, production Central
   origin/JWKS, and update signing trust/origin using approved operational
   controls; keep all capabilities fail-closed until then.
4. Approve/provision Local PostgreSQL and credentials; implement and validate
   real backup, media consistency, restore, recovery, and existing absolute
   media-path transition using disposable Windows databases.
5. Implement a verified update transaction, install-directory binding,
   post-install health checks, and binary-only rollback; test interrupted
   upgrades without modifying customer databases or media.
6. Complete independent DPoP/OAuth review, Windows DPAPI/ACL and packaged
   startup acceptance, production TLS/proxy checks, and authorized real-camera
   and multi-camera tests.
7. Record owner approval for Central/Local data ownership, migration
   rehearsal, backup retention, and support/recovery procedures.

**Final classification: NOT READY FOR RELEASE.** Passing automated tests and
source-level fixes do not close the active listener, signing/provenance,
database/restore, rollback, or deployment-acceptance blockers.
