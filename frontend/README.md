# FinPilot frontend

The browser frontend uses HTML, custom CSS, vanilla JavaScript and Bootstrap 5.3.9 from the jsDelivr CDN. No Node.js build step is required.

## Current pages

- `/` or `/index.html` — sign-in page.
- `/dashboard` — authenticated workspace overview.
- `/customers`, `/customers/new`, `/customers/{customer_id}` — customer directory, creation and detail views.
- `/account` — current user's profile and tenant information.
- `/verification` — verification cases, reviewer assignments, assignment history and verification decisions.

## Run locally

From `backend/`:

```powershell
uv run alembic upgrade head
uv run python -m admin_script.seed_admin
uv run uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/`. The initial administrator uses `ADMIN_EMAIL` and `ADMIN_PASSWORD` from the backend environment and must already have been seeded.

## Authentication and sessions

Login calls `POST /api/v1/auth/login`. An incorrect email/password/MFA code is shown in the page; inactive/locked accounts and rate limits receive separate messages. On success, access/refresh tokens and the login user context are stored in tab-scoped `sessionStorage`. Refreshing pages in the same tab preserves the session; closing the tab/browser session clears it. Authenticated pages validate identity through `/api/v1/me`; My Account additionally reads `/api/v1/profile`.

This storage approach is for the initial development frontend. JavaScript can read `sessionStorage`; before production use, prefer Secure, HttpOnly, SameSite cookies with CSRF protection and review the browser security policy.

## Content Security Policy

The backend's global security middleware uses a deny-by-default CSP for API routes. `install_frontend()` registers a small ASGI middleware outside that stack for browser UI paths only. It restores a restrictive frontend policy that permits same-origin scripts/styles/API calls and the integrity-pinned Bootstrap jsDelivr CDN. API paths retain their existing CSP. The middleware forwards response bodies unchanged and keeps the frontend's ordinary `Response` body delivery (not `FileResponse`/`StaticFiles`) to avoid the earlier ASGI path-send/Content-Length incompatibility.

## Docker Compose

From the repository root:

```powershell
docker compose -f docker/docker-compose.yml up -d --build
```

Open `http://127.0.0.1:8000/` through HAProxy.
