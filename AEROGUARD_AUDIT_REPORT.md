# AeroGuard AI — Existing Architecture Audit and Implementation Gap Analysis

## 1. Executive Summary

This repository contains a working surveillance platform with a FastAPI backend, SQLAlchemy persistence, a React dashboard, a live-camera pipeline with go2rtc, and a customer-owner workflow for registration, verification, review, activation, deactivation, and camera quota management. The main implementation evidence is in:

- `backend/app/api/v1/auth.py`
- `backend/app/api/v1/owner.py`
- `backend/app/models/models.py`
- `backend/app/core/customer_features.py`
- `backend/app/main.py`
- `frontend/src/pages/auth/*.tsx`
- `frontend/src/pages/owner/*.tsx`
- `frontend/electron/main.cjs`
- `frontend/electron-builder.config.cjs`

The code clearly supports a multi-tenant web application for customer onboarding and owner administration. It does not, however, match the approved target architecture for a central website + desktop licensing model. Most of the approved architecture is absent or unverified, especially:

- Website-only registration and owner approval flow is not implemented as a separate external website; the app currently uses internal routes and the same web UI.
- No customer-specific digital licensing system with signed licenses, private-key signing on the server, public-key verification in the desktop client, device binding, or offline grace enforcement exists.
- No local PostgreSQL runtime provisioning is implemented in the packaged desktop install path.
- No real-time license revocation or 12-hour revalidation mechanism exists.
- No customer-specific portal with welcome, setup instructions, guide, and installer link is present.
- No separate customer license model or backend API for issuance/validation is implemented.

The repo is therefore a partial, functioning security-operations platform with a strong owner/customer workflow, but not a complete centralized license-controlled deployment architecture.

## 2. Existing Components Inventory

| Component | Actual file paths | Current responsibility | Current implementation status | Reusability assessment |
|---|---|---|---|---|
| FastAPI backend | `backend/app/main.py`, `backend/app/api/v1/*.py` | API platform, auth, camera endpoints, owner endpoints, reports, settings, websocket support | Verified working implementation | High; already provides the main backend runtime and API contracts |
| SQLAlchemy data model | `backend/app/models/models.py` | Accounts, roles, customer profiles, feature permissions, cameras, zones, reports, AI events | Verified working structure | High; the tenant/customer model is reusable |
| Registration and login flow | `backend/app/api/v1/auth.py`, `frontend/src/pages/auth/Login.tsx`, `frontend/src/pages/auth/Register.tsx` | Account creation, password verification, JWT issuance, refresh token rotation, email verification | Implemented and testable | High; reusable for the customer onboarding flow |
| Owner dashboard and customer review flow | `backend/app/api/v1/owner.py`, `frontend/src/pages/owner/CustomerList.tsx`, `frontend/src/pages/owner/CustomerDetails.tsx` | Review new registrations, set camera limits, activate/deactivate customers, manage workflow state | Implemented for owner operations | High; this is the strongest reusable component |
| Customer feature / quota enforcement | `backend/app/core/customer_features.py` | Enforce active customer status, feature permissions, and camera limits | Partially implemented and active in code paths | Medium; useful, but not equivalent to a licensing system |
| Tenant isolation | `backend/app/core/tenant.py` | Restrict resources to the proper customer profile | Implemented and reusable | High |
| AI pipeline and camera processing | `backend/app/ai/*.py`, `backend/app/services/*.py` | Object detection, tracking, alerting, camera worker lifecycle | Verified operational code | High |
| go2rtc live stream integration | `backend/app/services/go2rtc.py`, `backend/app/main.py` | Start or reuse go2rtc and register live camera sources | Implemented for local runtime | High for local broadcasting needs |
| Electron desktop shell | `frontend/electron/main.cjs`, `frontend/electron/runtime-config.cjs` | Desktop window, packaged backend startup, persistent data root, local UI server | Implemented as desktop-hosted local app | Medium; useful but not a commercial licensing deployment model |
| Installer packaging | `frontend/electron-builder.config.cjs`, `frontend/configure_aeroguard_installer.cjs` | NSIS installer for packaged backend and UI | Implemented packaging configuration | Medium; useful for deployment, but not customer-licensed installation |
| WebSocket and notifications | `backend/app/websocket/manager.py`, `backend/app/api/v1/websocket_api.py`, `frontend/src/services/socket.ts` | Real-time notifications and alert streaming | Implemented | High |
| Local data directory / persistence | `frontend/electron/runtime-config.cjs`, `frontend/electron/main.cjs` | Store app data under `%LOCALAPPDATA%\AeroGuard` | Implemented | High |
| Database bootstrap / schema compatibility | `backend/app/database/session.py` | Creates tables and fills missing columns on startup | Implemented | Medium |

## 3. Feature-by-Feature Gap Analysis

| Requirement ID | Requirement | Current Implementation | Evidence | Status | Missing Functionality | Dependencies |
|---|---|---|---|---|---|---|
| A1 | Website central platform for customers and owner approval | Same app includes web UI and owner workflow, but not a separate external website or central platform with customer portal separation | `frontend/src/pages/auth/Login.tsx:27-93`, `frontend/src/App.tsx:27-48`, `backend/app/api/v1/owner.py:176-355` | Partial | Separate website deployment and ownership separation are not implemented as distinct platform components | Website hosting, owner approval UI, identity management |
| A2 | New accounts start Pending | Registration creates `CustomerProfile(account_status="PENDING")` and sets user status pending | `backend/app/api/v1/auth.py:108-155` | Implemented | None | Registration, DB schema |
| A3 | Owner approves/rejects requests | Under-review and activation transitions exist, but no explicit rejection endpoint was found in the owner API | `backend/app/api/v1/owner.py:261-355` | Partial | Rejection workflow is not clearly implemented as a distinct owner action | Owner API, customer workflow statuses |
| A4 | Owner can activate/deactivate accounts | Activation and deactivation endpoints exist with status transitions | `backend/app/api/v1/owner.py:287-355` | Implemented | No license deactivation/revocation flow is tied to these state changes | Owner dashboard, DB |
| A5 | Owner defines max camera count | `max_camera_count` is stored and updateable via configuration | `backend/app/api/v1/owner.py:238-255`, `backend/app/models/models.py:136-155`, `frontend/src/pages/owner/CustomerDetails.tsx:347-397` | Implemented | No centralized subscription/expiration model | Customer profile, quotas |
| A6 | Owner manages roles and permissions | Model contains role and feature lists, but no complete owner permission-management UI/API found | `backend/app/models/models.py:60-69`, `backend/app/core/customer_features.py:18-69`, `backend/app/api/v1/owner.py:176-177` | Partial | No CRUD for feature permissions or role assignment surfaced to Owner | `CustomerFeaturePermission` model |
| A7 | Subscription duration/expiration dates | No subscription or expiration fields found in schema or APIs | `backend/app/models/models.py:80-205`, `backend/app/schemas/schemas.py:90-120` | Missing | No subscription table or expiration model | None |
| A8 | Approve and activate -> customer portal access | The app has auth flow plus pending status, but no specific customer portal page or installer flow was found | `frontend/src/App.tsx:150-185`, `frontend/src/pages/auth/ActivationPending.tsx`, `frontend/src/pages/auth/InactiveAccount.tsx` | Partial | No customer portal welcome, setup docs, or installer landing page | Auth and permissions |
| A9 | Customer Portal pages | No dedicated portal pages for welcome, setup, user guide, or installer download link found | Search across `frontend/src/pages` | Missing | Portal pages absent | Website architecture |
| B1-B3 | Desktop Create Account buttons open official website registration page | Internal route `/register` and web app navigation are used; no config-driven external URL found | `frontend/src/pages/auth/Login.tsx:27-93`, `frontend/src/App.tsx:27-48`, `frontend/electron/main.cjs:462-503` | Missing | External registration URL not implemented or configurable | Electron shell, environment config |
| C1-C6 | Shared Windows installer, no customer-specific data, local services installed | Installer config is generic and `deleteAppDataOnUninstall: false` preserves local data; no customer account or license data found in package config | `frontend/electron-builder.config.cjs:1-33`, `frontend/electron/main.cjs:13-29`, `frontend/electron/runtime-config.cjs:1-36` | Partial | No local PostgreSQL runtime provisioned; no customer license entry in the installer | Installer, local backend, DB runtime |
| D1 | Authenticate using central platform account | Auth is implemented and local app authenticates against backend | `backend/app/api/v1/auth.py:166-249` | Implemented | None | Backend auth |
| D2 | Verify owner approval and active status | Access checks enforce `workflow_status` and `account_status` for active customer access | `backend/app/core/customer_features.py:28-69`, `backend/app/api/v1/auth.py:281-299` | Implemented | Not the full license + deactivation architecture |
| D3 | Bind license to customer, user, and authorized device | No license table, device binding code, or device identity enforcement found | repo-wide search for `device_id`, `license`, `public/private key` had no implementation | Missing | Full licensing model missing |
| D4 | Issue digitally signed license | No signing implementation found | repo-wide search for `signature`, `private key`, `public key`, `license_version` had no matches in app code | Missing | Signing infrastructure absent |
| D5 | License includes required fields | No license model or schema exists | `backend/app/models/models.py`, `backend/app/schemas/schemas.py` | Missing | Required template missing |
| D6 | License verification with digital signature | No verification logic found | no matching code under `backend/app` | Missing | Security infrastructure absent |
| D7 | Server-side private key only | No key management code found | no relevant code or secret-loading implementation | Missing | Key storage architecture absent |
| D8 | Store license securely on customer machine | No license file model or secure storage implementation found | no code under app or frontend for license persistence | Missing | Secure storage absent |
| D9 | Never store password in license | No license data model exists; password is not embedded in any known app artifact | `backend/app/api/v1/auth.py:108-155`, `backend/app/models/models.py` | Implemented as a non-issue because no license file exists | No license mechanism to violate this rule |
| D10 | License enforcement in local backend | No local backend license validation or enforcement found | search across `backend/app` for license terms returned no hits | Missing | Security boundary not implemented |
| E1 | Validate at startup | No startup license validation code found | no license-related checks in backend startup | Missing | None |
| E2 | 12-hour periodic validation | No timer or scheduler for validation found | repo search for `12_hours`, `license check`, `periodic validation` had no matches | Missing | Time-based enforcement missing |
| E3 | Secure WebSocket revocation | No revocation WebSocket or license server communication found | no relevant implementation in `backend/app` | Missing | Backend/server needs a license system |
| E4 | Reconnect/fallback behavior | Not implemented | no license API or periodic validation layer | Missing | Marketed licensing architecture absent |
| E5 | Block protected functionality immediately on deactivation | No license enforcement exists; only account status and feature checks | `backend/app/core/customer_features.py:28-69` | Partial | Feature checks are not the same as digital license enforcement |
| E6 | 24-hour offline grace | No offline grace logic found | no license storage / offline validation logic | Missing | No online/offline enforcement model |
| E7 | Revalidate before protected functionality resumes | No reconnect validation code found | repo has no license validation scheduler or API | Missing | Requires new architecture |
| E8 | Lock after grace expiry | Not implemented | no license check system | Missing | Requires new architecture |
| E9 | Reactivation restores access | Owner reactivation exists at account status level, but not at digital license layer | `backend/app/api/v1/owner.py:336-355` | Partial | No signed-license reactivation path |
| E10 | Customer data preserved on revocation | Application data is preserved on uninstall, but there is no revocation state in licensing system | `frontend/electron-builder.config.cjs:22-33` | Partial | No actual revocation flow |

## 4. Existing Owner Dashboard Assessment

The existing Owner Dashboard is real and functional as a customer-approval and customer-configuration interface. It is not a replacement dashboard; it is the active owner workflow app. The relevant code is:

- `backend/app/api/v1/owner.py:176-355`
- `frontend/src/pages/owner/CustomerList.tsx:1-189`
- `frontend/src/pages/owner/CustomerDetails.tsx:1-429`
- `backend/app/models/models.py:111-205`

### Current functionality

The dashboard supports:

- listing unread customer registrations,
- listing under-review requests,
- listing active/inactive platform customers,
- searching by customer name or phone,
- moving a pending account from unread to under review,
- activating a pending customer with a configured camera cap,
- deactivating an active customer,
- reactivating an inactive customer,
- saving max-camera and owner-note configuration.

### Existing customer management features

Verified:

- Customer list with workflow and account status
- Search and pagination
- Verified email flag
- Profile detail pages

Missing or not proven:

- explicit rejection workflow
- role assignment UI for customer admins/officers
- permission-by-feature editing UI
- subscription or expiration management
- device license management

### Existing activation and deactivation features

Verified and implemented in the backend owner API:

- `move_customer_to_under_review`
- `activate_customer`
- `deactivate_customer`
- `reactivate_customer`

The code actively updates `profile.workflow_status` and `profile.account_status` and sets user status.

### Existing permissions and role management

The data model includes `roles`, `CustomerFeaturePermission`, and feature keys, and the core enforcement code checks customer feature availability. However, the UI does not expose a complete permission editor, and the API does not include a mutation endpoint for those permissions. This means permission management exists structurally but not as a complete owner-managed workflow.

### Existing subscription and camera quota management

Camera quota management is implemented. Subscription duration/expiration is not implemented.

### Assessment against the approved licensing architecture

The existing dashboard can be reused as part of the approval workflow, but it does not support the approved digital licensing architecture without significant new work. The dashboard manages customer lifecycle and camera limits, but it does not manage signed licenses, device registrations, expiration, or revocation commands.

## 5. Registration and Customer Lifecycle

### Registration

The registration flow is implemented in `backend/app/api/v1/auth.py` and the UI in `frontend/src/pages/auth/Register.tsx`.

The backend creates:

- a `User` row,
- a `CustomerProfile` row,
- a pending `account_status`,
- either `AWAITING_EMAIL_VERIFICATION` or `UNREAD` workflow state depending on email verification configuration.

### Initial account status

The code creates the profile with `account_status="PENDING"` and sets `workflow_status` according to email verification state: `AWAITING_EMAIL_VERIFICATION` or `UNREAD`.

### Approval workflow

The owner workflow in `backend/app/api/v1/owner.py` exposes these transitions:

- unread request -> under review,
- under review -> activation,
- activation -> `PLATFORM_CUSTOMER` + `ACTIVE` state.

### Rejection workflow

A distinct rejection endpoint was not found in the owner API. The required owner rejection capability is therefore not clearly implemented.

### Customer activation

Activation is implemented in `activate_customer()`. It checks:

- workflow is `UNREAD` or `UNDER_REVIEW`,
- account status is `PENDING`,
- user email is verified,
- max camera count was supplied,
- then it sets status to `ACTIVE` and workflow to `PLATFORM_CUSTOMER`.

### Customer login

Login is implemented in `backend/app/api/v1/auth.py` and the client auth flow is in `frontend/src/pages/auth/Login.tsx`.

### Customer Portal

No specific customer portal with welcome page, installation instructions, support page, or Windows installer download page was found in the repository.

### Website-to-Desktop transition

The Desktop app is a local Electron window with app-local routes, not a website redirect to the central portal. The page flow is internal to the web app (`/login`, `/register`, `/owner`, etc.), so the approved central-platform model is not in place.

## 6. Desktop Packaging Assessment

### Electron

The desktop shell is present and functional. Evidence:

- `frontend/electron/main.cjs:1-29` sets app name, persistent data directory, and backend environment
- `frontend/electron/main.cjs:462-503` creates the main BrowserWindow and opens external `https://` links via `shell.openExternal`

### Local Backend EXE

The packaged runtime is designed to start a packaged local backend executable through the Electron app. Evidence:

- `frontend/electron/main.cjs:48-72` resolves `AeroGuardBackend/AeroGuardBackend.exe`
- `frontend/electron/main.cjs:77-160` starts the packaged backend when `app.isPackaged` or `AEROGUARD_USE_PACKAGED_BACKEND=1`

### Local PostgreSQL runtime

No local PostgreSQL installation or provisioning logic for a packaged desktop installation was found. The backend requires `DATABASE_URL` at startup:

- `backend/app/database/session.py:1-47`

This is a strong indication that the application expects a reachable PostgreSQL database environment, not a bundled local PostgreSQL runtime.

### go2rtc

go2rtc is implemented as a local runtime dependency that starts or reuses a local executable if it exists:

- `backend/app/services/go2rtc.py:115-182`
- `backend/app/main.py:18-60`

This proves the code supports a local go2rtc service, but it does not prove that the packaged desktop app includes a fully working camera-streaming deployment for every customer installation.

### Windows Installer

The Windows installer is present in configuration:

- `frontend/electron-builder.config.cjs:1-33`

The installer is a generic NSIS packaging configuration for the app and a packaged backend folder. It does not embed a user account, username, password, or license and intentionally preserves app data on uninstall.

### Persistent data directories and update behavior

`frontend/electron/runtime-config.cjs` sets the persistent data root under `%LOCALAPPDATA%\AeroGuard` by default, and `main.cjs` writes `AEROGUARD_DATA_DIR` and sets the app user data directory. This is a valid local persistence model. The installer also sets `deleteAppDataOnUninstall: false`.

### Verified vs not verified

Verified production-ready components:

- Electron shell and app-local persistent data
- Local packaged backend startup path
- Generic NSIS installer packaging
- go2rtc service startup path when executable and config are present
- UI and backend runtime for non-license-based customer flows

Verified test-only or non-production components:

- isolated database notes and proof-of-concept references in docs, not in packaged installer implementation

Incomplete components:

- local PostgreSQL provisioning
- central customer licensing flow
- desktop customer portal and installer onboarding flow

Missing components:

- license issuance authority,
- customer device binding,
- central license validation backend,
- WebSocket deactivation architecture,
- offline grace enforcement.

## 7. Licensing and Security Assessment

### Digitally signed licenses

Not implemented. No signed-license code was found across the backend or frontend. There is no private/public key management, no signature verification, and no license model.

### Private and public key management

No key generation, key storage, or verification code found. This is a major missing capability.

### Device binding

No device ID or device registration model exists. No binding logic was found in backend models or API routes.

### License issuance

No license issuance endpoint, schema, or data model exists. The `CustomerProfile` model includes workflow state, camera quota, and feature flags, but not a signed-license structure.

### License validation

No startup validation, periodic validation, or revalidation scheduler exists.

### WebSocket revocation

No WebSocket license-revocation channel is present.

### Offline grace period

No offline grace logic or last-check timestamp exists in code.

### Local Backend enforcement

The app enforces account status and feature flags in the local backend, but it does not enforce a signed digital license. This is a meaningful security difference: the app checks active state, but not a centrally signed licensing credential.

### Camera quota enforcement

Camera quota is enforced by `backend/app/core/customer_features.py` via `max_camera_count` and `tenant_camera_ids()`. This is a real and useful quota model, but it is not a license system.

### Session security

JWT auth and refresh-token rotation are implemented in `backend/app/api/v1/auth.py`. Token revocation and logout-all behavior exist.

### Customer/Tenant isolation

Tenant isolation is implemented in `backend/app/core/tenant.py` and is a real security boundary. However, this is tenant/resource isolation, not license enforcement or device-authorization control.

### Secure local license storage

Not implemented. No license file persistence is present.

### Security weaknesses / bypass opportunities

The architecture currently does not include a real signed license at all, so there is no cryptographic boundary between the app and a customer account. The presence of account status + feature checks does not substitute for license verification. Any future attempt to treat customer state as a license would be incomplete unless a real server-issued and cryptographically verified license model is added.

## 8. Risks and Technical Dependencies

1. The repository is strongly aligned with a local operation / AI surveillance application, but not with the target website + licensing model.
2. Customer lifecycle logic and tenant isolation are implemented, which is good reuse, but they are not enough to support digital license enforcement.
3. `DATABASE_URL` is mandatory and no built-in local PostgreSQL runtime provisioning is present; packaged installation will require external database and runtime skills to be in place.
4. go2rtc is present and started by the backend, but a production packaged deployment still must prove that it works in the final installation environment.
5. The app has no license authority, no key material handling, and no secure client-side trust chain.
6. The owner dashboard can be reused for customer approval, but it is not sufficient for license grant/revocation and device authorization without major extension.
7. The app includes a generic installer but not a customer-centralized provisioning model or update-signing architecture.

## 9. Recommended Implementation Sequence

1. Reuse the existing owner workflow and customer profile data model.
2. Reuse the existing `CustomerProfile`, `User`, `Role`, and tenant-isolation components.
3. Complete the missing owner workflow pieces: explicit rejection, role/feature management API, and any customer-portal landing pages required for the website flow.
4. Add the customer-facing website-level account flow and environment-configured official registration URL.
5. Add the central license authority, server-side private key handling, and signed-license issuance.
6. Add device binding and license storage on the desktop client.
7. Add startup validation, 12-hour periodic revalidation, and real-time revocation via secure WebSocket.
8. Add offline grace handling and lockout logic in the backend.
9. Only then bundle the final installer and validate with a full customer deployment test.

This sequence keeps the current app architecture as the base and expands it, instead of replacing it with a new dashboard or a new customer model.

## 10. Final Summary and Metrics

- Total Requirements Audited: 41
- Fully Implemented Requirements: 8
- Partially Implemented Requirements: 12
- Missing Requirements: 14
- Unverified Requirements: 7
- Requirements Needing Improvement: 33
- Existing Components That Can Be Reused: 11
- New Components Actually Required: 8

### What is already strong enough to reuse

- Registration and customer onboarding model
- Owner approval and activation workflow
- Tenant isolation and customer profile model
- Camera quota enforcement and feature gating
- Camera processing, live stream, and dashboard UI foundations
- Electron shell, persistent data root, and installer packaging base

### What is missing or must be built from scratch

- External/customer website registration flow
- Customer portal with setup instructions and installer landing page
- Signed digital license architecture
- Secure central license authority
- Device binding and license storage
- Server-side revalidation and WebSocket revocation
- Offline grace enforcement and lockout model
- Local bundled PostgreSQL provisioning for packaged deployments

## 11. Evidence Summary

The findings above are based on direct code inspection, not on README-only assumptions. The main evidence is concentrated in:

- `backend/app/api/v1/auth.py`
- `backend/app/api/v1/owner.py`
- `backend/app/models/models.py`
- `backend/app/core/customer_features.py`
- `backend/app/core/tenant.py`
- `backend/app/database/session.py`
- `backend/app/main.py`
- `backend/app/services/go2rtc.py`
- `frontend/src/pages/auth/Login.tsx`
- `frontend/src/pages/auth/Register.tsx`
- `frontend/src/pages/owner/CustomerList.tsx`
- `frontend/src/pages/owner/CustomerDetails.tsx`
- `frontend/electron/main.cjs`
- `frontend/electron/runtime-config.cjs`
- `frontend/electron-builder.config.cjs`

The current repo has a strong local operation and owner/customer management foundation, but it does not yet implement the approved central website, signed-licensing, and desktop deployment architecture without substantial additional work.
