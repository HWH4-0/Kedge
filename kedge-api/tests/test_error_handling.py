import concurrent.futures
import json
import os
import sys
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from groq import APITimeoutError, AuthenticationError, BadRequestError, RateLimitError

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

import main  # noqa: E402


@pytest.fixture(autouse=True)
def reset_caches():
    with main._bank_init_lock:
        main._initialized_banks.clear()
    with main._baseline_cache_lock:
        main._baseline_cache.clear()
    main._invalidate_memory_verdict_cache()
    yield
    with main._bank_init_lock:
        main._initialized_banks.clear()
    with main._baseline_cache_lock:
        main._baseline_cache.clear()
    main._invalidate_memory_verdict_cache()


def _mock_httpx_response(status_code: int, headers=None) -> httpx.Response:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, headers=headers or {}, request=request)


def _ok_completion(payload: dict):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))]
    )


def test_empty_diff_returns_400_json_with_cors_headers():
    client = TestClient(main.app)
    res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"diff_text": "   \n  ", "use_memory": False},
    )
    assert res.status_code == 400
    assert res.json()["detail"] == "Diff text cannot be empty."
    assert res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")


def test_missing_diff_field_returns_422_validation_error():
    client = TestClient(main.app)
    res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"use_memory": False},
    )
    assert res.status_code == 422


def test_missing_groq_key_returns_json_error_with_cors(monkeypatch):
    monkeypatch.setattr(main, "GROQ_API_KEY", "")
    client = TestClient(main.app)
    res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"diff_text": "diff --git a/app.py b/app.py\n+x = 1", "use_memory": False},
    )
    assert res.status_code == 500
    assert "GROQ_API_KEY not configured" in res.json()["detail"]
    assert res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")


def test_temporary_rpm_rate_limit_retries_with_backoff_and_succeeds(monkeypatch):
    calls = 0
    sleeps = []

    class TransientRateLimitGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise RateLimitError(
                    "Rate limit reached for model openai/gpt-oss-120b on requests per minute (RPM): Limit 10, Used 10. Please try again in 1.2s.",
                    response=_mock_httpx_response(429, headers={"retry-after": "1.2"}),
                    body={"error": {"message": "Rate limit reached on requests per minute (RPM)."}},
                )
            return _ok_completion(
                {
                    "risk_level": "LOW",
                    "risk_score": 12,
                    "headline": "Safe change",
                    "explanation": "Recovered after bounded RPM retry.",
                    "blast_radius": [],
                    "checklist": ["Run tests"],
                    "cited_incidents": [],
                }
            )

    monkeypatch.setattr(main, "get_groq", lambda: TransientRateLimitGroq())
    monkeypatch.setattr(main.time, "sleep", lambda s: sleeps.append(s))

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": "+rpm_test = 1", "use_memory": False})
    assert res.status_code == 200
    assert res.json()["risk_score"] == 12
    assert calls == 3
    assert sleeps == [1.2, 1.5]


def test_daily_quota_exhaustion_does_not_retry_and_returns_clear_429(monkeypatch):
    calls = 0
    sleeps = []

    class DailyQuotaGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            nonlocal calls
            calls += 1
            raise RateLimitError(
                "Rate limit reached for model `openai/gpt-oss-120b` in organization on requests per day (RPD): Limit 100, Used 100, Requested 1. Key gsk_secret123",
                response=_mock_httpx_response(429, headers={"retry-after": "3600"}),
                body={"error": {"message": "requests per day (RPD) limit reached"}},
            )

    monkeypatch.setattr(main, "get_groq", lambda: DailyQuotaGroq())
    monkeypatch.setattr(main.time, "sleep", lambda s: sleeps.append(s))

    client = TestClient(main.app)
    res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"diff_text": "+rpd_test = 1", "use_memory": False},
    )
    assert res.status_code == 429
    assert calls == 1
    assert sleeps == []
    assert res.headers.get("retry-after") == "3600"
    assert res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")
    detail = res.json()["detail"]
    assert "daily quota exhausted" in detail.lower()
    assert "rpd" in detail.lower()
    assert "gsk_" not in detail


def test_large_retry_after_skips_long_sleep_and_returns_429(monkeypatch):
    calls = 0
    sleeps = []

    class LongWaitRateLimitGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            nonlocal calls
            calls += 1
            raise RateLimitError(
                "Rate limit reached on requests per minute (RPM). Please try again in 30s.",
                response=_mock_httpx_response(429, headers={"retry-after": "30"}),
                body={"error": {"message": "requests per minute (RPM)"}},
            )

    monkeypatch.setattr(main, "get_groq", lambda: LongWaitRateLimitGroq())
    monkeypatch.setattr(main.time, "sleep", lambda s: sleeps.append(s))

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": "+wait_test = 1", "use_memory": False})
    assert res.status_code == 429
    assert calls == 1
    assert sleeps == []
    assert res.headers.get("retry-after") == "30"


def test_groq_rate_limit_concurrent_singleflight_shares_failure(monkeypatch):
    call_count = 0

    class ConcurrentRateLimitedGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            nonlocal call_count
            call_count += 1
            import time as _time

            _time.sleep(0.05)
            raise RateLimitError(
                "Rate limit reached on requests per day (RPD): Limit 100, Used 100 for key gsk_testsecret123456",
                response=_mock_httpx_response(429),
                body={"error": {"message": "Rate limit exceeded"}},
            )

    monkeypatch.setattr(main, "get_groq", lambda: ConcurrentRateLimitedGroq())
    client = TestClient(main.app)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            client.post,
            "/api/analyze",
            headers={"Origin": "https://kedge-ai.vercel.app"},
            json={"diff_text": "diff --git a/a.py b/a.py\n+a = 1", "use_memory": False},
        )
        f2 = pool.submit(
            client.post,
            "/api/analyze",
            headers={"Origin": "https://kedge-ai.vercel.app"},
            json={"diff_text": "diff --git a/a.py b/a.py\n+a = 1", "use_memory": True},
        )
        r1 = f1.result()
        r2 = f2.result()

    assert call_count == 1
    for res in (r1, r2):
        assert res.status_code == 429
        detail = res.json()["detail"]
        assert "daily quota exhausted" in detail.lower()
        assert "gsk_" not in detail
        assert res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")


def test_single_memory_request_includes_stateless_and_caches_equivalent_runs(monkeypatch):
    calls = []

    class FakeHindsightWithMatch:
        def recall(self, bank_id: str, query: str):
            return SimpleNamespace(
                results=[
                    SimpleNamespace(
                        id="uuid-1",
                        text="[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py caused 502 outage.",
                        entities=["backend/auth.py", "WEBHOOK_SECRET"],
                        scores=SimpleNamespace(final=0.92, reranker=0.95, semantic=0.90, keyword=0.90),
                        metadata=None,
                    )
                ]
            )

        def reflect(self, bank_id: str, query: str, context=None, budget: str = "low"):
            return SimpleNamespace(text="Recurring missing WEBHOOK_SECRET check in backend/auth.py.")

        def retain(self, bank_id: str, content: str, metadata=None, **kwargs):
            return SimpleNamespace(success=True)

        def get_bank_config(self, bank_id: str):
            return {"bank_id": bank_id}

        def close(self):
            pass

    class TrackingGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            calls.append(kwargs)
            is_memory_call = len(calls) % 2 == 0
            if is_memory_call:
                return _ok_completion(
                    {
                        "risk_level": "HIGH",
                        "risk_score": 82,
                        "headline": "Missing WEBHOOK_SECRET risk",
                        "explanation": "Matches inc-01.",
                        "blast_radius": ["Render Workers"],
                        "checklist": ["Verify WEBHOOK_SECRET"],
                        "cited_incidents": [
                            {"id": "inc-01", "date": "14 days ago", "title": "Webhook 502", "match_reason": "auth.py"}
                        ],
                    }
                )
            return _ok_completion(
                {
                    "risk_level": "LOW",
                    "risk_score": 18,
                    "headline": "Stateless auth check",
                    "explanation": "Baseline env lookup.",
                    "blast_radius": [],
                    "checklist": ["Run unit tests"],
                    "cited_incidents": [],
                }
            )

    monkeypatch.setattr(main, "get_hindsight", lambda: FakeHindsightWithMatch())
    monkeypatch.setattr(main, "get_groq", lambda: TrackingGroq())

    client = TestClient(main.app)
    diff = "diff --git a/backend/auth.py b/backend/auth.py\n+secret = os.environ['WEBHOOK_SECRET']"
    r1 = client.post("/api/analyze", json={"diff_text": diff, "use_memory": True})
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["risk_score"] == 82
    assert body1["stateless_assessment"]["risk_score"] == 18
    assert body1["stateless_assessment"]["inspector"]["hindsight_status"] == "disabled"
    assert len(calls) == 2
    assert calls[0]["max_completion_tokens"] == main.MAX_COMPLETION_TOKENS_ANALYZE
    assert calls[0]["reasoning_effort"] == "low"

    # Identical request hits baseline + memory caches -> 0 extra Groq calls
    r2 = client.post("/api/analyze", json={"diff_text": diff, "use_memory": True})
    assert r2.status_code == 200
    assert r2.json()["risk_score"] == 82
    assert len(calls) == 2

    # Logging a new incident invalidates memory verdict cache (baseline stays cached -> only 1 new Groq call)
    log_res = client.post(
        "/api/incidents",
        json={
            "title": "New auth failure",
            "error_log": "KeyError",
            "diff_summary": "auth.py",
            "fix": "Validate env",
        },
    )
    assert log_res.status_code == 200
    r3 = client.post("/api/analyze", json={"diff_text": diff, "use_memory": True})
    assert r3.status_code == 200
    assert len(calls) == 3


def test_non_gpt_oss_model_omits_reasoning_effort(monkeypatch):
    captured = []

    class CaptureModelGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            captured.append(kwargs)
            return _ok_completion(
                {
                    "risk_level": "LOW",
                    "risk_score": 10,
                    "headline": "Safe",
                    "explanation": "Clean.",
                    "blast_radius": [],
                    "checklist": ["Run tests"],
                    "cited_incidents": [],
                }
            )

    monkeypatch.setattr(main, "GROQ_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(main, "get_groq", lambda: CaptureModelGroq())

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": "+x = 1", "use_memory": False})
    assert res.status_code == 200
    assert captured[0]["model"] == "llama-3.3-70b-versatile"
    assert "reasoning_effort" not in captured[0]


def test_groq_auth_and_timeout_errors_return_structured_http_with_cors(monkeypatch):
    class AuthFailGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            raise AuthenticationError(
                "Invalid API Key gsk_secret_token_999",
                response=_mock_httpx_response(401),
                body={"error": {"message": "Invalid API key"}},
            )

    monkeypatch.setattr(main, "get_groq", lambda: AuthFailGroq())
    client = TestClient(main.app)
    auth_res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"diff_text": "+x = 1", "use_memory": False},
    )
    assert auth_res.status_code == 502
    assert "authentication failed" in auth_res.json()["detail"].lower()
    assert "gsk_" not in auth_res.json()["detail"]
    assert auth_res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")

    class TimeoutGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
            raise APITimeoutError(request=request)

    monkeypatch.setattr(main, "get_groq", lambda: TimeoutGroq())
    timeout_res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"diff_text": "+y = 2", "use_memory": False},
    )
    assert timeout_res.status_code == 504
    assert "timed out" in timeout_res.json()["detail"].lower()
    assert timeout_res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")


def test_groq_json_validate_failed_retries_without_response_format(monkeypatch):
    calls = []

    class JsonFallbackGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            calls.append(kwargs)
            if "response_format" in kwargs:
                raise BadRequestError(
                    "json_validate_failed: Failed to generate JSON",
                    response=_mock_httpx_response(400),
                    body={"error": {"code": "json_validate_failed"}},
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="```json\n"
                            + json.dumps(
                                {
                                    "risk_level": "LOW",
                                    "risk_score": 10,
                                    "headline": "Safe change",
                                    "explanation": "Recovered JSON without response_format.",
                                    "blast_radius": [],
                                    "checklist": ["Run tests"],
                                    "cited_incidents": [],
                                }
                            )
                            + "\n```"
                        )
                    )
                ]
            )

    monkeypatch.setattr(main, "get_groq", lambda: JsonFallbackGroq())
    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": "+z = 3", "use_memory": False})
    assert res.status_code == 200
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]
    assert res.json()["risk_score"] == 10


def test_unhandled_exception_returns_json_500_with_cors(monkeypatch):
    def explode(_diff_text: str):
        raise RuntimeError("boom secret_trace_internal")

    monkeypatch.setattr(main, "extract_diff_context", explode)
    client = TestClient(main.app, raise_server_exceptions=False)
    res = client.post(
        "/api/analyze",
        headers={"Origin": "https://kedge-ai.vercel.app"},
        json={"diff_text": "+crash = 1", "use_memory": False},
    )
    assert res.status_code == 500
    assert res.json()["detail"] == "Internal server error while processing request."
    assert "secret_trace_internal" not in res.text
    assert res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")


def test_fetch_pr_validation_and_error_handling(monkeypatch):
    client = TestClient(main.app)

    bad_url = client.post("/api/fetch-pr", json={"pr_url": "https://example.com/not-a-pr"})
    assert bad_url.status_code == 400
    assert "valid public github pr url" in bad_url.json()["detail"].lower()

    monkeypatch.setattr(
        main.httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(
            404, request=httpx.Request("GET", "https://github.com/o/r/pull/1.diff")
        ),
    )
    not_found = client.post("/api/fetch-pr", json={"pr_url": "https://github.com/o/r/pull/1"})
    assert not_found.status_code == 400
    assert "http 404" in not_found.json()["detail"].lower()

    def net_err(*args, **kwargs):
        raise httpx.ConnectError(
            "DNS failed", request=httpx.Request("GET", "https://github.com/o/r/pull/1.diff")
        )

    monkeypatch.setattr(main.httpx, "get", net_err)
    conn_fail = client.post("/api/fetch-pr", json={"pr_url": "https://github.com/o/r/pull/1"})
    assert conn_fail.status_code == 502
    assert "github fetch error" in conn_fail.json()["detail"].lower()


def test_out_of_range_scores_clamped_and_aligned():
    low = main._normalize_verdict({"risk_score": -40, "risk_level": "CRITICAL"})
    assert low["risk_score"] == 0
    assert low["risk_level"] == "LOW"

    high = main._normalize_verdict({"risk_score": 250, "risk_level": "LOW"})
    assert high["risk_score"] == 100
    assert high["risk_level"] == "CRITICAL"

    nan_verdict = main._normalize_verdict({"risk_score": float("nan"), "risk_level": "CRITICAL"})
    assert nan_verdict["risk_score"] == 20
    assert nan_verdict["risk_level"] == "LOW"
