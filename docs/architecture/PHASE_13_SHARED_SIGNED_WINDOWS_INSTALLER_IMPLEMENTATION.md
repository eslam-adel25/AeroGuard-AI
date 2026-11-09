# Phase 13 - Shared Signed Windows Installer

## Status

**PARTIALLY IMPLEMENTED - UNSIGNED VALIDATION ARTIFACT; PRODUCTION DEPLOYMENT BLOCKED.**

The existing electron-builder architecture produces one customer-neutral
Windows x64 NSIS installer. Runtime identity, authentication, subscription,
license activation, camera configuration, and Local data remain runtime
concerns. No customer account, token, camera URL, credential, database, or
surveillance data was added to the package.

The artifact is **unsigned** because no approved code-signing certificate or
signing configuration is available in this environment. PyInstaller is also
not installed, so the existing staged backend executable was packaged as a
prebuilt artifact rather than rebuilt.

## Starting worktree and handoff

The worktree was already dirty from Phases 7-12. Existing modifications and
untracked files were preserved; no reset, restore, staging, commit, database
recreation, or customer-data operation was performed.

Phase 12 handoff requirements were preserved:

- loopback Local API and go2rtc management;
- no production go2rtc WebRTC/ICE listener;
- authenticated Electron camera media authorization;
- production rejection of unpinned RTSP hostnames;
- DPAPI camera credential protection;
- bounded go2rtc recovery and stream reconciliation.

## Packaging audit

| Area | Status | Evidence / result |
|---|---|---|
| Electron packaging | COMPLETE | `electron-builder.config.cjs`, Electron 45.2.3, x64 target |
| React production build | COMPLETE | `npm run build` passed |
| FastAPI backend packaging | PARTIAL | Existing staged PyInstaller output packaged; rebuild unavailable |
| Python runtime dependencies | PARTIAL | Present in staged `_internal` tree; clean rebuild not performed |
| go2rtc binary/config | COMPLETE for packaged config | Bundled 1.9.15 binary; API, RTSP, and WebRTC listeners explicitly bind to loopback; no static streams |
| Local data separation | COMPLETE in runtime design | Electron uses Local data root outside install directory |
| DPAPI integration | COMPLETE from Phase 12 | Existing backend lifecycle retained |
| Installer / upgrade behavior | PARTIAL | NSIS configured to preserve app data; disposable upgrade/install not executed |
| Windows ACL | BLOCKED | No destructive or production ACL test performed |
| Code signing | BLOCKED | `Get-AuthenticodeSignature`: `NotSigned`; no certificate configured |
| Runtime integrity | PARTIAL | Existing runtime checks and Electron packaging retained; no authenticated installer manifest |
| Uninstall / data preservation | PARTIAL | `deleteAppDataOnUninstall: false`; actual uninstall not run |
| PostgreSQL provisioning | BLOCKED | No approved PostgreSQL runtime artifact was available for validation |

## Shared installer architecture

`frontend/electron-builder.config.cjs` packages:

- Electron Main/preload and the React `dist` build in ASAR;
- `installer-resources/AeroGuardBackend` as an external backend resource;
- the existing go2rtc executable, models, Python dependencies, and approved
  runtime files already present in the staged backend tree;
- an x64 NSIS target with selectable installation directory;
- desktop and Start Menu shortcuts;
- `deleteAppDataOnUninstall: false`.

The package contains no customer-specific runtime identity or license state.
The installer does not activate a customer and does not create a customer
database.

## Phase 12 packaging preservation

The source and electron-builder staging configuration were synchronized
before the Sprint 1 rebuild, and the generated unpacked package was verified
afterward. The configuration contains:

```yaml
api:
  listen: "127.0.0.1:1984"
  local_auth: true
rtsp:
  listen: "127.0.0.1:8556"
webrtc:
  listen: "127.0.0.1:8555"
log:
  level: info
```

All three listener addresses are explicit loopback addresses. The source,
staging input, and rebuilt unpacked package configurations have the same
SHA-256: `4850F1F306609CF26D2EF4D14889A8724502D0FDA561A740BF5B58579CF972FA`.
They contain no static streams, RTSP URLs, credentials, or customer
identifiers. The renderer preserves its WebRTC-first/MSE-fallback behavior;
the WebRTC listener is loopback-only rather than omitted.

## Artifact

Build command:

```powershell
Set-Location frontend
npm run dist:win
```

Initial Phase 13 artifact (superseded by Sprint 1):

- Path: `frontend/release/AeroGuard-AI-0.0.0-Windows-x64-Setup.exe`
- Architecture: Windows x64
- Size: `387,716,120` bytes
- SHA-256:
  `55319C051BD067781DCCD958E5FC9678D16C91C3D46BF5587228B360AD233E1F`
- Signature: **NotSigned**

The Sprint 1 Windows x64 package was rebuilt from the current React/Electron
source and synchronized packaging resources. Its artifact facts are recorded
below; the backend runtime executable itself was not rebuilt because
PyInstaller was unavailable in the selected Python 3.12 environment. The
prebuilt backend binary is therefore not evidence that the current Python
service source is in the package.

Sprint 1 packaged runtime hashes:

- `AeroGuardBackend.exe`: `FC07AA0758FAC5590565259D8DD66136AA6488648880329FDA992988EDA9F611`
- `go2rtc.exe`: `994AA42768D2D6E1BBCF561C85BF9C46CAFA705A90A13537CD38BE2FAEE287DE`

electron-builder reported that signing was skipped for the Electron,
backend, and go2rtc executables because no certificate was configured.

## Validation executed

- `npm run dist:win`: passed; NSIS installer created.
- `npm run build`: passed with existing chunk-size and dynamic-import warnings.
- `npm run lint`: passed with three existing warnings.
- `node --check frontend/electron/main.cjs`: passed.
- `node --test frontend/electron/*.test.cjs`: 30 passed.
- Full backend suite: 427 passed, 172 warnings.
- Python compilation: passed.
- `git diff --check`: passed.
- Packaged configuration inspection: passed; no customer streams or WebRTC
  listener found.
- Installer hash and PE/signature inspection: completed; artifact is unsigned.

### Release Closure Sprint 1 validation

- `npm run dist:win`: passed; electron-builder 26.18.1 produced the x64 NSIS
  installer from Electron 45.2.3. Signing was skipped because no certificate
  was configured.
- Current installer path: `frontend/release/AeroGuard-AI-0.0.0-Windows-x64-Setup.exe`;
  size **387,722,821 bytes**; SHA-256
  `4BDA8078922BFEC3A5A5CD027F2267864470B85DB450F93F2A914C4D3A8BD0A1`.
  Authenticode inspection returned **NotSigned**.
- The generated package contains the staged backend executable and go2rtc
  1.9.15 executable; the backend executable hash matches the staged prebuilt
  file. No `.env`, customer database, private key, or PKCS#12 file was found in
  the unpacked backend runtime.
- The packaged backend executable is 61,120,428 bytes, SHA-256
  `FC07AA0758FAC5590565259D8DD66136AA6488648880329FDA992988EDA9F611`.
  The packaged go2rtc executable is 21,620,224 bytes, SHA-256
  `994AA42768D2D6E1BBCF561C85BF9C46CAFA705A90A13537CD38BE2FAEE287DE`.
- The go2rtc source, staging, and package configs match. NSIS remains
  interactive/per-user with a selectable directory and
  `deleteAppDataOnUninstall: false`.
- Controlled go2rtc tests used isolated ports and verified API, RTSP, WebRTC
  TCP, and WebRTC UDP listeners are loopback-only. Both test processes shut
  down cleanly; restart created no duplicate process.
- Regression tests: backend selected suite **33 passed, 5 warnings**;
  Electron syntax and full test suite **41 passed**; frontend lint passed with
  three existing warnings; production build passed with existing warnings.
- The backend executable was not rebuilt; a clean packaged application
  launch, install/upgrade/uninstall test, and real-camera test were not run.

Not executed:

- Fresh installation into a disposable Windows environment.
- Upgrade and uninstall data-preservation tests.
- Clean packaged application startup with a real Local database.
- Real camera or multi-camera playback validation.
- Windows ACL enforcement and denial tests.
- Authenticode chain verification.
- PyInstaller rebuild and runtime-check execution.
- PostgreSQL provisioning validation.

## Remaining blockers

1. Production signing requires an approved organization certificate, private
   key handled outside the repository, timestamping configuration, and
   post-signature chain verification.
2. PyInstaller is unavailable in the current environment; the staged backend
   executable was not rebuilt from the current source.
3. PostgreSQL runtime provisioning remains unverified and is not silently
   bundled.
4. Fresh install, upgrade, uninstall, ACL, clean startup, and real-camera
   validation require a disposable Windows deployment environment.
5. Phase 12 deployment blockers remain acceptance requirements and were not
   reclassified as passed by packaging alone.

Phase 14 and Phase 15 were not implemented.
