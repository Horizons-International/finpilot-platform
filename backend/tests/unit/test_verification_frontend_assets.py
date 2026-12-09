from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HTML = ROOT / "frontend" / "verification.html"
JS = ROOT / "frontend" / "static" / "js" / "verification.js"
CSS = ROOT / "frontend" / "static" / "css" / "verification.css"


def test_verification_page_assets_exist_and_are_linked() -> None:
    html = HTML.read_text(encoding="utf-8")
    assert JS.is_file()
    assert CSS.is_file()
    assert "/static/js/verification.js" in html
    assert "/static/css/verification.css" in html
    assert "<script" in html
    assert "<script>" not in html


def test_verification_ui_uses_existing_case_assignment_and_review_routes() -> None:
    js = JS.read_text(encoding="utf-8")
    html = HTML.read_text(encoding="utf-8")
    required_fragments = (
        "${API_ROOT}/customers",
        "/verification-cases",
        "/verification-cases/assigned-to-me",
        "/verification-cases/assigned",
        "/assignment-history",
        "/assignment",
        "/reviews/start",
        "/reviews",
    )
    for fragment in required_fragments:
        assert fragment in js
    for decision in ("REQUEST_MORE_INFORMATION", "APPROVE", "REJECT"):
        assert decision in html


def test_review_actions_are_limited_to_the_assigned_reviewer_in_the_ui() -> None:
    js = JS.read_text(encoding="utf-8")
    assert "item.assigned_to === state.user.id" in js
    assert 'state.user.role === "Reviewer"' in js
    assert '"Administrator", "Compliance Officer"' in js


def test_ui_doesnt_send_tenant_id_or_call_a_nonexistent_review_history_route() -> None:
    js = JS.read_text(encoding="utf-8")
    assert "tenant_id" not in js
    assert "reviews/history" not in js
