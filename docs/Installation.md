# Installation, Build, and Run

This document reflects the local development workflow for the current repository layout.

Prerequisites

- Python 3.10+ or 3.12+ for the backend environment.
- Node.js 18+ and npm for the frontend.
- A Legacy database reachable through `DATABASE_URL`.
- A separate Central connection URL supplied to the process through an approved protected environment or secret provider. Do not copy `DATABASE_URL` or store the Central URL in `backend/.env`.

Backend setup

1. Create and activate a virtual environment.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
```

2. Install backend dependencies.

```bash
pip install -r requirements.txt
```

3. Set the required environment variables.

```bash
set DATABASE_URL=postgresql+psycopg2://user:pass@localhost:5432/aeroguard
set SECRET_KEY=change-me
```

4. For a standalone Legacy Website backend in development, select the Legacy profile and start it on port 8002.

```powershell
$env:AEROGUARD_RUNTIME_PROFILE = "legacy"
$env:AEROGUARD_ALLOW_LEGACY_PROFILE = "1"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8002
```

The Legacy Swagger UI will be available at http://127.0.0.1:8002/docs. Central listens separately on port 8000.

Frontend setup

1. Install frontend dependencies.

```bash
cd ../frontend
npm install
```

2. Start the Website Vite dev server on port 5174.

```bash
npm run dev -- --host 127.0.0.1 --port 5174
```

3. Keep the Website Vite server running on port 5174 to serve the customer and owner portal and Desktop authorization page. For a full local stack, first inject the separately provisioned Central URL into the current process through an approved protected mechanism, then use the repository-root launcher:

```powershell
.\run-aeroguard-dev.ps1
```

This starts Central on port 8000, Legacy on port 8002, Website Vite on port 5174, and then invokes the Desktop launcher. Desktop Local listens on port 8001 and the Desktop renderer on port 5175. The Desktop launcher performs a read-only preflight of the existing `aeroguard_local` database against the Local ORM schema and migration head; it stops without creating or migrating a database if the Local database is missing or incomplete. Direct `npm run electron:dev` use from `frontend/` requires Website Vite on port 5174 and `AEROGUARD_LOCAL_DATABASE_URL` to be configured already.

4. Build for production.

```bash
npm run build
```

Notes

- The frontend defaults to the same-origin /api/v1 base URL when VITE_API_BASE_URL is not provided.
- The Vite config proxies /api, /ws, and /uploads to the backend during development.
- The current repository includes a backend test suite under backend/tests; you can run individual tests with pytest.
