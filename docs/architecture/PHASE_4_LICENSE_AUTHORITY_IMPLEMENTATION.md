# Phase 4 — Central License Authority and Subscriptions

**Status: PARTIALLY IMPLEMENTED — Phase 4 is not complete.**

This work extends the existing Central/Local/Legacy architecture. It does not
add a payment gateway, Local activation, signed license artifacts, or
cryptographic signing.

## 1. Initial feature audit

The following matrix records the state found before Phase 4 implementation:

| Requirement | Initial status | Audit finding |
|---|---|---|
| Customer/tenant anchor | COMPLETE | `CustomerProfile` already owns the customer workflow and account lifecycle. |
| Customer feature permissions | COMPLETE | `CustomerFeaturePermission`, `all_features`, and the six application feature keys already exist. |
| Owner customer workflow | PARTIALLY IMPLEMENTED | Owner APIs and pages support review, activation, account configuration, and feature permissions, but not subscription management. |
| Camera quota | PARTIALLY IMPLEMENTED | `max_camera_count` is enforced by existing runtime quota logic, but is not sourced from a Central subscription/license. |
| Device quota | MISSING | No Central device enrollment/registry or device quota enforcement existed. |
| Subscription plans and pricing | MISSING | No plan, price, interval, or pricing-basis model/API/UI existed. |
| Customer subscription lifecycle/history | MISSING | No independent subscription status, snapshot, renewal, or event history existed. |
| External payment records and decisions | MISSING | No manual payment submission/Owner approval workflow existed. |
| Central license authority | MISSING | No license record or authoritative entitlement interface existed. |
| Audit records | PARTIALLY IMPLEMENTED | Central `ActivityLog` already audits customer-owner actions, but did not cover subscription/payment events. |
| Central ORM and migration isolation | COMPLETE | `CentralBase`, runtime model binding, and a Central-only Alembic environment already existed. |
| Customer portal subscription visibility | PARTIALLY IMPLEMENTED | The portal showed account/registration status only. |

## 2. Existing components reused

- `CustomerProfile` remains the tenant/customer anchor; subscription status is
  stored separately and does not change registration or account status.
- Existing `CustomerFeaturePermission`, `all_features`, and `FEATURE_KEYS`
  determine the customer's selected features. Effective Central feature access
  is constrained by both those selections and an active license's plan snapshot.
- Existing Owner authorization, `ActivityLog`, customer details view, owner
  service, customer portal route, and portal page were extended rather than
  replaced.
- New mapped classes are registered only in `CentralBase` and are selected
  through the existing runtime-model binding. Local and Legacy metadata were
  not extended with subscription tables.
- Existing Local feature entitlements and camera quota behavior remain
  unchanged.

## 3. Newly implemented components

- Central models/tables for configurable plans, subscription snapshots,
  payment decisions, subscription event history, and authoritative license
  records.
- `license_authority` service for plan configuration, assignment, renewal,
  manual payment decisions, lifecycle transitions, effective feature/quota
  lookup, and lazy expiry on entitlement/history reads.
- Central Owner APIs for plan listing/creation/update/enable-disable,
  assignment, renewal, subscription status,
  payment review, customer history, and effective entitlements.
- Customer portal APIs for own subscription/payment history and submitting an
  external payment reference for Owner review.
- Owner customer-details UI for plan creation/edit/enable/disable, assignment,
  renewal, lifecycle actions, and payment approval/rejection. Customer portal
  UI now shows the customer's own subscription and payment history and accepts
  manual payment-reference submission.
- Central-only Alembic revision
  [`c081fac4b37a_central_license_authority.py`](../../alembic_central/versions/c081fac4b37a_central_license_authority.py).

Renewal creates a new subscription and event; historical pricing/entitlements
remain in the old record. A renewed subscription is not activated until a
matching payment is approved. Assignment is serialized on the customer profile
row to prevent concurrent current subscriptions. Disabled plans cannot be
assigned, while existing plan/subscription references are retained.

## 4. Review of the prior runtime/bootstrap changes

| File | Change and reason | Contract/test | Runtime impact and isolation |
|---|---|---|---|
| [`backend/app/main.py`](../../backend/app/main.py) | The substantial diff replaces one implicit app assembly with profile-specific router sets, app factories, session dependencies, and model bindings. This lets Central load only identity/Owner/portal routes, Local load its local identity/surveillance routes, and Legacy retain the compatibility route set. Profile-owned engines are disposed by their app; Central/Local schema creation was removed from startup in favor of migrations, while Legacy retains its prior `create_all`/compatibility path. The patchable `ai_engine` remains available for shutdown tests; AI and go2rtc imports now happen explicitly at Local/Legacy startup rather than being eagerly loaded for Central, and the broad AI import catch was removed so failures surface. | `test_central_profile_mounts_identity_and_owner_routes_only`; `test_local_profile_mounts_local_auth_and_surveillance_routes`; `test_profile_startup_does_not_connect_or_create_schema`; `test_profile_apps_bind_dependencies_to_their_own_profile_engines`; `test_profile_assembly_does_not_start_local_services`; `test_application_shutdown_closes_ai_processor`. | Central and Local use only their explicitly configured, distinct profile engines and model sets. Central does not start AI/go2rtc or mount surveillance routes. Local starts Local services without Central models. Legacy remains opt-in/nonproduction and keeps `DATABASE_URL` behavior. |
| [`backend/app/core/runtime_paths.py`](../../backend/app/core/runtime_paths.py) | Adds the shared resolver for optional `AEROGUARD_DATA_DIR`, upload roots, and log roots so runtime services use one configurable data location. It was reviewed but not changed during Phase 4. | `test_runtime_paths_default_to_backend_directories`; `test_runtime_paths_use_configured_data_directory`; `test_application_and_upload_api_share_upload_root_resolver`. | Changes filesystem locations only. It does not select or connect to a database. All runtime profiles share the resolver while remaining database/model isolated. |
| [`backend/app/api/v1/uploads.py`](../../backend/app/api/v1/uploads.py) | Replaces hard-coded upload-root and Legacy ORM imports with the shared path resolver and `models_for_session`. Role lookup is profile-aware (`local_role` for Local, Legacy role relation otherwise); avatar access is rejected in Local because Local has no avatar identity projection. Event/camera authorization now queries the bound profile models. | `test_application_and_upload_api_share_upload_root_resolver`; runtime-profile, authorization, tenant-isolation, and upload tests. | The protected-upload router is mounted only by Local/Legacy apps, never Central. Local queries use Local models; Legacy queries retain Legacy behavior. No Central data or profile database is used. |

The broader uncommitted Central/Local/Legacy architecture work visible in the
worktree was preserved; it was not reverted or treated as Phase 4 evidence.

## 5. Modified files and reasons

| File | Reason |
|---|---|
| [`backend/app/models/central.py`](../../backend/app/models/central.py) | Add Central-only subscription and license tables/mappings. |
| [`backend/app/models/runtime_models.py`](../../backend/app/models/runtime_models.py) | Expose the new mapped models only for Central sessions. |
| [`backend/app/services/license_authority.py`](../../backend/app/services/license_authority.py) | Implement plan, subscription, payment, lifecycle, history, and entitlement rules. |
| [`backend/app/api/v1/owner.py`](../../backend/app/api/v1/owner.py) | Add Owner-authorized Central management APIs and audit-backed actions. |
| [`backend/app/api/v1/portal.py`](../../backend/app/api/v1/portal.py) | Return only the authenticated customer's subscription/payment details and accept their payment submission. |
| [`backend/app/core/customer_features.py`](../../backend/app/core/customer_features.py) | Constrain Central effective features and quota lookups by license data while preserving no-subscription fallback and Local behavior. |
| [`backend/app/schemas/schemas.py`](../../backend/app/schemas/schemas.py) | Define request/response shapes for plans, subscriptions, payments, entitlements, and portal data. |
| [`alembic_central/versions/c081fac4b37a_central_license_authority.py`](../../alembic_central/versions/c081fac4b37a_central_license_authority.py) | Add the new Central schema. No Legacy or Local migration was added. |
| [`backend/tests/test_license_authority.py`](../../backend/tests/test_license_authority.py) | Cover pricing snapshots, disabled plans, lifecycle/payment audit, entitlement selection, renewal history, authorization, and customer isolation. |
| [`backend/tests/test_owner_customer_management.py`](../../backend/tests/test_owner_customer_management.py) | Assert the Owner permissions response includes plan-available features while preserving existing permission state. |
| [`backend/tests/test_profile_alembic.py`](../../backend/tests/test_profile_alembic.py) | Update Central migration-history expectation and retain schema/profile isolation assertions. |
| [`frontend/src/services/ownerService.ts`](../../frontend/src/services/ownerService.ts) | Add typed Owner plan/subscription/payment API methods. |
| [`frontend/src/pages/owner/CustomerDetails.tsx`](../../frontend/src/pages/owner/CustomerDetails.tsx) | Embed the new management panel in the existing customer-details workflow. |
| [`frontend/src/pages/owner/CustomerSubscriptionsPanel.tsx`](../../frontend/src/pages/owner/CustomerSubscriptionsPanel.tsx) | Add Owner plan configuration and customer subscription/payment controls. |
| [`frontend/src/services/api.ts`](../../frontend/src/services/api.ts) | Add typed customer portal subscription/payment data and payment submission method. |
| [`frontend/src/pages/CustomerPortal.tsx`](../../frontend/src/pages/CustomerPortal.tsx) | Display the customer's subscription/payment history and collect manual external-payment reference. |
| [`frontend/src/i18n/translations/en.ts`](../../frontend/src/i18n/translations/en.ts), [`frontend/src/i18n/translations/ar.ts`](../../frontend/src/i18n/translations/ar.ts) | Add English and Arabic strings for the extended Owner and customer portal UI. |
| [`backend/app/main.py`](../../backend/app/main.py) | Preserve the prior bootstrap contracts while removing a broad optional-import catch and keeping AI startup profile-specific. |

## 6. Database migration and backup status

- Central revision created and tested through disposable SQLite Alembic
  upgrade/downgrade/isolation tests.
- **Not applied to any persistent database.**
- The Central database URL is unset in the process and in `backend/.env`.
  `backend/.env` contains a Legacy URL naming `aeroguard_db`; it was not used
  or contacted.
- `pg_dump` is unavailable in this environment, and no verified Central test
  database backup was available. No `SELECT current_database()` was run.
- Because the required Central target/database check and pre-migration backup
  could not be completed, the migration was left unapplied. Before a live
  apply, configure only the Central test URL, confirm
  `SELECT current_database()` returns exactly `aeroguard_central_test`,
  confirm it is not the Legacy database, and take/validate a Central backup.
- No Local schema or Legacy migration history was changed by Phase 4.

## 7. API and UI changes

Owner endpoints added under `/api/v1/owner`:

- `GET/POST /subscriptions/plans`, `PATCH /subscriptions/plans/{plan_id}`
- `GET/POST /customers/{profile_id}/subscriptions`
- `POST /subscriptions/{subscription_id}/renew`
- `GET /subscriptions/{subscription_id}/payments`
- `POST /subscriptions/payments/{payment_id}/approve|reject`
- `PATCH /subscriptions/{subscription_id}/status`
- `GET /customers/{profile_id}/entitlements`

Customer endpoints added under `/api/v1/portal`:

- `GET /account` now includes only that customer's subscription and payment
  history in Central mode.
- `POST /subscriptions/{subscription_id}/payments` accepts an external
  reference, amount, and optional note; the profile-scoped lookup rejects
  cross-customer subscription IDs.

Plan prices, currency, interval, pricing basis, camera/device quotas, features,
and enabled status are configurable. Existing subscriptions retain snapshots
when plans change or are disabled. Payment review is manual; no payment gateway
or card data is handled.

## 8. Tests executed

- Focused Phase 4/runtime-isolation selection:
  `python -m pytest tests/test_license_authority.py tests/test_profile_alembic.py tests/test_orm_metadata_separation.py tests/test_customer_portal.py tests/test_customer_feature_enforcement.py tests/test_owner_customer_management.py tests/test_frame_diagnostics.py tests/test_runtime_paths.py tests/test_partition_test_data.py -q`
  (run from `backend/`) — **87 passed, 31 warnings**.
- Full backend regression suite:
  `python -m pytest tests -q` (run from `backend/`) — **343 passed, 136 warnings**.
- Frontend:
  `npm run build` — **passed** (TypeScript check and Vite build; existing
  bundle-size and ineffective-dynamic-import warnings remain).

An initial run using the standalone `pytest` entry point could not import the
backend `app` package during collection; using `python -m pytest` from
`backend/` resolved the invocation issue. The first full run after adding the
Owner response field found one expected-response assertion that needed updating;
the focused and full suites passed after that regression expectation was
updated.

## 9. Remaining blockers and incomplete requirements

1. **Device quota is defined, snapshotted, and exposed, but not enforced.**
   No existing Central device registry or stable device identity exists.
   Local activation/device binding is explicitly out of scope, so treating
   refresh-token sessions as physical devices would be incorrect.
2. **Central camera quota is available from the license authority and used by
   Central entitlement helpers, but it is not synchronized into Local runtime
   camera creation.** Local schema changes and Local activation were prohibited
   for this task; Local continues to use its existing projected profile quota.
3. **Persistent Central migration remains unapplied** until the Central target
   identity and a verified pre-migration backup can be confirmed.
4. Expiration is applied lazily during subscription-history/effective-license
   lookups; there is no background expiration scheduler.

No Phase 5 signing, key management, local activation, or other later-phase
work was started.

## 10. Phase 4 completion status

**PARTIALLY IMPLEMENTED — NOT COMPLETE.** The Central plan, subscription,
payment, audit, license, Owner UI/API, and customer visibility slices are
implemented and tested. Device quota enforcement, Local consumption of
Central camera entitlements, and the required safe persistent migration are
not complete; therefore Phase 4 is not claimed complete.
