# Phase 10 — Local Offline Policy

## Status

**IMPLEMENTED — DEPLOYMENT VALIDATION BLOCKED.** The Local policy evaluator,
persisted synchronization timing, bounded offline grace, clock rollback
protection, Electron Main scheduler, safe policy API, and Settings visibility
are implemented. Windows production deployment, trusted time sources, and
operational validation remain deployment concerns.

## Initial audit

| Capability | Initial status |
|---|---|
| Central signed license synchronization | COMPLETE |
| Signed issuance and expiration timestamps | COMPLETE |
| Local last successful synchronization | COMPLETE |
| Mandatory 12-hour policy | MISSING |
| Electron Main scheduler | PARTIAL — refresh timer only |
| Offline availability detection | PARTIAL |
| 24-hour grace calculation | MISSING |
| Local policy persistence | PARTIAL — license row existed |
| Clock rollback protection | MISSING |
| WSS revocation precedence | COMPLETE |
| Restart recovery | PARTIAL |
| Policy status API | MISSING |
| Policy status UI | MISSING |

## Reused Phase 8/9 components

Central remains the only license authority. The implementation reuses the
existing signed license artifact, Central JWKS verification, Local binding and
anti-rollback checks, atomic Local license persistence, Phase 9 revocation
deduplication, Electron secure credential storage, and the Electron-owned WSS
revocation client. No Central credentials, private keys, or signed-artifact
mutation were added to Local or the renderer.

## Policy semantics

- A successful Local synchronization sets `next_check_due_at` to
  `last_synced_at + 12 hours`.
- A transient Central failure after the due time starts grace at the persisted
  due time and sets `grace_deadline_at` to due time plus 24 hours.
- Effective permission never exceeds the earlier of the signed `exp` and the
  grace deadline.
- Known revocation, device revocation, subscription inactivity, signature
  failure, binding mismatch, signed expiration, and clock rollback take
  precedence over grace.
- Grace is a Local operational state; it never changes the signed artifact.

The policy states include `ONLINE_VALID`, `CHECK_DUE`, `OFFLINE_GRACE`,
`OFFLINE_EXPIRED`, `LICENSE_EXPIRED`, `LICENSE_REVOKED`, `DEVICE_REVOKED`,
`SUBSCRIPTION_INACTIVE`, `INVALID_SIGNATURE`, `CUSTOMER_MISMATCH`,
`DEVICE_MISMATCH`, `CLOCK_ROLLBACK`, `SECURITY_ERROR`, and `NOT_ACTIVATED`.
`operation_allowed` is a derived, read-only result for Phase 11 consumers.

## Persistence and clock integrity

The existing `local_license_states` singleton now stores the next due time,
grace deadline, last Central failure, policy state, and highest observed UTC
wall-clock time. Synchronization and policy updates are transactional.
Backward movement greater than five minutes produces `CLOCK_ROLLBACK`; the
grace deadline is never moved forward. This is OS-clock protection, not
tamper-proof timekeeping; a trusted server or hardware clock is still needed
for stronger guarantees.

## Electron Main scheduler

The existing synchronization function is used for manual and scheduled
operations. Electron schedules one bounded timer from the persisted Local due
time, prevents overlapping synchronization requests, retries transient Central
availability failures with a five-minute bounded retry and jitter, and stops
on disconnect or application shutdown. Startup and successful Desktop session
establishment reuse the same path. Local persistence failures do not count as
successful synchronization.

## Phase 9 precedence

Accepted WSS revocations update the same Local singleton policy state and
override offline grace immediately. Duplicate events remain idempotent and
Electron ACK/NACK behavior remains gated on the Local result.

## API and UI

`GET /api/v1/license/status` exposes the safe license and policy summary.
`GET /api/v1/license/policy` exposes the derived policy decision, and
`POST /api/v1/license/policy/central-unavailable` records a transient Central
availability failure. Settings displays policy state, next mandatory check,
grace deadline, signed expiration, and last successful synchronization using
the existing Arabic/English translation system. No policy controls are
editable.

## Migration

Added Local migration `d8f4a1b2c3e4_local_offline_policy.py` after
`b4e8c1d2f607`. No Central or Legacy migration was changed.

## Validation

- Phase 10 Local policy and migration tests: 18 passed.
- Full backend suite: 410 passed, 168 warnings.
- Electron suite: 30 passed.
- Frontend lint passed with three existing warnings.
- Frontend production build passed.
- Python compilation, Electron syntax validation, and `git diff --check`
  passed.

## Deferred boundaries and deployment blockers

Phase 11 entitlement enforcement remains deferred: this phase does not block
camera creation, quotas, AI processing, reports, restricted zones, or other
feature APIs. Production validation remains blocked on Windows deployment,
TLS/proxy behavior, trusted time operations, and operational monitoring.
Phases 12–15 remain out of scope.
