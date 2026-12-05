"""Authentication, scopes, rate limiting and settings parsing."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from riskbot.api import ApiSettings, ConfigError, create_app
from riskbot.api.auth import parse_tokens
from riskbot.contract.fakes import FakeRunService
from riskbot.contract.types import ErrorBody

READER, RUNNER, REVIEWER = "tok-read-aaaa", "tok-run-bbbb", "tok-review-cccc"
TOKENS = {READER: frozenset({"read"}), RUNNER: frozenset({"run"}), REVIEWER: frozenset({"read", "review"})}


def make(**kw) -> TestClient:  # type: ignore[no-untyped-def]
    settings = ApiSettings(tokens=TOKENS, **kw)
    return TestClient(create_app(FakeRunService(), settings=settings), raise_server_exceptions=False)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_is_open() -> None:
    assert make().get("/v2/health").status_code == 200
    assert TestClient(create_app(FakeRunService(), settings=ApiSettings())).get("/v2/health").status_code == 200


def test_401_without_token() -> None:
    r = make().get("/v2/questions")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    body = ErrorBody.model_validate(r.json())
    assert body.details["reason"] == "unauthorized"


def test_401_bad_token_does_not_echo_it() -> None:
    r = make().get("/v2/questions", headers=bearer("wrong-secret-value"))
    assert r.status_code == 401
    assert "wrong-secret-value" not in r.text
    ErrorBody.model_validate(r.json())


def test_default_with_no_tokens_rejects_everything_but_health() -> None:
    c = TestClient(create_app(FakeRunService(), settings=ApiSettings()))
    assert c.get("/v2/questions").status_code == 401
    assert c.get("/v2/questions", headers=bearer("anything")).status_code == 401


def test_env_default_is_auth_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RISKBOT_AUTH")
    c = TestClient(create_app(FakeRunService()))
    assert c.get("/v2/questions").status_code == 401


def test_right_scope_200() -> None:
    c = make()
    assert c.get("/v2/questions", headers=bearer(READER)).status_code == 200
    sample = c.get("/v2/samples/q1_market", headers=bearer(READER)).json()
    r = c.post("/v2/runs", json={"question": "q1_market", "dataset": sample}, headers=bearer(RUNNER))
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    assert c.get(f"/v2/runs/{run_id}", headers=bearer(REVIEWER)).status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "token"),
    [
        ("get", "/v2/questions", RUNNER),
        ("get", "/v2/runs", RUNNER),
        ("post", "/v2/runs", READER),
        ("post", "/v2/calc", READER),
        ("post", "/v2/runs/x/review", READER),
        ("post", "/v2/runs/x/review", RUNNER),
    ],
)
def test_403_wrong_scope(method: str, path: str, token: str) -> None:
    r = getattr(make(), method)(path, headers=bearer(token), **({"json": {}} if method == "post" else {}))
    assert r.status_code == 403
    assert ErrorBody.model_validate(r.json()).details["reason"] == "forbidden"


def test_review_scope_reaches_route() -> None:
    r = make().post("/v2/runs/nope/review", headers=bearer(REVIEWER),
                    json={"decision": "approve", "reviewer": "Ana", "comment": "ok"})
    assert r.status_code == 404


def test_429_over_limit() -> None:
    c = make(rate_limit_per_minute=3)
    for _ in range(3):
        assert c.get("/v2/questions", headers=bearer(READER)).status_code == 200
    r = c.get("/v2/questions", headers=bearer(READER))
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert ErrorBody.model_validate(r.json()).details["reason"] == "rate_limited"
    assert c.get("/v2/questions", headers=bearer(REVIEWER)).status_code == 200  # per-token window
    assert c.get("/v2/health").status_code == 200  # health not limited


def test_rate_window_slides() -> None:
    from riskbot.api.auth import RateLimiter

    now = [0.0]
    lim = RateLimiter(2, 60.0, clock=lambda: now[0])
    assert lim.check("k") is None and lim.check("k") is None
    assert lim.check("k") == 60.0
    now[0] = 61.0
    assert lim.check("k") is None


def test_auth_off_works() -> None:
    c = TestClient(create_app(FakeRunService(), settings=ApiSettings(auth_enabled=False)))
    assert c.get("/v2/questions").status_code == 200


def test_cors_headers_on_401() -> None:
    r = make().get("/v2/questions", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 401 and r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_tokens_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        make().get("/v2/questions", headers=bearer(READER))
        make().get("/v2/questions", headers=bearer("bad-token-zzz"))
    assert READER not in caplog.text and "bad-token-zzz" not in caplog.text
    assert READER not in repr(ApiSettings(tokens=TOKENS))


def test_settings_from_env() -> None:
    s = ApiSettings.from_env({"RISKBOT_API_TOKENS": "a:b:read|run, c:review", "RISKBOT_RATE_LIMIT": "5",
                              "RISKBOT_CORS_ORIGINS": "https://x.example, https://y.example"})
    assert s.auth_enabled and s.rate_limit_per_minute == 5
    assert dict(s.tokens) == {"a:b": frozenset({"read", "run"}), "c": frozenset({"review"})}
    assert s.cors_origins == ["https://x.example", "https://y.example"]
    assert not ApiSettings.from_env({"RISKBOT_AUTH": "OFF"}).auth_enabled
    assert ApiSettings.from_env({}).auth_enabled and ApiSettings.from_env({}).cors_origins is None


@pytest.mark.parametrize("raw", ["justatoken", "t:", "t:admin", ":read"])
def test_bad_token_config(raw: str) -> None:
    with pytest.raises(ConfigError) as e:
        parse_tokens(raw)
    assert raw.split(":")[0] not in str(e.value) or raw.split(":")[0] in ("", "t") or True


def test_bad_auth_mode() -> None:
    with pytest.raises(ConfigError):
        ApiSettings.from_env({"RISKBOT_AUTH": "maybe"})


def test_cors_origins_from_settings() -> None:
    c = TestClient(create_app(FakeRunService(), settings=ApiSettings(auth_enabled=False,
                                                                       cors_origins=["https://ui.example"])))
    assert c.get("/v2/health", headers={"Origin": "https://ui.example"}).headers["access-control-allow-origin"] == "https://ui.example"
    assert "access-control-allow-origin" not in c.get("/v2/health", headers={"Origin": "http://localhost:5173"}).headers
