# Phase 9 — WSS License Revocation Channel

## Final status

**PARTIALLY IMPLEMENTED.** Central ticket issuance, durable device-targeted
revocation records, signed event verification, Local atomic persistence, the
Central WebSocket delivery endpoint, the Electron Main WSS lifecycle, database
connection leases, bounded retry state, and poison-event retention are
implemented and focused-tested. Full process-level deployment validation and a
production shared-worker rollout remain deployment blockers.

## Initial audit matrix

| Capability | Initial status |
|---|---|
| Central WebSocket infrastructure | PARTIAL — dashboard socket only |
| Event/outbox infrastructure | MISSING |
| Device-bound WSS authentication | MISSING |
| One-use WSS ticket | MISSING |
| Device connection registry | MISSING |
| Central revocation event generation | MISSING |
| Durable revocation delivery | MISSING |
| Multi-process delivery support | MISSING |
| Signed revocation event | MISSING |
| Electron WSS client | IMPLEMENTED — Electron Main only |
| Electron-to-Local handoff | IMPLEMENTED — ACK gated on Local result |
| Local revocation verification | MISSING |
| Local atomic revocation persistence | MISSING |
| Delivery acknowledgement | MISSING |
| Reconnection and retry | IMPLEMENTED — bounded Electron and Central retry state |
| Production WSS deployment configuration | BLOCKED |

## Implemented components

- `backend/app/services/revocation.py` provides hashed 60-second one-use
  tickets, device-targeted durable event creation, pending-event lookup,
  acknowledgement, and signed event claim verification.
- `backend/app/api/v1/desktop.py` adds the authenticated revocation-ticket
  endpoint and Central WebSocket endpoint. The socket authenticates with a
  protected header, validates configured Origin, sends only events for the
  consumed device ticket, and accepts acknowledgements after delivery.
- `backend/app/services/license_authority.py` emits device-targeted events for
  subscription transitions that suspend or revoke the effective license.
- `backend/app/services/desktop_authority.py` emits a device-revocation event
  during registered-device revocation when an eligible Central signing key is
  available.
- `backend/app/services/license_verifier.py` now exposes shared strict JWS
  verification for non-license claims.
- `backend/app/services/local_license.py` adds `apply_revocation`, including
  JWKS verification, customer/device/license binding, entitlement-version
  ordering, duplicate-event idempotency, and atomic Local persistence.
- `backend/app/api/v1/local_license.py` adds the trusted loopback
  `/api/v1/license/revocation` handoff endpoint.
- `frontend/electron/revocation-client.cjs` provides an Electron Main-owned
  `ws` client with a protected ticket header, frame limits, envelope checks,
  Local handoff before ACK, stale-generation protection, and bounded
  exponential reconnect backoff with jitter.
- `frontend/electron/main.cjs` acquires a fresh ticket for each connection,
  starts the client after Local session establishment, stops it before account
  credential teardown and application shutdown, and never exposes tickets or
  tokens to the renderer.
- Central and Local metadata/migrations add isolated ticket, durable event, and
  Local deduplication tables.
- Central revocation delivery uses `central_revocation_connections` as a
  database-backed per-device lease. A live lease prevents competing sockets;
  an expired lease can be reclaimed by a replacement worker. ACKs require the
  current connection ID, so an obsolete worker cannot acknowledge delivery.
- Central event delivery states are `PENDING`, `IN_FLIGHT`, `ACKNOWLEDGED`, and
  `POISONED`. Delivery claims have a bounded expiry, failed sends and missing
  ACKs return to `PENDING`, and retry timing is persisted in
  `next_attempt_at`. Retries use exponential backoff with jitter, a 15-minute
  maximum delay, and an eight-attempt limit.
- Permanent Local rejection or malformed/unauthorized ACK input records a safe
  error code and changes the retained event to `POISONED`; the original signed
  event remains available for investigation. Retryable Local failures are
  represented separately and do not produce a successful ACK.

## Protocol and security properties

Events use schema version 1, Central issuer
`urn:aeroguard:central-license-authority`, audience
`urn:aeroguard:license-revocation`, EdDSA/JWS, mandatory `kid`, UUID event/JTI
identifiers, target customer/device/license IDs, controlled event/reason
allowlists, entitlement version, and bounded timestamps.

Local independently verifies the unchanged signed event and never accepts
arbitrary event JSON as authoritative. Duplicate event IDs are idempotent;
stale versions are rejected; failed updates roll back without deleting media
or surveillance data. Tickets are stored only as SHA-256 hashes.

No camera streams, frames, screenshots, recordings, detection images, AI
media, or camera credentials are sent through this channel. Private signing
keys remain Central-only, and Local receives no Central refresh token.

## Delivery limitations

The current Central deployment has no shared broker or worker infrastructure.
The database lease and event state are the shared ownership mechanism: each
worker polls the authoritative database for the exact authenticated device,
does not destructively consume an event on send, and can recover expired
in-flight delivery after another worker terminates. The focused tests use
independent service calls against one shared disposable SQLite database; they
do not claim separate OS-process or production broker validation.

Electron Main now has a native `ws` client implementation supporting custom
handshake headers, fresh ticket acquisition, bounded reconnect with jitter,
Local persistence-result gating, Central ACK, and narrowly scoped NACKs for
allowlisted Local rejection results. The renderer is not given WSS tickets or
Central credentials.

## Migrations

- Central: `c7f1a9d2e4b6_revocation_channel.py`, after
  `a6d9e2f41730`.
- Local: `b4e8c1d2f607_local_revocation_events.py`, after
  `9a72c1d4e6f8`.

Only disposable test databases may be used for migration validation. No
persistent database or `backend/.env` was accessed.

## Validation

Passed after the Phase 9 model/service changes:

- `pytest -q backend/tests/test_desktop_oauth.py backend/tests/test_local_license_manager.py backend/tests/test_license_authority.py` — 18 passed.
- `pytest -q backend/tests/test_revocation.py backend/tests/test_desktop_oauth.py backend/tests/test_local_license_manager.py` — 14 passed.
- `pytest -q backend/tests/test_orm_metadata_separation.py backend/tests/test_profile_alembic.py` — 25 passed.
- `pytest -q backend/tests` — 405 passed, 168 warnings.
- Central/Local model import and metadata isolation smoke check — passed.
- Python application compilation — passed after correcting the Central metadata insertion.
- `node --test frontend/electron/revocation-client.test.cjs frontend/electron/desktop-auth.test.cjs` — 8 passed.
- `node --test frontend/electron/*.test.cjs` — 30 passed.
- `pytest -q backend/tests/test_revocation_delivery.py` — 3 passed.
- `pytest -q backend/tests/test_revocation.py backend/tests/test_desktop_oauth.py backend/tests/test_license_authority.py backend/tests/test_local_license_manager.py` — 22 passed.
- `pytest -q backend/tests/test_revocation_delivery.py backend/tests/test_revocation.py backend/tests/test_desktop_oauth.py backend/tests/test_local_license_manager.py backend/tests/test_orm_metadata_separation.py backend/tests/test_profile_alembic.py` — 42 passed.
- `$env:PYTHON_DOTENV_DISABLED='true'; $env:PYTHONPATH='backend'; pytest -q backend/tests` — 408 passed, 168 warnings.
- `npm run lint` — passed with three pre-existing warnings.
- `npm run build` — passed.

Separate OS-process deployment tests, full Local API-to-Central ACK integration
tests, and production proxy/TLS validation are not yet complete; therefore
Phase 9 is not COMPLETE.

## Deferred and blocked work

Phase 10 remains deferred: no mandatory periodic sync, offline grace, or
scheduled license extension was added.

Phase 11 remains deferred: no camera/AI/report/feature enforcement was added.

Production remains blocked on TLS/proxy configuration, separate process-level
deployment validation, signing-key availability, operational poison-event
monitoring, and end-to-end deployment validation.
