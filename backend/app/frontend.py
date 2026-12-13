"""Serve the lightweight same-origin FinPilot browser frontend.

Frontend files are deliberately returned as ordinary in-memory Response bodies
instead of FileResponse/StaticFiles. Some Starlette/Uvicorn combinations use the
optional ``http.response.pathsend`` ASGI extension for file responses. A
BaseHTTPMiddleware in the surrounding application stack can consume that
extension without forwarding the file bytes, leaving Content-Length inconsistent.
The frontend bundle is small, so reading these local assets and returning a
normal Response is a simple, compatible way to avoid that transport path.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"

_FRONTEND_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "frame-src 'self' blob:; "
    "connect-src 'self'; "
    "font-src 'self' data: https://cdn.jsdelivr.net; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

_WORKSPACE_NAVIGATION_SCRIPT = (
    '<script src="/static/js/workspace-navigation.js" defer></script>'
)


def _is_frontend_path(path: str) -> bool:
    """Identify browser UI routes and their same-origin static assets."""
    return (
        path
        in {
            "/",
            "/index.html",
            "/dashboard",
            "/account",
            "/customers",
            "/verification",
            "/reset-password",
            "/forgot-password",
        }
        or path.startswith("/customers/")
        or path.startswith("/static/")
    )


class FrontendContentSecurityPolicyMiddleware:
    """Restore the frontend CSP after the global API security middleware.

    SecurityMonitoringMiddleware intentionally applies a deny-all CSP to API
    responses. It also replaces any CSP already set by a route. This outer ASGI
    middleware restores a narrowly-scoped policy only for frontend pages/assets,
    allowing same-origin JavaScript and the integrity-pinned Bootstrap CDN while
    leaving API routes under the existing restrictive policy.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = str(scope.get("path", "/"))
        if scope.get("type") != "http" or not _is_frontend_path(path):
            await self.app(scope, receive, send)
            return

        async def send_with_frontend_csp(message: Message) -> None:
            if message.get("type") == "http.response.start":
                message = dict(message)
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"content-security-policy"
                ]
                headers.append(
                    (
                        b"content-security-policy",
                        _FRONTEND_CONTENT_SECURITY_POLICY.encode("ascii"),
                    )
                )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_frontend_csp)


def _with_workspace_navigation(content: str) -> str:
    """Add the shared navigation behavior once, immediately before body close."""
    if "/static/js/workspace-navigation.js" in content:
        return content

    body_close = re.search(r"</body\s*>", content, flags=re.IGNORECASE)
    if body_close is None:
        return f"{content}\n{_WORKSPACE_NAVIGATION_SCRIPT}\n"

    return (
        f"{content[: body_close.start()]}\n"
        f"{_WORKSPACE_NAVIGATION_SCRIPT}\n"
        f"{content[body_close.start() :]}"
    )


def _html_response(
    path: Path, *, include_workspace_navigation: bool = False
) -> HTMLResponse:
    """Read a small local HTML document and return a regular ASGI body."""
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HTTPException(status_code=404, detail="Frontend page not found") from exc

    if include_workspace_navigation:
        content = _with_workspace_navigation(content)

    return HTMLResponse(
        content=content,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": _FRONTEND_CONTENT_SECURITY_POLICY,
        },
    )


def _asset_response(asset_path: str) -> Response:
    """Return one static asset without FileResponse's optional path-send path."""
    static_root = STATIC_DIR.resolve()
    candidate = (static_root / asset_path).resolve()

    try:
        candidate.relative_to(static_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Static asset not found") from exc

    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Static asset not found")

    try:
        content = candidate.read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=404, detail="Static asset not found") from exc

    media_type, _ = mimetypes.guess_type(candidate.name)
    return Response(
        content=content,
        media_type=media_type or "application/octet-stream",
        headers={"Cache-Control": "no-cache"},
    )


def install_frontend(app: FastAPI) -> None:
    """Register login, workspace, account, password pages and local assets."""
    index_file = FRONTEND_DIR / "index.html"
    dashboard_file = FRONTEND_DIR / "dashboard.html"
    customers_file = FRONTEND_DIR / "customers.html"
    customer_new_file = FRONTEND_DIR / "customer-new.html"
    customer_detail_file = FRONTEND_DIR / "customer-detail.html"
    verification_file = FRONTEND_DIR / "verification.html"
    account_file = FRONTEND_DIR / "account.html"
    reset_password_file = FRONTEND_DIR / "reset-password.html"
    forgot_password_file = FRONTEND_DIR / "forgot-password.html"

    required_files = {
        "index.html": index_file,
        "dashboard.html": dashboard_file,
        "account.html": account_file,
        "verification.html": verification_file,
    }

    missing_files = [
        name for name, path in required_files.items() if not path.is_file()
    ]

    if not STATIC_DIR.is_dir():
        missing_files.append("static/")

    if missing_files:
        raise RuntimeError(
            "FinPilot frontend assets are missing. "
            f"Expected directory: {FRONTEND_DIR}. "
            f"Missing: {', '.join(missing_files)}"
        )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/index.html", response_class=HTMLResponse, include_in_schema=False)
    def frontend_home() -> HTMLResponse:
        return _html_response(index_file)

    @app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
    def frontend_dashboard() -> HTMLResponse:
        return _html_response(dashboard_file, include_workspace_navigation=True)

    @app.get("/account", response_class=HTMLResponse, include_in_schema=False)
    def frontend_account() -> HTMLResponse:
        return _html_response(account_file, include_workspace_navigation=True)

    @app.get("/verification", response_class=HTMLResponse, include_in_schema=False)
    def frontend_verification() -> HTMLResponse:
        return _html_response(verification_file, include_workspace_navigation=True)

    @app.get("/reset-password", response_class=HTMLResponse, include_in_schema=False)
    def frontend_reset_password() -> HTMLResponse:
        return _html_response(reset_password_file)

    @app.get("/forgot-password", response_class=HTMLResponse, include_in_schema=False)
    def frontend_forgot_password() -> HTMLResponse:
        return _html_response(forgot_password_file)

    @app.get("/customers/new", response_class=HTMLResponse, include_in_schema=False)
    def frontend_customer_new() -> HTMLResponse:
        return _html_response(customer_new_file, include_workspace_navigation=True)

    @app.get("/customers", response_class=HTMLResponse, include_in_schema=False)
    def frontend_customers() -> HTMLResponse:
        return _html_response(customers_file, include_workspace_navigation=True)

    @app.get(
        "/customers/{customer_id}",
        response_class=HTMLResponse,
        include_in_schema=False,
    )
    def frontend_customer_detail(customer_id: str) -> HTMLResponse:
        # The API performs UUID validation and tenant-scoped record authorization.
        # The frontend route only returns the static view shell.
        del customer_id
        return _html_response(customer_detail_file, include_workspace_navigation=True)

    @app.get("/static/{asset_path:path}", include_in_schema=False)
    def frontend_asset(asset_path: str) -> Response:
        return _asset_response(asset_path)

    # Register this last so it wraps the existing security middleware. The
    # global middleware replaces route CSP headers with default-src 'none';
    # without this scoped override the browser blocks frontend JavaScript.
    app.add_middleware(FrontendContentSecurityPolicyMiddleware)
