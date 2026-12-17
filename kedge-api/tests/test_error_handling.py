import concurrent.futures
import json
import os
import sys
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient
from groq import APITimeoutError, AuthenticationError, BadRequestError, RateLimitError

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

import main  # noqa: E402


def _mock_httpx_response(status_code: int) -> httpx.Response:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, request=request)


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


def test_groq_rate_limit_returns_429_json_with_cors_and_singleflight_blocks_duplicate(monkeypatch):
    call_count = 0

    class RateLimitedGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            nonlocal call_count
            call_count += 1
            import time

            time.sleep(0.05)
            raise RateLimitError(
                "Rate limit exceeded for key gsk_testsecret123456",
                response=_mock_httpx_response(429),
                body={"error": {"message": "Rate limit exceeded"}},
            )

    monkeypatch.setattr(main, "get_groq", lambda: RateLimitedGroq())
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
        assert "rate limit" in detail.lower()
        assert "gsk_" not in detail
        assert res.headers.get("access-control-allow-origin") in ("*", "https://kedge-ai.vercel.app")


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
