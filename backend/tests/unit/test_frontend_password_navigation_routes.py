"""Regression tests for password pages and shared workspace navigation."""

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
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        return await call_next(request)


def _make_app(tmp_path: Path, monkeypatch: Any) -> FastAPI:
    frontend_dir = tmp_path / "frontend"
    static_dir = frontend_dir / "static"
    (static_dir / "js").mkdir(parents=True)
    for name, title in (
        ("index.html", "FinPilot sign in"),
        ("dashboard.html", "FinPilot dashboard"),
        ("account.html", "FinPilot account"),
        ("verification.html", "Verification"),
        ("reset-password.html", "FinPilot reset password"),
        ("forgot-password.html", "FinPilot forgot password"),
        ("customer-onboarding-step.html", "FinPilot onboarding step"),
        # Match the production asset's exact casing. GitHub Actions runs on
        # Linux, where this filename is distinct from the uppercase-C variant.
        ("customer-onboarding-documents.html", "FinPilot onboarding documents"),
    ):
        (frontend_dir / name).write_text(
            f"<!doctype html><title>{title}</title>", encoding="utf-8"
        )

    monkeypatch.setattr(frontend, "FRONTEND_DIR", frontend_dir)
    monkeypatch.setattr(frontend, "STATIC_DIR", static_dir)
    app = FastAPI()
    app.add_middleware(PassThroughMiddleware)
    frontend.install_frontend(app)
    return app


def _get(app: FastAPI, path: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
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


def _body(messages: list[dict[str, Any]]) -> bytes:
    return b"".join(
        item.get("body", b"")
        for item in messages
        if item.get("type") == "http.response.body"
    )


def test_reset_password_page_is_served_with_frontend_csp(
    tmp_path: Path, monkeypatch: Any
) -> None:
    messages = _get(_make_app(tmp_path, monkeypatch), "/reset-password")
    start = next(item for item in messages if item["type"] == "http.response.start")
    headers = dict(start["headers"])
    assert start["status"] == 200
    assert _body(messages) == b"<!doctype html><title>FinPilot reset password</title>"
    assert b"default-src 'self'" in headers[b"content-security-policy"]


def test_forgot_password_page_is_served_with_frontend_csp(
    tmp_path: Path, monkeypatch: Any
) -> None:
    messages = _get(_make_app(tmp_path, monkeypatch), "/forgot-password")
    start = next(item for item in messages if item["type"] == "http.response.start")
    headers = dict(start["headers"])
    assert start["status"] == 200
    assert _body(messages) == b"<!doctype html><title>FinPilot forgot password</title>"
    assert b"default-src 'self'" in headers[b"content-security-policy"]


def test_workspace_pages_include_shared_navigation_script(
    tmp_path: Path, monkeypatch: Any
) -> None:
    app = _make_app(tmp_path, monkeypatch)
    messages = _get(app, "/dashboard")
    body = _body(messages)
    assert b"/static/js/workspace-navigation.js" in body
    assert body.count(b"/static/js/workspace-navigation.js") == 1

    # The login and password recovery forms do not receive workspace navigation.
    login_body = _body(_get(app, "/"))
    reset_body = _body(_get(app, "/reset-password"))
    assert b"workspace-navigation.js" not in login_body
    assert b"workspace-navigation.js" not in reset_body
