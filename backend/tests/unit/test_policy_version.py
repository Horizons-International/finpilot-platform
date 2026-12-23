from types import SimpleNamespace

from app.api.branch_fast_track import _policy_version


def _policy(*, enabled=True, max_risk_score=50, risk_factor_keys=None):
    return SimpleNamespace(
        enabled=enabled,
        max_risk_score=max_risk_score,
        risk_factor_keys=list(risk_factor_keys or []),
    )


def test_policy_version_is_stable_for_identical_inputs() -> None:
    policy = _policy(risk_factor_keys=["country_of_residence", "customer_age"])
    first = _policy_version(policy)
    second = _policy_version(policy)
    assert first == second
    assert len(first) == 64
    assert all(ch in "0123456789abcdef" for ch in first)


def test_policy_version_changes_when_factor_keys_change() -> None:
    one = _policy(risk_factor_keys=["country_of_residence"])
    two = _policy(risk_factor_keys=["customer_age"])
    assert _policy_version(one) != _policy_version(two)


def test_policy_version_changes_when_max_score_changes() -> None:
    one = _policy(max_risk_score=40, risk_factor_keys=["country_of_residence"])
    two = _policy(max_risk_score=60, risk_factor_keys=["country_of_residence"])
    assert _policy_version(one) != _policy_version(two)


def test_policy_version_changes_when_enabled_flag_changes() -> None:
    on = _policy(enabled=True, risk_factor_keys=["country_of_residence"])
    off = _policy(enabled=False, risk_factor_keys=["country_of_residence"])
    assert _policy_version(on) != _policy_version(off)


def test_policy_version_is_order_independent_for_factor_keys() -> None:
    first = _policy(risk_factor_keys=["a", "b"])
    second = _policy(risk_factor_keys=["b", "a"])
    assert _policy_version(first) == _policy_version(second)
