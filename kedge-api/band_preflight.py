"""
Local pre-push gate for Band AI Desktop workflow.
Reads current `git diff` (or a fallback sample) and runs Kedge pre-flight check.
"""
import json
import os
import subprocess
import sys
import urllib.request

API_URL = os.getenv("KEDGE_API_URL", "http://localhost:8000").rstrip("/")


def get_git_diff() -> str:
    try:
        out = subprocess.check_output(["git", "diff", "HEAD"], stderr=subprocess.DEVNULL)
        text = out.decode("utf-8", errors="ignore").strip()
        if text:
            return text
    except Exception:
        pass
    return (
        'diff --git a/backend/auth.py b/backend/auth.py\n'
        '+    secret = os.environ["WEBHOOK_SECRET"]\n'
    )


def main():
    diff_text = get_git_diff()
    req = urllib.request.Request(
        f"{API_URL}/api/analyze",
        data=json.dumps({"diff_text": diff_text, "use_memory": True}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    level = data.get("risk_level", "LOW")
    inspector = data.get("inspector", {})
    impact = data.get("memory_impact", {})
    print(f"[Kedge Pre-Flight] {level} ({data.get('risk_score', 0)}/100): {data.get('headline')}")
    if impact:
        print(
            f"Memory Status: {impact.get('influence_status', 'UNKNOWN')} | "
            f"Delta: {impact.get('score_delta', 0)} ({impact.get('assessment_change', '')})"
        )
    print(
        f"Hindsight Recall: {inspector.get('total_retrieved', 0)} retrieved, "
        f"{inspector.get('relevant_count', 0)} relevant, "
        f"{inspector.get('memories_used', 0)} used in {inspector.get('recall_latency_ms', 0)}ms"
    )
    for inc in data.get("cited_incidents", []):
        print(f"Cited Incident: {inc.get('title')} ({inc.get('date')}) - {inc.get('match_reason')}")
    for item in data.get("checklist", []):
        print(f"  [ ] {item}")

    if level in ("CRITICAL", "HIGH"):
        sys.exit(1)


if __name__ == "__main__":
    main()
