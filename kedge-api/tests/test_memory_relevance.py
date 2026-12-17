import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hindsight_client_api.exceptions import NotFoundException, UnauthorizedException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: E402


WEBHOOK_AUTH_DIFF = """diff --git a/backend/auth.py b/backend/auth.py
index 8f31a2c..b91d4e1 100644
--- a/backend/auth.py
+++ b/backend/auth.py
@@ -42,8 +42,14 @@ async def handle_webhook(request: Request):
     payload = await request.body()
-    # TODO: enforce strict signature check
-    event = json.loads(payload)
+    sig = request.headers.get("X-Webhook-Signature")
+    secret = os.environ["WEBHOOK_SECRET"]
+    if not verify_hmac(payload, sig, secret):
+        raise HTTPException(status_code=401, detail="Invalid signature")
+    event = json.loads(payload)
     return {"received": True, "type": event.get("type")}"""

ZOHO_DNS_DIFF = """diff --git a/infra/dns.tf b/infra/dns.tf
index 2190c1a..77a4b90 100644
--- a/infra/dns.tf
+++ b/infra/dns.tf
@@ -18,6 +18,12 @@ resource "cloudflare_record" "spf_root" {
   zone_id = var.cloudflare_zone_id
   name    = "@"
   type    = "TXT"
-  value   = "v=spf1 include:zoho.com ~all"
+  value   = "v=spf1 include:mailgun.org ~all"
   ttl     = 300
 }"""

VERCEL_EDGE_DIFF = """diff --git a/vercel.json b/vercel.json
index 441a82e..991c3f0 100644
--- a/vercel.json
+++ b/vercel.json
@@ -2,6 +2,9 @@
   "functions": {
     "src/app/api/export/route.ts": {
-      "maxDuration": 60
+      "runtime": "edge",
+      "memory": 128
     }
   }
 }"""

FASTAPI_PR_16972_DIFF = """diff --git a/fastapi/encoders.py b/fastapi/encoders.py
index e578768dac5b3..2e95764c0170f 100644
--- a/fastapi/encoders.py
+++ b/fastapi/encoders.py
@@ -83,6 +83,8 @@ def decimal_encoder(dec_value: Decimal) -> int | float:
 
 ENCODERS_BY_TYPE: dict[type[Any], Callable[[Any], Any]] = {
     bytes: lambda o: o.decode(),
+    bytearray: lambda o: bytes(o).decode(),
+    memoryview: lambda o: bytes(o).decode(),
     Color: str,
     PyExtraColor: str,
     datetime.date: isoformat,
diff --git a/tests/test_jsonable_encoder.py b/tests/test_jsonable_encoder.py
index efb07c03148bc..5936d192527d4 100644
--- a/tests/test_jsonable_encoder.py
+++ b/tests/test_jsonable_encoder.py
@@ -84,6 +84,11 @@ def test_encode_dict():
     }
 
 
+@pytest.mark.parametrize("value", [b"foo", bytearray(b"foo"), memoryview(b"foo")])
+def test_encode_bytes_like(value):
+    assert jsonable_encoder(value) == "foo"
+"""


class FakeHttpResp:
    def __init__(self, status: int, reason: str, body: str):
        self.status = status
        self.reason = reason
        self.data = body.encode("utf-8")

    def getheaders(self):
        return {}


class FakeHindsight:
    def __init__(self, recall_results=None, bank_exists=True, fail_auth=False):
        self._base_url = "https://api.hindsight.vectorize.io"
        self.bank_exists = bank_exists
        self.fail_auth = fail_auth
        self.recall_results = recall_results if recall_results is not None else []
        self.retained = []
        self.recall_queries = []
        self.reflect_calls = []
        self.create_bank_calls = []
        self.closed = False

    def get_bank_config(self, bank_id: str):
        if self.fail_auth:
            raise UnauthorizedException(
                http_resp=FakeHttpResp(401, "Unauthorized", '{"detail":"Invalid API key"}'),
                body='{"detail":"Invalid API key"}',
            )
        if not self.bank_exists:
            body = f'{{"detail":"Bank \'{bank_id}\' not found"}}'
            raise NotFoundException(http_resp=FakeHttpResp(404, "Not Found", body), body=body)
        return {"bank_id": bank_id}

    def create_bank(self, bank_id: str, **kwargs):
        self.create_bank_calls.append(bank_id)
        self.bank_exists = True
        return SimpleNamespace(bank_id=bank_id)

    def list_memories(self, bank_id: str, limit: int = 15):
        if not self.bank_exists:
            body = f'{{"detail":"Bank \'{bank_id}\' not found"}}'
            raise NotFoundException(http_resp=FakeHttpResp(404, "Not Found", body), body=body)
        return SimpleNamespace(total=len(self.retained), items=self.retained[:limit])

    def retain(self, bank_id: str, content: str, metadata=None, **kwargs):
        self.bank_exists = True
        self.retained.append(
            SimpleNamespace(
                id=f"mem-{len(self.retained) + 1}",
                text=content,
                var_date="2026-12-17",
                entities=",".join((metadata or {}).keys()) or "incident",
                metadata=metadata,
            )
        )
        return SimpleNamespace(success=True)

    def recall(self, bank_id: str, query: str):
        self.recall_queries.append(query)
        return SimpleNamespace(results=self.recall_results)

    def reflect(self, bank_id: str, query: str, context=None, budget: str = "low"):
        self.reflect_calls.append({"query": query, "context": context, "budget": budget})
        return SimpleNamespace(text="Direct incident pattern confirmed for matched configuration files.")

    def close(self):
        self.closed = True


class RecordingGroq:
    def __init__(self, response_payload: dict):
        self.response_payload = response_payload
        self.prompts = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.prompts.append(kwargs["messages"])
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(self.response_payload))
                )
            ]
        )


def make_recall_item(id_: str, text: str, entities=None, scores=None, metadata=None):
    score_obj = SimpleNamespace(**scores) if isinstance(scores, dict) else None
    return SimpleNamespace(
        id=id_,
        text=text,
        entities=entities or [],
        scores=score_obj,
        metadata=metadata,
    )


@pytest.fixture(autouse=True)
def reset_bank_cache():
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
    with main._baseline_cache_lock:
        main._baseline_cache.clear()


def test_extract_signals_handles_vercel_json_without_truncating():
    ctx = main.extract_diff_context(VERCEL_EDGE_DIFF)
    assert "vercel.json" in ctx["files"]
    assert "vercel.js" not in ctx["files"]
    assert "route.ts" in ctx["files"]
    assert "api/export" in ctx["strong_anchors"]
    assert "serverless_edge" in ctx["domains"]


def test_webhook_auth_pr_recalls_direct_env_incident(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-1",
            "[Incident inc-01 | 14 days ago] Title: Render 502 Outage on /webhook | "
            "Diff: Added strict os.environ['WEBHOOK_SECRET'] HMAC check in backend/auth.py | "
            "Error: KeyError: 'WEBHOOK_SECRET'",
            entities=["backend/auth.py", "WEBHOOK_SECRET"],
            scores={"final": 0.91, "reranker": 0.94, "semantic": 0.85, "keyword": 0.88},
        ),
        make_recall_item(
            "uuid-2",
            "Incident inc-01 occurred involving a 502 outage on /webhook due to missing WEBHOOK_SECRET in backend/auth.py.",
            scores={"final": 0.89, "reranker": 0.90, "semantic": 0.84, "keyword": 0.86},
        ),
        make_recall_item(
            "uuid-3",
            "Incident inc-02 occurred due to SPF TXT record collision in infra/dns.tf.",
            scores={"final": 0.12, "reranker": 0.04, "semantic": 0.15, "keyword": None},
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "CRITICAL",
            "risk_score": 90,
            "headline": "Missing WEBHOOK_SECRET check risks Render 502 outage",
            "explanation": "Direct match to inc-01 in backend/auth.py.",
            "blast_radius": ["Render Workers", "/webhook"],
            "checklist": ["Provision WEBHOOK_SECRET in Render"],
            "cited_incidents": [
                {"id": "inc-01", "date": "14 days ago", "title": "Render 502 Outage", "match_reason": "auth.py + WEBHOOK_SECRET"},
                {"id": "inc-99", "date": "now", "title": "Hallucinated", "match_reason": "fake"},
            ],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["risk_level"] == "CRITICAL"
    assert [c["id"] for c in data["cited_incidents"]] == ["inc-01"]
    assert data["inspector"]["total_retrieved"] == 3
    assert data["inspector"]["relevant_count"] == 2
    assert data["inspector"]["direct_count"] == 2
    assert data["inspector"]["excluded_count"] == 1
    assert data["inspector"]["supporting_incident_ids"] == ["inc-01"]
    assert len(fake_hs.reflect_calls) == 1
    assert data["inspector"]["recalled_memories"][0]["score"] == 0.94
    assert data["inspector"]["recalled_memories"][2]["relevance"] == "unrelated"
    assert data["inspector"]["recalled_memories"][2]["included_in_analysis"] is False


def test_zoho_dns_pr_recalls_spf_incident(monkeypatch):
    ctx = main.extract_diff_context(ZOHO_DNS_DIFF)
    assert "cache_oom" not in ctx["domains"]
    candidates = [
        make_recall_item(
            "uuid-dns",
            "[Incident inc-02 | 21 days ago] Title: Zoho Mail Delivery Drop (SPF TXT Collision) | "
            "Diff: Replaced root TXT record in infra/dns.tf with Mailgun SPF only",
            entities=["infra/dns.tf", "TXT", "zoho.com"],
            scores={"final": 0.88, "reranker": 0.92, "semantic": 0.82, "keyword": 0.85},
        ),
        make_recall_item(
            "uuid-redis",
            "[Incident inc-08 | 29 days ago] Redis OOM Crash From Unbounded Cache Keys | Fix: Set explicit ex=3600 TTL",
            entities=["Redis", "TTL"],
            scores={"final": 0.25, "reranker": 0.05, "semantic": 0.15, "keyword": None},
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "HIGH",
            "risk_score": 85,
            "headline": "Root TXT overwrite drops Zoho SPF authorization",
            "explanation": "Matches inc-02 in infra/dns.tf.",
            "blast_radius": ["Zoho Mail"],
            "checklist": ["Merge SPF mechanisms into one TXT record"],
            "cited_incidents": [{"id": "inc-02", "date": "21 days ago", "title": "Zoho Mail Drop", "match_reason": "dns.tf + SPF"}],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": ZOHO_DNS_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()
    assert data["inspector"]["direct_count"] == 1
    assert data["inspector"]["supporting_incident_ids"] == ["inc-02"]
    assert [c["id"] for c in data["cited_incidents"]] == ["inc-02"]


def test_vercel_edge_pr_recalls_edge_incident(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-edge",
            "[Incident inc-03 | 9 days ago] Title: Vercel Edge Runtime 25s Timeout & Node Crypto Crash | "
            "Diff: Switched src/app/api/export/route.ts runtime to edge in vercel.json",
            entities=["vercel.json", "api/export"],
            scores={"final": 0.87, "reranker": 0.91, "semantic": 0.81, "keyword": 0.84},
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "HIGH",
            "risk_score": 85,
            "headline": "Edge runtime for /api/export previously caused 504 timeouts",
            "explanation": "Matches inc-03 in vercel.json.",
            "blast_radius": ["/api/export"],
            "checklist": ["Keep /api/export on Node.js runtime"],
            "cited_incidents": [{"id": "inc-03", "date": "9 days ago", "title": "Vercel Edge Timeout", "match_reason": "vercel.json + edge"}],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": VERCEL_EDGE_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()
    assert data["inspector"]["direct_count"] == 1
    assert data["inspector"]["supporting_incident_ids"] == ["inc-03"]
    assert [c["id"] for c in data["cited_incidents"]] == ["inc-03"]


def test_fastapi_pr_16972_excludes_unrelated_edge_memories_and_skips_reflect(monkeypatch):
    unrelated_candidates = [
        make_recall_item(
            f"uuid-edge-{i}",
            "Incident inc-03 involved a 504 GATEWAY_TIMEOUT and ReferenceError: fs is not defined when using Vercel Edge Runtime for /api/export.",
            entities=["vercel.json", "/api/export"],
            scores={"final": 0.35 - i * 0.02, "reranker": 0.08, "semantic": 0.24, "keyword": None},
        )
        for i in range(5)
    ]
    fake_hs = FakeHindsight(recall_results=unrelated_candidates)
    # Simulate an LLM trying to cite inc-03 anyway; backend grounding must strip it
    fake_groq = RecordingGroq(
        {
            "risk_level": "LOW",
            "risk_score": 10,
            "headline": "Adding bytearray and memoryview support to jsonable_encoder is low risk",
            "explanation": "No relevant historical incidents matching fastapi/encoders.py were retrieved from memory.",
            "blast_radius": [],
            "checklist": ["Run parameterized encoder tests"],
            "cited_incidents": [{"id": "inc-03", "date": "9 days ago", "title": "Wrong", "match_reason": "bad"}],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["risk_level"] == "LOW"
    assert data["risk_score"] == 10
    assert data["cited_incidents"] == []
    assert data["pattern_insight"] == ""
    assert len(fake_hs.reflect_calls) == 0
    assert data["inspector"]["total_retrieved"] == 5
    assert data["inspector"]["relevant_count"] == 0
    assert data["inspector"]["memories_matched"] == 0
    assert data["inspector"]["excluded_count"] == 5
    assert data["inspector"]["supporting_incident_ids"] == []
    assert data["inspector"]["raw_memories"] == []
    assert all(m["relevance"] == "unrelated" and not m["included_in_analysis"] for m in data["inspector"]["recalled_memories"])
    assert len(fake_groq.prompts) == 1
    assert data["memory_impact"]["has_impact"] is False
    assert data["memory_impact"]["impact_label"] == "No impact"
    assert data["memory_impact"]["assessment_change"] == "Score unchanged (10/100)"
    assert data["memory_impact"]["score_delta"] == 0


def test_indirect_domain_match_distinguished_from_direct(monkeypatch):
    diff = """diff --git a/payments/billing.py b/payments/billing.py
+++ b/payments/billing.py
+stripe_key = os.environ["STRIPE_API_KEY"]
"""
    candidates = [
        make_recall_item(
            "uuid-1",
            "[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py because env var was missing.",
            scores={"final": 0.62, "reranker": 0.48, "semantic": 0.55, "keyword": None},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "MEDIUM",
            "risk_score": 55,
            "headline": "Strict os.environ lookup shares past missing-secret pattern",
            "explanation": "Indirect pattern from inc-01 regarding unvalidated env vars.",
            "blast_radius": ["Billing Service"],
            "checklist": ["Confirm STRIPE_API_KEY in deployment env"],
            "cited_incidents": [{"id": "inc-01", "date": "14 days ago", "title": "Env var outage", "match_reason": "Shared env_secrets pattern"}],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": diff, "use_memory": True})
    assert res.status_code == 200
    data = res.json()
    assert data["inspector"]["direct_count"] == 0
    assert data["inspector"]["indirect_count"] == 1
    assert data["inspector"]["recalled_memories"][0]["relevance"] == "indirect"
    assert len(fake_hs.reflect_calls) == 1


def test_empty_memory_results_and_no_invented_scores(monkeypatch):
    fake_hs = FakeHindsight(recall_results=[])
    fake_groq = RecordingGroq(
        {
            "risk_level": "LOW",
            "risk_score": 15,
            "headline": "Clean change",
            "explanation": "No relevant historical incidents were retrieved from memory.",
            "blast_radius": [],
            "checklist": ["Run unit tests"],
            "cited_incidents": [],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()
    assert data["inspector"]["total_retrieved"] == 0
    assert data["inspector"]["relevant_count"] == 0
    assert data["inspector"]["recalled_memories"] == []
    assert len(fake_hs.reflect_calls) == 0


def test_none_scores_are_never_fabricated(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-no-score",
            "[Incident inc-01] KeyError: 'WEBHOOK_SECRET' in backend/auth.py",
            scores=None,
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "HIGH",
            "risk_score": 80,
            "headline": "Matches inc-01",
            "explanation": "Matches inc-01.",
            "blast_radius": ["Auth"],
            "checklist": ["Set WEBHOOK_SECRET"],
            "cited_incidents": [{"id": "inc-01", "date": "14d", "title": "Auth", "match_reason": "auth.py"}],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True})
    assert res.status_code == 200
    mem = res.json()["inspector"]["recalled_memories"][0]
    assert mem["score"] is None
    assert mem["scores"] is None


def test_stateless_analysis_skips_hindsight(monkeypatch):
    fake_hs = FakeHindsight(recall_results=[])
    fake_groq = RecordingGroq(
        {
            "risk_level": "LOW",
            "risk_score": 12,
            "headline": "Stateless review",
            "explanation": "No organizational memory provided.",
            "blast_radius": [],
            "checklist": ["Run tests"],
            "cited_incidents": [],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": False})
    assert res.status_code == 200
    data = res.json()
    assert fake_hs.recall_queries == []
    assert data["inspector"]["total_retrieved"] == 0
    assert data["inspector"]["memories_matched"] == 0


def test_feedback_persistence_and_bank_initialization(monkeypatch):
    fake_hs = FakeHindsight(bank_exists=False)
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)

    client = TestClient(main.app)
    mem_before = client.get("/api/memories")
    assert mem_before.status_code == 200
    assert fake_hs.create_bank_calls == ["prod-core"]

    post_res = client.post(
        "/api/incidents",
        json={
            "title": "Confirmed Risk: Missing WEBHOOK_SECRET",
            "error_log": "KeyError: 'WEBHOOK_SECRET'",
            "diff_summary": "backend/auth.py",
            "fix": "Validate WEBHOOK_SECRET on startup",
        },
    )
    assert post_res.status_code == 200
    body = post_res.json()
    assert body["status"] == "retained"
    assert body["incident_id"].startswith("inc-")

    mem_after = client.get("/api/memories")
    assert mem_after.status_code == 200
    assert mem_after.json()["total"] == 1


class SequencedGroq:
    def __init__(self, responses: list[dict]):
        self.responses = list(responses)
        self.prompts = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.prompts.append(kwargs["messages"])
        payload = self.responses.pop(0) if self.responses else {}
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))]
        )


def test_zero_relevant_memories_preserves_stateless_score_exactly(monkeypatch):
    """Regression: FastAPI PR #16972 with 10 unrelated memories must keep exact baseline score (e.g. 45 -> 45)."""
    unrelated_10 = [
        make_recall_item(
            f"uuid-unrel-{i}",
            f"Incident inc-0{i % 5 + 1} involved Vercel Edge Runtime 504 timeout or DNS SPF TXT collision.",
            entities=["vercel.json", "dns.tf"],
            scores={"final": 0.4 - i * 0.02, "reranker": 0.09, "semantic": 0.2, "keyword": None},
        )
        for i in range(10)
    ]
    fake_hs = FakeHindsight(recall_results=unrelated_10)
    # Even if baseline returned MEDIUM 45/100, memory-assisted must NOT drop to 10/100 when 0 memories are relevant
    seq_groq = SequencedGroq(
        [
            {
                "risk_level": "MEDIUM",
                "risk_score": 45,
                "headline": "Encoder change may raise UnicodeDecodeError on non-UTF-8 bytes",
                "explanation": "Extending ENCODERS_BY_TYPE decodes bytearray/memoryview as UTF-8.",
                "blast_radius": ["Serialization"],
                "checklist": ["Add non-UTF-8 edge-case tests"],
                "cited_incidents": [],
            },
            # This second response must NEVER be called when 0 relevant memories exist
            {
                "risk_level": "LOW",
                "risk_score": 10,
                "headline": "Should not be called",
                "explanation": "Should not be called",
                "blast_radius": [],
                "checklist": [],
                "cited_incidents": [],
            },
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    stateless = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": False}).json()
    assisted = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()

    assert stateless["risk_level"] == "MEDIUM"
    assert stateless["risk_score"] == 45
    assert assisted["risk_level"] == "MEDIUM"
    assert assisted["risk_score"] == 45
    assert assisted["inspector"]["total_retrieved"] == 10
    assert assisted["inspector"]["relevant_count"] == 0
    assert assisted["inspector"]["excluded_count"] == 10
    assert assisted["cited_incidents"] == []
    assert assisted["memory_impact"]["has_impact"] is False
    assert assisted["memory_impact"]["impact_label"] == "No impact"
    assert assisted["memory_impact"]["assessment_change"] == "Score unchanged (45/100)"
    assert assisted["memory_impact"]["score_delta"] == 0
    assert len(seq_groq.prompts) == 1
    assert len(fake_hs.reflect_calls) == 0


def test_direct_relevant_memory_produces_legitimate_score_increase(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-1",
            "[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py caused 502 outage.",
            entities=["backend/auth.py", "WEBHOOK_SECRET"],
            scores={"final": 0.92, "reranker": 0.95, "semantic": 0.88, "keyword": 0.9},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            {
                "risk_level": "LOW",
                "risk_score": 18,
                "headline": "Adds HMAC signature check in auth.py",
                "explanation": "Baseline stateless review sees standard env lookup.",
                "blast_radius": [],
                "checklist": ["Run unit tests"],
                "cited_incidents": [],
            },
            {
                "risk_level": "CRITICAL",
                "risk_score": 90,
                "headline": "Missing WEBHOOK_SECRET check risks Render 502 outage",
                "explanation": "Direct match to inc-01 in backend/auth.py escalated risk from 18 to 90.",
                "blast_radius": ["Render Workers", "/webhook"],
                "checklist": ["Provision WEBHOOK_SECRET in Render"],
                "cited_incidents": [
                    {"id": "inc-01", "date": "14 days ago", "title": "Render 502 Outage", "match_reason": "auth.py + WEBHOOK_SECRET"}
                ],
            },
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    stateless = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": False}).json()
    assisted = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True}).json()

    assert stateless["risk_score"] == 18
    assert assisted["risk_level"] == "CRITICAL"
    assert assisted["risk_score"] == 90
    assert assisted["memory_impact"]["has_impact"] is True
    assert assisted["memory_impact"]["score_delta"] == 72
    assert "LOW → CRITICAL" in assisted["memory_impact"]["assessment_change"]
    assert [c["id"] for c in assisted["cited_incidents"]] == ["inc-01"]


def test_hindsight_api_failure_gracefully_falls_back_to_stateless(monkeypatch):
    def fail_hindsight():
        raise main.HTTPException(status_code=502, detail="Hindsight Cloud unreachable")

    fake_groq = RecordingGroq(
        {
            "risk_level": "LOW",
            "risk_score": 14,
            "headline": "Stateless review",
            "explanation": "Diff looks clean.",
            "blast_radius": [],
            "checklist": ["Run unit tests"],
            "cited_incidents": [],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", fail_hindsight)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()
    assert data["risk_level"] == "LOW"
    assert data["risk_score"] == 14
    assert data["cited_incidents"] == []
    assert data["inspector"]["hindsight_status"] == "unavailable"
    assert "Hindsight Cloud unreachable" in data["inspector"]["memory_error"]
    assert data["memory_impact"]["has_impact"] is False
    assert data["memory_impact"]["impact_label"] == "No impact"
    assert data["memory_impact"]["assessment_change"] == "Score unchanged (14/100)"
    assert "stateless analysis only" in data["explanation"].lower()


def test_score_consistency_uses_shared_rubric_and_zero_temperature(monkeypatch):
    captured_kwargs = []

    class CaptureGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            captured_kwargs.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "risk_level": "LOW",
                                    "risk_score": 12,
                                    "headline": "Safe change",
                                    "explanation": "Safe additive change.",
                                    "blast_radius": [],
                                    "checklist": ["Run tests"],
                                    "cited_incidents": [],
                                }
                            )
                        )
                    )
                ]
            )

    fake_hs = FakeHindsight(recall_results=[])
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: CaptureGroq())

    client = TestClient(main.app)
    r1 = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": False}).json()
    r2 = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()

    assert r1["risk_score"] == r2["risk_score"] == 12
    assert r1["risk_level"] == r2["risk_level"] == "LOW"
    assert captured_kwargs[0]["temperature"] == 0.0
    assert "LOW (0-25)" in captured_kwargs[0]["messages"][0]["content"]


def test_false_alarm_feedback_note_excluded_from_outage_evidence(monkeypatch):
    """Multi-chunk false alarm (like split inc-1797535346 in Hindsight) must be preserved as context, never cited as an outage."""
    candidates = [
        make_recall_item(
            "uuid-fa-1",
            "Incident inc-1797535346 involves adding bytearray and memoryview support to the JSON encoder in fastapi/encoders.py.",
            entities=["fastapi/encoders.py", "bytearray", "memoryview"],
            scores={"final": 0.91, "reranker": 0.93, "semantic": 0.89, "keyword": 0.9},
        ),
        make_recall_item(
            "uuid-fa-2",
            "The verified fix for incident inc-1797535346 is to downrank the pattern for similar diffs.",
            entities=["inc-1797535346"],
            scores={"final": 0.72, "reranker": 0.65, "semantic": 0.6, "keyword": None},
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "LOW",
            "risk_score": 10,
            "headline": "Adding bytearray and memoryview support is low risk",
            "explanation": "Additive encoder change with unit tests.",
            "blast_radius": [],
            "checklist": ["Run encoder tests"],
            "cited_incidents": [],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    stateless = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": False}).json()
    data = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()

    assert stateless["risk_score"] == data["risk_score"] == 10
    assert data["inspector"]["relevant_count"] == 0
    assert data["inspector"]["memories_matched"] == 0
    assert data["inspector"]["false_alarm_count"] == 2
    assert len(data["inspector"]["false_alarm_matches"]) == 1
    assert data["inspector"]["false_alarm_matches"][0]["incident_id"] == "inc-1797535346"
    assert data["inspector"]["recalled_memories"][0]["record_type"] == "false_alarm"
    assert data["inspector"]["recalled_memories"][0]["included_as_incident_evidence"] is False
    assert data["cited_incidents"] == []
    assert data["memory_impact"]["has_impact"] is False
    assert data["memory_impact"]["impact_label"] == "No impact"
    assert data["memory_impact"]["assessment_change"] == "Score unchanged (10/100)"
    assert data["memory_impact"]["score_delta"] == 0
    assert "false alarm" in data["explanation"].lower()


def test_unverified_assessment_excluded_from_confirmed_incident_evidence(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-unv",
            "[Record Type: unverified_assessment] [Incident inc-555 | Just now] Title: Confirmed Risk: Encoder warning",
            entities=["fastapi/encoders.py"],
            scores={"final": 0.85, "reranker": 0.88, "semantic": 0.8, "keyword": None},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "LOW",
            "risk_score": 12,
            "headline": "Low risk change",
            "explanation": "Simple type addition.",
            "blast_radius": [],
            "checklist": ["Run tests"],
            "cited_incidents": [],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    data = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()
    assert data["inspector"]["relevant_count"] == 0
    assert data["inspector"]["unverified_count"] == 1
    assert data["inspector"]["recalled_memories"][0]["record_type"] == "unverified_assessment"
    assert data["inspector"]["recalled_memories"][0]["included_as_incident_evidence"] is False
    assert data["cited_incidents"] == []
    assert data["memory_impact"]["has_impact"] is False


def test_false_alarm_downranks_false_positive_baseline_without_citing_outage(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-fa",
            "Incident inc-1797535346 involves adding bytearray and memoryview support in fastapi/encoders.py. "
            "Marked pre-flight warning as false alarm; downrank this pattern.",
            entities=["fastapi/encoders.py", "bytearray"],
            scores={"final": 0.91, "reranker": 0.93, "semantic": 0.89, "keyword": 0.9},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    fake_groq = RecordingGroq(
        {
            "risk_level": "MEDIUM",
            "risk_score": 45,
            "headline": "Binary decoding warning",
            "explanation": "Could raise UnicodeDecodeError on non-UTF-8 bytes.",
            "blast_radius": ["Serialization"],
            "checklist": ["Test UTF-8"],
            "cited_incidents": [],
        }
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: fake_groq)

    client = TestClient(main.app)
    data = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()
    assert data["risk_level"] == "LOW"
    assert data["risk_score"] == 15
    assert data["cited_incidents"] == []
    assert data["memory_impact"]["has_impact"] is True
    assert data["memory_impact"]["impact_label"] == "Reduced risk"
    assert data["memory_impact"]["score_delta"] == -30
    assert "Risk reduced by -30 pts" in data["memory_impact"]["assessment_change"]


def test_concurrent_stateless_and_memory_requests_share_singleflight_baseline(monkeypatch):
    import concurrent.futures

    call_count = 0

    class SlowGroq:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            nonlocal call_count
            call_count += 1
            time.sleep(0.05)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "risk_level": "LOW",
                                    "risk_score": 10 if call_count == 1 else 25,
                                    "headline": "Low risk",
                                    "explanation": "Safe change.",
                                    "blast_radius": [],
                                    "checklist": ["Run tests"],
                                    "cited_incidents": [],
                                }
                            )
                        )
                    )
                ]
            )

    import time
    fake_hs = FakeHindsight(recall_results=[])
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: SlowGroq())

    client = TestClient(main.app)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(client.post, "/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": False})
        f2 = pool.submit(client.post, "/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
        r1 = f1.result().json()
        r2 = f2.result().json()

    assert call_count == 1
    assert r1["risk_score"] == r2["risk_score"] == 10
    assert r2["memory_impact"]["score_delta"] == 0


def test_memory_impact_identical_scores_with_cited_memory_reports_no_impact(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-cited-same",
            "[Incident inc-1797535346 | 2 days ago] TypeError during fastapi/encoders.py bytearray serialization.",
            entities=["fastapi/encoders.py", "jsonable_encoder", "bytearray"],
            scores={"final": 0.90, "reranker": 0.92, "semantic": 0.88, "keyword": 0.90},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            {
                "risk_level": "LOW",
                "risk_score": 10,
                "headline": "Adds bytearray and memoryview support",
                "explanation": "Additive encoder update with tests.",
                "blast_radius": [],
                "checklist": ["Run parameterized tests"],
                "cited_incidents": [],
            },
            {
                "risk_level": "LOW",
                "risk_score": 10,
                "headline": "Adds bytearray and memoryview support",
                "explanation": "Retrieved inc-1797535346 for context; score remains 10/100.",
                "blast_radius": [],
                "checklist": ["Run parameterized tests"],
                "cited_incidents": [
                    {
                        "id": "inc-1797535346",
                        "date": "2 days ago",
                        "title": "FastAPI encoder check",
                        "match_reason": "fastapi/encoders.py",
                    }
                ],
            },
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    stateless = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": False}).json()
    assisted = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()

    assert stateless["risk_score"] == 10
    assert assisted["risk_score"] == 10
    assert [c["id"] for c in assisted["cited_incidents"]] == ["inc-1797535346"]
    assert assisted["memory_impact"]["has_impact"] is False
    assert assisted["memory_impact"]["impact_label"] == "No impact"
    assert assisted["memory_impact"]["assessment_change"] == "Score unchanged (10/100)"
    assert assisted["memory_impact"]["score_delta"] == 0


def test_memory_impact_increased_and_reduced_and_invalid_scores(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-inc",
            "[Incident inc-901 | 5 days ago] fastapi/encoders.py serialization edge case.",
            entities=["fastapi/encoders.py", "jsonable_encoder"],
            scores={"final": 0.90, "reranker": 0.91, "semantic": 0.89, "keyword": 0.90},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            {
                "risk_level": "LOW",
                "risk_score": 10,
                "headline": "Stateless low risk",
                "explanation": "Baseline encoder review.",
                "blast_radius": [],
                "checklist": ["Run tests"],
                "cited_incidents": [],
            },
            {
                "risk_level": "LOW",
                "risk_score": 15,
                "headline": "Slight risk bump",
                "explanation": "Edge case noted in inc-901 (+5 pts).",
                "blast_radius": [],
                "checklist": ["Add binary payload test"],
                "cited_incidents": [
                    {"id": "inc-901", "date": "5 days ago", "title": "Encoder check", "match_reason": "encoders.py"}
                ],
            },
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    assisted = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True}).json()
    assert assisted["memory_impact"]["has_impact"] is True
    assert assisted["memory_impact"]["impact_label"] == "Increased risk"
    assert assisted["memory_impact"]["score_delta"] == 5
    assert "Risk increased by +5 pts" in assisted["memory_impact"]["assessment_change"]

    # Unit checks covering all 6 exact cases on compute_memory_impact
    assert main.compute_memory_impact(10, 10, "LOW", "LOW")["impact_label"] == "No impact"
    assert main.compute_memory_impact(10, 10, "LOW", "LOW")["assessment_change"] == "Score unchanged (10/100)"

    inc = main.compute_memory_impact(10, 15, "LOW", "LOW")
    assert inc["impact_label"] == "Increased risk"
    assert inc["score_delta"] == 5
    assert "+5" in inc["assessment_change"]

    red = main.compute_memory_impact(45, 15, "MEDIUM", "LOW")
    assert red["impact_label"] == "Reduced risk"
    assert red["score_delta"] == -30
    assert "-30" in red["assessment_change"]

    for bad_a, bad_b in [
        (None, 10),
        (10, None),
        (float("nan"), 10),
        (10, float("inf")),
        ("10", 10),
        (True, 10),
    ]:
        unk = main.compute_memory_impact(bad_a, bad_b)
        assert unk["impact_label"] == "Unknown impact"
        assert unk["impact_label"] != "No impact"
        assert unk["score_delta"] is None
        assert unk["has_impact"] is False
