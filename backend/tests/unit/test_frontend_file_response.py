"""Regression tests for frontend body delivery through ASGI middleware."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Message, Scope

import app.frontend as frontend


class PassThroughMiddleware(BaseHTTPMiddleware):
    """Model a BaseHTTPMiddleware request-logging/telemetry wrapper."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        return await call_next(request)


def _make_app(tmp_path: Path, monkeypatch: Any) -> FastAPI:
    frontend_dir = tmp_path / "frontend"
    static_dir = frontend_dir / "static"
    (static_dir / "js").mkdir(parents=True)
    (static_dir / "css").mkdir(parents=True)
    (static_dir / "js" / "app.js").write_text(
        "console.log('FinPilot');", encoding="utf-8"
    )
    (static_dir / "css" / "app.css").write_text(
        "body { color: navy; }", encoding="utf-8"
    )
    (frontend_dir / "index.html").write_text(
        "<!doctype html><title>FinPilot sign in</title>", encoding="utf-8"
    )
    (frontend_dir / "dashboard.html").write_text(
        "<!doctype html><title>FinPilot dashboard</title>", encoding="utf-8"
    )
    (frontend_dir / "customers.html").write_text(
        "<!doctype html><title>FinPilot customers</title>", encoding="utf-8"
    )
    (frontend_dir / "verification.html").write_text(
        "<!doctype html><title>Verification</title>", encoding="utf-8"
    )
    (frontend_dir / "customer-new.html").write_text(
        "<!doctype html><title>FinPilot new customer</title>", encoding="utf-8"
    )
    (frontend_dir / "customer-detail.html").write_text(
        "<!doctype html><title>FinPilot customer detail</title>", encoding="utf-8"
    )
    (frontend_dir / "account.html").write_text(
        "<!doctype html><title>FinPilot account</title>", encoding="utf-8"
    )
    (frontend_dir / "reset-password.html").write_text(
        "<!doctype html><title>FinPilot reset password</title>", encoding="utf-8"
    )
    (frontend_dir / "forgot-password.html").write_text(
        "<!doctype html><title>FinPilot forgot password</title>", encoding="utf-8"
    )
    (frontend_dir / "customer-onboarding-step.html").write_text(
        "<!doctype html><title>FinPilot customer onboarding step</title>",
        encoding="utf-8",
    )
    (frontend_dir / "customer-onboarding-documents.html").write_text(
        "<!doctype html><title>FinPilot customer onboarding documents</title>",
        encoding="utf-8",
    )

    monkeypatch.setattr(frontend, "FRONTEND_DIR", frontend_dir)
    monkeypatch.setattr(frontend, "STATIC_DIR", static_dir)

    app = FastAPI()
    app.add_middleware(PassThroughMiddleware)
    frontend.install_frontend(app)
    return app


def _asgi_get_with_pathsend(app: FastAPI, path: str) -> list[dict[str, Any]]:
    """Call the app with Uvicorn's optional pathsend extension advertised."""
    messages: list[dict[str, Any]] = []
    raw_path = path.encode("ascii")

    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": raw_path,
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "extensions": {"http.response.pathsend": {}},
    }

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        messages.append(dict(message))

    asyncio.run(app(scope, receive, send))
    return messages


def _response_body(messages: list[dict[str, Any]]) -> bytes:
    return b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )


def _assert_valid_body(messages: list[dict[str, Any]], expected: bytes) -> None:
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    headers = dict(response_start["headers"])
    raw_body = _response_body(messages)
    body = raw_body.replace(
        b'<script src="/static/js/workspace-navigation.js" defer></script>',
        b"",
    ).rstrip(b"\n")

    assert response_start["status"] == 200
    assert body == expected
    assert int(headers[b"content-length"]) == len(raw_body)
    assert all(message["type"] != "http.response.pathsend" for message in messages)


def test_frontend_html_body_is_preserved_through_base_http_middleware(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)

    messages = _asgi_get_with_pathsend(app, "/")

    _assert_valid_body(messages, b"<!doctype html><title>FinPilot sign in</title>")
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    headers = dict(response_start["headers"])
    assert b"cdn.jsdelivr.net" in headers[b"content-security-policy"]
    assert headers[b"cache-control"] == b"no-store"


def test_dashboard_html_body_is_preserved_through_base_http_middleware(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/dashboard")
    _assert_valid_body(messages, b"<!doctype html><title>FinPilot dashboard</title>")


def test_static_asset_body_is_preserved_through_base_http_middleware(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/static/js/app.js")
    _assert_valid_body(messages, b"console.log('FinPilot');")
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    headers = dict(response_start["headers"])
    assert headers[b"content-type"].startswith(b"text/javascript")


def test_static_asset_path_cannot_escape_static_directory(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    outside = tmp_path / "secret.txt"
    outside.write_text("not public", encoding="utf-8")
    messages = _asgi_get_with_pathsend(app, "/static/../../secret.txt")
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    assert response_start["status"] == 404
    assert b"not public" not in _response_body(messages)


def test_customer_directory_page_is_served_through_base_http_middleware(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/customers")
    _assert_valid_body(messages, b"<!doctype html><title>FinPilot customers</title>")


def test_new_customer_page_is_served_through_base_http_middleware(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/customers/new")
    _assert_valid_body(messages, b"<!doctype html><title>FinPilot new customer</title>")


def test_customer_detail_page_is_served_through_base_http_middleware(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(
        app, "/customers/12345678-1234-1234-1234-123456789012"
    )
    _assert_valid_body(
        messages, b"<!doctype html><title>FinPilot customer detail</title>"
    )


class DenyAllCSPMiddleware:
    """Model the API security middleware's default-deny CSP replacement."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
        async def send_deny_all(message: Message) -> None:
            if message.get("type") == "http.response.start":
                message = dict(message)
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"content-security-policy"
                ]
                headers.append((b"content-security-policy", b"default-src 'none'"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_deny_all)


def test_frontend_csp_overrides_global_api_default_deny_policy(
    tmp_path: Path, monkeypatch: Any
) -> None:
    frontend_dir = tmp_path / "frontend"
    static_dir = frontend_dir / "static"
    static_dir.mkdir(parents=True)
    (frontend_dir / "index.html").write_text(
        "<!doctype html><title>Login</title>", encoding="utf-8"
    )
    (frontend_dir / "dashboard.html").write_text(
        "<!doctype html><title>Dashboard</title>", encoding="utf-8"
    )
    (frontend_dir / "account.html").write_text(
        "<!doctype html><title>Account</title>", encoding="utf-8"
    )
    (frontend_dir / "verification.html").write_text(
        "<!doctype html><title>Verification</title>", encoding="utf-8"
    )
    (frontend_dir / "reset-password.html").write_text(
        "<!doctype html><title>Reset password</title>", encoding="utf-8"
    )
    (frontend_dir / "forgot-password.html").write_text(
        "<!doctype html><title>Forgot password</title>", encoding="utf-8"
    )
    (frontend_dir / "customer-onboarding-step.html").write_text(
        "<!doctype html><title>FinPilot customer onboarding step</title>",
        encoding="utf-8",
    )
    (frontend_dir / "customer-onboarding-documents.html").write_text(
        "<!doctype html><title>FinPilot customer onboarding documents</title>",
        encoding="utf-8",
    )
    (static_dir / "login.js").write_text("console.log('loaded')", encoding="utf-8")
    monkeypatch.setattr(frontend, "FRONTEND_DIR", frontend_dir)
    monkeypatch.setattr(frontend, "STATIC_DIR", static_dir)

    app = FastAPI()

    @app.get("/api/test")
    def api_test() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(DenyAllCSPMiddleware)
    frontend.install_frontend(app)
    messages = _asgi_get_with_pathsend(app, "/")
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    policy = dict(response_start["headers"])[b"content-security-policy"].decode("ascii")

    assert "default-src 'self'" in policy
    assert "script-src 'self' https://cdn.jsdelivr.net" in policy
    assert "default-src 'none'" not in policy

    api_messages = _asgi_get_with_pathsend(app, "/api/test")
    api_start = next(m for m in api_messages if m["type"] == "http.response.start")
    api_policy = dict(api_start["headers"])[b"content-security-policy"].decode("ascii")
    assert api_policy == "default-src 'none'"


def test_account_page_is_served_with_frontend_csp(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/account")
    _assert_valid_body(messages, b"<!doctype html><title>FinPilot account</title>")
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    policy = dict(response_start["headers"])[b"content-security-policy"]
    assert b"script-src 'self'" in policy


def test_reset_password_page_is_served_with_frontend_csp(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/reset-password")
    _assert_valid_body(
        messages, b"<!doctype html><title>FinPilot reset password</title>"
    )
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    policy = dict(response_start["headers"])[b"content-security-policy"]
    assert b"script-src 'self'" in policy


def test_index_html_alias_serves_login_page(tmp_path: Path, monkeypatch: Any) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/index.html")
    _assert_valid_body(messages, b"<!doctype html><title>FinPilot sign in</title>")


def test_forgot_password_page_is_served_with_frontend_csp(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/forgot-password")
    _assert_valid_body(
        messages, b"<!doctype html><title>FinPilot forgot password</title>"
    )
    response_start = next(m for m in messages if m["type"] == "http.response.start")
    headers = dict(response_start["headers"])
    assert b"script-src 'self'" in headers[b"content-security-policy"]


def test_workspace_pages_include_shared_navigation_script(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _asgi_get_with_pathsend(app, "/dashboard")
    body = _response_body(messages)
    assert b"/static/js/workspace-navigation.js" in body
