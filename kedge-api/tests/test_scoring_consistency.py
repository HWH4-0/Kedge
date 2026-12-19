import json
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

import main  # noqa: E402
from tests.test_memory_relevance import (  # noqa: E402
    FASTAPI_PR_16972_DIFF,
    FakeHindsight,
    SequencedGroq,
    WEBHOOK_AUTH_DIFF,
    make_recall_item,
)


@pytest.fixture(autouse=True)
def clear_caches():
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


def _verdict(score: int, level: str = "LOW", cited=None, explanation: str = "Baseline review."):
    return {
        "risk_level": level,
        "risk_score": score,
        "headline": "Assessment summary",
        "explanation": explanation,
        "blast_radius": ["Service"] if score >= 60 else [],
        "checklist": ["Run test suite"],
        "cited_incidents": cited or [],
    }


def test_1_no_relevant_memories_returns_no_relevant_memory_status(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-edge",
            "Incident inc-03 involved a 504 GATEWAY_TIMEOUT on Vercel Edge Runtime /api/export.",
            entities=["vercel.json", "/api/export"],
            scores={"final": 0.25, "reranker": 0.05, "semantic": 0.20, "keyword": None},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq([_verdict(10, "LOW")])
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["stateless_assessment"]["risk_score"] == 10
    assert data["risk_score"] == 10
    assert data["blast_radius"] == []
    assert data["memory_impact"]["score_delta"] == 0
    assert data["memory_impact"]["influence_status"] == "NO RELEVANT MEMORY"
    assert data["memory_impact"]["impact_label"] == "No impact"
    assert data["memory_impact"]["memories_retrieved_count"] == 1
    assert data["memory_impact"]["memories_relevant_count"] == 0
    assert data["memory_impact"]["memories_used_count"] == 0
    assert data["inspector"]["memories_used"] == 0


def test_2_relevant_memories_without_additional_risk_evidence_never_marked_influenced(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-enc",
            "[Incident inc-700 | 10 days ago] Checked fastapi/encoders.py jsonable_encoder changes.",
            entities=["fastapi/encoders.py", "jsonable_encoder"],
            scores={"final": 0.88, "reranker": 0.90, "semantic": 0.85, "keyword": 0.88},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            _verdict(10, "LOW"),
            _verdict(
                10,
                "LOW",
                cited=[
                    {
                        "id": "inc-700",
                        "date": "10 days ago",
                        "title": "Encoder review",
                        "match_reason": "fastapi/encoders.py",
                    }
                ],
                explanation="Reviewed inc-700 alongside additive encoder support.",
            ),
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["stateless_assessment"]["risk_score"] == 10
    assert data["risk_score"] == 10
    assert data["blast_radius"] == []
    assert data["memory_impact"]["score_delta"] == 0
    assert data["memory_impact"]["influence_status"] == "MEMORY-RETRIEVED, NO MATERIAL IMPACT"
    assert data["memory_impact"]["influence_status"] != "MEMORY-INFLUENCED"
    assert data["memory_impact"]["impact_label"] == "No impact"
    assert (
        "did not provide sufficient additional risk evidence to change the baseline score"
        in data["memory_impact"]["influence_reason"].lower()
    )
    assert "did not provide sufficient additional risk evidence" in data["explanation"].lower()


def test_3_relevant_incident_increases_risk_and_marks_memory_influenced(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-1",
            "[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py caused 502 outage.",
            entities=["backend/auth.py", "WEBHOOK_SECRET"],
            scores={"final": 0.93, "reranker": 0.95, "semantic": 0.90, "keyword": 0.91},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            _verdict(18, "LOW"),
            _verdict(
                90,
                "CRITICAL",
                cited=[
                    {
                        "id": "inc-01",
                        "date": "14 days ago",
                        "title": "Render 502 Outage",
                        "match_reason": "backend/auth.py + WEBHOOK_SECRET",
                    }
                ],
                explanation="Direct match to inc-01 increased risk from 18 to 90.",
            ),
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["stateless_assessment"]["risk_score"] == 18
    assert data["risk_score"] == 90
    assert data["risk_level"] == "CRITICAL"
    assert data["memory_impact"]["score_delta"] == 72
    assert data["memory_impact"]["influence_status"] == "MEMORY-INFLUENCED"
    assert data["memory_impact"]["impact_label"] == "Increased risk"
    assert data["memory_impact"]["memories_used_count"] == 1
    assert data["memory_impact"]["used_incident_ids"] == ["inc-01"]
    assert data["inspector"]["memories_used"] == 1


def test_4_relevant_evidence_reduces_risk_without_bias_toward_increasing(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-mit",
            "[Incident inc-302 | 6 days ago] Verified mitigation in backend/auth.py handles fallback safely when default guard exists.",
            entities=["backend/auth.py", "WEBHOOK_SECRET"],
            scores={"final": 0.90, "reranker": 0.91, "semantic": 0.88, "keyword": 0.89},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            _verdict(45, "MEDIUM"),
            _verdict(
                18,
                "LOW",
                cited=[
                    {
                        "id": "inc-302",
                        "date": "6 days ago",
                        "title": "Verified fallback mitigation",
                        "match_reason": "backend/auth.py mitigation pattern",
                    }
                ],
                explanation="Prior verified mitigation inc-302 confirms safe fallback, reducing risk.",
            ),
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["stateless_assessment"]["risk_score"] == 45
    assert data["risk_score"] == 18
    assert data["risk_level"] == "LOW"
    assert data["memory_impact"]["score_delta"] == -27
    assert data["memory_impact"]["influence_status"] == "MEMORY-INFLUENCED"
    assert data["memory_impact"]["impact_label"] == "Reduced risk"
    assert data["memory_impact"]["used_incident_ids"] == ["inc-302"]


def test_5_memories_retrieved_but_llm_ignores_them_prevents_drift_and_false_influence(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-1",
            "[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py.",
            entities=["backend/auth.py", "WEBHOOK_SECRET"],
            scores={"final": 0.90, "reranker": 0.92, "semantic": 0.88, "keyword": 0.89},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    # LLM ignored retrieved memory (no cited_incidents) AND drifted score 10 -> 14
    seq_groq = SequencedGroq(
        [
            _verdict(10, "LOW"),
            _verdict(14, "LOW", cited=[], explanation="Ignored historical records."),
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    # Ungrounded score drift is prevented when 0 retrieved memories were cited/used
    assert data["stateless_assessment"]["risk_score"] == 10
    assert data["risk_score"] == 10
    assert data["blast_radius"] == []
    assert data["memory_impact"]["score_delta"] == 0
    assert data["memory_impact"]["memories_relevant_count"] == 1
    assert data["memory_impact"]["memories_used_count"] == 0
    assert data["memory_impact"]["influence_status"] == "MEMORY-RETRIEVED, NO MATERIAL IMPACT"
    assert data["memory_impact"]["influence_status"] != "MEMORY-INFLUENCED"


def test_6_hindsight_unavailable_returns_memory_unavailable_and_valid_stateless(monkeypatch):
    def fail_hs():
        raise main.HTTPException(status_code=502, detail="Hindsight API timeout")

    seq_groq = SequencedGroq([_verdict(14, "LOW")])
    monkeypatch.setattr(main, "get_hindsight", fail_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": FASTAPI_PR_16972_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["stateless_assessment"]["risk_score"] == 14
    assert data["risk_score"] == 14
    assert data["cited_incidents"] == []
    assert data["inspector"]["hindsight_status"] == "unavailable"
    assert data["memory_impact"]["influence_status"] == "MEMORY UNAVAILABLE"
    assert data["memory_impact"]["score_delta"] == 0


def test_7_and_8_risk_category_aligned_with_score_and_response_schema_consistent(monkeypatch):
    fake_hs = FakeHindsight(recall_results=[])
    # Deliberately return mismatched risk_level from LLM (`LOW` for score `85`); normalization aligns it to `CRITICAL`
    seq_groq = SequencedGroq([_verdict(85, "LOW")])
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": "+danger = eval(user_input)", "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["risk_score"] == 85
    assert data["risk_level"] == "CRITICAL"
    assert data["stateless_assessment"]["risk_score"] == 85
    assert data["stateless_assessment"]["risk_level"] == "CRITICAL"
    assert data["memory_impact"]["score_delta"] == 0
    assert data["memory_impact"]["influence_status"] == "NO RELEVANT MEMORY"
    assert set(data.keys()) >= {
        "risk_level",
        "risk_score",
        "headline",
        "explanation",
        "checklist",
        "cited_incidents",
        "memory_impact",
        "stateless_assessment",
        "inspector",
    }


def test_9_repeated_analysis_consistency(monkeypatch):
    candidates = [
        make_recall_item(
            "uuid-rep",
            "[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py caused 502 outage.",
            entities=["backend/auth.py", "WEBHOOK_SECRET"],
            scores={"final": 0.91, "reranker": 0.94, "semantic": 0.88, "keyword": 0.90},
        )
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            _verdict(18, "LOW"),
            _verdict(
                88,
                "CRITICAL",
                cited=[
                    {
                        "id": "inc-01",
                        "date": "14 days ago",
                        "title": "Render 502 Outage",
                        "match_reason": "backend/auth.py + WEBHOOK_SECRET",
                    }
                ],
                explanation="Consistent match to inc-01.",
            ),
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    r1 = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True}).json()
    r2 = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True}).json()

    assert r1["stateless_assessment"]["risk_score"] == r2["stateless_assessment"]["risk_score"] == 18
    assert r1["risk_score"] == r2["risk_score"] == 88
    assert r1["risk_level"] == r2["risk_level"] == "CRITICAL"
    assert r1["memory_impact"] == r2["memory_impact"]
    assert r1["inspector"]["used_incident_ids"] == r2["inspector"]["used_incident_ids"] == ["inc-01"]


def test_10_malformed_and_duplicate_memory_records(monkeypatch):
    candidates = [
        SimpleNamespace(id="uuid-empty", text=None, entities=None, scores=None, metadata=None),
        SimpleNamespace(
            id="uuid-dup-1",
            text="[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py caused 502 outage.",
            entities=["backend/auth.py", None, "WEBHOOK_SECRET"],
            scores={"final": float("nan"), "reranker": True, "semantic": 0.91, "keyword": float("inf")},
            metadata="malformed-non-dict",
        ),
        SimpleNamespace(
            id="uuid-dup-2",
            text="[Incident inc-01 | 14 days ago] KeyError: 'WEBHOOK_SECRET' in backend/auth.py caused 502 outage.",
            entities="backend/auth.py, WEBHOOK_SECRET",
            scores=SimpleNamespace(final=0.90, reranker=0.93, semantic=0.88, keyword=None),
            metadata=None,
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            {"risk_score": True, "headline": None, "checklist": "Run tests", "blast_radius": None},
            {
                "risk_score": "86.0",
                "headline": "Critical env outage match",
                "explanation": "Matches inc-01 in backend/auth.py.",
                "blast_radius": "Render Workers",
                "checklist": ["Set WEBHOOK_SECRET"],
                "cited_incidents": [
                    {"id": "inc-01", "date": "14d", "title": "Webhook 502", "match_reason": "auth.py"},
                    "invalid-non-dict",
                ],
            },
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": WEBHOOK_AUTH_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    # Empty text filtered out, duplicate inc-01 deduplicated to 1 supporting memory, NaN/bool scores sanitized
    assert data["inspector"]["total_retrieved"] == 2
    assert data["inspector"]["memories_matched"] == 1
    assert data["inspector"]["recalled_memories"][0]["score"] is None
    assert data["inspector"]["recalled_memories"][0]["scores"] == {"semantic": 0.91}
    assert data["stateless_assessment"]["risk_score"] == 20
    assert data["stateless_assessment"]["checklist"] == ["Run tests"]
    assert data["risk_score"] == 86
    assert data["risk_level"] == "CRITICAL"
    assert data["blast_radius"] == ["Render Workers"]
    assert [c["id"] for c in data["cited_incidents"]] == ["inc-01"]
    assert data["memory_impact"]["influence_status"] == "MEMORY-INFLUENCED"


def test_11_unfamiliar_cli_pr_with_low_reranker_noise_excludes_unrelated_memories(monkeypatch):
    click_diff = """diff --git a/src/click/termui.py b/src/click/termui.py
--- a/src/click/termui.py
+++ b/src/click/termui.py
@@ -40,0 +41,6 @@
+def style(text, timeout=None):
+    config_file = "foo.txt"
+    if timeout is None:
+        return str(text)
+    return str(text)
"""
    # Simulate unrelated memories that previously triggered generic http_timeout / .txt -> dns_spf noise
    candidates = [
        make_recall_item(
            "uuid-timeout",
            "[Incident inc-07 | 25 days ago] WorkerTimeout waiting on requests.post() without explicit timeout=",
            entities=["requests", "gunicorn"],
            scores={"final": 0.14, "reranker": 0.06, "semantic": 0.18, "keyword": None},
        ),
        make_recall_item(
            "uuid-dns",
            "[Incident inc-02 | 21 days ago] Zoho Mail Delivery Drop SPF TXT Collision in infra/dns.tf",
            entities=["infra/dns.tf", "zoho"],
            scores={"final": 0.94, "reranker": 0.90, "semantic": 0.66, "keyword": 5.68},
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq([_verdict(12, "LOW")])
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": click_diff, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    assert data["inspector"]["total_retrieved"] == 2
    assert data["inspector"]["relevant_count"] == 0
    assert data["inspector"]["memories_used"] == 0
    assert data["inspector"]["excluded_count"] == 2
    assert data["memory_impact"]["influence_status"] == "NO RELEVANT MEMORY"
    assert data["memory_impact"]["score_delta"] == 0


def test_12_duplicate_uuid_citation_deduplicated_to_human_incident_id(monkeypatch):
    from tests.test_memory_relevance import ZOHO_DNS_DIFF

    candidates = [
        make_recall_item(
            "8d54e6cd-277c-4bb3-a5a1-eca6f8ba223d",
            "[Incident inc-02 | 21 days ago] Zoho Mail Delivery Drop (SPF TXT Collision) in infra/dns.tf replacing root TXT record.",
            entities=["infra/dns.tf", "TXT", "zoho.com"],
            scores={"final": 0.92, "reranker": 0.94, "semantic": 0.90, "keyword": 0.91},
        ),
        make_recall_item(
            "9f001122-277c-4bb3-a5a1-eca6f8ba9999",
            "Replacing root TXT record in infra/dns.tf dropped Zoho Mail SPF authorization.",
            entities=["infra/dns.tf", "zoho.com", "TXT"],
            scores={"final": 0.89, "reranker": 0.90, "semantic": 0.87, "keyword": 0.88},
        ),
    ]
    fake_hs = FakeHindsight(recall_results=candidates)
    seq_groq = SequencedGroq(
        [
            _verdict(42, "MEDIUM"),
            _verdict(
                78,
                "HIGH",
                cited=[
                    {"id": "inc-02", "date": "21d", "title": "Zoho Mail Delivery Drop", "match_reason": "dns.tf + SPF"},
                    {"id": "9f001122-277c-4bb3-a5a1-eca6f8ba9999", "date": "21d", "title": "Zoho SPF TXT Collision", "match_reason": "dns.tf + zoho"},
                ],
                explanation="Direct match to inc-02.",
            ),
        ]
    )
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)
    monkeypatch.setattr(main, "get_groq", lambda: seq_groq)

    client = TestClient(main.app)
    res = client.post("/api/analyze", json={"diff_text": ZOHO_DNS_DIFF, "use_memory": True})
    assert res.status_code == 200
    data = res.json()

    # Duplicate UUID chunk covering inc-02 is suppressed; human-readable inc-02 appears once
    assert [c["id"] for c in data["cited_incidents"]] == ["inc-02"]
    assert data["inspector"]["used_incident_ids"] == ["inc-02"]
    assert data["inspector"]["memories_used"] == 1
    assert data["memory_impact"]["used_incident_ids"] == ["inc-02"]


def test_13_isolated_feedback_submission_confirmed_and_false_alarm(monkeypatch):
    fake_hs = FakeHindsight(recall_results=[])
    monkeypatch.setattr(main, "get_hindsight", lambda: fake_hs)

    client = TestClient(main.app)
    r_conf = client.post(
        "/api/incidents",
        json={
            "title": "Confirmed Risk: Missing WEBHOOK_SECRET",
            "error_log": "KeyError: 'WEBHOOK_SECRET'",
            "diff_summary": "backend/auth.py",
            "fix": "Validate env on boot",
            "record_type": "unverified_assessment",
        },
    )
    assert r_conf.status_code == 200
    assert r_conf.json()["status"] == "retained"
    assert r_conf.json()["record_type"] == "unverified_assessment"

    r_fa = client.post(
        "/api/incidents",
        json={
            "title": "False Alarm Note: Encoder type update",
            "error_log": "User marked pre-flight warning as false alarm",
            "diff_summary": "fastapi/encoders.py",
            "fix": "Downrank this pattern for similar diffs",
            "record_type": "false_alarm",
        },
    )
    assert r_fa.status_code == 200
    assert r_fa.json()["status"] == "retained"
    assert r_fa.json()["record_type"] == "false_alarm"
    assert len(fake_hs.retained) == 2


