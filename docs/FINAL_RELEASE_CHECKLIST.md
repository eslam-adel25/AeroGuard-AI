# AeroGuard AI — Final Release Checklist

**Release gate:** Do not distribute or activate production updates until every
required item is evidenced and approved. Test-only results do not count as
production acceptance.

## Repository and build provenance

- [ ] **[Release engineering]** Rebuild the backend from the reviewed source
  with the approved, reproducible PyInstaller environment; record toolchain,
  source revision, dependency inventory, and artifact hashes.
- [ ] **[Release engineering]** Rebuild the installer/package so its embedded
  go2rtc config includes `webrtc.listen: 127.0.0.1:8555`; verify generated
  outputs do not retain the old wildcard default.
- [ ] **[Security / release engineering]** Sign the installer and packaged
  executables with the approved Authenticode certificate, timestamp them,
  verify the publisher chain and signature on a clean Windows machine, and
  archive provenance. Do not ship the recorded `NotSigned` artifact.
- [ ] **[Release engineering]** Verify the final package contains no customer
  credentials, camera URLs, tokens, private keys, test fixtures, or
  development-only config.

## Current go2rtc exposure and process ownership

- [ ] **[Host owner — maintenance window]** Review the observed orphan process
  `PID 2708` at `D:\GP1\backend\tools\go2rtc.exe`. Stop it only after confirming
  its identity and obtaining host-owner approval; do not terminate an
  unverified process.
- [ ] **[Release engineering]** In a clean disposable Windows environment,
  launch the packaged app and enumerate every TCP and UDP listener owned by
  go2rtc. Confirm API `1984`, RTSP `8556`, and WebRTC `8555` are loopback-only;
  no wildcard, LAN, or public listener is acceptable.
- [ ] **[Backend]** Verify an unmanaged go2rtc process causes a safe startup
  error and is never adopted or supplied camera URLs.
- [ ] **[Network / security]** Validate Local API host/origin restrictions,
  Electron media authorization, firewall posture, DNS/RTSP destination
  policy, and camera credential redaction on the packaged build.

## Central/Local deployment and customer-data safety

- [ ] **[Database owner]** Provision separately identified Central and Local
  PostgreSQL destinations. Confirm the Local service cannot use Central or
  Legacy credentials/URLs and that both listeners are restricted as approved.
- [ ] **[Database owner]** Approve each migration target by identity, take a
  recoverable pre-migration backup, rehearse the Central and Local migration
  histories independently on disposable copies, and obtain owner approval
  before any production migration.
- [ ] **[Backend / database owner]** Implement Local PostgreSQL provisioning,
  database-role/credential generation and protected storage, health/readiness
  checks, startup schema verification, and graceful process shutdown.
- [ ] **[Data-transition owner]** Inventory legacy Local media paths and
  database references. Rehearse a non-destructive mapping into the canonical
  Local data root; verify counts, checksums, permissions, and recovery.
- [ ] **[Data-transition owner]** Prove with logs/network tests that Central
  receives only approved identity, entitlement, licensing, and revocation
  data—not camera URLs, credentials, frames, recordings, screenshots, or
  surveillance events.
- [ ] **[Backup owner]** Wire backup packages to a real maintenance/quiescence
  barrier and verified PostgreSQL dump/archive; test encrypted backup,
  database/media consistency, restore preflight, staged restore, and rollback
  against disposable Windows PostgreSQL instances.
- [ ] **[Installer owner]** Test fresh install, upgrade, interrupted upgrade,
  uninstall, reinstall, data-directory preservation, ACLs, and recovery in a
  disposable Windows VM. Never use a customer database for these tests.

## Authentication, signing, licensing, and updates

- [ ] **[Security]** Obtain an independent review of DPoP, PKCE, device
  binding, refresh rotation, replay handling, Central/Local authorization,
  license verification, and revocation. Record findings and resolution.
- [ ] **[Identity / operations]** Validate production HTTPS origins, TLS
  termination/proxy behavior, issuer/audience/JWKS routing, device enrollment,
  revocation delivery, key rotation, monitoring, and incident response.
- [ ] **[Key custodian]** Provision Central license-signing private keys using
  an approved protected provider; test authorization, audit, backup/recovery,
  rotation, revocation, and public-key publication without placing private
  material in the package or repository.
- [ ] **[Update authority]** Provision a release-only Ed25519 signing key in
  the trusted signer/KMS, configure its public key separately in Central and
  the packaged Desktop trust map, configure the exact R2 HTTPS origin and
  Authenticode publisher thumbprint, and rehearse key rotation/recovery. The
  checked-in trust map is intentionally empty, so production Desktop checks
  remain disabled until these deployment values are supplied.
- [x] **[Update engineering]** Implement Central verified release ingestion,
  atomic publication, Owner pause/withdraw/policy controls, automatic Desktop
  polling and download, interactive NSIS installation, and binary-only
  backup/health-marker rollback. Customer data is outside the install backup.
- [x] **[Release engineering]** Provide a one-command runner that signs unsigned
  metadata with a separately provisioned protected Ed25519 key (or verifies a
  supplied signature), checks the manifest and local artifact before upload,
  requires the pinned Authenticode publisher, then requests Central publication.
  Provisioning emits only public key values and refuses a non-empty key directory.
- [ ] **[QA]** Execute the signed v1.0.0-to-staging-v1.0.1 flow against the
  actual configured R2 and Central deployment on disposable Windows VMs;
  verify the installer, interrupted install, rollback, camera shutdown
  confirmation, data preservation, multi-customer discovery, invalid
  signature/hash rejection, and release withdrawal. Unit tests and mocked
  installer handoff are not production or customer-device evidence.

## Functional and operational acceptance

- [ ] **[QA / operations]** Validate Central account/Owner/portal flows,
  tenant isolation, quota behavior, activation, offline grace, clock rollback,
  device revocation, and Local recovery using separate test tenants and
  disposable databases.
- [ ] **[QA / customer acceptance]** Validate authorized real-camera and
  multi-camera playback, WebRTC-to-MSE fallback, camera credential protection,
  recording/event/report flows, and behavior after entitlement reduction.
- [ ] **[Operations]** Verify logs, monitoring, alerting, support diagnostics,
  backup schedules/retention, disaster recovery, and escalation runbooks.
- [ ] **[Product / security / operations]** Sign final acceptance of the
  migration plan, threat model, backup/restore evidence, installer provenance,
  update/rollback evidence, and customer support procedures.

## Go/no-go

- [ ] All release blockers in
  [Phase 15 readiness report](./architecture/PHASE_15_FINAL_SECURITY_DATA_TRANSITION_RELEASE_READINESS.md)
  are closed with evidence.
- [ ] Final CI/backend/Electron/frontend checks pass on the release candidate;
  warnings are reviewed and documented.
- [ ] Release artifacts are signed, hashes are recorded, and clean-machine
  Windows acceptance passes.
- [ ] Security, database, release, and product owners approve **GO**.

**Current disposition: NO-GO — NOT READY FOR RELEASE.**
