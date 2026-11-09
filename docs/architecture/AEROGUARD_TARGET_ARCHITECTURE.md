# AeroGuard AI Target Architecture

**Phase:** 3 - Owner workflow extensions  
**Status:** Phase 0 completed and owner-approved; Phases 1-2 complete and awaiting owner review; Phase 3 implementation complete in the worktree and awaiting owner review; Phases 4-15 not started  
**Evidence snapshot:** 2026-11-08  
**Scope:** Central website and licensing control plane plus a customer-local Windows desktop runtime

> The approved architecture remains binding. Phase 2 portal code is implemented in the worktree but is not a verified production deployment or signed release. The Central/Local runtime is not production-ready until the gaps in [the Phase 1 inventory](../audit/AEROGUARD_CENTRAL_LOCAL_RUNTIME_INVENTORY.md) are closed. No production migration or customer-data transition is authorized.

## 1. Executive summary

AeroGuard already has reusable customer registration, email verification, a single Owner workflow, tenant-aware authorization, customer feature checks, camera quota checks, an AI/camera processing pipeline, an Electron shell, and a Windows x64 packaging path in the current worktree. The existing Owner Dashboard is the control surface to retain and extend; this design does not introduce a replacement.

The target is a **central control plane and a customer-local data plane**:

- The central website and Central Platform Backend are authoritative for customer identity, account approval and status, customer permissions, camera quota, subscription validity, device authorization, license signing, and software release metadata.
- Each customer's Windows computer runs the Electron shell, a local FastAPI backend, PostgreSQL, go2rtc, AI inference, and all camera and surveillance data. The central platform receives no camera streams, recordings, screenshots, or AI frames.
- One customer-neutral Windows x64 installer is published for all customers. First activation binds a device to an already-approved customer account; no customer credentials or license are embedded in the installer.
- Each device holds a server-signed entitlement and a server-signed validation lease. Startup must attempt online validation. Normal online validation is every 12 hours. A secure WebSocket channel delivers revocation without waiting for that interval. When the central service is unreachable, use the last valid lease for no more than 24 hours from the last successful validation, subject to the anti-rollback limitation described below.
- Central and local deployments should be **separate runtime profiles built from the existing repository**, with explicit module and database boundaries. This avoids cloning the whole backend while preventing the local camera runtime from becoming the licensing authority or the central service from receiving surveillance data.
- Electron Main Process supervises the complete local runtime. Closing the Desktop window exits the application and stops every owned monitoring process; reopening it starts the runtime and restores saved configuration/state. No tray-resident or independent always-running surveillance service is allowed.
- The temporary current portal origin is `https://aero-guard-ai.vercel.app/`, supplied through trusted deployment/release configuration. A permanent domain may replace it without architectural redesign.
- Owner-controlled `max_devices` is tenant-wide and defaults to one. Activation reservations are short-lived and quota checks are transactional. Device replacement or quota reduction requires explicit Owner device selection and revocation.
- Desktop authentication uses browser-based OAuth 2.0 Authorization Code with PKCE (S256). Subscription payment occurs externally; the Owner manually records and approves renewals.

There is no verified central website deployment, license authority, device registry, signed license, revocation channel, 24-hour offline policy, signed customer installer, or local PostgreSQL provisioner in the inspected repository. A source-level Central customer portal is implemented in the Phase 2 worktree but is not a verified deployment. These new capabilities are not assumed to be live services.

### 1.1 Recorded initial Git status

At the start of Phase 1, Git reported:

```text
## main...origin/main
 M backend/app/api/v1/uploads.py
 M backend/app/main.py
 M backend/app/services/go2rtc.py
 M frontend/package-lock.json
 M frontend/package.json
 M frontend/vite.config.ts
?? AEROGUARD_AUDIT_REPORT.md
?? apply_aeroguard_electron_runtime_patch.cjs
?? backend/app/core/runtime_paths.py
?? backend/packaging/
?? backend/tests/test_runtime_paths.py
?? frontend/configure_aeroguard_installer.cjs
?? frontend/electron-builder.config.cjs
?? frontend/electron-builder.config.cjs.before-local-electron.bak
?? frontend/electron/
?? frontend/installer-resources/
?? frontend/package.json.before-installer-2026-11-08T09-30-00-796Z.bak
?? frontend/release/
```

The audit report and Electron/runtime/packaging work were untracked or modified before this document. They were treated as evidence only and were not altered. In particular, packaging observations below describe the **current worktree**, not a claim that those files are committed, complete, or already deployed.

### 1.2 Design principles

1. Retain the current Owner Dashboard, customer/profile identities, API contracts, tenant checks, camera services, and existing visual system unless a verified gap requires an extension.
2. Keep central authority and local surveillance data in separate processes and databases. No direct database sharing between a customer's computer and the central service.
3. Enforce licenses, entitlements, permissions, and quotas in the Local Backend, not merely in React or Electron navigation.
4. Treat the signed license as an offline-verifiable entitlement, not as a substitute for user authentication or tenant checks.
5. Make deactivation and license version changes durable and ordered; a stale response must never undo a newer revocation.
6. Preserve customer data on every deactivation, subscription expiry, quota change, network loss, update, and uninstall.
7. Prefer the existing stack and PostgreSQL. Introduce a new transport, key-management, or update dependency only where the control-plane/local-runtime boundary requires it.
8. Treat the signed-off decisions below as fixed; only genuinely unresolved deployment details remain open.

## Approved Architecture Decisions — Owner Sign-off

The project owner has approved the following target decisions. They are binding for subsequent implementation planning and must not be re-opened as choices:

| Decision | Approved policy |
|---|---|
| Portal origin | Temporary current origin: `https://aero-guard-ai.vercel.app/`; configurable through deployment/release configuration. The final permanent domain remains replaceable without redesign. |
| Desktop authentication | External system browser using OAuth 2.0 Authorization Code + PKCE (S256), `state`, `nonce`, exact registered callback URI, short-lived one-time code, and explicit redirect/callback allowlisting. No embedded website-password form and no default Device Authorization Flow. |
| Device quota | Central tenant/customer-level `max_devices`, default `1` device per customer account across all its users. Owner may manually change the limit. Pending activation reservations are short-lived and quota reservation is transactional. |
| Device identity and replacement | Unique cryptographic identity/key per device; prefer TPM-backed non-exportable Windows keys, with protected DPAPI fallback. No credential cloning. Owner explicitly revokes the old device or approves replacement. If lowering quota below active-device count, Owner selects devices to revoke before the change applies. |
| Runtime lifecycle | Electron Main Process supervises the whole local runtime. Closing the Desktop window exits AeroGuard and stops all owned runtime processes; reopening starts them in dependency order and restores saved configuration/operating state. No tray-resident monitoring or independent always-running Windows Service. |
| Customer data | Never automatically delete surveillance data on deactivation, expiry, device revocation, quota changes, disconnect, close, update, uninstall, or reinstall. Preserve it through runtime stop/restart. Low storage warns; when exhausted, stop/reject new writes safely rather than deleting or overwriting existing data. |
| Payment and subscription | Payment is external/off-site. No payment gateway or card data processing. Owner manually confirms payment and updates subscription dates/status. |
| License and timing | Ed25519-signed JWS-compatible entitlements; signing private key server-side only. Mandatory validation at startup, online validation every 12 hours while Desktop runs, immediate connected-device WSS revocation, and 24-hour offline grace from last successful validation. |
| Camera quota | Separate from device quota. Owner sets `max_camera_count` centrally. Local Admin chooses active cameras using saved selection/priority; if none exists after a reduction, prompt the Admin. Excess cameras are paused by quota and their data/configuration remain intact. |
| Distribution | One shared customer-neutral Windows x64 installer; stable and internal-preview release channels; Authenticode SHA-256 signing with RFC3161 timestamping. |
| Existing functionality | Reuse the existing Owner Dashboard, customer-management flow/model, tenant isolation, feature-permission foundations, camera/AI services, Electron packaging foundation, and dashboard WebSocket for dashboard notifications. License revocation uses a separate channel. |
| Processing boundary | Camera capture, RTSP decoding, AI inference, recordings, screenshots, uploads, alerts, reports, and surveillance persistence remain local. |

The following remain genuinely open deployment details, not product-policy decisions: final permanent domain; hosting and KMS/HSM vendor; release/code-signing key custody; central deployment topology and measured scaling; supported Windows/TPM matrix; PostgreSQL version/runtime packaging; local data-directory placement; and telemetry retention/operational SLOs. These do not alter the approved behavior above.

## 2. Current verified architecture

### 2.1 Application and deployment facts

| Area | Verified current state | Status / caveat |
|---|---|---|
| Frontend | A React/TypeScript Vite single-page application. `App.tsx` routes login, registration, customer pages, and the Owner pages in the same application. | Existing; distinct central website hosting is not verified. |
| Backend | One FastAPI app registers authentication, camera, user, report, settings, dashboard WebSocket, AI, upload, and Owner routers. | Existing code is a combined application; its production deployment topology is unknown. |
| Account flow | `/auth/register` creates a user and pending customer profile; optional email verification precedes the Owner review flow. Existing web routes remain; Desktop Create Account opens the configured portal registration route. | Existing registration and verification are reused. The Desktop link is not OAuth activation or device binding. |
| Owner workflow | One Owner-only API and the existing Owner customer list/detail pages support review, activation, deactivation, reactivation, notes, and camera quota. No distinct rejection action or complete Owner permission editor was verified. | Reuse and extend these surfaces; do not make a second dashboard. |
| Tenant model | `customer_profiles` is the canonical tenant identity. Users, profiles, roles, feature permissions, and customer-owned resource IDs are modeled in the existing SQLAlchemy layer. | Existing and reusable; this is not a license or device model. |
| Database | The backend requires `DATABASE_URL`; SQLAlchemy connects to that configured database. Alembic revisions exist. Startup also creates missing tables and calls a schema-compatibility routine. | No separate central/local DB deployments or packaged local PostgreSQL runtime were verified. Do not infer the database's production location from the connection string. |
| AI and streams | The backend owns camera APIs, OpenCV/YOLO processing, event persistence, and go2rtc lifecycle hooks. | Reuse locally. A deployment that runs these services centrally would violate the approved target and must be prevented by deployment profile. |
| Realtime | `/ws/dashboard` authenticates a JWT and checks user, tenant, and feature access for dashboard notifications. | Existing dashboard channel; it is not license revocation. |
| Desktop | Electron code in the current worktree starts or reuses a local FastAPI process, serves the packaged UI on loopback, and uses a persistent data root. | Electron files and related packaging changes are currently untracked/modified. Treat as a work-in-progress baseline. |
| Installer/runtime | The worktree contains Electron Builder NSIS x64 configuration and a PyInstaller backend spec including AI assets and go2rtc. The NSIS config preserves app data on uninstall. | A fully provisioned local PostgreSQL deployment, signed release pipeline, and production installer acceptance are not verified. |
| go2rtc bind | The checked-in config binds its API and RTSP listener to loopback, but `webrtc.listen: ":8555"` is a wildcard bind. | Must be reviewed and restricted for a customer-local-only service before release. |
| Central platform | No independent Central Platform Backend, deployed customer portal, or website hosting configuration was verified. | New target deployment responsibility. |

### 2.2 Existing reusable components and evidence

File references below are relative to the repository root. Line anchors refer to the inspected snapshot and should be rechecked if files move.

| Reusable component | Current evidence | Proposed use |
|---|---|---|
| FastAPI router assembly and startup | [`backend/app/main.py`](../../backend/app/main.py#L31) and router registrations at [`main.py`](../../backend/app/main.py#L119) | Keep the existing app factory patterns, but add explicit central/local assemblies so a local desktop instance cannot mount Owner or license-authority routes and the central profile cannot mount camera/inference routes. |
| Registration and authentication | [`backend/app/api/v1/auth.py`](../../backend/app/api/v1/auth.py#L92) through the current auth routes | Reuse central account identity, password hashing, email verification, token issuance, and throttling. Add Desktop OAuth Authorization Code + PKCE activation separately; never place a central password in the Desktop or a license. |
| Owner customer workflow | [`backend/app/api/v1/owner.py`](../../backend/app/api/v1/owner.py#L216), [`owner.py`](../../backend/app/api/v1/owner.py#L247), and transitions at [`owner.py`](../../backend/app/api/v1/owner.py#L282) | Extend the existing Owner screens and API for rejection, permission editing, subscription status, device visibility, and license/revocation status. Preserve existing actions. |
| Owner Dashboard UI | [`frontend/src/pages/owner/CustomerList.tsx`](../../frontend/src/pages/owner/CustomerList.tsx) and [`frontend/src/pages/owner/CustomerDetails.tsx`](../../frontend/src/pages/owner/CustomerDetails.tsx) | Extend these views using existing styling and workflows. Exact Owner actions remain behind the existing `require_owner` authorization. |
| Canonical customer and user IDs | [`backend/app/models/models.py`](../../backend/app/models/models.py#L65), [`models.py`](../../backend/app/models/models.py#L112), and feature grants at [`models.py`](../../backend/app/models/models.py#L179) | Use `customer_profile_id` and `user_id` as central identifiers in new device/license records; do not mint duplicate central customer identities. |
| Feature permission and quota policy | [`backend/app/core/customer_features.py`](../../backend/app/core/customer_features.py#L30) and quota routines at [`customer_features.py`](../../backend/app/core/customer_features.py#L106) | Reuse feature keys and quota semantics as policy inputs; add the signed entitlement as a second mandatory local enforcement source. |
| Tenant isolation | [`backend/app/core/tenant.py`](../../backend/app/core/tenant.py#L16) and tenant filters throughout that module | Retain and test tenant-scoped access in both control-plane owner operations and local resource APIs. License validity does not replace tenant isolation. |
| Camera persistence and lifecycle | [`backend/app/models/models.py`](../../backend/app/models/models.py#L241), camera create at [`backend/app/api/v1/cameras.py`](../../backend/app/api/v1/cameras.py#L257), and start/stop routes at [`cameras.py`](../../backend/app/api/v1/cameras.py#L532) | Keep camera API/service and data model local; enforce the signed max-camera limit at every create/start/processing boundary. |
| Dashboard WebSocket | [`backend/app/api/v1/websocket_api.py`](../../backend/app/api/v1/websocket_api.py#L85) and [`frontend/src/services/socket.ts`](../../frontend/src/services/socket.ts) | Keep for operational events. Add a separate, device-authenticated license channel; do not overload dashboard JWT/socket semantics. |
| Local Electron shell and data root | [`frontend/electron/main.cjs`](../../frontend/electron/main.cjs#L20), process management at [`main.cjs`](../../frontend/electron/main.cjs#L80), and [`frontend/electron/runtime-config.cjs`](../../frontend/electron/runtime-config.cjs) | Reuse packaged backend startup, loopback UI, child-process lifecycle, and persistent-data conventions; harden process ownership and introduce narrowly scoped main-process IPC only where needed. |
| Local runtime packaging | [`backend/packaging/aeroguard_backend.spec`](../../backend/packaging/aeroguard_backend.spec), [`backend/packaging/entrypoint.py`](../../backend/packaging/entrypoint.py), and [`frontend/electron-builder.config.cjs`](../../frontend/electron-builder.config.cjs) | Use as packaging scaffolding. Add PostgreSQL, signed manifests, migrations, runtime checks, and update-safe install behavior; verify all are shipped before calling the installer complete. |
| Customer feature and tenant tests | [`backend/tests/test_customer_feature_enforcement.py`](../../backend/tests/test_customer_feature_enforcement.py), [`test_tenant_isolation.py`](../../backend/tests/test_tenant_isolation.py), [`test_owner_customer_management.py`](../../backend/tests/test_owner_customer_management.py), and [`test_websocket_authorization.py`](../../backend/tests/test_websocket_authorization.py) | Extend these patterns with license, device, revocation, offline, quota-race, and data-preservation tests. |

### 2.3 Current architecture diagram

The diagram represents code found in the repository. It does not assert where a production instance is hosted. The Electron, packaged backend, and installer nodes are present in the current worktree but have uncommitted changes.

```mermaid
flowchart LR
  subgraph ExistingCode["EXISTING CODE - deployment location not verified"]
    UI["React/Vite SPA\nlogin, registration, Owner, customer UI"]
    API["One FastAPI app\n/auth, /owner, /cameras, /ai, /users, /reports"]
    DB[("Configured DATABASE_URL\nSQLAlchemy models + Alembic")]
    AI["OpenCV / YOLO\ncamera workers and decision engine"]
    RTC["go2rtc process"]
    WS["/ws/dashboard\nJWT + tenant/feature checks"]
    UI -->|"HTTP + dashboard WS"| API
    API --> DB
    API --> AI
    AI --> DB
    API --> RTC
  end
  subgraph Worktree["EXISTING IN WORKTREE; uncommitted packaging work"]
    Installer["Electron Builder NSIS x64 config"]
    Desktop["Electron shell"]
    PackagedAPI["Packaged local FastAPI EXE"]
    LocalUI["Packaged SPA on loopback"]
    Desktop --> PackagedAPI
    Desktop --> LocalUI
    Installer --> Desktop
  end
  API -. "No separate central deployment proven" .-> CentralUnknown["Central website / control plane\nnot verified"]
  RTC -. "config advertises loopback candidate,\nbut WebRTC listen is wildcard" .-> BindRisk["Current local bind configuration"]
```

### 2.4 Current behavior and material gaps

- The existing registration creates `User` and `CustomerProfile` records in one configured database, with `PENDING` account status. It does not itself establish a separate central website.
- The Owner workflow supports unread/under-review requests, activation, deactivation, reactivation, notes, and `max_camera_count`. It does not implement a separate reject action or full Owner-managed feature-permission CRUD.
- `CustomerProfile.max_camera_count`, `CustomerFeaturePermission`, and `all_features` are existing access/quota state, not cryptographic licensing, device authorization, or subscription validity.
- Existing local API authorization is necessary and reusable, but it does not prove a signed license. Existing feature checks do not create an offline lease.
- Phase 2 Desktop Create Account links open the configured central `/register` route in the system browser. `frontend/portal-config.json` contains the release origin and exact-origin allowlist; Electron rejects arbitrary renderer-provided external URLs.
- PostgreSQL provisioning, dedicated local DB credentials, a device public/private key, the license authority, signature verification, device binding, real-time revocation, 12-hour validation, offline grace, and update-signature validation are not implemented.
- `go2rtc.yaml` binds its WebRTC listener to all interfaces. The target must limit local RTSP, WebRTC, API, and local backend services to loopback or a separately justified, authenticated listener and verify the actual listening sockets in packaged acceptance testing.

## 3. Target architecture

### 3.1 Recommended deployment separation

Use the existing repository and shared domain contracts, but ship **two explicitly composed runtime profiles**:

1. **Central profile:** website/customer portal, existing Owner application, central auth/customer database, licensing authority, device registry, subscription state, release metadata, and central WebSocket gateway.
2. **Local profile:** Electron renderer/main process, local FastAPI API, local user/session and license enforcement, PostgreSQL, camera/AI services, go2rtc, uploads, logs, screenshots, and recordings.

The two profiles are separate processes, configurations, database credentials, migrations, and network trust zones. The central profile has no camera-processing route or access to the local DB. The local profile has no Owner/customer mutation route and cannot issue or sign a license. They may share tested Python modules for contract types, signature verification, canonical serialization, and stable feature identifiers; they must not share live database connections or implicit authority.

This is the smallest safe separation: it reuses the current FastAPI, SQLAlchemy, Pydantic, React, and Electron stack and avoids maintaining two copies of all API/business logic. It does require deliberate extraction of control-plane and data-plane modules and explicit route allowlists. A single unrestricted process mounted in both places would leave the desktop as a counterfeit authority and the central service with unnecessary camera capabilities.

### 3.2 Target system context diagram

```mermaid
flowchart LR
  Owner["Owner operator"]
  Customer["Customer / customer admin"]
  Cameras["Customer cameras and local video files"]
  Owner -->|"HTTPS"| Portal["EXISTING UI TO BE EXTENDED\nCentral Website + existing Owner Dashboard"]
  Customer -->|"HTTPS"| Portal
  Portal -->|"HTTPS API"| Central["TO BE EXTENDED / NEW\nCentral Platform Backend"]
  Central --> CentralDB[("Central PostgreSQL\nidentity, tenant, entitlement, devices")]
  Central --> Signer["NEW\nLicense Signing boundary\nprivate key server-side only"]
  Central --> Releases["TO BE EXTENDED / NEW\nsigned release metadata and downloads"]
  Portal -->|"shared installer download"| Customer
  Customer -->|"install + first activation"| Desktop["NEW CUSTOMER INSTALL\nshared Windows x64 installer"]
  Desktop --> Local["EXISTING WORKTREE; TO BE HARDENED\nElectron + local FastAPI + local PostgreSQL"]
  Local --> CameraNode["EXISTING SERVICES\nOpenCV/YOLO + go2rtc + camera APIs"]
  Cameras --> CameraNode
  Local -->|"browser OAuth PKCE + outbound HTTPS validation"| Central
  Local -->|"outbound WSS license events"| Central
  Local --> LocalDB[("Local PostgreSQL\ncamera config, detections, events, customer files")]
  CameraNode --> LocalDB
```

There is deliberately no camera/media connection from the local data plane to the central control plane. Browser-based OAuth activation, license validation, revocation, and release metadata are the only designed Desktop-to-Central communication paths. The portal origin is configured at release/deployment time; `https://aero-guard-ai.vercel.app/` is the temporary current value, not a permanent-domain decision.

### 3.3 Central Platform vs Local Desktop component diagram

```mermaid
flowchart TB
  subgraph Central["CENTRAL PLATFORM - NEW DEPLOYMENT / EXISTING MODULES TO BE EXTENDED"]
    Portal["Customer Portal\nNEW"]
    OwnerUI["Existing Owner Dashboard\nEXISTING; extend"]
    CentralAPI["Central FastAPI profile\nTO BE EXTENDED"]
    Auth["Central auth + customer/tenant APIs\nEXISTING; isolate"]
    Entitlement["Subscription + entitlement service\nNEW"]
    Signer["Ed25519 signing boundary\nNEW; private key server-side"]
    Devices["Device registry + license history\nNEW; tenant max_devices"]
    Reservations["Short-lived activation reservations\nNEW; transactional quota"]
    Outbox["Transactional revocation outbox\nNEW"]
    Gateway["Device WSS gateway\nNEW"]
    CentralDB[("Central PostgreSQL\nexisting identity/profile tables\n+ new licensing tables")]
    Portal --> CentralAPI
    OwnerUI --> CentralAPI
    CentralAPI --> Auth
    CentralAPI --> Entitlement
    Entitlement --> CentralDB
    Auth --> CentralDB
    Entitlement --> Signer
    Entitlement --> Devices
    Devices --> Reservations
    CentralAPI --> Outbox
    Outbox --> Gateway
  end
  subgraph Local["CUSTOMER DEVICE - EXISTING WORKTREE RUNTIME; TO BE HARDENED"]
    Electron["Electron Main lifecycle supervisor + renderer\nEXISTING; extend"]
    LocalAPI["Local FastAPI profile\nEXISTING; split and extend"]
    LocalAuth["Local operator auth + tenant checks\nEXISTING; extend"]
    LicenseManager["License Manager / verifier\nNEW"]
    CamAPI["Camera, upload, report APIs\nEXISTING"]
    CameraWorkers["Camera capture / RTSP workers\nEXISTING; Electron-supervised"]
    AI["AI / recording workers\nEXISTING; Electron-supervised"]
    RTC["go2rtc process\nEXISTING; Electron-supervised"]
    PG["Local PostgreSQL process\nNEW; Electron-managed"]
    PGData[("Persistent PostgreSQL data directory\noutside app install; retained on shutdown")]
    CustomerFiles[("Persistent recordings, screenshots,\nconfiguration and customer files")]
    DeviceKey["Per-device private key + protected lease\nNEW; TPM preferred, DPAPI fallback"]
    Job["Windows Job Object\nowns child process tree;\nkill-on-close is crash fallback"]
    Exit["Desktop Exit\nall runtime processes stop;\npersistent data remains"]
    Electron -->|"starts; waits for readiness"| PG
    PG -->|"ready"| Electron
    Electron -->|"after PostgreSQL ready"| LocalAPI
    LocalAPI -->|"health check"| Electron
    Electron -->|"assigns/owns child processes"| Job
    Job -->|"supervises"| PG
    Job -->|"supervises"| LocalAPI
    Job -->|"supervises"| RTC
    Job -->|"supervises"| AI
    Job -->|"supervises"| CameraWorkers
    LocalAPI -->|"SQL; sole application data-access path"| PG
    PG -->|"reads/writes; process stop preserves files"| PGData
    LocalAPI -->|"restores/persists settings"| CustomerFiles
    CameraWorkers -->|"local recordings / frames"| CustomerFiles
    Electron -->|"graceful ordered shutdown"| Exit
    CameraWorkers -->|"stopped"| Exit
    AI -->|"stopped"| Exit
    RTC -->|"stopped"| Exit
    LocalAPI -->|"stopped"| Exit
    PG -->|"stopped; data files retained"| Exit
    Exit -. "Job Object kills only any remaining children after grace period" .-> Job
    LocalAPI --> LocalAuth
    LocalAPI --> LicenseManager
    LocalAPI --> CamAPI
    CamAPI -->|"authorize and control selected cameras"| CameraWorkers
    CameraWorkers -->|"authorized frames"| AI
    CameraWorkers -->|"stream sessions"| RTC
    LocalAPI -->|"start/stop after license, config and quota checks"| RTC
    LicenseManager --> DeviceKey
  end
  Electron -->|"system browser OAuth Authorization Code + PKCE"| Portal
  LocalAPI -->|"outbound HTTPS validation"| CentralAPI
  LocalAPI -->|"outbound WSS; no media"| Gateway
  Signer -. "pinned public verification keys only" .-> LicenseManager
```

No camera, video, screenshot, recording, or AI-data path connects the two component groups.

### 3.4 Central and local responsibility matrix

| Concern | Central Website / Platform | Customer Desktop / Local Backend |
|---|---|---|
| Customer registration, email verification, approval/rejection | Authoritative; reuse existing registration/auth and Owner workflows, add missing rejection/portal behavior | No customer creation or approval authority |
| Identity, roles, account state | Central user and tenant records are canonical; Owner can change status and permissions | Authenticate local operators as approved by the owner-decided identity policy; map users to stable central subject IDs where authorized |
| Subscription validity | Authoritative dates/status, manually updated by Owner after external payment confirmation | Enforce only a signature-verified signed entitlement/lease; cannot extend validity |
| License issuance and signing | Build claims from current customer/device state; sign with server-only private key | Verify signature with pinned public keys; never has signing private key |
| Device authorization | Record public key, tenant/user binding, state, last seen, and monotonic entitlement version; enforce configured tenant-wide `max_devices` (default `1`) with short-lived reservations | Generate unique per-device key locally; prefer TPM-backed non-exportable storage, use protected DPAPI fallback, prove possession |
| Camera quota and feature permissions | Source of truth in existing profile and permission structures, with new entitlement versioning | Enforce signed max camera count/features in backend dependencies and camera/worker services |
| Video, RTSP URLs, AI frames, screenshots, recordings, uploads | Must not receive or store these; no media telemetry | Own and process locally; persist in customer data root |
| Camera configuration, AI events and reports | Must not receive customer surveillance content; no remote DB access | Local PostgreSQL and filesystem are authoritative for surveillance records |
| Real-time deactivation | Update central state and durable outbox atomically; send signed event over authenticated WSS | Validate event, persist a revocation latch/version, stop protected operations immediately |
| Offline behavior | Not reachable during outage or while Desktop is closed; cannot promise delivery until a device reconnects | Use last valid signed lease for at most 24 hours from last successful validation while the process runs; require online validation after an offline reboot if elapsed time is uncertain |
| Local runtime lifecycle | No local runtime process remains after Desktop exits | Electron Main starts, health-checks, supervises, and shuts down the complete process tree; no tray monitoring or independent always-running Windows Service |
| Subscription payment | No card/payment processing; Owner manually confirms external payment and renewal | Apply signed subscription entitlement; preserve all local data on expiry |
| Software releases | Publish signed release metadata and shared customer-neutral artifacts | Verify publisher signature/hash/compatibility before staging; never delete customer data |
| Audit records | Keep account, device, entitlement, and licensing events only, with defined retention | Keep local operational/security logs; avoid uploading customer camera data |

### 3.5 Component inventory and change type

| Component | State | Responsibility and boundary |
|---|---|---|
| Existing Owner Dashboard | EXISTING; extend only for verified gaps | Central-only operator UI. Retains customer review, activation, deactivation, and quota settings. Add approved rejection, permission, subscription, device-quota, and device/license status actions without replacing the existing dashboard. |
| Customer Portal | Phase 2 worktree pages implemented; central hosting/deployment remains unverified | Reuses existing registration/verification and shows self-account state, installation guidance, and the safe unavailable-download state. Rejected state, OAuth device activation, and signed release distribution remain future work. |
| Central Platform Backend | Existing FastAPI modules to be deployed/extended; central runtime assembly is new | Central auth, canonical `User`/`CustomerProfile`, customer/owner APIs, subscription and entitlement service, device registry, signed licensing, revocation outbox, software metadata. No camera/AI routes. |
| License Authority | NEW module within central backend trust boundary | Authorize claims from current central state, issue signatures, version changes, and audit signing activity. Must have no callable signing operation in Local profile. |
| Signing-key service | NEW operational capability | Server-only private-key custody, key ID/rotation, access audit, backup/recovery. Prefer an existing enterprise KMS/HSM if the owner has one; none is verified. |
| License event gateway | NEW central capability; existing dashboard WS remains separate | Authenticated per-device WSS channel, ordered replayable event delivery and acknowledgement backed by the central DB outbox. |
| Shared Windows installer | Existing worktree packaging scaffold; harden and complete | One x64 NSIS build, customer-neutral. No credentials, account IDs, tenant values, license, or device-specific key. |
| Electron shell | Existing worktree code; extend/harden | Starts/stops local services, hosts renderer, handles narrowly scoped external links, and may relay OS operations. No policy authority. |
| Local FastAPI Backend | Existing API/AI code; split and extend | Sole enforcement boundary for local API, database writes, AI workers, camera start, uploads, and license state. Does not issue entitlements. |
| Local PostgreSQL | NEW packaged/provisioned runtime | Customer-local persistence only. Bind locally, use random dedicated credentials, separate data from install directory, and preserve data on uninstall/update. |
| go2rtc | Existing local integration; harden | Local stream relay only. Restrict its listeners to loopback by default and verify actual binds; no central exposure. |
| AI engine and models | EXISTING | Reuse local OpenCV/YOLO services and packaged models. Keep frame processing and model files local. |
| Release metadata and update verifier | NEW | Signed manifest, hashes, component compatibility, staged install, rollback, and migration policy. Prefer the central website origin before introducing a separate vendor/provider. |

## 4. Customer lifecycle and account navigation

### 4.1 Customer journey

| Step | Target behavior | Current status |
|---|---|---|
| 1. Register | Customer opens the central website's registration page and submits the existing registration fields. | Registration endpoint/UI exist in the current app; separate central site routing is not verified. |
| 2. Pending state | Central backend creates a pending user/profile and performs configured email verification. | Existing. Keep `PENDING` account state and current verification flow. |
| 3. Owner review | Existing Owner Dashboard lists unread requests and moves eligible requests under review. | Existing. Preserve the same dashboard and endpoints. |
| 4. Approve/reject | Owner approves with quota and entitlement settings or rejects with an auditable reason; rejection is distinct from deactivation. | Activation exists; explicit rejection is missing/not verified. New API/UI required. |
| 5. Activation | Owner marks approved customer active and assigns quota, feature permissions, and subscription validity. | Activation and quota exist; full permission editor and subscription validity are missing. |
| 6. Portal access | Customer sees their own account state, installation guide, and current release availability. | Phase 2 adds the welcome/account and guide pages. Device status and account/permission details beyond the self-summary remain future work. |
| 7. Download | Portal returns the same signed Windows x64 installer for every customer. | Phase 2 download page stays disabled: no verified signed installer or trusted release metadata is available. |
| 8. Install | Customer installs without customer-specific credentials, tenant IDs, or licenses. | Target rule; installer must be verified to contain no customer-specific material. |
| 9. First activation | Customer authorizes the Desktop from the central website; server binds a generated device public key to the central customer/user. | New. |
| 10. Run locally | Local Backend verifies entitlements and enforces them for all protected operations; camera/AI data remain local. | Existing local features are reusable; license gate is new. |
| 11. Maintain | Scheduled validation, real-time revocation, quota/permission refresh, and signed component updates occur without data loss. | New. |

### 4.2 Desktop Create Account links

Both login-page `Create Account` links now target the configured central registration route (see [`Login.tsx`](../../frontend/src/pages/auth/Login.tsx#L90) and [`Login.tsx`](../../frontend/src/pages/auth/Login.tsx#L233)). In the packaged Desktop, Electron opens that URL in the OS default browser only when its origin and exact route pass the release allowlist. The temporary current portal origin is `https://aero-guard-ai.vercel.app/`, configured in `frontend/portal-config.json`; it is not the final permanent domain. This phase implements registration navigation only, not OAuth or device binding.

Recommended behavior:

- Release configuration contains the HTTPS **portal origin** and exact origin allowlist. Production uses `https://aero-guard-ai.vercel.app/`; a later permanent HTTPS domain must update the configured origin and allowlist together.
- Development may override the origin only through the explicit development override, and only in an unpackaged build. Packaged builds ignore that override.
- Electron parses navigation URLs and permits only exact configured HTTPS portal routes. Arbitrary renderer-provided URLs, unlisted origins, credentials, query strings, and fragments are not opened externally.
- The renderer does not receive unrestricted `shell.openExternal` or Node integration. The Electron main process retains the only external-open operation and applies the allowlist before opening the system browser.
- The configured release origin and allowlist are shared between the renderer and Electron via the packaged release config. Invalid release configuration fails closed; it must not silently use an untrusted URL.

Desktop authentication uses OAuth 2.0 Authorization Code with PKCE S256 in the external system browser. Create a cryptographically random `state`, `nonce`, and PKCE verifier/challenge; register an exact callback URI (prefer a private-use URI scheme owned by the signed application or a loopback callback bound only to loopback, with the selected mechanism verified for supported Windows releases). The central website authenticates with its existing account and redirects only to the exact registered callback. The Local Backend exchanges a short-lived, one-time code with the verifier and validates issuer, audience, nonce, state, redirect URI, and device proof. Do not accept open redirects, wildcards, or caller-supplied callback destinations. The user never enters a website password in an embedded Electron form. Account registration, login, account access, installer downloads, and OAuth callbacks use the configured trusted portal origin.

## 5. Central licensing architecture

### 5.1 License objects and signing

Use two signed objects, both bound to one central customer, user, and registered device:

1. **Entitlement license:** the server-authorized account status, subscription dates, camera limit, and feature/permission claims for that device.
2. **Validation lease:** a fresh server-time anchor and `offline_valid_until` set to no later than 24 hours after the successful validation. It also contains the current monotonic entitlement version and license hash. The lease supports the approved offline grace; it is not a renewal beyond it.

Recommended signature format: compact JWS using `alg=EdDSA` with Ed25519, a protected `kid`, and canonicalized JSON claims. The current Windows backend runtime lock includes `cryptography`; interoperability, canonicalization, and crypto-version compatibility must be proven in Phase 4. Reject unknown algorithms, unknown `kid`, malformed/duplicate claims, wrong issuer/audience, and unsupported versions. Never accept an unsigned or algorithm-downgraded payload.

The signing private key is held only by a server-side signing boundary, preferably a managed KMS/HSM selected by the owner. Signing calls require least privilege and are audited. It is not stored in the repository, database, installer, Desktop, local PostgreSQL, or a customer-readable config. The Local Backend contains only pinned public keys and verifies every license, lease, key-rotation statement, and revocation event.

Key rotation uses versioned `kid`s and an overlap period: the desktop trusts a small root set embedded in signed application code; a root-signed keyset publishes active verification keys; new licenses carry the new `kid`; old keys are retired only after the supported offline lease window and a measured update/activation migration. Private-key compromise requires emergency key revocation, a signed keyset update, and a documented reactivation/recovery path. Exact backup, rotation cadence, and KMS/HSM provider are open operational decisions.

### 5.2 Proposed signed license payload

The payload is illustrative and contains no customer password, camera content, or stream URL. `account_status` and permissions are signed snapshots; the version controls freshness.

| Field | Type | Purpose |
|---|---|---|
| `iss` | URI/string | Central license authority identifier. |
| `aud` | string | Exact AeroGuard Local Backend product/runtime audience. |
| `license_id` | UUID | Stable license issuance identifier. |
| `license_version` | integer | Schema version; reject unsupported versions. |
| `entitlement_version` | integer | Monotonically increasing per customer/device authorization state. A newer state supersedes all older responses. |
| `customer_profile_id` | UUID | Existing central `CustomerProfile` identity; not a new customer identity. |
| `subject_user_id` | UUID | Existing central `User` authorized to activate/use this device. |
| `device_id` | UUID | Server-assigned registered device ID. |
| `device_key_thumbprint` | base64url/string | Binds the license to proof of possession of the registered device key. |
| `account_status` | enum | Signed account entitlement state, e.g. active or inactive. Non-active never grants protected functionality. |
| `subscription_id` | UUID | Required reference to the central `customer_subscriptions.subscription_id` record for customers covered by the approved AeroGuard subscription model. |
| `subscription_valid_from`, `subscription_valid_until` | RFC 3339 timestamps | Required signed snapshot of the central subscription record's `valid_from` and `valid_until`; no local extension is permitted. |
| `max_camera_count` | non-negative integer or null | Maximum configured/processable cameras when `quota_mode=finite`; `null` is not interpreted without the explicit mode. Separate from `max_devices`. |
| `quota_mode` | enum | `finite` or an explicit legacy-unlimited grant. Prevents ambiguous null values and preserves existing migrated-customer semantics until the Owner changes them. |
| `max_devices` | positive integer | Centrally Owner-managed maximum active devices for the entire customer account; default is `1`, irrespective of user count. Enforced during transactional activation reservation. |
| `subscription_status` | enum | Required signed snapshot of `customer_subscriptions.status` (`CURRENT` or `EXPIRED`); reflects manual Owner renewal and validity dates. |
| `features` | array of stable keys | Existing `FEATURE_KEYS` where applicable; unknown grants are rejected. |
| `permissions` | object/map | Versioned capability/role claims needed locally; grants are deny-by-default and intersected with local authorization. |
| `iat`, `nbf`, `exp` | integer timestamps | Issuance, not-before, and signed license expiry. |
| `jti` | UUID/string | Unique token identifier for audit and duplicate detection. |
| `policy_version` | integer | Version of local enforcement and offline policy rules. |

The signed validation lease includes `iss`, `aud`, `customer_profile_id`, `subject_user_id`, `device_id`, `license_id`, `license_hash`, `entitlement_version`, `server_time`, `validated_at`, `offline_valid_until`, `jti`, and `kid`. `offline_valid_until` cannot exceed `validated_at + 24 hours`; normal online revalidation is due every 12 hours. The service validates current central state on every request and never returns an old ACTIVE lease after a later deactivation. The subscription claims are mandatory for customers covered by the approved subscription model; `exp` must not extend beyond the signed subscription validity. On subscription expiry, Local Backend locks protected operations while retaining all local customer data. Desktop cannot renew the subscription or extend its validity.

### 5.3 Device binding and activation

- Local device enrollment creates a cryptographic key pair. The private key is non-exportable where Windows CNG/TPM support permits; otherwise protect it with Windows DPAPI and strict per-user ACLs. The public key and thumbprint are sent to the central control plane.
- Use the approved external-browser OAuth Authorization Code + PKCE flow. The central website authenticates the user; the returned one-time code is bound to the exact redirect URI, PKCE verifier, state/nonce, and device proof.
- Central issues a device-scoped credential that is proof-of-possession bound to the key. It is not a reusable customer password or a general user access token.
- Each license is issued to exactly one `device_id` and public-key thumbprint. Changing hardware or reinstalling must use an explicit owner-approved device-replacement flow; do not derive trust from a mutable MAC address, disk serial, or other spoofable hardware identifier.
- Device count is tenant/customer-wide, not per user. Add/retain `max_devices` on the customer profile with default `1`; Owner may manually increase or decrease it. A short-lived pending reservation consumes one available slot to prevent parallel OAuth activations from racing. Reservation creation and count check occur in one serializable/locked database transaction; expired or explicitly cancelled reservations release their slot.
- On the final activation exchange, lock/recheck the tenant quota and reservation, consume the reservation, and create the active device record atomically. If the quota was reduced or a competing activation won, deny activation without issuing a license.
- Replacement requires explicit Owner revocation of the previous device or explicit approval of its replacement. When reducing `max_devices` below the current active count, the Owner must choose devices to revoke; the central transaction revokes selected devices and updates the limit atomically. Never choose devices automatically.
- Device credential revocation, license revocation, and customer deactivation are separate audited events; customer data is retained in all cases.

### 5.4 License issue, refresh, and version rules

1. Activation and every validation/renewal read current customer status, subscription validity, permissions, quota, device state, and latest entitlement version from the central database.
2. Owner account/quota/permission/subscription/device updates and their outbox events commit transactionally. A signed entitlement is generated from a consistent committed snapshot.
3. A response with an `entitlement_version` below the locally stored highest version is rejected. Equal versions are idempotent only when license hash and device/customer/user bindings also match.
4. Owner deactivation, device removal, quota/permission changes, subscription expiry, and reactivation each increment the relevant entitlement version. Reactivation produces a new active version; it cannot erase a local revocation latch while offline.
5. Central validation is required during startup when reachable and is due every 12 hours. A cached valid lease may be used only when the central service is unreachable and the 24-hour grace has not elapsed. Once connectivity returns, validate current central state before restoring any locked functionality.
6. No license API accepts client-supplied role, quota, status, expiration, or feature grants as authoritative.

## 6. Revocation and offline policy

### 6.1 Real-time revocation channel

On Owner deactivation, the central transaction sets `account_status=INACTIVE`, advances the entitlement version, revokes affected device/license state, records the actor/reason, and inserts durable outbox events. A separate device WebSocket sends the event over TLS/WSS to all affected connected devices. Each event includes a server signature, `event_id`, device/customer/license IDs, monotonic version, event type, issued time, and reason code; it excludes surveillance data.

The Local Backend verifies the connection, signed event, audience, customer/device binding, and version; persists a durable revocation latch; acknowledges the event; then denies new protected API calls and stops protected camera/AI workers. Electron may reflect the locked state in the UI, but cannot be the enforcer. Duplicate events are idempotent. Out-of-order or lower-version events are ignored; a higher revocation version is never overwritten by a stale validation response.

The channel uses a single-use, short-lived WSS ticket issued after device proof-of-possession, not a long-lived token in the URL. The client automatically reconnects with bounded exponential backoff and jitter; it reauthenticates and requests events after its last acknowledged sequence. The server replays pending outbox events or sends the latest signed state snapshot before considering the device synchronized. Delivery is at-least-once; local application is exactly-once by durable `event_id`/version handling.

If WSS becomes unavailable, immediately attempt one authenticated HTTPS validation using device proof-of-possession to retrieve current central state; then retry HTTPS validation with bounded exponential backoff and jitter while the channel is unavailable, without resetting the fixed 12-hour schedule or exceeding central rate limits. Reconnect WSS automatically and resynchronize from the last acknowledged event/version. While WSS is healthy, do not add a periodic HTTP heartbeat beyond the required 12-hour validation. If both channels are unreachable, the client continues only under its currently valid 24-hour offline lease. The fixed 12-hour validation is not a revocation delay for a connected device: a device with WSS receives the command independently, and a WSS outage uses HTTPS fallback. A fully disconnected device cannot receive a remote command until communication returns; this is an unavoidable limitation of the approved policy.

### 6.2 Offline grace and clock integrity

The 24-hour clock starts at the last successful, signature-verified central validation time, never at app startup or the last failed request.

Recommended local record:

- Store the signed lease and public-key ID; store the highest accepted entitlement version, last server time, lease expiry, and revocation latch in a protected local state store.
- Use Windows DPAPI under a dedicated application identity and ACLs as baseline protection; keep the private device key in a Windows-protected key store. Do not store plaintext secrets in a local PostgreSQL row or ordinary config file.
- During one OS boot, combine the signed server-time anchor with a monotonic OS clock and detect wall-clock rollback/large discontinuity. A rollback, failed integrity check, corrupted state, mismatched key, or lower version must not extend the lease.
- Persist a protected highest-seen server-time/version anchor across restart. On restart, revalidate online before enabling protected operations when possible. If offline, only allow use when the protected timestamp and available trusted elapsed-time evidence prove the lease remains within 24 hours.
- DPAPI and filesystem ACLs protect against ordinary users and accidental modification; they do not defeat a local Windows administrator who controls the machine. A software clock plus encrypted file cannot prove elapsed powered-off time if an administrator rolls the system clock back.
- Prefer TPM-backed non-exportable device keys when available, with DPAPI-protected fallback. Use Windows monotonic elapsed-time sources and the approved offline lease policy; do not rely on an independent process or Windows Service for clock protection. If Windows reboots while offline and elapsed time cannot be reliably established, require online validation before any protected operation resumes.

Use a Windows monotonic elapsed-time source that counts sleep/hibernation where supported, together with a persisted boot identity/reference and protected validation anchor. If Windows rebooted while offline and the elapsed time since the last successful validation cannot be established reliably, require online validation before any protected operation resumes. A closed Desktop process cannot receive a live WSS event; its next launch must check the latest signed central entitlement before protected operation when online. If it launches offline, apply only the approved bounded lease and integrity rules; never treat the lease as proof that no revocation occurred while disconnected.

### 6.3 State machine

`ACTIVE_OFFLINE_GRACE` is a local runtime state, not a new account/subscription/device status. Central registration, account access, subscription, device, and derived license state remain separate dimensions. A signed `REVOKED`/`DEACTIVATED` event already received is sticky while offline; a successful current online validation is required to clear its latch after reactivation.

```mermaid
stateDiagram-v2
  [*] --> UNREGISTERED
  UNREGISTERED --> PENDING_APPROVAL: central account registered
  PENDING_APPROVAL --> VALIDATING: owner approval + activation request
  PENDING_APPROVAL --> REJECTED: owner rejection
  VALIDATING --> ACTIVE: valid current signed license + lease
  VALIDATING --> PENDING_APPROVAL: account still pending
  VALIDATING --> DEACTIVATED: central account inactive
  VALIDATING --> EXPIRED: subscription/license expired
  VALIDATING --> DEVICE_MISMATCH: key or device binding mismatch
  VALIDATING --> ACTIVE_OFFLINE_GRACE: network lost; valid prior lease
  ACTIVE --> VALIDATING: startup or 12-hour validation due
  ACTIVE --> ACTIVE_OFFLINE_GRACE: central unreachable; lease valid
  ACTIVE --> DEACTIVATED: signed owner deactivation
  ACTIVE --> REVOKED: signed device/license revocation
  ACTIVE --> EXPIRED: signed expiry reached
  ACTIVE --> DEVICE_MISMATCH: local key/state integrity failure
  ACTIVE_OFFLINE_GRACE --> ACTIVE: current online validation succeeds
  ACTIVE_OFFLINE_GRACE --> DEACTIVATED: signed deactivation received
  ACTIVE_OFFLINE_GRACE --> REVOKED: signed device/license revocation
  ACTIVE_OFFLINE_GRACE --> EXPIRED: license/subscription expiry reached
  ACTIVE_OFFLINE_GRACE --> OFFLINE_GRACE_EXPIRED: 24-hour lease elapsed
  ACTIVE_OFFLINE_GRACE --> DEVICE_MISMATCH: clock/key/state integrity uncertain
  OFFLINE_GRACE_EXPIRED --> VALIDATING: connection restored; validate current state
  DEACTIVATED --> VALIDATING: central reactivation; fresh validation
  REVOKED --> VALIDATING: device explicitly reauthorized; fresh activation
  EXPIRED --> VALIDATING: subscription renewed; fresh validation
  DEVICE_MISMATCH --> VALIDATING: online device recovery/rebind
```

`REJECTED` is a registration outcome, distinct from account deactivation. Owner may explicitly reopen/reconsider a rejected registration through an audited workflow. No additional `SUSPENDED` account/device state is part of this design.

| Event | Required transition/action |
|---|---|
| Successful startup validation | Accept only a signature-valid, current, version-matching response; replace lease and anchor; enter `ACTIVE` only if account, subscription, device, and feature claims permit it. |
| Startup while offline | If a previously verified lease remains valid and tamper/clock checks establish remaining time, enter `ACTIVE_OFFLINE_GRACE`; otherwise block protected functions and enter `VALIDATING`/`OFFLINE_GRACE_EXPIRED`. |
| HTTPS or WSS disconnect | Preserve current state and lease; start WSS reconnect. Do not reset the 24-hour anchor. |
| Owner deactivation or device revocation | On signed higher-version event, persist a sticky `DEACTIVATED`/`REVOKED` latch before stopping services. Never clear it on network loss or an older ACTIVE response. |
| Offline 24-hour expiry | Enter `OFFLINE_GRACE_EXPIRED`; block license-protected operations and new camera/AI processing. Preserve customer data and allow recovery/diagnostic access. |
| License/subscription expiry | Block protected operations at signed expiry even if the offline lease might otherwise be valid; retain local data. |
| Owner reactivation | Central issues a higher version. Only a fresh online validation/activation clears the latch; cached old active licenses cannot restore service. |
| Device authorization change | Treat as a higher-version revocation for the old key/device; new binding requires explicit activation and does not copy the old device's private key. |
| Clock rollback or tamper evidence | Never move the anchor backward or extend the lease. Require online validation; use `DEVICE_MISMATCH` where identity/key integrity has changed. |

## 7. Camera quota and permission enforcement

### 7.1 Enforcement chain

```mermaid
flowchart LR
  Owner["EXISTING Owner Dashboard\nquota/features/status"]
  CentralDB[("Central customer profile\n+ feature permissions")]
  Sign["NEW signed entitlement\nversion + max_cameras + features"]
  License["NEW Local License Manager\nverify signature, expiry, version"]
  API["EXISTING local FastAPI API\nTO BE EXTENDED with license dependencies"]
  CameraAPI["EXISTING camera create/start/stop"]
  Worker["EXISTING camera workers and AI engine"]
  LocalDB[("Local PostgreSQL\nretain all camera/data rows")]
  Owner --> CentralDB --> Sign --> License --> API --> CameraAPI --> Worker
  CameraAPI --> LocalDB
  License -. "invalid / inactive / stale / over-quota" .-> Deny["deny create/start/processing\npreserve records/files"]
```

### 7.2 Rules

- **Creation:** Local Backend verifies a currently usable license, feature permission, tenant/user authorization, and camera quota in one transaction before adding a camera. Serialize competing creations on the customer entitlement row/lock and enforce again at the service layer; do not trust a React count.
- **Quota reached:** Return a stable `403` or `409` entitlement error with the current allowed count and remediation. Never create an extra camera and rely on a frontend warning.
- **Quota increase:** A central entitlement version change is signed and validated; local service enables capacity only after signature and version checks. Existing data remains untouched.
- **Quota decrease:** Do not delete camera records, zones, detections, AI events, uploads, screenshots, or recordings. Block new additions immediately after the new signed entitlement is accepted. Excess configured cameras become `PAUSED_BY_QUOTA`; preserve configuration and data.
- **Camera selection after a decrease:** The customer Admin selects active cameras locally using a saved camera-priority/selection policy. If no selection exists, prompt the local Admin before resuming cameras. Never silently choose and permanently discard camera configurations. The Local Backend enforces the selection and quota; frontend state alone is insufficient.
- **Direct API calls:** All camera create/start routes, background worker startup/recovery, upload-to-camera creation, and any admin/CLI path that can start processing must call the same backend entitlement service. UI visibility is not an enforcement mechanism.
- **Permissions:** Signed feature keys are intersected with the locally authenticated user's role and tenant checks. `Owner` is a central platform role and must not be a local bypass. Unknown features and absent grants are denied.
- **Quota meaning:** `max_camera_count` is centrally Owner-controlled per customer and remains distinct from `max_devices`. It limits camera creation, activation, import, and runtime processing. Configured cameras may exceed the current processing allowance and remain preserved as paused.
- **Legacy null quota:** Existing [`Database.md`](../Database.md) documents null as unlimited for migrated legacy customers. Represent any retained legacy-unlimited entitlement explicitly in the signed license; do not silently lock out or cap existing customers during conversion. New Owner-set quotas remain explicit numeric values.
- **Permission format:** Reuse `FEATURE_KEYS` and `CustomerFeaturePermission` where they fit. Do not assume the current six UI feature keys are a complete local operation-level permission model; add versioned capability mapping only for verified new gates.

## 8. Customer Desktop and local runtime

### 8.1 Electron and Local Backend boundaries

**Electron main process**

- Is the lifecycle supervisor for the complete customer-local runtime while the Desktop application is open. It starts, health-checks, and owns local PostgreSQL, FastAPI, go2rtc, AI/camera/RTSP/recording workers, local WebSocket/internal communications, and the renderer. Closing the main window exits the application; it must not minimize to tray or leave background monitoring running.
- Creates a Windows Job Object for all application-owned process trees with kill-on-close as crash containment. First request graceful shutdown; use Job Object termination only if a child fails to exit within its shutdown deadline. Prevent children from escaping the owned job. The Job Object is not a data store and closing it never deletes files.
- Owns app startup/shutdown, packaged paths, loopback UI hosting, child-process supervision, and OS-default-browser opening for allowlisted portal URLs.
- Uses the configured portal origin (`https://aero-guard-ai.vercel.app/` as the temporary current value) for OAuth/browser navigation; validate the origin and exact callback against release configuration.
- May own a small device-channel transport only if needed; it must pass messages to Local Backend for signature verification and durable policy application. It must not independently authorize operations.
- Provides a narrow preload API with context isolation, sandboxing, and no renderer Node integration. Existing secure BrowserWindow settings are useful and must be preserved.
- Verifies the Local Backend process identity; a loopback port and an OpenAPI title alone are not a sufficient trust proof. Prefer an OS-protected named pipe or a per-launch random challenge/secret provisioned to the owned child process, plus PID/process ownership checks. Do not attach to an arbitrary process on a port.

**Renderer**

- Keeps the existing interface and workflows; displays server-derived license status, quota, and actionable connection/revocation state.
- Never decides whether a camera, API, or AI worker is allowed. All views are advisory and reflect Local Backend responses.
- Cannot select arbitrary external URLs or read key material.

**Local FastAPI Backend**

- Owns local auth context, tenant scoping, signed license/lease verification, protected persistence, all protected API dependencies, camera and AI worker authorization, quota checks, and state recovery.
- Fails closed for protected functions when no valid online license or offline lease is available; preserves local customer data and exposes safe recovery/status routes.
- Must not serve Owner control-plane routes, the license private key, or central customer mutation APIs in the Desktop runtime.

### 8.2 Local install and startup sequence

1. Electron Main starts.
2. Verify the signed installation files and persistent data directories/ACLs; acquire a single-instance lock, create the Windows Job Object, and safely inspect any stale AeroGuard process or port state.
3. Start local PostgreSQL as an Electron-managed child using the persistent data directory outside the application installation. Initialize only an absent data directory; never reset or recreate existing database files.
4. Wait for authenticated PostgreSQL readiness. Run safe compatibility checks and approved, versioned migrations with backup/preflight before any schema change; report failures explicitly and preserve prior data.
5. Start the Local FastAPI Backend in a gated state after PostgreSQL is ready.
6. Wait for the authenticated Local Backend health check. No monitoring worker or camera stream may start yet.
7. Perform mandatory startup license validation: use online validation when reachable, otherwise accept only a still-valid signed lease within 24 hours with trustworthy elapsed-time evidence. Verify account/subscription/device status, permissions, features, and entitlements. After an offline reboot with uncertain elapsed time, require online validation before protected operations.
8. Restore saved camera configurations, zones, local settings, and Admin-selected camera priority/selection from the persistent database and files.
9. Verify the selected camera count against the signed `max_camera_count`. If selection is absent after a quota reduction, prompt the local Admin; pause excess cameras without deleting configuration or data.
10. Start go2rtc under Electron's Job Object and verify its health and loopback listener.
11. Start entitled AI, recording, and other required supporting workers under the Job Object.
12. Start only selected, quota-permitted camera capture, RTSP streams, and frame processing.
13. Establish the device-authenticated licensing WSS connection and synchronize pending events/state. If WSS is unavailable, use authenticated HTTPS fallback and reconnect with replay; no stale entitlement may clear a persisted revocation.

Present the existing Desktop UI after required health checks and WSS synchronization. A dependency/startup failure is visible and must not be hidden behind a success-shaped empty UI. Monitoring stays gated until license validation, configuration restoration, and quota checks complete. Startup is deterministic, serialized, and health-checked; PostgreSQL and FastAPI must be ready before dependent state is restored.

### 8.3 Runtime shutdown, crash recovery, and Windows lifecycle

When the main window is closed or the user explicitly exits:

1. Treat window close as application exit. Do not hide to tray, minimize to tray, defer quit, or retain an app background task.
2. Stop accepting new camera starts, imports, recordings, and other monitoring work.
3. Stop camera capture, RTSP streams/connections, decoders, and local camera sessions.
4. Gracefully drain and stop AI and recording workers; cancel/await in-process processing and close worker IPC/WebSockets.
5. Flush pending operations and database writes, safely finish or roll back active transactions, and close database sessions.
6. Stop go2rtc gracefully.
7. Stop the Local FastAPI Backend gracefully, then request a clean PostgreSQL shutdown after its database connections are closed.
8. Wait for all owned child processes to exit and release ports, sockets, and file handles. If a child exceeds its bounded graceful-shutdown deadline, terminate only the remaining children in the Electron-owned Job Object; this is crash containment, not the normal shutdown path.
9. Close the Job Object after graceful shutdown and exit Electron completely. Never delete or reset the PostgreSQL data directory, camera configuration, uploads, recordings, screenshots, logs, or other customer files.

Windows Job Objects with kill-on-close prevent orphaned descendants if Electron crashes or is forcibly terminated. Register for Windows session ending/shutdown/sign-out and Electron process termination events; initiate the same graceful stop sequence within the OS deadline, then let Job Object closure terminate any remaining owned child processes. If termination is abrupt, PostgreSQL performs its normal crash recovery at next launch; do not reinitialize or remove its data. A stale process/lock must be inspected and safely recovered before startup rather than blindly killed.

This design has **no independent Windows Service** for surveillance, PostgreSQL, Local Backend, clock protection, or any other runtime function. Windows Service APIs are a rejected deployment option. No local runtime process may operate independently of Electron Main; Desktop Exit stops all AeroGuard runtime processes, with Job Object kill-on-close reserved for crash/timeout cleanup.

### 8.4 Windows process, ports, and permissions

- Start application-managed child processes with least privilege under the Desktop user's approved context; do not install Windows Services, always-on service tasks, or require elevated processes to keep monitoring alive.
- Bind local FastAPI, PostgreSQL, go2rtc API, RTSP, WebRTC, and internal communication to loopback by default. No firewall opening is required for customer camera processing on the same host. Any LAN access feature requires separate approval and authenticated transport.
- Allocate ports safely and authenticate service-to-service requests. A random port is not a security control by itself.
- Verify with OS socket inspection after full Desktop shutdown that no owned local-only process still listens on `0.0.0.0`, `::`, loopback, or a customer LAN adapter. The existing `go2rtc.yaml` wildcard WebRTC listener is a known configuration gap to correct before release.
- Keep secrets out of command-line arguments, logs, crash reports, installer properties, and environment exports visible to unrelated processes. Use ACL-protected secret handling and redact RTSP credentials.

### 8.5 Customer data lifecycle

| Data | Authoritative location | Central copy? | Deactivation / expiry / quota decrease | Update / uninstall |
|---|---|---|---|---|
| Central user, role, customer profile, email status | Central PostgreSQL | Yes, authoritative | Keep; access may be blocked but records are not deleted | Retain under central retention policy; no installer action |
| Subscription, entitlement, device IDs, license audit | Central PostgreSQL and signing service | Yes | Mark inactive/revoked/expired; retain audit and reactivation history | Independent of local uninstall |
| License and lease | Signed object stored locally with protected state | No central copy of local key; central retains issuance metadata/hash | Replace/revoke by version; never delete surveillance data | Update in place atomically; application uninstall preserves customer data and DB, including any permitted local license state needed for recovery |
| User local auth/session | Local PostgreSQL and protected session storage as approved | No password/hash copy to central beyond ordinary central account auth | Block login/operations according to license state; do not delete the user's local data | Preserve DB on update/uninstall |
| Camera configuration and source URLs | Local PostgreSQL | Never | Preserve even if camera exceeds new quota; excess cameras pause by quota | Migrate in place with backup; runtime stop does not reset configuration; preserve on uninstall |
| Uploads and video files | Local data root | Never | Preserve | Exclude from app update; retain on uninstall |
| Detection, tracking, AI events, reports | Local PostgreSQL | Never | Preserve | Migrate/back up; retain on uninstall |
| Screenshots, recordings, model assets, logs | Local data root or immutable installed model assets | Never for customer footage/screenshots | Preserve; licensing actions do not delete | Preserve customer-owned files; replace only verified immutable app-owned model/runtime assets |
| Release metadata and hashes | Central release service/cache | Metadata only | Unrelated | Stage new packages separately; rollback never rolls back customer data |

Closing Desktop stops processes only: it does not delete or reset the database or customer files. Deactivation, subscription expiry, device revocation, quota reduction, network disconnection, application update, uninstall, close, reinstallation, and runtime restart are **never automatic deletion triggers**. Uninstall must preserve the customer data directory and local database, including `%ProgramData%\AeroGuard` if that location is selected; do not remove it with an installer cleanup hook. Low-storage conditions produce a visible warning; when storage is exhausted, safely stop/reject new writes and preserve existing files/records rather than deleting or overwriting them. Reactivation and app relaunch restore access to preserved data. The current NSIS setting `deleteAppDataOnUninstall: false` is a useful starting behavior, not proof that every data path is safe. Explicit customer-requested deletion/retention policy remains separate and must never be implied by uninstall.

### 8.6 Runtime lifecycle acceptance criteria

- After normal Desktop exit, no AeroGuard monitoring or runtime process remains active: no camera/RTSP connection, AI inference/recording worker, Local Backend, go2rtc, application-managed PostgreSQL, or internal monitoring WebSocket.
- Closing the Desktop window exits the application; it does not leave a tray icon, hidden process, background task, or independent Windows Service monitoring.
- After exit, no AeroGuard-owned local port/socket listener remains.
- PostgreSQL data directory, customer data directories, local database, and customer files remain present and intact.
- Reopening Desktop starts PostgreSQL, Local Backend, licensing, go2rtc, and authorized workers in deterministic health-checked order.
- Previously configured cameras, zones, feature/permission state, selection policy, and saved runtime settings are restored. Previously active monitoring resumes only after fresh startup license validation (or a still-valid offline lease with trustworthy elapsed-time evidence) and local Admin camera selection checks.
- Previously stored recordings, footage, screenshots, detections, tracking, alerts, AI events, reports, and history remain available after close/reopen, deactivation/reactivation, update, uninstall/reinstall, and runtime recovery.
- Crash, forced process termination, Windows shutdown/sign-out, or power loss triggers best-effort graceful cleanup followed by Job Object cleanup; next launch performs database crash recovery and never reinitializes existing data.

## 9. API contracts

Routes below are proposed contract names. Existing paths are identified as present in the current single FastAPI application; central hosting and runtime separation remain future work. New endpoints must enforce authorization in the backend and use request/response schemas, rate limits, audit records, idempotency, and tenant scoping appropriate to the operation.

| Method / route or event | Caller; auth | Required request | Response / effect | Existing component / status |
|---|---|---|---|---|
| `POST /api/v1/auth/register` | Public website; rate-limited | Existing registration fields; validate and normalize | Pending user/profile; email-verification state | Existing [`auth.py`](../../backend/app/api/v1/auth.py#L92); host on central profile, not Desktop registration UI |
| `POST /api/v1/auth/login`, `/refresh`, `/verify`, `/verify-otp` | Website browser; existing auth/verification | Existing credentials/token/code contracts | Existing central website session and verification state | Existing auth module; keep customer password out of Desktop license |
| `GET /api/v1/owner/requests/unread`, `/requests/under-review` | Owner only | Pagination/search | Existing customer summaries | Existing owner APIs; central only |
| `POST /api/v1/owner/customers/{id}/under-review` | Owner only | Customer profile ID | Updated workflow state | Existing; use current workflow rules |
| `POST /api/v1/owner/customers/{id}/activate` | Owner only, idempotency key recommended | Approved quota and any configured permissions | Commit active state, advance entitlement version, write outbox | Existing activation; extend transaction to license event |
| `POST /api/v1/owner/customers/{id}/reject` | Owner only | `reason_code`, optional bounded note, expected profile version | Rejected workflow state, audit entry; no device/license access | **New**; rejection must remain distinct from deactivation |
| `PATCH /api/v1/owner/customers/{id}/configuration` | Owner only | Existing max camera count/notes plus expected version | Saved config and entitlement version change if policy changed | Existing quota/notes route; extend to outbox |
| `PUT /api/v1/owner/customers/{id}/permissions` | Owner only | Versioned feature/capability allow/deny set | Authoritative permission state and entitlement version | **New mutation API**; reuse `CustomerFeaturePermission` and feature keys |
| `PUT /api/v1/owner/customers/{id}/subscription` | Owner only | `valid_from`, `valid_until`, `status`, optional external reference/audit note | Manually updated subscription record and entitlement version; no payment processing | **New**; external payment is confirmed off-site by Owner |
| `PATCH /api/v1/owner/customers/{id}/device-quota` | Owner only | `max_devices`; if reducing below active count, explicit list of device IDs to revoke | Transactionally updates tenant-wide quota and selected device revocations, version and outbox; rejects if selected devices are not exact/eligible | **New**; default `max_devices=1` |
| `POST /api/v1/owner/customers/{id}/deactivate` and `/reactivate` | Owner only | Customer ID, expected version/reason | State/version commit and durable per-device event | Existing status transitions; extend with transactional outbox and immediate revocation |
| `POST /api/v1/desktop/activation-attempts` | Local Backend; TLS, rate limited | Device public key/thumbprint, product/runtime version, device nonce and proof | Short-lived activation attempt ID; no account or license is assigned yet | **New**; does not accept or return website password |
| `GET /oauth/authorize` | External browser; authenticated central customer; OAuth client allowlist | `client_id`, exact `redirect_uri`, `response_type=code`, S256 `code_challenge`, `state`, `nonce`, activation attempt ID | Authenticated consent; creates short-lived tenant-scoped device reservation transactionally; redirects one-time code only to registered callback | **New** central OAuth Authorization Code + PKCE |
| `GET /oauth/callback` (registered app URI) | Electron callback handler; state/nonce validation | One-time code and state | Delivers code to Local Backend over verified loopback/private URI handler | **New**; exact URI registered; only allowlisted callback; no open redirect |
| `POST /oauth/token` | Local Backend; TLS + PKCE verifier + device proof | One-time code, verifier, activation attempt, device proof | Atomically consumes reservation and creates active device; returns device-scoped credential and signed license/lease | **New**; rejects expired, replayed, wrong-client, wrong-redirect, or quota-stale requests |
| `POST /api/v1/desktop/devices/{device_id}/validate` | Local Backend; short-lived device token + proof-of-possession | Last version/hash, nonce, app version | Current signed license/lease or explicit inactive/revoked/expired response | **New**; server reads current authoritative state, never trusts client claims |
| `POST /api/v1/desktop/devices/{device_id}/socket-ticket` | Local Backend; device token + proof-of-possession | Client nonce, last acknowledged event version | Short-lived single-use WSS ticket | **New**; no long-lived token in query string |
| `WSS /ws/license/devices` | Registered device ticket, TLS, device/customer binding | `HELLO(last_event_id, entitlement_version)`, `ACK(event_id, version)` | Signed, ordered `LICENSE_REVOKED`, `ENTITLEMENT_CHANGED`, or `STATE_SNAPSHOT` | **New**; separate from existing `/ws/dashboard` |
| `GET /api/v1/desktop/releases?channel=&platform=&components=` | Customer portal public metadata; artifact download authenticated/authorized as decided | Platform/version/channel | Signed manifest, hashes, compatibility constraints, download links | **New**; no provider assumed |
| `GET /api/v1/desktop/installer/windows-x64` | Customer portal; approved access policy | Optional release version | Same shared signed x64 installer and metadata for all customers | **New**; no personalized package |
| Local `POST /api/v1/cameras` and `POST /api/v1/cameras/{id}/start` | Local user token; tenant, feature, valid license dependencies | Existing camera input | Existing response, or explicit license/quota error | Existing endpoints; add Local Backend license gate in all execution paths |

For new device endpoints, response bodies must include stable machine-readable error codes (`PENDING_APPROVAL`, `ACCOUNT_DEACTIVATED`, `SUBSCRIPTION_EXPIRED`, `DEVICE_QUOTA_REACHED`, `DEVICE_REVOKED`, `DEVICE_MISMATCH`, `VERSION_STALE`, `LICENSE_INVALID`) and correlation IDs. Do not expose detailed secrets or internal key-service errors. OAuth redirect URIs and portal origins are compared against explicit configuration allowlists; arbitrary redirects are rejected.

## 10. Database integration

### 10.1 Existing schema reuse

| Existing table/model | Reuse |
|---|---|
| `users` / `Role` | Canonical central login and role identity. Preserve current `user_id` UUID; do not store password material in a license or copy central password hashes to a local DB. |
| `customer_profiles` | Canonical central customer/tenant ID, approval workflow, active state, `max_camera_count`, and `all_features`. Extend through explicit migrations only when needed. |
| `customer_feature_permissions` | Existing per-customer feature grants with unique `(customer_profile_id, feature_key)`; use as source for signed feature claims. |
| `refresh_tokens`, email verification, activity logs | Reuse in central profile for current auth lifecycle and audit; add purpose-scoped device credentials separately. |
| `cameras`, `restricted_zones`, `detections`, `trackings`, `ai_events`, `reports`, `user_settings` | Keep in local PostgreSQL with local surveillance data. These must not be copied to the central licensing DB. |
| Existing Alembic history | Continue with explicit central/local migration branches or separately versioned migration locations. Do not run migrations in Phase 1. |

### 10.2 New central data

| Proposed table/field | Key fields and constraints | Reason |
|---|---|---|
| `customer_subscriptions` | `subscription_id` PK; `customer_profile_id` FK; product/plan key; `status` (`CURRENT` or `EXPIRED`); `valid_from`, `valid_until`; created/updated by; audit timestamps; check `valid_until > valid_from`; justified index `(customer_profile_id, status, valid_until)` | Canonical subscription record referenced by every applicable signed entitlement. License claims map `subscription_id` directly and map DB `status`, `valid_from`, and `valid_until` to `subscription_status`, `subscription_valid_from`, and `subscription_valid_until`. Owner manually confirms external payment and updates dates/status; no gateway or card data is processed. |
| `customer_profiles.max_devices` | Non-null positive integer, default `1`, check `>=1` | Tenant/customer-wide device limit across all users. Owner controls changes. This field is distinct from `max_camera_count`. |
| `customer_devices` | `device_id` PK; customer/user FKs; public key and thumbprint; state (`PENDING`, `ACTIVE`, `REVOKED`); `entitlement_version`; registration/revocation/last-seen timestamps; unique public-key thumbprint per active policy | Device registration and revocation do not exist. Store only public key material centrally. |
| `device_activation_reservations` | Reservation ID PK; customer profile FK; activation attempt/device public-key thumbprint; state; created/expiry/consumed/cancelled timestamps; unique active reservation per activation attempt/key | Short-lived reservation prevents concurrent OAuth activations from exceeding tenant `max_devices`. Index tenant/state/expiry for transactional quota checks and cleanup. Expired reservations stop counting; cleanup only changes reservation state, never customer data. |
| `license_issuances` | `license_id` PK; device/customer/user refs; `license_version`, `entitlement_version`, `kid`, claims hash, issue/expiry/revocation timestamps, status | Auditable issuance history without duplicating all identity/permission fields. Keep signed payload storage only if required for forensic replay, encrypted and retention-limited. |
| `license_event_outbox` | `event_id` PK; device ref; event type; monotonic version; signed event payload/hash; created/delivered/acked/retry state; unique `(device_id, entitlement_version, event_type)` where semantics allow | Durable delivery across central process restarts. A central customer mutation and its event must commit atomically. Index unsent events by creation/retry state. |
| `desktop_releases` / manifest metadata | Component, platform, channel, version, compatibility range, manifest/signature/hash, publish/revoke state, artifact URL | Central metadata only; binary storage choice is an owner/deployment decision. |
| `owner audit records` | Actor, customer/device target, action, reason, before/after version, timestamp, correlation ID, optional external payment reference/internal note | Required to explain and recover approval, quota, permission, manual subscription renewal, selected device revocation, and device replacement. Reuse existing activity audit only if it can represent immutable security-grade events and retention. |

Do not store signing private keys in any table. Do not add a second `customer` table duplicating `CustomerProfile`. `max_devices` belongs to the customer profile and has an approved default of one; `max_camera_count` remains a separate quota. Subscription status/dates are Owner-managed after off-site payment confirmation. Do not store card numbers, CVVs, or payment credentials.

### 10.3 New local data

- Preserve local surveillance tables and their tenant/resource foreign keys.
- Add a minimal local tenant anchor, for example `local_customer_context`, keyed by the existing central `customer_profile_id` UUID and containing only the identifier plus current verified entitlement version/state. Adapt local tenant resolution to this anchor rather than copying central customer name, email, phone, owner notes, approval workflow, or subscription fields.
- Add a local subject mapping for each local operator, keyed by local principal and mapped to the existing central `user_id` UUID where authorized. Keep only the local identity/role information needed to authenticate and authorize local operations. Local credentials, if chosen, are independently created and hashed; never copy central passwords or password hashes.
- Preserve the existing `customer_profile_id` values on local camera/resource rows during migration. Repoint their tenant foreign keys to the local tenant anchor or retain a minimal compatibility mapping; do not require a live central database lookup for local processing.
- Add a minimal `local_license_state` record for non-secret operational metadata if needed: device ID, license ID, highest entitlement version, current state, last verified server time, signed lease hash, and key ID. The signed license and device private key should be in protected OS storage rather than plaintext DB columns.
- Add a local device-key reference, not private-key bytes; never store the central signing key locally.
- Add local migration/audit records for migration outcome, update transaction, and data-preserving rollback.
- Local user subject IDs may refer to central UUIDs, but local authorization/user provisioning must be explicitly designed. Do not copy central password hashes or full customer profiles by default. Offline operator authentication and local role mapping remain **OPEN — OWNER DECISION REQUIRED**.

### 10.4 Migration and tenant ownership

1. First decide and inventory which existing database deployment currently owns each customer's users, profiles, cameras, and AI data. The inspected repository does not prove a current central/local split.
2. Back up and reconcile legacy records and tenant ownership before splitting databases. Preserve ambiguous/unmapped data; do not delete or silently reassign it.
3. Keep central `customer_profile_id` and `user_id` UUIDs stable across any approved export. Local resource ownership remains in local DB and is not bulk-synced centrally.
4. Create the local tenant anchor and user-subject mapping, preserving existing customer/resource UUIDs and the documented legacy-null-quota behavior. Do not duplicate central PII/password hashes into the local data plane.
5. Create separate credentials and allowlists for Central and Local profile migrations. No Local DB credential is accepted by the central service and vice versa.
6. Replace ad hoc production schema mutation with explicit, reviewed Alembic migrations and startup preflight. Existing `create_all` and schema-compatibility code are not substitutes for a safely ordered central/local schema migration.
7. Test upgrade, interrupted migration, restore, rollback, duplicate legacy IDs, missing tenant IDs, and finite/unlimited quota continuity on a copy of customer data before any production rollout.

## 11. Modular updates and shared installer

### 11.1 Release model

Publish one customer-neutral Windows x64 installer containing compatible versions of:

- Electron shell and React/Vite renderer.
- Local FastAPI executable and Python/native runtime.
- AI engine and model files.
- PostgreSQL runtime and migration scripts.
- go2rtc executable/configuration.
- Pinned license public-key root/keyset and license policy version.

The installer is built from a release manifest, not from account/customer data. No username, password, license token, customer quota, or tenant ID is baked into files, metadata, or command-line arguments.

### 11.2 Update contracts and controls

- Version Electron, renderer, Local Backend, database schema, AI/models, PostgreSQL, go2rtc, license policy, and manifest independently. Maintain an explicit compatibility matrix; reject unsupported combinations before applying updates.
- Sign the whole installer with Authenticode SHA-256 and RFC3161 timestamping; sign a canonical update manifest with a release key. Publish through stable and internal-preview channels. The manifest includes product, platform, component/version, minimum compatible versions, SHA-256 digest, signature/key ID, release channel, and migration compatibility.
- Verify both publisher signature and hash before extraction. Hash alone proves integrity relative to a manifest, not publisher authenticity.
- Stage a new version in a separate immutable directory. Stop workers gracefully, back up DB and customer files, apply compatible migrations, health-check, then atomically switch active version.
- A UI-only release updates renderer assets and must not rebuild or redistribute PyTorch unless a verified native/runtime dependency change requires it.
- If startup or migration health checks fail, restore the previous application/runtime version and database backup or use a specifically designed reversible/expand-contract migration. Do not rollback by deleting data.
- Offline clients may continue under the currently valid license lease and existing software. They do not install unsigned offline packages. A customer-initiated offline package flow requires a signed manifest and a rollback/revocation policy.
- Preserve customer DB, uploads, logs, recordings, screenshots, and settings through app update and uninstall. The uninstall flow must explicitly distinguish app files from customer data and never silently delete the latter.

No update provider or object-storage service is verified. First compare reuse of the central website/API with a dedicated update provider: website reuse has lower infrastructure/maintenance overhead but must be load-tested for binary downloads and safe CDN/cache behavior; a provider may improve distribution/availability but adds cost, credentials, operational ownership, and supply-chain configuration. **Do not select a provider before the owner confirms expected download scale, hosting, support, and release operations.**

## 12. Security architecture and threat model

The "current exposure" column describes the inspected implementation, not a finding that a feature is exploitable. Signed licensing and its protections do not exist yet; residual risks remain even after implementation.

| Threat / scenario | Current exposure verified | Proposed protection and enforcement location | Residual limitation |
|---|---|---|---|
| License forgery or claim modification | No signed license or signature verifier is present. Existing account/feature state is not a cryptographic entitlement. | Ed25519-signed JWS; strict issuer/audience/version/algorithm validation and pinned public keys in Local Backend. | A compromised Local Backend binary or administrator can patch client-side checks. |
| Private signing-key exposure | No signing-key system exists in repository. | Server-only KMS/HSM or protected signing service, least privilege, audit, key IDs, rotation/recovery; never put key in DB/repo/installer/Desktop. | KMS account compromise, operator error, or poor recovery still compromises issuance. |
| Device cloning/key theft | No device key binding/registry exists. | Device-generated proof-of-possession key; prefer non-exportable Windows key storage/TPM with protected DPAPI fallback; per-device licenses, tenant-wide transactional quota, and explicit Owner revocation/replacement. | Software fallback can be copied by a sufficiently privileged local attacker; one-device default is Owner-adjustable. |
| License file modification/rollback | No local license file/state implementation exists. | Verify signature each use; DPAPI/ACL-protected state; highest-version and revocation latch; compare license hash/device thumbprint; fail closed on invalid state. | Local administrator can alter binaries/state and may defeat software-only controls. |
| Clock rollback and restart | No offline clock policy exists. | Signed central time anchor, monotonic time during boot, protected persisted anchor/version, rollback detection, online revalidation after uncertain restart. | Powered-off elapsed time cannot be proven from an adjustable clock alone; if elapsed time is uncertain, startup requires successful online validation. |
| WebSocket impersonation or interception | Existing dashboard WS checks a JWT but is not a license channel. | TLS/WSS, short-lived single-use ticket, device-key proof-of-possession, signed device-bound event, strict audience and sequence. | Host trust compromise or stolen device key can impersonate until key revocation. |
| Replay or duplicate revocation/activation | No license event protocol exists. | Signed event IDs/nonces, monotonic entitlement versions, durable idempotency, reject stale sequence, ACK/replay from outbox. | Requires durable central event history and correct transaction/version semantics. |
| Stale ACTIVE response after deactivation | No license issuance/version model exists. | Atomic account/version/outbox mutation; central reads current state; local highest-version latch; reject older response; reactivation requires higher-version online validation. | Event cannot arrive while a device is offline; approved grace remains a bounded exposure window. |
| Direct API or UI bypass | Existing feature/quota checks are present in selected FastAPI dependencies; UI restrictions alone are not the enforcement target. | Guard every local API/service/worker path with local license + local user/tenant/feature authorization; test direct HTTP and background restart paths. | A local administrator can patch local software; server-side licensing cannot provide perfect tamper resistance on customer-controlled hardware. |
| Camera quota bypass/race | Quota helper and owner check exist; camera routes and services need license-version integration and concurrent-request verification. | Transactional lock/atomic check in Local Backend; shared entitlement service on create/start/import/worker paths; local Admin selects active cameras after quota reduction, while excess cameras pause without data loss. | Device admin can modify local binary/database; quota is enforceable within supported runtime, not against a fully controlled host. |
| Unauthorized customer data access | Tenant-scoped resource helpers and tests exist. No central/local data boundary is yet verified. | Preserve tenant checks at every route and filesystem lookup; separate DB credentials and network allowlists; central APIs never expose local media. | Misconfigured deployments or legacy ownership gaps need data migration and operational review. |
| Tenant isolation failure | `customer_profiles`, tenant helpers, owner-vs-customer handling, and tenant tests are present. | Reuse IDs and helpers; add new device/license customer FK checks; add cross-tenant negative tests and scoped unique constraints. | Existing ambiguous legacy rows need explicit mapping; no automated inference. |
| Local privilege escalation / process abuse | Packaged local backend and go2rtc exist in worktree. The current go2rtc WebRTC listener is wildcard-bound; Electron may reuse a process by API title. | Electron-owned Job Object lifecycle, ACLs, loopback-only binds, process ownership/challenge, random DB credentials, no shell interpolation, signed binaries, minimal ports; normal Desktop exit stops all owned processes. | Local admin can control the machine; local-user threat boundary and multi-user operation require owner decision. |
| Unauthorized local service access | Local backend binds loopback by default in `main.py`; a reachable local service still needs a strong trust handshake. | Verify owned process, authenticate local IPC/API, rotate per-launch secret, CSRF/origin checks for browser-facing endpoints, no unauthenticated privileged routes. | Same-user malware may access per-user resources; local admin remains trusted by OS. |
| Tampered update or supply-chain package | No signed release manifest/update verifier is present. | Authenticode installer signing, signed manifest, pinned release key, per-component hashes, compatibility checks, secure key rotation, staged install, rollback test. | Signing pipeline compromise or compromised build dependencies can produce signed malicious code. |
| Customer surveillance data exfiltration | No license service exists; target must avoid adding an upload path for media. Existing runtime handles customer data and streams. | Explicit data allowlist for central licensing telemetry; block media/RTSP/frame fields from central schemas; network tests assert no video path; local-only processing. | Customer-controlled RTSP sources and network behavior still need local SSRF/network egress controls outside this licensing design. |
| Low storage or full disk | Existing database/media storage pressure has no target enforcement specified here. | Warn local Admin before exhaustion; reject/stop new database/media writes safely at exhaustion, surface the failure, and preserve existing rows/files. Never silently delete or overwrite customer data to recover space. | Hardware failure or filesystem corruption can still cause data loss; backup and restore remain operational requirements. |

## 13. Architecture Decision Records

### ADR-01 - Separate central and local runtime profiles

- **Decision:** One repository/shared codebase with separate Central and Local runtime assemblies, distinct route allowlists, credentials, databases, and deployment artifacts.
- **Alternatives:** Keep one unrestricted FastAPI deployment; fork/duplicate the backend; move all functions to a new microservice fleet.
- **Recommendation and reasoning:** Runtime separation avoids duplicate camera/auth/tenant logic while creating a hard control-plane/data-plane boundary. A monolithic deployment with all routers mounted locally or centrally violates least privilege; a fork creates long-term divergence.
- **Security:** Central cannot process video; local cannot issue licenses or act as Owner.
- **Operations:** Two profiles need deployment/migration checks but reuse current Python stack; no new distributed platform required initially.
- **Code impact:** Refactor `main.py` router assembly and isolate central-only/local-only services.
- **Owner approval:** Required for deployment topology and data migration plan.

### ADR-02 - Separate central and local PostgreSQL databases

- **Decision:** Reuse PostgreSQL and existing model concepts, but keep central identity/licensing data and local surveillance data in different DB instances with separate credentials.
- **Alternatives:** One shared remote database; one local SQLite file; new database technology.
- **Recommendation and reasoning:** PostgreSQL is already the data stack and current packaging dependencies; isolated DBs prevent WAN dependency for local processing and prevent central media access.
- **Security:** Network boundaries plus separate credentials; no central DB URL in the installer.
- **Operations:** PostgreSQL runtime provisioning, backup, upgrades, and migration ownership become new product responsibilities.
- **Code impact:** Split migration/profile config and reconcile current database ownership before rollout.
- **Owner approval:** Required for instance-per-device vs shared central DB hosting and local install scope.

### ADR-03 - Preserve and extend the existing Owner Dashboard

- **Decision:** Keep the existing Owner Dashboard and customer workflow; add only verified missing actions.
- **Alternatives:** New dashboard or replacement identity/customer model.
- **Recommendation and reasoning:** Existing owner APIs and UI already cover review, activation, deactivation, reactivation, quota, and notes. Duplicate customer systems risk conflicting states.
- **Security:** Central Owner role remains platform-wide and is never represented as a Local Backend bypass.
- **Operations:** One control surface for approval, subscription, permissions, and revocation.
- **Code impact:** Extend existing owner API/UI and add audit/outbox transactions.
- **Owner approval:** Significant UI/UX changes require explicit approval; this ADR preserves the existing design.

### ADR-04 - Signed entitlement + validation lease using Ed25519 JWS

- **Decision:** Sign versioned, device-bound entitlement and time-limited validation lease with Ed25519; Local Backend verifies pinned public keys.
- **Alternatives:** Shared secret HMAC in Desktop; unsigned JSON; TLS-only online check; proprietary binary token.
- **Recommendation and reasoning:** Asymmetric signatures permit offline verification without shipping issuance authority. Ed25519 is compact and deterministic and the current backend lock contains `cryptography`; interoperability and key-roll tests must prove the selected implementation.
- **Security:** Private key server-only; no algorithm downgrade; strict audience and key IDs.
- **Operations:** KMS/HSM, rotation, backup, emergency recovery, and code signing require ownership.
- **Code impact:** New shared schemas/verifier and central signing API.
- **Approved algorithm:** Ed25519-signed JWS-compatible entitlements and leases.
- **Open deployment detail:** Signing-key custody/provider, rotation/recovery ownership, and incident response remain unresolved.

### ADR-05 - Reuse central customer identity; add device/subscription records

- **Decision:** Reuse existing `customer_profile_id`, `user_id`, and feature records. Add normalized subscription, device, issuance, and outbox records; do not duplicate customers.
- **Alternatives:** New licensing customer registry; license fields on every resource; treat JWT as license.
- **Recommendation and reasoning:** Existing profile is already canonical for customer/tenant/quota; separate normalized records capture new concepts without conflating them.
- **Security:** Foreign-key scope and tenant checks on every new record; no password in license.
- **Operations:** Controlled Alembic migrations and pre-rollout identity mapping.
- **Code impact:** Extend models and Owner API only after explicit migration review.
- **Open product details:** Plan labels/term lengths and customer-requested retention/export behavior remain open; payment stays external and subscription changes are Owner-entered.

### ADR-06 - OAuth PKCE activation and per-device keys

- **Decision:** Electron opens the configured central origin in the system browser and uses OAuth 2.0 Authorization Code + PKCE (S256), `state`, `nonce`, exact registered callback, and one-time short-lived code. Central binds the generated device public key to the authenticated customer profile/user.
- **Alternatives:** Enter central username/password in Desktop; OAuth Device Authorization Flow as the default; copy a license file between devices; bind by MAC address.
- **Recommendation and reasoning:** Keeps central passwords out of Electron and binds entitlement to proof of device-key possession using a standard browser-based flow.
- **Security:** Exact allowlisted origins/callbacks, one-time code and PKCE verifier, short-lived tenant-scoped activation reservation, rate limits, per-device key rotation/revocation. Prefer non-exportable TPM-backed keys with DPAPI-protected fallback.
- **Operations:** Requires activation portal, device support, and explicit Owner replacement/revocation workflow.
- **Code impact:** New device activation API and local key manager.
- **Approved device quota:** Tenant-wide, default one, Owner-adjustable, with explicit device revocation/replacement.
- **Open deployment/product details:** TPM support matrix and local/offline user-auth behavior.

### ADR-07 - Separate license WSS channel with transactional outbox

- **Decision:** Add a distinct device channel and durable central outbox; keep `/ws/dashboard` for operational events.
- **Alternatives:** Poll every few minutes; reuse dashboard WebSocket; in-process-only push; add a message broker immediately.
- **Recommendation and reasoning:** Meets immediate connected-device revocation, ordered replay, and process-restart recovery without unnecessary polling or premature new infrastructure.
- **Security:** WSS, short-lived device ticket, signed versioned event, idempotent ACK, TLS; customer deactivation cannot be overwritten by stale ACTIVE state.
- **Operations:** Start with DB-backed outbox and a single WebSocket gateway/DB wake-up; benchmark. Add a broker only if multi-instance routing/throughput requires it.
- **Code impact:** New license event manager, outbox, ACK/replay.
- **Open deployment details:** Scaling/availability objectives and gateway deployment topology.

### ADR-08 - Enforce approved offline policy with fail-closed integrity handling

- **Decision:** Mandatory validation at startup when online, periodic validation every 12 hours, signed last-success lease for at most 24 hours, and separate WSS revocation.
- **Alternatives:** System-clock-only grace; indefinite offline use; wait 12 hours for revocation; no offline mode.
- **Recommendation and reasoning:** Preserves the fixed project policy and isolates the unavoidable disconnected-device limitation. Signed server time, monotonic version, protected state, and rollback detection reduce casual tampering.
- **Security:** A revocation latch remains active offline; stale responses cannot clear it.
- **Operations:** Trusted elapsed time across power-off/reboot is a hardware/platform constraint; require online validation if it cannot be proven.
- **Code impact:** Local license state machine and protected persistence.
- **Approved runtime rule:** An offline reboot with uncertain elapsed time requires successful online validation.
- **Open deployment detail:** Supported Windows/TPM baseline.

### ADR-09 - Enforce camera quota/permission in Local Backend and preserve over-quota data

- **Decision:** Central profile is authoritative; local API verifies signed entitlement and applies quota/feature gates to creates and actual processing. Quota reduction preserves all records/files; local Admin selects active cameras using saved selection/priority, or is prompted if none exists. Excess processing is paused by quota.
- **Alternatives:** UI-only hiding; delete excess cameras; allow unlimited processing from existing configs.
- **Recommendation and reasoning:** Backend enforcement prevents direct API bypass; deleting user data violates policy; unbounded old configs bypass quota.
- **Security:** Recheck on request, worker startup, and entitlement update; preserve tenant/user permission checks.
- **Operations:** Locking and over-quota reporting need tests and customer messaging.
- **Code impact:** Extend `customer_features.py`, camera routes/services, and AI worker lifecycle.

### ADR-10 - Windows-protected local keys/state; do not claim administrator-proof storage

- **Decision:** Use Windows DPAPI/ACL-protected license state and key storage, prefer a non-exportable CNG/TPM device key, and use Electron Main to supervise the complete local runtime. No independent always-running Windows Service is part of the target.
- **Alternatives:** Plaintext files/DB; embed an app-wide encryption key; claim software encryption defeats local admin.
- **Recommendation and reasoning:** OS-protected storage is the minimal safe baseline; a shared app key can be extracted from the installer. TPM strengthens device binding where supported.
- **Security:** Protects against casual/standard-user access; local administrator can still modify local software.
- **Operations:** Windows-version/TPM compatibility, recovery, and per-user vs per-machine install need tested support matrix.
- **Code impact:** New Windows key/state adapter and recovery process; Electron-owned process lifecycle.
- **Open deployment details:** Supported Windows/TPM matrix and per-user versus per-machine data/runtime scope.

### ADR-11 - Provision PostgreSQL locally; preserve data outside program files

- **Decision:** Package a customer-neutral, pinned local PostgreSQL runtime and initialize only an absent data directory with generated credentials and loopback binding.
- **Alternatives:** Require a customer-managed external PostgreSQL; use a shared central DB; switch to a new DB.
- **Recommendation and reasoning:** Local PostgreSQL preserves local processing/offline operation and reuses the existing relational model. No local PostgreSQL provisioner was verified.
- **Security:** Dedicated DB role, ACL-protected credentials, local bind, Electron-owned process supervision and port security.
- **Operations:** Adds binary size, CVE/patch responsibility, backups, process supervision, and data migration costs. Version and installer ownership are required.
- **Code impact:** New installer runtime and health/migration orchestration; reuse SQLAlchemy/Alembic.
- **Open deployment details:** Local data-directory placement, PostgreSQL version/runtime packaging, backup/restore expectations, and per-user versus per-machine scope.

### ADR-12 - Website-origin release metadata before selecting an update provider

- **Decision:** Reuse the central website origin for signed release manifests and downloads initially; choose a dedicated provider only after scale and availability requirements are known.
- **Alternatives:** Immediate dedicated update SaaS/CDN; unsigned self-update; full installer for every UI change.
- **Recommendation and reasoning:** Avoids an unsubstantiated new dependency while retaining signed component boundaries; UI-only releases remain independent of PyTorch.
- **Security:** Signed manifests, hashes, key rotation, Authenticode SHA-256 with RFC3161 timestamping, staged updates, and migration rollback.
- **Operations:** Central website bandwidth and release service availability must be measured; provider adds cost and credentials.
- **Code impact:** New release metadata, verifier, and updater.
- **Approved release policy:** Stable and internal-preview channels; UI-only releases do not repackage PyTorch without a real dependency change.
- **Open deployment details:** Release hosting/provider, auto-update behavior, availability target, and code-signing certificate ownership.

## 14. Remaining deployment and operating decisions

Product decisions in Section 1.1 are approved and are not reopened here. The following deployment details remain unresolved; no approved product behavior is conditional on resolving them.

| ID | Remaining decision | Current approved constraint |
|---|---|---|
| O-01 | What permanent production website domain will replace the temporary configured origin when ready? | Current configured origin is `https://aero-guard-ai.vercel.app/`; domain replacement is a configuration change. Exact HTTPS origin and callback allowlisting remain mandatory. |
| O-02 | Where is the central production deployment today, if any, and which current DB owns live customer/camera records? | Verify before migration; do not assume the repo's configured DB is central or local. |
| O-03 | Which subscription product/plan labels and exact term lengths should the Owner select when manually recording an off-site payment? | Owner manually confirms external payment and updates validity dates/status; no payment gateway, card data, or automated billing. |
| O-04 | What are rejection messages, appeal/reapply rules, and customer-requested retention/export behavior? | Rejection is distinct from deactivation. No automatic data deletion; uninstall is never a deletion trigger. |
| O-05 | What local user-authentication and offline authorization model applies after browser-based central activation? | OAuth Authorization Code + PKCE authenticates activation; do not collect/store central website passwords in Desktop. |
| O-06 | Which Windows versions/editions and TPM capabilities are supported? | Prefer TPM-backed non-exportable keys; protected DPAPI fallback is required where TPM support is unavailable. |
| O-07 | Which central signing-key custody service, recovery method, rotation owner, and incident response process are approved? | Use a managed KMS/HSM if one exists; none is verified; do not commit a private key to source or DB. |
| O-08 | Is central deployment single-instance initially, and what are availability, scale, and revocation-delivery objectives? | DB transactional outbox plus replayable WebSocket gateway; add broker only with a measured need. |
| O-09 | Which PostgreSQL version/runtime packaging, local data-directory placement, backup/restore expectations, and per-user versus per-machine installation scope are supported? | Electron supervises the complete local runtime; Desktop exit stops all processes. Preserve customer data on close, update, uninstall, and reinstall. |
| O-10 | Which release hosting/provider, auto-update behavior, availability target, and code-signing certificate ownership are approved? | Stable and internal-preview channels; Authenticode SHA-256 with RFC3161 timestamping; signed manifests/components; no unnecessary PyTorch repackaging. |
| O-11 | What local telemetry/operational retention is permitted? | Default to minimal device/license/software-version telemetry only; never transmit streams, frames, screenshots, recording, camera URL, or camera labels. |

## 15. Phased implementation roadmap

Phase 0 is complete and the architecture/product decisions in Section 1.1 remain binding. The owner authorized Phase 1 on 2026-11-08 and subsequently authorized Phase 2. Phase 1 and Phase 2 implementation are complete and awaiting owner review; the earlier statement that Phase 1 was in progress is historical. Phases 3-15 have not started and retain their own phase gates. Unresolved deployment details must be resolved only for phases they actually block.

### Phase 0 - Approved architecture baseline

- **Objective:** Record the approved architecture and decisions as the baseline for any future implementation request.
- **Changes/reuse:** Documentation only; retain existing Owner Dashboard, UI, camera pipeline, tenant model, and shared installer policy.
- **Dependencies:** None.
- **Database impact:** None.
- **Security impact/risk:** Prevents implementation against unapproved trust boundaries; risk low.
- **Tests/acceptance:** Approved decisions are recorded in Section 1.1; deployment unknowns are tracked in Section 14.
- **Definition of Done:** Owner-approved architecture baseline; this approval does not authorize implementation.

### Phase 1 - Central/local boundaries and migration inventory

- **Objective:** Verify current deployment and data ownership, define central/local runtime profiles, API allowlists, and separate migration histories.
- **Changes/reuse:** Refactor `main.py` composition plan; reuse current FastAPI modules, SQLAlchemy, tenant helpers, and Alembic conventions.
- **New components:** Runtime profile assembly and deployment boundary checks.
- **Dependencies:** Phase 0; O-02, O-09.
- **Database impact:** Inventory only initially; no production migration until mapping and backup approval.
- **Security impact/risk:** High; determines where identity and customer video live.
- **Tests/acceptance:** Contract tests ensure central profile mounts no camera/AI routes and local profile mounts no Owner/license-authority signing routes; validate separate DB credentials.
- **Definition of Done:** Signed-off migration/data map, runtime route matrix, threat boundary, and tested profile startup on isolated databases.

Phase 1 was implemented and validated in the worktree. Database ownership, model/migration separation, and deployment blockers remain recorded in the Phase 1 inventory; Phase 1 completion is not production approval.

### Phase 2 - Central website and customer portal

- **Objective:** Provide central registration, verification, account status, customer welcome/install guide, device activation entry, and shared installer download page.
- **Changes/reuse:** Reuse existing auth/register/verify and existing React design system; preserve dark navy styling and current page behavior.
- **New components:** Central portal routes/pages, download metadata presentation, registration URL configuration.
- **Dependencies:** Phase 1; O-01, O-10.
- **Database impact:** Reuse current `users`/`customer_profiles`; no duplicate customer table.
- **Security impact/risk:** Public signup abuse and account/session security; retain rate limits, validation, CSRF/origin rules.
- **Tests/acceptance:** Registration-to-verification flow, pending user experience, approved/unapproved portal permissions, shared identical installer hash for multiple test customers.
- **Definition of Done:** Customer can register and see correct pending/approved portal states without any camera media reaching central service.

Phase 2 implementation is complete in the worktree. Existing registration, verification, authentication, and Owner activation/deactivation workflows were reused; a Central-only self-account endpoint, welcome page, installation guide, safe unavailable-download state, and exact-origin Desktop registration link were added. No signed release is available, so downloads remain disabled. Implementation evidence is recorded in the [Phase 2 tracker](../audit/AEROGUARD_IMPLEMENTATION_TRACKER.md) and [feature matrix](../audit/AEROGUARD_PHASE_2_FEATURE_MATRIX.md).

### Phase 3 - Complete existing Owner workflow

- **Objective:** Complete only missing Owner actions in the existing dashboard.
- **Changes/reuse:** Extend current `CustomerList`, `CustomerDetails`, `/owner` APIs; keep review, activate, deactivate, reactivate, notes, and quota behavior.
- **New components:** Auditable rejection and permission editing in the existing dashboard. Subscription and device/license status surfaces are added with their authoritative APIs in later phases.
- **Dependencies:** Phase 1; Phase 2 for customer portal status.
- **Database impact:** Permission reuse; subscription table and device views may require later-phase migrations.
- **Security impact/risk:** Owner-only authorization, CSRF, same-tenant references, audit; risk medium.
- **Tests/acceptance:** Existing Owner tests remain green; negative tests prove non-Owner cannot approve/reject/change quota/permissions/device state.
- **Definition of Done:** One existing Owner Dashboard controls the canonical customer lifecycle; no second management system.

### Phase 4 - Central license authority

- **Objective:** Compute entitlements from canonical account, quota, permission, and subscription state.
- **Changes/reuse:** Reuse `CustomerProfile`, `User`, `CustomerFeaturePermission`; add version increments and transactional outbox hook to status/quota/permission/subscription updates.
- **New components:** Entitlement service, subscription/device APIs, Owner subscription/device/license status extensions, audit records, central issuance/validation contract.
- **Dependencies:** Phases 1-3; O-03, O-07, O-08.
- **Database impact:** Central `customer_subscriptions`, `customer_devices`, `license_issuances`, `license_event_outbox`.
- **Security impact/risk:** High; central account state becomes software authority.
- **Tests/acceptance:** State-to-entitlement contract tests; concurrent owner update/validation tests; stale versions never issue active state.
- **Definition of Done:** Entitlement issuance reads current database state only and emits durable, versioned events atomically.

### Phase 5 - Digital license signing and key lifecycle

- **Objective:** Sign and verify versioned license and validation lease payloads.
- **Changes/reuse:** Reuse `cryptography` only after pinned compatibility verification; common typed schemas and canonical serialization.
- **New components:** Signing boundary, public keyset/root, verifier, `kid` rotation and incident/recovery playbook.
- **Dependencies:** Phase 4; O-07.
- **Database impact:** Issuance metadata only; private keys remain outside database.
- **Security impact/risk:** Critical; compromise enables forged entitlement.
- **Tests/acceptance:** Signature tamper, wrong audience/issuer, key rotation, unknown algorithm/key, duplicate/ambiguous JSON claims, expired/not-before and fuzz cases.
- **Definition of Done:** Cross-version tests pass and private-key custody/rotation/recovery is reviewed and approved; no private key in source, build, DB, or installer.

### Phase 6 - Device binding and website activation

- **Objective:** Bind an approved central user/customer to a device-generated key without exposing central password to Desktop.
- **Changes/reuse:** Reuse existing central auth/tenant/customer IDs; add OAuth Authorization Code + PKCE and device proof-of-possession.
- **New components:** Browser activation UX, exact-origin/callback allowlist, transactional activation reservation, local key provider, device-scoped credential.
- **Dependencies:** Phases 2, 4, 5; O-05, O-06.
- **Database impact:** Device state and activation audit in central DB; local key reference only.
- **Security impact/risk:** High; account/device takeover, malicious redirect, and OAuth consent phishing.
- **Tests/acceptance:** Cross-tenant authorization denied; wrong redirect/state/nonce, expired/replayed code, PKCE mismatch, device-key mismatch, and quota race denied; replacement/revocation workflow tested.
- **Definition of Done:** Same customer-neutral installer activates distinct test devices only after central user approval; no central password/license shipped.

### Phase 7 - Local PostgreSQL provisioning

- **Objective:** Establish an Electron-supervised, durable customer-local database runtime that stops on app exit and survives app update/uninstall.
- **Changes/reuse:** Reuse SQLAlchemy, current models, Alembic, runtime path helpers, and existing packaging scaffold.
- **New components:** Pinned PostgreSQL distribution, initialization/health/credential handling, Electron process supervision, backup/restore and migration preflight.
- **Dependencies:** Phase 1; O-09.
- **Database impact:** Existing local schema remains authoritative for camera/customer data; new local license metadata migration only.
- **Security impact/risk:** High; DB credentials, ports, filesystem ACLs, and process identity.
- **Tests/acceptance:** Fresh install, restart, duplicate launch, port collision, permission denial, upgrade, interrupted migration, restore, and uninstall data-retention tests.
- **Definition of Done:** Local DB starts only on loopback with generated credentials and existing data is neither overwritten nor deleted.

### Phase 8 - Desktop License Manager

- **Objective:** Verify signed license/lease, maintain local state, and expose explicit policy status to local backend.
- **Changes/reuse:** Reuse Electron child lifecycle and FastAPI backend; keep cryptographic enforcement inside Local Backend.
- **New components:** Local license manager/state machine, protected key/state store, central activation/validation client, safe status/recovery API.
- **Dependencies:** Phases 5-7; device activation Phase 6.
- **Database impact:** Minimal local license-state metadata; sensitive key material protected by OS.
- **Security impact/risk:** High; client-side trust and local tampering.
- **Tests/acceptance:** License payload validation, startup online/offline, signature failure, persistence/restart, binding mismatch, safe non-protected diagnostics.
- **Definition of Done:** Local Backend refuses protected operation without a valid lease and never silently creates an active fallback.

### Phase 9 - Real-time revocation

- **Objective:** Deliver deactivation and device/entitlement changes to connected devices without waiting for 12-hour validation.
- **Changes/reuse:** Reuse existing TLS deployment patterns and central customer states; do not reuse dashboard event authorization as the licensing protocol.
- **New components:** Device WSS ticket, event gateway, transactional outbox dispatcher, replay/ACK and local sticky latch.
- **Dependencies:** Phases 4-8; O-10.
- **Database impact:** Durable outbox/ack state.
- **Security impact/risk:** High; ordering, replay, availability, account/device binding.
- **Tests/acceptance:** Connected revoke latency target set by owner; duplicate/out-of-order delivery, gateway restart, reconnect replay, stale ACTIVE response, and multiple devices tested.
- **Definition of Done:** A connected device persists a valid revocation and stops protected APIs/workers before any next periodic validation; offline behavior is explicitly bounded.

### Phase 10 - Offline grace and state-machine completion

- **Objective:** Enforce mandatory startup validation, 12-hour periodic validation, 24-hour grace, restart behavior, and fail-closed recovery.
- **Changes/reuse:** Extend Phase 8 manager with verified server anchor, monotonic timing, tamper detection and explicit states.
- **New components:** Windows trusted-state adapter and Electron-owned process lifecycle integration.
- **Dependencies:** Phases 7-9; O-06, O-07.
- **Database impact:** Protected local anchor/version metadata; no customer data change.
- **Security impact/risk:** High; system time and local admin limits.
- **Tests/acceptance:** Time rollback, clock jump, process restart, full reboot, corrupted state, offline expiry at exactly the policy boundary, reactivation, and connection-restoration cases.
- **Definition of Done:** Grace starts only at the last successful validation and never resets on startup/disconnect; limitations and hardware support are documented.

### Phase 11 - Local Backend enforcement and camera quota

- **Objective:** Make all protected API and AI operations depend on a valid local entitlement and user/tenant permissions.
- **Changes/reuse:** Extend `customer_features.py`, `tenant.py`, cameras, upload workflows, AI worker lifecycle, existing tests.
- **New components:** Shared local authorization dependency and over-quota state behavior.
- **Dependencies:** Phases 3-10; O-05.
- **Database impact:** Local enforcement metadata only; no destructive quota migration.
- **Security impact/risk:** High; direct API, concurrency, background task bypass.
- **Tests/acceptance:** Direct HTTP, alternate route/import, multiple concurrent creates, background worker restart, feature denial, tenant isolation, quota increase/decrease and preservation.
- **Definition of Done:** Every route and worker is backend-enforced; all customer data survives deactivation, expiry, lower quota, and recovery.

### Phase 12 - Production go2rtc and local network hardening

- **Objective:** Ensure all local media/control services are local-only and supervised in the packaged environment.
- **Changes/reuse:** Reuse existing go2rtc service/config, stream registration, and runtime health checks.
- **New components:** Port/listener assertions, sanitized diagnostics, service restart/cleanup behavior.
- **Dependencies:** Phases 7, 11; O-09.
- **Database impact:** None.
- **Security impact/risk:** High; network exposure and credentials.
- **Tests/acceptance:** Socket inspection for IPv4/IPv6 loopback-only listeners, RTSP/WebRTC playback locally, network-interface isolation, process cleanup and firewall tests.
- **Definition of Done:** Packaged API/RTSP/WebRTC/DB bind behavior is verified and no service is exposed beyond approved local interfaces.

### Phase 13 - Shared Windows x64 installer

- **Objective:** Produce and validate one customer-neutral installer that provisions the full local runtime.
- **Changes/reuse:** Harden Electron Builder and PyInstaller scaffolding; include PostgreSQL, migrations, models, go2rtc and license public keys.
- **New components:** Installer health/preflight, safe upgrade/uninstall, Authenticode release process, customer data backup/restore.
- **Dependencies:** Phases 2, 5-12; O-09, O-10.
- **Database impact:** Initialize/migrate local DB with backup; preserve all customer data.
- **Security impact/risk:** High; supply chain, native binaries and Windows permissions.
- **Tests/acceptance:** Install on clean supported Windows x64, activate multiple test tenants with same artifact hash, verify Authenticode SHA-256 signature and RFC3161 timestamp, uninstall/reinstall without data loss, inspect installer for secrets/customer values.
- **Definition of Done:** Same installer works for all customers, is signed, customer-neutral, and preserves local data.

### Phase 14 - Modular release and update system

- **Objective:** Publish signed component manifests and update UI/runtime/model components independently with compatibility checks.
- **Changes/reuse:** Reuse central website origin and release metadata from Phase 2 where approved.
- **New components:** Manifest signer/verifier, update staging/switch/rollback, component compatibility policy.
- **Dependencies:** Phase 13; O-07, O-10.
- **Database impact:** Version/migration metadata; no data deletion.
- **Security impact/risk:** High; signed supply chain and downgrade protection.
- **Tests/acceptance:** Tampered signature/hash, unsupported combination, interrupted update, rollback, DB backup restore, UI-only update without PyTorch package redistribution.
- **Definition of Done:** A staged release is verified before execution and rollback preserves customer data and licensing revocation state.

### Phase 15 - Data transition, security review, and end-to-end acceptance

- **Objective:** Pilot the central/local split and verify all fixed policy and data-retention requirements before general release.
- **Changes/reuse:** Reconcile existing records, run migrations on copied data, retain Owner workflow and all local media paths.
- **New components:** Customer transition playbook, operational dashboards/alerts for licensing delivery, recovery and signed release response.
- **Dependencies:** Phases 1-14; only deployment decisions blocking production operation resolved.
- **Database impact:** Approved data-preserving central/local migration with backups, checksums, tenant mapping, and rollback.
- **Security impact/risk:** Critical; full end-to-end control-plane and installer threat surface.
- **Tests/acceptance:** Threat-model review; tenant isolation; onboarding/rejection/reactivation; signature forgery; device cloning; OAuth PKCE and exact callback; reservation concurrency; manual renewal; WSS disconnect/reconnect; connected revocation; 12h/24h boundaries; clock manipulation/reboot; quota race/decrease/camera selection; offline mode; low-storage write rejection; normal/forced runtime shutdown with no orphan processes; restore configuration on relaunch; upgrade/uninstall preservation; no media egress.
- **Definition of Done:** Owner-signed acceptance evidence, recovery tested, no unresolved critical risk, telemetry/privacy approved, and production rollback/incident procedures ready.

## 16. Required diagrams index

The diagrams in Sections 2-7 and 11 cover the required views:

1. Current architecture: Section 2.3.
2. Target system context: Section 3.2.
3. Central versus local components: Sections 3.2-3.4 and responsibility matrix.
4. Registration and approval: Section 16.1.
5. First Desktop activation with OAuth PKCE and device quota reservation: Section 16.2.
6. Validation and renewal: Section 16.3.
7. Real-time revocation: Section 16.4.
8. Offline grace state machine: Section 6.3.
9. Camera quota enforcement: Section 7.1.
10. Installation/runtime startup: Section 16.5.
11. Runtime shutdown and reopen with data preservation: Section 16.6.
12. Modular updates: Section 16.7.

### 16.1 Registration and approval sequence

```mermaid
sequenceDiagram
  actor C as Customer
  participant W as Central Website
  participant A as Central Auth/API
  participant O as Existing Owner Dashboard
  participant DB as Central PostgreSQL
  C->>W: Open registration page
  W->>A: POST /auth/register
  A->>DB: Create pending User + CustomerProfile
  A-->>W: Pending / email verification required
  W-->>C: Verification and pending status
  C->>A: Complete email verification
  A->>DB: Mark verified, workflow UNREAD
  O->>A: GET unread requests
  A->>DB: Read tenant-scoped customer summary
  O->>A: Move to review / approve / reject
  A->>DB: Owner-authorized state + quota + permissions + audit
  A->>DB: Commit entitlement version and outbox event
  A-->>O: Updated customer/device/license status
  W-->>C: Approved portal or rejection status
```

### 16.2 First Desktop activation sequence

```mermaid
sequenceDiagram
  actor C as Customer
  participant E as Electron / Local Backend
  participant B as System Browser
  participant W as Central Website / OAuth
  participant A as Central Auth / Activation API
  participant CB as Registered Loopback Callback
  participant S as Server Signer
  participant DB as Central PostgreSQL
  C->>E: Start shared installer, launch Desktop
  E->>E: Generate per-device key, TPM preferred, DPAPI-protected fallback
  E->>A: Create short-lived activation attempt + public key + proof
  A-->>E: Attempt ID
  E->>B: Open configured central origin with OAuth PKCE S256 request
  B->>W: Authorization Code request + state + nonce + exact callback
  C->>W: Authenticate in browser, never enter credentials in Desktop
  W->>A: Validate user, account, allowlisted redirect and device attempt
  A->>DB: Lock customer quota, count ACTIVE devices/reservations
  A->>DB: Create short-lived tenant-scoped reservation transactionally
  W-->>CB: Redirect one-time authorization code + state
  CB-->>E: Deliver code over registered loopback callback
  E->>A: POST token + PKCE verifier + device proof
  A->>DB: Atomically consume reservation, bind device/user/customer, set version
  A->>S: Sign entitlement and validation lease
  S-->>A: Signed license + lease
  A-->>E: Device credential + signed objects
  E->>E: Verify signature, bindings and versions, persist protected state
  E-->>C: Enable only locally authorized functions
  Note over A,DB: Expired/denied attempts release reservations, rejected/replayed codes never activate a device
```

### 16.3 License validation and renewal sequence

```mermaid
sequenceDiagram
  participant L as Local License Manager
  participant A as Central Validation API
  participant DB as Central PostgreSQL
  participant S as Signer
  L->>L: Startup: verify cached signature and secure state
  L->>A: Validate device proof + last version/hash + nonce
  A->>DB: Read current account, subscription, device, entitlement version
  alt Current entitlement permits use
    A->>S: Sign current license and lease with server time
    S-->>A: Signed objects
    A-->>L: Current signed license + lease + version
    L->>L: Verify, compare monotonic version, persist anchor
  else Inactive, expired, revoked or mismatch
    A-->>L: Explicit denial/status (never stale ACTIVE license)
    L->>L: Persist lock/latch, deny protected operations
  end
  Note over L,A: Repeat validation every 12 hours, WSS revocation is independent
```

### 16.4 Real-time revocation sequence

```mermaid
sequenceDiagram
  actor O as Owner
  participant UI as Existing Owner Dashboard
  participant A as Central Owner API
  participant DB as Central PostgreSQL + outbox
  participant G as License WebSocket Gateway
  participant L as Local Backend
  participant W as Local camera/AI workers
  O->>UI: Deactivate customer
  UI->>A: Owner-authenticated deactivate request
  A->>DB: Set inactive + increment version + insert outbox in one transaction
  DB-->>G: Durable event available
  G-->>L: Signed DEVICE_REVOKED/ACCOUNT_DEACTIVATED event over WSS
  L->>L: Verify signature/device/version, persist latch, ACK event
  L->>W: Stop protected camera/AI operations
  L-->>G: ACK(event_id, entitlement_version)
  Note over L: A disconnected device cannot receive the command until reconnect
  Note over L: Old ACTIVE validation response is rejected by monotonic version
```

### 16.5 Installation and runtime startup sequence

```mermaid
sequenceDiagram
  actor C as Customer
  participant I as Shared signed Installer
  participant E as Electron Main
  participant Job as Windows Job Object
  participant PG as Local PostgreSQL Process
  participant D as Persistent PostgreSQL Data Directory
  participant B as Local FastAPI Backend
  participant A as Central Platform
  participant R as go2rtc
  participant AI as AI and recording workers
  participant Cam as Camera capture / RTSP workers
  participant G as Licensing WSS Gateway
  C->>I: Download the same Windows x64 artifact
  I->>I: Verify publisher signature, install immutable binaries
  E->>E: Start, verify install files and persistent data directory
  E->>Job: Create Job Object and supervise child processes
  E->>PG: Start managed PostgreSQL using the existing data directory
  PG->>D: Open existing files, initialize only if directory is absent
  PG-->>E: Authenticated readiness
  E->>PG: Run safe versioned migration after backup/preflight
  E->>B: Start Local Backend in gated mode
  B-->>E: Authenticated health check passes
  B->>A: Mandatory startup license validation (online or valid offline lease)
  A-->>B: Current signed license/lease or explicit denial
  B->>B: Verify subscription, permissions and entitlements
  B->>PG: Restore camera configurations, zones and saved selection/priority
  PG-->>B: Restored application state
  B->>B: Verify selected count <= max_camera_count, prompt if selection is missing
  E->>R: Start go2rtc under Job Object, verify health and loopback bind
  E->>AI: Start entitled AI, recording and supporting workers under Job Object
  E->>Cam: Start selected, quota-permitted capture/RTSP/frame processing
  B->>G: Establish device-authenticated licensing WSS
  G-->>B: Synchronize pending events and current state
  E-->>C: Show Desktop after startup gates and health checks pass
  Note over PG,D: PostgreSQL stops with Desktop, persistent database files remain for the next launch
```

### 16.6 Runtime shutdown and reopen sequence

```mermaid
sequenceDiagram
  actor C as Customer
  participant E as Electron Main
  participant Job as Windows Job Object
  participant B as Local Backend
  participant Cam as Camera capture / RTSP workers
  participant W as AI and recording workers
  participant R as go2rtc
  participant PG as Local PostgreSQL process
  participant D as Persistent data directories and customer files
  participant A as Central Platform
  participant G as Licensing WSS Gateway
  C->>E: Close Desktop window / Exit
  E->>B: Reject new monitoring work, initiate graceful shutdown
  E->>Cam: Stop camera capture, RTSP streams and local sessions
  Cam-->>E: Camera and stream work stopped
  E->>W: Gracefully drain and stop AI/recording workers
  W-->>E: Workers stopped, pending operations flushed
  B->>PG: Flush writes, finish/rollback transactions, close DB sessions
  B->>R: Stop go2rtc gracefully
  E->>B: Stop Local FastAPI Backend gracefully
  B-->>E: Backend stopped
  E->>PG: Request clean PostgreSQL shutdown
  PG->>D: Close process, retain persistent database/files
  E->>E: Wait for child exit, release sockets and handles
  E->>Job: Close after graceful shutdown, kill only timed-out children as fallback
  E-->>C: Exit, no active AeroGuard monitoring process
  Note over E,D: Job Object forced termination is crash/timeout fallback only, normal shutdown preserves all data
  C->>E: Reopen Desktop
  E->>E: Verify installation and persistent data, create Job Object
  E->>Job: Own all newly started child processes
  E->>PG: Start PostgreSQL using existing data directory
  PG-->>E: Ready, recover existing database without reinitializing
  E->>PG: Run versioned migration only after backup/preflight
  E->>B: Start Local Backend gated, wait for health check
  B->>A: Validate license before protected operations
  A-->>B: Current signed license/lease
  B->>PG: Restore saved configurations and camera selection policy
  B->>B: Verify selection against max_camera_count
  E->>R: Start go2rtc
  E->>W: Start authorized AI and recording workers
  E->>Cam: Resume only authorized, selected camera streams
  B->>G: Establish licensing WSS and synchronize state
  E-->>C: Restore configuration and preserved customer data
  Note over E,C: On Electron crash or forced termination, Job Object kills owned descendants, next launch follows the same gated startup sequence
```

### 16.7 Modular update architecture

```mermaid
flowchart LR
  Release["NEW release pipeline\nbuild + SBOM + tests + signing"]
  Manifest["NEW signed manifest\nversion, hash, compatibility, key ID"]
  Website["Central Website / Release API\nTO BE EXTENDED"]
  Client["Local update verifier\nverify publisher, manifest, component signatures"]
  Stage["Local staging area\nseparate immutable component versions"]
  Switch["Atomic activation\nhealth checks + version compatibility"]
  Backup[("Local DB/files backup\ncustomer-owned data")]
  Rollback["Rollback to prior app/runtime\nnever delete customer data"]
  UI["Renderer release"]
  API["Local Backend release"]
  AI["AI/model release"]
  PG["PostgreSQL runtime"]
  RTC["go2rtc release"]
  Release --> Manifest --> Website --> Client --> Stage
  Stage --> UI
  Stage --> API
  Stage --> AI
  Stage --> PG
  Stage --> RTC
  Client --> Backup
  Stage --> Switch
  Switch -->|"health/migration failure"| Rollback
  Backup --> Rollback
```

## 17. Requirement traceability matrix

| Requirement | Design location | Planned implementation phase(s) |
|---|---|---|
| Preserve existing functionality; do not rebuild usable features | Sections 1.2, 2.2, 3.1, ADR-01/03 | P0-P3, P8, P11 |
| Preserve and extend the existing Owner Dashboard; no duplicate | Sections 2.2, 3.4, 4, ADR-03 | P0, P3 |
| Preserve existing UI/UX and seek approval for significant changes | Sections 1.2, 3.4, 4.1, ADR-03 | P0-P3 |
| Central website is authority for registration, approval, activation, roles, permissions, quota, license, subscription and downloads | Sections 3.2-3.4, 4, 5, 9-10 | P1-P6 |
| One shared Windows x64, customer-neutral installer | Sections 3.2, 11, Phase 13 | P13 |
| All camera/AI/video/screenshot/recording data stays local | Sections 1.2, 3.2-3.3, 8.5, threat model | P1, P7, P11-P13, P15 |
| Startup validation mandatory; normal revalidation every 12 hours | Sections 5.2-5.3, 6, state machine | P8, P10 |
| Real-time secure WebSocket revocation, independent of 12-hour schedule | Section 6.1 and revocation diagram | P9 |
| Offline grace is at most 24 hours since last successful validation | Sections 5.2, 6.2-6.3 | P10 |
| Online reconnection validates before protected functionality is restored | Sections 5.3, 6.1, 6.3 | P8-P10 |
| Address clock manipulation, restart, tamper, sticky deactivation | Section 6.2-6.3, ADR-08/10 | P8, P10, P15 |
| Asymmetric license signature; server-only private key; public key on Desktop | Section 5.1-5.2, ADR-04 | P4-P5 |
| License bound to customer, user, and device; includes status/quota/permissions/times/version | Sections 5.1-5.2, 5.3, API contracts | P4-P8 |
| Backend, not Frontend, enforces license/status/permissions/quota/device/API access | Sections 3.1, 7, 8.1, threat model | P8, P11 |
| Never delete customer data on deactivation, expiry, quota reduction, disconnection, close, update, uninstall, or reinstall; reject new writes safely on full storage | Sections 7.2, 8.5-8.6, 11.2 | P7, P11-P15 |
| Prefer existing dependencies, models, services, and infrastructure | Sections 1.2, 2.2, 3.1, ADRs | P1-P15 |
| Phase 1 and Phase 2 are authorized; Phases 3-15 remain gated | Header, Section 1.1, Section 15, Section 18, implementation tracker | Phase 1 and Phase 2 only |
| Inspect audit/docs/current implementation without secrets or DB connection | Sections 1.1-2, evidence references | Completed as design evidence; no DB connection |
| Desktop Create Account buttons open configured central site in default browser securely | Section 4.2 | P2, P13 |
| OAuth Authorization Code + PKCE; exact callbacks; no Device Authorization default | Sections 1.1, 4.2, 9, 16.2 | P2, P6 |
| Tenant-wide device quota defaults to one; transactional reservation and explicit Owner revocation selection | Sections 1.1, 5, 9-10, 16.2 | P4, P6 |
| Owner manually records off-site payment renewal; no gateway/card processing | Sections 1.1, 9-10, Phase 3-4 | P3-P4 |
| Electron owns all local runtime processes and stops them on Desktop exit | Sections 1.1, 8.1-8.4, 8.6, 16.5-16.6 | P7-P8, P12-P15 |
| Startup and graceful shutdown follow the approved process order; PostgreSQL data files and customer data persist | Sections 3.3, 8.2-8.6, 16.5-16.6 | P7-P8, P12-P15 |
| Reopen restores configuration and monitoring only after license/quota gates | Sections 8.2-8.3, 8.6, 16.5-16.6 | P7-P8, P15 |
| Stable/internal-preview releases, Authenticode SHA-256 + RFC3161 timestamp | Sections 1.1, 11, ADR-12 | P13-P14 |
| Evaluate FastAPI separation without duplicating the backend | Section 3.1, ADR-01 | P1 |
| Reuse or extend actual tenant, Owner, roles, permission, quota, camera models | Sections 2.2, 7, 10, ADR-03/05/09 | P1-P4, P11 |
| Address multiple devices, event order/replay, restart, ACK, stale state, reconnect | Sections 5.3, 6.1, ADR-06/07 | P6, P9 |
| Address PostgreSQL initialization/credentials/migrations, process lifecycle, firewall, go2rtc binds | Section 8.2-8.3, ADR-11 | P7, P12-P13 |
| Modular signed updates, compatibility, rollback, UI-only releases independent of PyTorch | Section 11, update diagram, ADR-12 | P14 |
| API contracts, central/local DB placement, indexes and migration dependencies | Sections 9-10 | P1-P14 |
| Threat model includes license, device, clock, WS, quota, tenant, privilege, storage, lifecycle, and update threats | Section 12 | P15 |
| Major architectural decisions and unknown business rules identified | Sections 13-14 | P0-P15 |
| Roadmap covers approval, portal, Owner, licensing, signing, binding, Desktop, revocation, grace, enforcement, quotas, PostgreSQL, go2rtc, installer, updates, E2E | Section 15 | P0-P15 |
| Required Mermaid diagrams | Sections 2.3, 3.2, 6.3, 7.1, 16.1-16.7 | Future phases as listed |
| Phase 1 runtime inventory and Phase 2 customer portal evidence | [Central/Local runtime inventory](../audit/AEROGUARD_CENTRAL_LOCAL_RUNTIME_INVENTORY.md), [Phase 2 feature matrix](../audit/AEROGUARD_PHASE_2_FEATURE_MATRIX.md), and [implementation tracker](../audit/AEROGUARD_IMPLEMENTATION_TRACKER.md) | Phase 1 and Phase 2 |

## 18. Phase 1, Phase 2, and Phase 3 implementation status

- **Fixed policies:** Design keeps mandatory startup validation, 12-hour normal validation, immediate connected-device WebSocket revocation, 24-hour offline grace from last successful validation, central signing authority, central quota control, no customer data deletion, and one shared installer.
- **Owner Dashboard:** The existing dashboard and customer records are reused. No replacement dashboard or duplicate customer-management system is proposed.
- **Processing/data boundary:** AI inference, cameras, go2rtc, PostgreSQL surveillance records, uploads, screenshots, recordings, and logs remain local. No video or frame path to central is designed.
- **Key boundary:** License signing private keys remain server-side; desktop receives only public verification keys and signed objects.
- **Current vs future evidence:** Existing code and uncommitted worktree scaffolding are distinguished from new components. Verified route, model, migration, and runtime evidence and unresolved deployment facts are recorded in the [Phase 1 inventory](../audit/AEROGUARD_CENTRAL_LOCAL_RUNTIME_INVENTORY.md), [Phase 2 feature matrix](../audit/AEROGUARD_PHASE_2_FEATURE_MATRIX.md), and [Phase 3 feature matrix](../audit/AEROGUARD_PHASE_3_FEATURE_MATRIX.md).
- **Diagrams and roadmap:** The required architecture, journey, activation, renewal, revocation, state-machine, quota, install, and modular update diagrams are included; roadmap dependencies are explicit.
- **Data preservation and lifecycle:** Deactivation, subscription expiry, device revocation, quota decrease, network loss, Desktop close, update, uninstall, and reinstall preserve customer data. Low storage stops/rejects new writes without deleting or overwriting existing data. Electron supervises the complete runtime; normal close stops all monitoring processes and reopening restores saved configuration only after licensing/quota gates.
- **Phase 1 implementation:** Explicit Central and Local route assemblies, profile-specific database URL selection, Electron Local-profile selection, route-boundary tests, and source inventories are implemented. Phase 1 validation evidence is retained in [AEROGUARD_IMPLEMENTATION_TRACKER.md](../audit/AEROGUARD_IMPLEMENTATION_TRACKER.md). The database split and production deployment are not complete.
- **Phase 2 implementation:** Existing registration, verification, login, account status, and Owner workflows are reused. The Central-only account-summary endpoint, customer portal, installation guide, unavailable download state, and constrained Desktop registration link are implemented. Validation passed: 278 backend tests, 10 Node tests, frontend production build, changed backend compile check, and targeted ESLint. No signed customer installer or production portal deployment is available.
- **Phase 3 implementation:** The existing Owner Dashboard, customer lifecycle, configuration, customer feature registry/enforcement, camera quota, and ActivityLog model are reused. The worktree adds a persisted `REJECTED` workflow state with Owner/time/message metadata, auditable rejection and explicit reconsideration, a rejected-request queue, customer-portal status/message, and Owner editing for existing feature permissions. Validation passed: 284 canonical backend tests, frontend production build, changed Python compile check, targeted ESLint excluding the pre-existing `App.tsx` ref diagnostic, and `git diff --check`. Alembic revision 007 is authored but was not run; production database ownership and transition approval remain blockers.
- **Data-transition gate:** No production database was accessed, no migration was run, and no customer records were moved or changed. Production ownership, data reconciliation, and the cross-database foreign-key plan remain blockers before any data transition.
- **Approval gate:** Phase 3 implementation is complete in the worktree and awaiting owner review. No production database was accessed and revision 007 was not executed. Stop here; do not begin Phase 4 or subsequent phases without explicit project-owner approval.
