# REST API Reference

All backend routes are mounted under /api/v1 unless noted otherwise. Authentication uses Bearer JWTs in the Authorization header, and the backend exposes the OpenAPI docs at /docs when the server is running.

Authentication

- POST /api/v1/auth/register — creates a user, hashes the password, and optionally sends a verification email.
- POST /api/v1/auth/login — authenticates a user and returns access/refresh tokens plus user metadata.
- POST /api/v1/auth/refresh — exchanges a refresh token for a new access token.
- GET /api/v1/auth/verify — verifies a token sent during registration or email change flows.
- POST /api/v1/auth/resend-verification — reissues verification email data.
- POST /api/v1/auth/logout — revokes a refresh token.
- POST /api/v1/auth/verify-otp — verifies a six-digit email code.

Cameras

- POST /api/v1/cameras/ — creates a camera record and accepts form data for LIVE, USB, or UPLOAD sources.
- GET /api/v1/cameras/ — lists cameras, scoped by ownership unless the caller is an Administrator.
- POST /api/v1/cameras/{camera_id}/start — starts AI processing for a camera in the background.
- POST /api/v1/cameras/{camera_id}/stop — stops AI processing for a camera.
- POST /api/v1/cameras/{camera_id}/zones — adds a restricted zone.
- GET /api/v1/cameras/{camera_id}/zones — lists restricted zones.
- DELETE /api/v1/cameras/{camera_id} — deletes a camera and related records.
- GET /api/v1/cameras/{camera_id}/stream — streams annotated MJPEG frames.

Users and profile

- GET /api/v1/users/profile — returns the current user profile.
- PUT /api/v1/users/profile — updates profile details.
- POST /api/v1/users/profile/password — changes the password and revokes existing refresh tokens.
- POST /api/v1/users/profile/avatar — uploads an avatar.
- GET /api/v1/users/profile/activity — returns recent activity history.
- GET /api/v1/users/profile/sessions — lists current sessions.
- POST /api/v1/users/profile/logout-all — revokes all refresh tokens for the current user.
- Admin-only endpoints exist under /api/v1/users for user management and role lookup.

Customer portal

- GET /api/v1/portal/onboarding — authenticated customers can view their own registration details, persisted email-verification and workflow/account statuses, next action, and customer-visible feature assignments. The profile is resolved through the authenticated user's profile or tenant membership; no profile identifier is accepted. Owner-only notes are excluded.
- GET /api/v1/portal/account — requires an active `PLATFORM_CUSTOMER` profile and returns customer-visible subscription, license, payment, and feature-assignment details. Pending accounts must use the onboarding endpoint and do not receive active customer resources.

Reports

- GET /api/v1/reports/summary — returns a summary payload for a requested date range.
- GET /api/v1/reports/dashboard — returns analytics payload used by the dashboard.
- POST /api/v1/reports/generate — generates and stores a report.
- GET /api/v1/reports/ — lists persisted reports.
- GET /api/v1/reports/{report_id} — retrieves report contents and metadata.
- GET /api/v1/reports/export/csv — exports a report as CSV.
- GET /api/v1/reports/export/excel — exports a report as Excel when openpyxl is installed.
- GET /api/v1/reports/export/pdf — exports a report as PDF.
- DELETE /api/v1/reports/{report_id} — deletes a persisted report.

AI events

- GET /api/v1/ai/events — lists AI events.
- GET /api/v1/ai/events/{event_id} — fetches one event.
- GET /api/v1/ai/events/{event_id}/screenshot — returns the stored screenshot.
- POST /api/v1/ai/events/manual — manually creates an AI event.

Realtime notifications

- WebSocket endpoint: ws://<host>/ws/dashboard?token=<ACCESS_TOKEN>
- The frontend uses this endpoint to receive ai_event, new_alert, ai_status, alarm_state, and camera_status messages.

Desktop releases and update policy

- GET /api/v1/updates/latest?platform=win32&architecture=x64&channel=stable — returns the newest published, verified signed manifest and the global update policy. When paused or no release exists, `release` is null. No customer selection is required.
- POST /api/v1/updates/ingest — trusted release-runner endpoint. Requires `Authorization: Bearer <AEROGUARD_RELEASE_UPLOAD_TOKEN>` and a signed manifest. Central validates the Ed25519 signature, version, target, metadata, configured HTTPS R2 origin, artifact length, and SHA-256 before publication.
- GET /api/v1/owner/updates/policy — Owner-only global pause/mandatory/auto-download/minimum-version/check-interval state.
- PUT /api/v1/owner/updates/policy — Owner-only global update policy changes; mandatory releases require automatic download.
- GET /api/v1/owner/updates/releases — Owner-only release history and distribution status.
- POST /api/v1/owner/updates/releases/{release_id}/retract — Owner-only emergency withdrawal with a reason.
- `backend/scripts/upload_desktop_release.py <manifest.json> <installer.exe>` is the one-command authorized upload entrypoint. It signs unsigned manifest metadata using the protected release key (or verifies a supplied signature), validates the local artifact and its Authenticode publisher before upload, then invokes Central ingestion. A per-release Owner publish step is not part of the workflow. The separate one-time `backend/scripts/provision_desktop_release_key.py <absolute-key-directory>` tool provisions a dedicated key and emits only public key configuration.

Implementation notes

- Passwords are hashed with bcrypt in backend/app/core/security.py.
- JWT verification and refresh-token storage are implemented server-side.
- Authentication endpoints use an in-memory rate-limit bucket per client and per username.
