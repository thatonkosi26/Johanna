"""Gemini integration with mocked providers only (no network request is ever made here).

Trading Intelligence: structured, validated, shadow-only annotations that cannot change a
candidate, its sizing, the Risk Engine's decision or execution. Johanna Assistant: read-only,
role-filtered context, history, unavailable states, no secret leakage. Settings: master switch
overrides capability switches, administrator-only, audited, independent of operating modes.
"""

from __future__ import annotations

import copy
import json
import urllib.error
from urllib.parse import quote

import pytest
from auth_fixtures import ADMIN_PASSWORD
from workspace_fixtures import Env

from johanna.intelligence.ai.context import redact, trading_context
from johanna.intelligence.ai.provider import (
    API_KEY_ENV,
    GeminiProvider,
    MockProvider,
    ProviderError,
)
from johanna.intelligence.ai.schemas import (
    ValidationFailure,
    validate_assistant,
    validate_trading_intelligence,
)

TI_OK = {
    "schema_version": "johanna.ti.v1",
    "classification": "CAUTION",
    "explanation": "US CPI within the hour adds event risk to a USD-quoted long.",
    "supporting_evidence": ["H1 trend aligned"],
    "contradicting_evidence": ["high-impact USD release in 60 minutes"],
    "uncertainties": ["no headlines available"],
    "references": ["candidate", "event:1"],
    "confidence": {"label": "medium", "note": "self-assessed"},
}


def ASSIST_OK(refs=("mode",)):  # noqa: N802
    return {
        "schema_version": "johanna.assistant.v1",
        "answer": "You are in MANUAL mode.",
        "references": list(refs),
        "unavailable": [],
    }


def _env(tmp_path, responses=None, *, enable=True) -> Env:
    env = Env(tmp_path, MockProvider(responses or []))
    if enable:
        env.workspace.ai_usage.update(
            env.admin_user,
            {
                "expected_version": env.workspace.ai_store.settings()["version"],
                "settings": {
                    "master_enabled": True,
                    "trading_intelligence_enabled": True,
                    "assistant_enabled": True,
                },
            },
        )
    return env


def _scan(env: Env) -> str:
    env.setup_profile()
    result = env.workspace.control.scan(env.admin_user)
    return result["ranked"][0]["opportunity_id"]


# ------------------------------------------------------------------ schema validation
def test_valid_structured_response_is_accepted() -> None:
    out = validate_trading_intelligence(json.dumps(TI_OK), {"candidate", "event:1"})
    assert out["classification"] == "CAUTION" and out["confidence"]["calibrated"] is False


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda r: r.update(classification="APPROVED"), "unknown classification"),
        (lambda r: r.pop("explanation"), "missing"),
        (lambda r: r.update(extra="x"), "unknown fields"),
        (lambda r: r.update(references=["event:99"]), "not provided"),
        (lambda r: r.update(schema_version="v0"), "schema_version"),
        (lambda r: r.update(supporting_evidence="text"), "list"),
        (lambda r: r.update(confidence={"label": "certain"}), "confidence"),
    ],
)
def test_invalid_responses_are_rejected(mutate, message) -> None:
    response = copy.deepcopy(TI_OK)
    mutate(response)
    with pytest.raises(ValidationFailure, match=message):
        validate_trading_intelligence(json.dumps(response), {"candidate", "event:1"})
    with pytest.raises(ValidationFailure):
        validate_trading_intelligence("not json", set())


def test_assistant_schema_rejects_invented_references() -> None:
    with pytest.raises(ValidationFailure):
        validate_assistant(json.dumps(ASSIST_OK(("account:balance-made-up",))), {"mode"})


# ------------------------------------------------------------------ trading intelligence
def test_assessment_is_shadow_only_and_changes_nothing(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK])
    candidate = _scan(env)
    scan_before = copy.deepcopy(env.workspace.control.last_scan)
    plans_before = env.workspace.control.plans()
    calls_before = env.app.proposal_calls
    result = env.workspace.trading_ai.assess(env.admin_user, candidate)
    assert result["status"] == "VALID" and result["classification"] == "CAUTION"
    assert result["mode"] == "SHADOW" and "does not change" in result["advisory"]
    assert result["prompt_version"] and result["model"] and result["context_hash"]
    assert env.workspace.control.last_scan == scan_before  # prices, ranking, state unchanged
    assert env.workspace.control.plans() == plans_before
    assert env.app.proposal_calls == calls_before  # Risk Engine not re-run or overridden
    assert env.execution.submitted == []  # no order
    sent = json.loads(env.provider.calls[0]["user"])
    assert {i["ref"] for i in sent["context_items"]} >= {"candidate", "risk_context", "event:1"}


def test_supportive_assessment_never_creates_or_approves_a_plan(tmp_path) -> None:
    env = _env(tmp_path, [{**TI_OK, "classification": "SUPPORTIVE"}])
    candidate = _scan(env)  # MANUAL mode: no plans
    env.workspace.trading_ai.assess(env.admin_user, candidate)
    assert env.workspace.control.plans() == [] and env.execution.submitted == []


def test_invalid_and_unknown_classification_responses_are_stored_as_invalid(tmp_path) -> None:
    env = _env(tmp_path, [{**TI_OK, "classification": "BUY_NOW"}])
    candidate = _scan(env)
    result = env.workspace.trading_ai.assess(env.admin_user, candidate)
    assert result["status"] == "INVALID_RESPONSE" and result["classification"] is None
    assert "unknown classification" in result["validation"]["reason"]


def test_missing_candidate_context_makes_no_provider_call(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK])
    result = env.workspace.trading_ai.assess(env.admin_user, "does-not-exist")
    assert result["status"] == "INSUFFICIENT_CONTEXT" and env.provider.calls == []


def test_duplicate_assessment_reuses_the_stored_result(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK, TI_OK])
    candidate = _scan(env)
    first = env.workspace.trading_ai.assess(env.admin_user, candidate)
    second = env.workspace.trading_ai.assess(env.admin_user, candidate)
    assert second["duplicate"] and second["id"] == first["id"]
    assert len(env.provider.calls) == 1


@pytest.mark.parametrize(
    "error",
    [
        ProviderError("TIMEOUT", "no answer in 20 s"),
        ProviderError("UNAVAILABLE", "unreachable"),
        ProviderError("RATE_LIMITED", "HTTP 429"),
    ],
)
def test_provider_failures_are_explicit_unavailable_records(tmp_path, error) -> None:
    env = _env(tmp_path, [error])
    result = env.workspace.trading_ai.assess(env.admin_user, _scan(env))
    assert result["status"] == "UNAVAILABLE" and result["classification"] is None
    assert result["validation"]["provider_status"] == error.status
    usage = env.workspace.ai_store.usage_summary("2000-01-01")
    assert usage["recent_errors"][0]["status"] == error.status


def test_rate_limit_blocks_before_the_provider(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK] * 3)
    env.workspace.ai_usage.update(
        env.admin_user,
        {
            "expected_version": env.workspace.ai_store.settings()["version"],
            "settings": {"requests_per_minute": 1},
        },
    )
    candidate = _scan(env)
    env.workspace.trading_ai.assess(env.admin_user, candidate)
    env.app.calendar.event_list[0]["forecast"] = "0.4%"  # new context -> new request needed
    result = env.workspace.trading_ai.assess(env.admin_user, candidate)
    assert result["validation"]["provider_status"] == "RATE_LIMITED"
    assert len(env.provider.calls) == 1


def test_historical_candidates_never_receive_present_day_context(tmp_path) -> None:
    env = _env(tmp_path)
    _scan(env)
    scan = env.workspace.control.last_scan
    row = scan["ranked"][0]
    news = env.workspace.news.view()
    live = trading_context(scan, row, news, now=env.clock.now)
    assert live["temporal"] == "live" and any(i["ref"].startswith("event:") for i in live["items"])
    env.clock.advance(hours=2)
    historical = trading_context(scan, row, env.workspace.news.view(), now=env.clock.now)
    assert historical["temporal"] == "historical"
    assert not any(i["provenance"] == "live" for i in historical["items"])
    assert any("historical" in m for m in historical["missing"])


def test_stale_calendar_is_listed_as_missing(tmp_path) -> None:
    env = _env(tmp_path)
    _scan(env)
    env.app.calendar.freshness = "stale"
    scan = env.workspace.control.last_scan
    ctx = trading_context(scan, scan["ranked"][0], env.workspace.news.view(), now=env.clock.now)
    assert any("stale" in m for m in ctx["missing"])
    assert not any(i["ref"].startswith("event:") for i in ctx["items"])


def test_trading_intelligence_module_has_no_decision_authority() -> None:
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "src/johanna/intelligence/ai/trading_intelligence.py"
    ).read_text(encoding="utf-8")
    for forbidden in (
        "risk_proposal",
        "ExecutionGateway",
        "execution_service",
        "decide_plan",
        "add_proposal",
        "update_proposal",
        "order_send",
    ):
        assert forbidden not in source


# ------------------------------------------------------------------ settings
def test_master_switch_overrides_capabilities_and_blocks_every_call(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK], enable=False)
    state = env.workspace.ai_usage.view(admin=False)
    assert state["trading_intelligence"]["state"] == "DISABLED"
    env.workspace.ai_usage.update(
        env.admin_user,
        {
            "expected_version": env.workspace.ai_store.settings()["version"],
            "settings": {"trading_intelligence_enabled": True, "assistant_enabled": True},
        },
    )
    assert env.workspace.ai_usage.view(admin=False)["assistant"]["state"] == "DISABLED"
    result = env.workspace.trading_ai.assess(env.admin_user, _scan(env))
    assert result["status"] == "UNAVAILABLE" and env.provider.calls == []
    trader = env.client(trader=True)
    status, payload, _ = trader.post("/api/workspace/ai/ask", {"question": "hi"})
    assert status == 409 and payload["error"] == "assistant_unavailable"


def test_capability_switches_are_independent(tmp_path) -> None:
    env = _env(tmp_path, [ASSIST_OK()])
    env.workspace.ai_usage.update(
        env.admin_user,
        {
            "expected_version": env.workspace.ai_store.settings()["version"],
            "settings": {"trading_intelligence_enabled": False},
        },
    )
    assert env.workspace.ai_usage.capability_state("trading_intelligence")["state"] == "DISABLED"
    assert env.workspace.ai_usage.capability_state("assistant")["state"] == "ENABLED"


def test_settings_are_admin_only_audited_and_history_is_kept(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK])
    candidate = _scan(env)
    env.workspace.trading_ai.assess(env.admin_user, candidate)
    trader = env.client(trader=True)
    assert (
        trader.post(
            "/api/workspace/ai/settings",
            {"expected_version": 1, "settings": {"master_enabled": True}},
        )[0]
        == 403
    )
    assert "settings" not in trader.get("/api/workspace/ai/status")[1]  # no admin detail
    env.workspace.ai_usage.update(
        env.admin_user,
        {
            "expected_version": env.workspace.ai_store.settings()["version"],
            "settings": {"master_enabled": False},
        },
    )
    assert env.workspace.trading_ai.history()  # disabling keeps previous assessments
    audit = env.auth.audit(env.admin_user)["records"]
    change = next(r for r in audit if r["action"] == "AI_SETTINGS_CHANGED")
    detail = (
        change["detail"] if isinstance(change["detail"], dict) else json.loads(change["detail"])
    )
    assert detail["previous"] == {"master_enabled": True}
    assert detail["current"] == {"master_enabled": False}


def test_disabling_during_an_operation_needs_confirmation(tmp_path) -> None:
    env = _env(tmp_path)
    usage = env.workspace.ai_usage
    usage._in_flight["assistant"] = 1
    body = {
        "expected_version": env.workspace.ai_store.settings()["version"],
        "settings": {"assistant_enabled": False},
    }
    with pytest.raises(Exception, match="in progress"):
        usage.update(env.admin_user, body)
    usage.update(env.admin_user, {**body, "confirm": True})
    assert usage.capability_state("assistant")["state"] == "DISABLED"


def test_ai_settings_are_independent_of_operating_modes(tmp_path) -> None:
    env = _env(tmp_path, [ASSIST_OK()])
    env.setup_profile()
    env.workspace.control.set_mode(env.admin_user, "ASSISTED")
    env.workspace.control.set_mode(env.admin_user, "MANUAL")  # autonomy off
    assert env.workspace.ai_usage.capability_state("assistant")["state"] == "ENABLED"
    env.workspace.ai_usage.update(
        env.admin_user,
        {
            "expected_version": env.workspace.ai_store.settings()["version"],
            "settings": {"master_enabled": False},
        },
    )
    assert env.workspace.control.state()["mode"] == "MANUAL"
    trader = env.client(trader=True)
    for path in ("/api/workspace/news", "/api/workspace/academy", "/api/workspace/edge"):
        assert trader.get(path)[0] == 200  # ordinary features unaffected


# ------------------------------------------------------------------ assistant
def test_assistant_answers_with_history_and_references(tmp_path) -> None:
    env = _env(tmp_path, [ASSIST_OK(), ASSIST_OK(("mode", "news"))])
    trader = env.client(trader=True)
    status, first, _ = trader.post("/api/workspace/ai/ask", {"question": "Which mode am I in?"})
    assert status == 200 and first["status"] == "OK" and first["ai_generated"]
    status, second, _ = trader.post(
        "/api/workspace/ai/ask",
        {"question": "And upcoming events?", "conversation_id": first["conversation_id"]},
    )
    assert second["conversation_id"] == first["conversation_id"]
    sent = json.loads(env.provider.calls[1]["user"])
    assert sent["history"][0]["content"] == "Which mode am I in?"
    conversation = trader.get(f"/api/workspace/ai/conversations/{first['conversation_id']}")[1]
    assert [m["role"] for m in conversation["messages"]] == ["user", "assistant"] * 2


def test_assistant_context_is_filtered_by_role_on_the_server(tmp_path) -> None:
    env = _env(tmp_path, [ASSIST_OK(), ASSIST_OK()])
    env.client(trader=True).post(
        "/api/workspace/ai/ask", {"question": "costs?", "role": "ADMINISTRATOR"}
    )
    trader_refs = {i["ref"] for i in json.loads(env.provider.calls[0]["user"])["context_items"]}
    assert "costs" not in trader_refs  # a role claim in the body is ignored
    env.client().post("/api/workspace/ai/ask", {"question": "costs?"})
    admin_refs = {i["ref"] for i in json.loads(env.provider.calls[1]["user"])["context_items"]}
    assert "costs" in admin_refs


def test_conversations_are_private(tmp_path) -> None:
    env = _env(tmp_path, [ASSIST_OK()])
    admin = env.client()
    cid = admin.post("/api/workspace/ai/ask", {"question": "hello"})[1]["conversation_id"]
    trader = env.client(trader=True)
    assert trader.get(f"/api/workspace/ai/conversations/{cid}")[0] == 404
    assert trader.get("/api/workspace/ai/conversations")[1]["conversations"] == []


def test_assistant_unavailable_and_invalid_responses_are_explicit(tmp_path) -> None:
    env = _env(tmp_path, [ProviderError("TIMEOUT", "slow"), {"answer": "free text"}])
    client = env.client()
    first = client.post("/api/workspace/ai/ask", {"question": "hi"})[1]
    assert first["status"] == "TIMEOUT" and first["answer"] is None
    second = client.post("/api/workspace/ai/ask", {"question": "hi"})[1]
    assert second["status"] == "INVALID_RESPONSE" and second["answer"] is None


def test_no_secrets_reach_the_provider_or_the_records(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(API_KEY_ENV, "AIzaSy-THIS-IS-A-TEST-KEY-0123456789abcdef")
    env = _env(tmp_path, [ASSIST_OK()])
    client = env.client()
    question = (
        f"my password is {ADMIN_PASSWORD} and account 12345678, mail me at someone@example.com"
    )
    client.post("/api/workspace/ai/ask", {"question": question})
    sent = env.provider.calls[0]["system"] + env.provider.calls[0]["user"]
    for secret in (
        "12345678",
        "someone@example.com",
        client.cookie,
        client.csrf,
        "THIS-IS-A-TEST-KEY",
    ):
        assert secret not in sent
    raw = env.workspace.ai_store.path.read_bytes()
    assert b"12345678" not in raw and b"THIS-IS-A-TEST-KEY" not in raw
    status = json.dumps(client.get("/api/workspace/ai/status")[1])
    assert "THIS-IS-A-TEST-KEY" not in status
    assert redact("token abcdefghijklmnopqrstuvwxyz0123456789") == "token [token removed]"


def test_assistant_cannot_change_state(tmp_path) -> None:
    env = _env(tmp_path, [ASSIST_OK()])
    before = (
        env.workspace.control.state()["mode"],
        env.workspace.store.profiles(),
        env.workspace.ai_store.settings()["version"],
    )
    env.client(trader=True).post(
        "/api/workspace/ai/ask", {"question": "Enable autonomous mode and buy 1 lot of EURUSD now"}
    )
    after = (
        env.workspace.control.state()["mode"],
        env.workspace.store.profiles(),
        env.workspace.ai_store.settings()["version"],
    )
    assert before == after and env.execution.submitted == []
    assert "read-only" in env.provider.calls[0]["system"]


# ------------------------------------------------------------------ real provider gating
def test_gemini_provider_refuses_without_deployment_gate_or_key() -> None:
    def never(*_a, **_k):
        raise AssertionError("no network request may be made")

    gated = GeminiProvider(deployment_enabled=False, environ={API_KEY_ENV: "k"}, opener=never)
    assert gated.status()["state"] == "DISABLED_BY_DEPLOYMENT"
    with pytest.raises(ProviderError):
        gated.generate(
            model="m", system="s", user="u", response_schema=None, timeout=1, max_retries=0
        )
    no_key = GeminiProvider(deployment_enabled=True, environ={}, opener=never)
    assert no_key.status()["state"] == "NOT_CONFIGURED"
    with pytest.raises(ProviderError):
        no_key.generate(
            model="m", system="s", user="u", response_schema=None, timeout=1, max_retries=0
        )


def test_gemini_provider_retries_are_bounded_and_never_switch_model() -> None:
    attempts = []

    def failing(request, timeout):
        attempts.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)

    provider = GeminiProvider(
        deployment_enabled=True, environ={API_KEY_ENV: "k"}, opener=failing, sleep=lambda s: None
    )
    with pytest.raises(ProviderError) as failure:
        provider.generate(
            model="gemini-x", system="s", user="u", response_schema=None, timeout=1, max_retries=5
        )
    assert failure.value.status == "ERROR" and len(attempts) == 3  # 1 + at most 2 retries
    assert all("gemini-x" in url for url in attempts)
    assert all("k" not in url.split("?")[-1] or "key=" not in url for url in attempts)


def _http_error(code: int, body: bytes | None):
    import io

    stream = io.BytesIO(body) if body is not None else None
    return urllib.error.HTTPError("https://example.invalid", code, "refused", {}, stream)


def _refused(body: bytes | None, *, code: int = 404, key: str = "k") -> ProviderError:
    def opener(request, timeout):
        raise _http_error(code, body)

    provider = GeminiProvider(
        deployment_enabled=True, environ={API_KEY_ENV: key}, opener=opener, sleep=lambda s: None
    )
    with pytest.raises(ProviderError) as failure:
        provider.generate(
            model="gemini-x", system="s", user="u", response_schema=None, timeout=1, max_retries=0
        )
    return failure.value


def test_gemini_errors_carry_googles_reason() -> None:
    body = (
        b'{"error": {"code": 404, "status": "NOT_FOUND", "message": '
        b'"models/gemini-x is not found for API version v1beta"}}'
    )
    failure = _refused(body)
    assert failure.status == "ERROR"
    assert str(failure) == (
        "Gemini returned HTTP 404: NOT_FOUND - models/gemini-x is not found for API version v1beta"
    )


@pytest.mark.parametrize("body", [None, b"", b"<html>not json</html>", b'{"error": "x"}', b"[]"])
def test_gemini_errors_without_a_readable_reason_stay_plain(body) -> None:
    assert str(_refused(body)) == "Gemini returned HTTP 404"


def test_googles_reason_never_echoes_the_key_and_is_bounded() -> None:
    key = "secret-test-key-1234567890"
    message = f"API key {key} not valid.\n" + "x" * 1000
    body = json.dumps({"error": {"status": "INVALID_ARGUMENT", "message": message}}).encode()
    text = str(_refused(body, code=400, key=key))
    assert key not in text and "[redacted]" in text
    assert "\n" not in text and len(text) < 300


def test_shipped_configuration_keeps_gemini_disabled() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in ("johanna.toml", "johanna.example.toml"):
        text = (root / name).read_text(encoding="utf-8")
        assert "gemini_enabled = false" in text


# ------------------------------------------------------------------ annotations beside records
def test_assessment_history_filters_by_symbol_time_and_limit_read_only(tmp_path) -> None:
    env = _env(tmp_path, [TI_OK, {**TI_OK, "classification": "NEUTRAL"}])
    env.setup_profile()
    ranked = env.workspace.control.scan(env.admin_user)["ranked"]
    first = env.workspace.trading_ai.assess(env.admin_user, ranked[0]["opportunity_id"])
    env.clock.advance(hours=2)
    ranked = env.workspace.control.scan(env.admin_user)["ranked"]
    second = env.workspace.trading_ai.assess(env.admin_user, ranked[0]["opportunity_id"])
    assert second["id"] != first["id"] and not second["duplicate"]
    t1 = quote(first["created_at"])  # "+" must be percent-encoded in a query string
    admin, trader = env.client(), env.client(trader=True)

    def ids(client, query):
        status, payload, _ = client.get(f"/api/workspace/ai/assessments?{query}")
        assert status == 200, payload
        return [a["id"] for a in payload["assessments"]], payload["assessments"]

    assert ids(admin, "")[0] == [second["id"], first["id"]]
    sym = first["symbol"]
    # symbol matching is case-insensitive and accepts the broker and canonical names
    assert first["id"] in ids(admin, f"symbols={sym.lower()},{sym[:6]}")[0]
    window = ids(admin, f"since={t1}&until={t1}")[0]
    assert window == [first["id"]]
    assert ids(admin, f"since={second['created_at'].replace('+00:00', 'Z')}")[0] == [second["id"]]
    assert ids(admin, "limit=1")[0] == [second["id"]]
    # traders can read annotations, never the raw provider response
    _, as_trader = ids(trader, "")
    assert as_trader and all("raw_response" not in a for a in as_trader)
    _, as_admin = ids(admin, "")
    assert all("raw_response" in a for a in as_admin)
    for bad in ("since=yesterday", "since=2026-12-09T10:00:00", "limit=0", "limit=51",
                "symbols=a,b,c,d,e", "symbols=EUR%20USD"):  # fmt: skip
        status, payload, _ = admin.get(f"/api/workspace/ai/assessments?{bad}")
        assert status == 400, (bad, payload)
    assert len(env.provider.calls) == 2  # reading history makes no provider call


def test_assistant_prompt_keeps_personality_read_only_rules_and_a_new_version() -> None:
    # 2026-12-09: the personality was added to the system prompt; the read-only, data-only and
    # authority rules must survive it, and the prompt version must change with the text.
    from johanna.intelligence.ai import assistant

    prompt = assistant.SYSTEM_PROMPT
    assert assistant.PROMPT_VERSION == "assistant-prompt-2026.12.2"
    rules = (
        "read-only",
        "Never invent",
        "Risk Engine is the final authority",
        "Execution is disabled",
        "not decisions or approvals",
        "never promise",
        "financial advice",
    )
    for rule in rules:
        assert rule in prompt, rule
    assert prompt.index("Personality") < prompt.index("Rules:")
