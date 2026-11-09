# Phase 12 - Local Network & go2rtc Security

## Status

**PARTIALLY IMPLEMENTED — DEPLOYMENT VALIDATION BLOCKED.**

The Local API and go2rtc management plane are loopback-restricted, Local Host
validation is enabled, development hosting defaults to loopback, and RTSP
destination validation protects the outbound camera boundary while preserving
private LAN addresses. Phase 15 found that omitting the `webrtc` configuration
does not disable go2rtc's default `:8555` listener. The source config now
explicitly binds WebRTC to `127.0.0.1:8555`, and the service refuses to attach
to an unmanaged go2rtc process. A pre-existing process with a wildcard-bound
8555 listener remains active and must be handled in an approved maintenance
window. Sprint 1 rebuilt the Windows x64 package from the synchronized
loopback-only configuration and verified controlled go2rtc TCP and UDP
listeners on isolated ports. The live pre-existing process was not stopped,
and a clean packaged application launch remains unverified.

Camera credentials are protected at rest with Windows DPAPI, with legacy URLs
migrated at Local startup. go2rtc recovery and desired-stream reconciliation
are implemented. Packaged Electron media requests now reauthorize the
camera-bound Local session before forwarding to go2rtc. The renderer attempts
WebRTC and falls back to MSE; both signaling paths use the authenticated
Electron proxy. DNS socket pinning and packaged deployment validation remain
unresolved.

## Starting audit

The starting worktree was intentionally dirty from Phases 7-11. Existing
changes were preserved; no files were reset, staged, committed, or deleted.
The existing Phase 7-11 reports, Electron supervision, Local API, camera
repository/API, capture pipeline, go2rtc service/configuration, frontend proxy,
and security tests were inspected before editing.

| Capability | Initial status | Phase 12 result |
|---|---|---|
| Local API loopback binding | COMPLETE | COMPLETE |
| Local Host/CORS/Origin validation | PARTIAL | PARTIAL - loopback Host validation; exact packaged Origin remains deployment-specific |
| Local API authentication | COMPLETE | COMPLETE |
| Local WebSocket authentication | COMPLETE | COMPLETE - existing token and authorization checks preserved |
| go2rtc process supervision | PARTIAL | Bounded recovery is implemented; orphan cleanup after abrupt parent exit remains unverified |
| go2rtc API binding | COMPLETE | COMPLETE - 127.0.0.1:1984 |
| go2rtc API authentication | PARTIAL | PARTIAL - version config has `local_auth`; raw API remains loopback-only |
| go2rtc stream authorization | PARTIAL | Packaged media proxy reauthorizes Local camera access; current listener/process behavior requires clean packaged verification |
| RTSP URL validation | PARTIAL | COMPLETE at API/capture validation boundary |
| SSRF/DNS-rebinding protection | MISSING | PARTIAL - production rejects unpinned hostnames by default; numeric destinations remain supported |
| RTSP credential protection at rest | MISSING | COMPLETE on Windows DPAPI; non-Windows is fail-closed |
| Credential redaction | PARTIAL | PARTIAL - API/error paths redact; third-party process logging is not fully proven |
| WebRTC/ICE exposure | PARTIAL | Source, installer staging input, and rebuilt package explicitly bind `webrtc.listen` to `127.0.0.1:8555`; the pre-existing wildcard-bound process and clean packaged-app launch remain unresolved |
| Unnecessary listener restriction | PARTIAL | API, RTSP, and WebRTC listeners are explicitly loopback-bound in source; packaged/runtime verification remains open |
| Child-process secret handling | PARTIAL | IMPROVED - filtered environment and no static source URLs; dynamic source URLs are sent only over loopback API |
| Windows file ACL protection | BLOCKED | BLOCKED - not verified in this environment |
| Surveillance-media isolation | COMPLETE | COMPLETE - no Central media or credential path added |
| Security regression coverage | PARTIAL | PARTIAL - focused RTSP and runtime tests added |

## Verified runtime facts

- Bundled go2rtc version: **1.9.15 (7c05066), windows/amd64**.
- Backend and packaged go2rtc binaries have the same observed SHA-256:
  `994AA42768D2D6E1BBCF561C85BF9C46CAFA705A90A13537CD38BE2FAEE287DE`.
- Packaged Production configuration uses:
  - API `127.0.0.1:1984`, with `local_auth: true`.
  - RTSP `127.0.0.1:8556`.
- WebRTC signaling/media uses the Local API proxy; the direct WebRTC listener
  is explicitly bound to `127.0.0.1:8555` in the source config so local
  playback is preserved without a LAN listener.
- Electron starts the backend on `127.0.0.1`; its packaged proxy remains the
  intended Desktop communication path.

## Network and process boundaries

The Local backend remains loopback-bound by Electron and the packaged
entrypoint default. Local application management still requires the existing
authenticated identity/session dependencies. Local runtime apps now apply
Starlette `TrustedHostMiddleware` with loopback hosts and an explicit
`AEROGUARD_ALLOWED_HOSTS` extension; non-production test compatibility permits
the test client host only outside production.

The Vite development server now defaults to `127.0.0.1`. LAN development
exposure requires an explicit `AEROGUARD_DEV_HOST` setting. Its go2rtc proxy
only forwards the two UUID-scoped media paths and returns 404 for management
or malformed paths; it is still a development-only loopback boundary and
does not provide the packaged Electron session authorization. The packaged
Electron proxy authorizes each media request through
`/api/v1/cameras/{camera_id}/media-access` using the current Local session and
tenant checks. No global Windows firewall rules were changed.

go2rtc management requests reject non-loopback `GO2RTC_BASE_URL` values and
credentials in that URL. The child process receives a filtered environment
with token, password, secret, private-key, and DPoP-named variables removed.
The service tracks active desired streams, reconciles them after startup and
recovery, and retries process recovery with bounded backoff. Executable/config
path integrity, duplicate-process ownership, and packaged process identity are
not yet cryptographically verified.

## RTSP validation

`backend/app/services/rtsp_security.py` is shared by camera API validation and
the OpenCV/FFmpeg capture source resolver. Its direct validation API supports
controlled hostname resolution and checks every returned address. The API and
capture call sites intentionally do not resolve hostnames synchronously:
existing camera startup and test behavior must not perform blocking DNS work,
and go2rtc later performs the actual connection resolution. It:

- permits only `rtsp` and `rtsps`;
- rejects control characters, malformed percent escapes, missing hosts,
  malformed ports, invalid user-info, and URLs over 2048 characters;
- supports standard ports 554/8554 and explicitly configured ports through
  `AEROGUARD_RTSP_ALLOWED_PORTS`;
- permits private IPv4 and IPv6 ULA camera addresses;
- rejects unspecified, loopback, link-local, multicast, reserved, and
  broadcast destinations;
- resolves hostnames and validates every returned A/AAAA address;
- permits public destinations only when
  `AEROGUARD_RTSP_ALLOW_PUBLIC=true`.

This is a destination-validation boundary, not a socket pinning mechanism.
Because go2rtc 1.9.15 performs its own later resolution, Production rejects
all hostname destinations, including when
`AEROGUARD_RTSP_ALLOW_UNPINNED_HOSTNAMES` is set. That override no longer
restores unsafe Production behavior. Existing records are preserved and are
not silently rewritten. Actual DNS rebinding protection at the go2rtc socket
boundary remains **BLOCKED**.

## Credentials and media isolation

The existing model stores camera credentials embedded in `cameras.stream_url`.
The Local model now transparently protects new and updated URLs with
versioned Windows DPAPI ciphertext (`dpapi:v1:`). Legacy plaintext rows are
migrated non-destructively during Local startup; malformed or undecryptable
ciphertext fails closed. API responses still remove user-info and redact
sensitive query keys.

No camera URL, password, frame, screenshot, recording, or surveillance event
was added to Central requests. go2rtc remains a Local process and camera
connections remain Local outbound connections.

## Modified files

- `backend/app/services/rtsp_security.py` - shared RTSP URL and destination
  validation.
- `backend/app/ai/capture.py` - applies the shared validation before capture.
- `backend/app/api/v1/cameras.py` - returns stable HTTP 400 validation errors.
- `backend/app/main.py` - Local loopback Host-header enforcement.
- `backend/app/services/go2rtc.py` - loopback management endpoint validation
  filtered child environment, bounded recovery, and stream reconciliation.
- `backend/app/services/local_camera_credentials.py` - versioned DPAPI
  protection and legacy migration.
- `backend/app/models/local.py` - Local camera URL protection lifecycle hooks.
- `backend/config/go2rtc.yaml` - explicitly loopback-bound API, RTSP, and
  WebRTC listeners.
- `frontend/installer-resources/AeroGuardBackend/_internal/config/go2rtc.yaml` -
  electron-builder input synchronized with the source configuration.
- `frontend/release/win-unpacked/resources/AeroGuardBackend/_internal/config/go2rtc.yaml` -
  generated package configuration verified after the Sprint 1 rebuild.
- `frontend/vite.config.ts` - loopback development server and filtered media proxy.
- `frontend/src/hooks/useGo2rtcLiveStream.ts` - attempts WebRTC and falls back
  to MSE through the authenticated Electron proxy.
- `backend/tests/test_rtsp_security.py` - malformed, private-LAN, DNS, and
  dangerous-destination coverage.
- `backend/tests/test_local_network_security.py` - Local Host-header rejection.
- `backend/tests/test_local_camera_credentials.py` - DPAPI round-trip and
  legacy readability coverage.
- `frontend/electron/main.cjs` - restricts the packaged go2rtc proxy to
  UUID-scoped media paths and blocks management API forwarding.
- `backend/app/api/v1/cameras.py` - camera-bound media authorization endpoint.
- `backend/tests/test_rtsp_security.py` - production hostname fallback policy.
- `backend/tests/test_go2rtc.py` - reconciliation revalidates production source policy.

## Validation

- Bundled go2rtc `--version`: passed.
- The prior controlled launch verified only that no UDP listener was
  observed; it did not check TCP listeners and therefore did not establish
  that the WebRTC listener was disabled.
- Focused RTSP/go2rtc/runtime tests: **30 passed**.
- Camera/go2rtc regression tests: **66 passed**.
- Credential/runtime mapping tests: **63 passed**.
- Full backend suite: **427 passed, 172 warnings**.
- Final required focused suite: **18 passed, 15 warnings**.
- Electron test suite: **30 passed**.
- Frontend lint: passed with three pre-existing warnings.
- Frontend production build: passed with existing chunk-size and dynamic-import warnings.
- Sprint 1 controlled go2rtc 1.9.15 tests: two isolated-port process runs
  verified loopback-owned API, RTSP, WebRTC TCP, and WebRTC UDP endpoints;
  both processes shut down cleanly, listeners disappeared, and restart did
  not create duplicate processes.
- Sprint 1 regression suite: **33 passed, 5 warnings** across
  `test_go2rtc.py`, `test_rtsp_security.py`, and
  `test_multi_camera_runtime.py`.
- Sprint 1 Electron syntax and full tests: **41 passed**.
- Sprint 1 frontend lint: passed with three existing warnings;
  production build passed with existing chunk-size and dynamic-import
  warnings as part of the Windows x64 package build.
- Sprint 1 generated package configuration matches source and packaging input
  (SHA-256 `4850F1F306609CF26D2EF4D14889A8724502D0FDA561A740BF5B58579CF972FA`);
  API, RTSP, and WebRTC are explicitly loopback-bound, with no static streams
  or RTSP credentials.
- Python compilation: passed.
- `git diff --check`: passed.

## Final security completion pass

- Previous RTSP validation, DPAPI lifecycle, loopback binding, Host checks,
  filtered child environment, bounded recovery, and stream reconciliation were
  re-verified.
- Camera-bound authorization is checked by the packaged Electron proxy before
  HTTP MSE requests and WebSocket signaling. The Local endpoint resolves the
  authenticated identity and tenant-owned camera; renderer-supplied UUIDs do
  not grant access by themselves.
- Management API enumeration, stream replacement, and stream deletion remain
  unavailable through Electron media routes and the filtered Vite development
  proxy. The Vite proxy remains loopback-only by default and is not an
  independent authorization boundary.
- The renderer attempts WebRTC and falls back to MSE. Both signaling paths
  pass through Electron camera authorization. The direct ICE listener is
  required for the WebRTC path and must be loopback-bound; omitting its config
  does not disable go2rtc's default listener. The rebuilt package now carries
  the explicit loopback setting; this does not establish a clean packaged
  application launch.
- Production unpinned hostname targets are rejected by default. Numeric
  private/VPN destinations remain supported. Actual DNS pinning and redirect
  enforcement inside go2rtc remain BLOCKED.
- DPAPI ciphertext is versioned, legacy migration is idempotent, non-Windows
  protection fails closed, and API responses redact credentials.
- The stream identifier is the camera UUID: go2rtc registers each source with
  `build_go2rtc_source_name(camera_id)`, and both Electron and the Local
  endpoint authorize that same identifier server-side.
- Live Vite proxy verification returned HTTP 404 for both the go2rtc
  management path and a malformed media source. This confirms filtering of
  those HTTP paths; direct WebSocket/ICE transport was not independently
  verified.
- The final Vite middleware was verified live with the same two HTTP requests:
  management path `404` and malformed media source `404`.
- The Phase 12 controlled launch checked UDP listeners but did not check TCP
  listeners. The Phase 15 read-only process inspection found the bundled
  go2rtc process listening on TCP 8555 at wildcard IPv6 and the host's LAN
  address, with no running parent process. It was not terminated because it
  was not started by this verification pass. Sprint 1 re-confirmed PID 2708,
  executable and command line, absent parent PID 22340, and TCP `[::]:8555`
  plus UDP `10.0.0.21:8555`; the API reported one producer. No established
  TCP connections were observed, but active camera/WebRTC use could not be
  ruled out, so the process remains untouched pending owner-approved
  maintenance.
- The Phase 15 source config now explicitly binds WebRTC to loopback, and
  `Go2RTCService` no longer attaches to an unmanaged service. Sprint 1
  verified the actual bundled go2rtc binary on isolated ports, independently
  checking TCP and UDP endpoints and clean shutdown/restart. The source,
  installer staging input, and rebuilt unpacked package now share the same
  config. No live process or customer camera was changed.

## Remaining blockers

1. The pre-existing process still exposes TCP 8555 on wildcard IPv6 and UDP
   8555 on the host LAN address. The host owner must assess its active stream
   and stop it in an approved maintenance window; then verify listeners after
   a clean packaged application launch.
2. DNS validation cannot pin the later go2rtc resolver/socket; Production
   rejects hostname targets rather than allowing an unpinned exception.
3. Windows ACLs, firewall rules, packaged executable trust, and authorized
   real-camera playback/multi-camera runtime behavior were not safely
   verifiable here.

No migration, staging, commit, firewall change, database reset, camera
deletion, or media upload to Central occurred.
