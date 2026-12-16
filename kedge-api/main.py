import ast
import json
import os
import re
import subprocess
import time
from typing import List

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from groq import Groq
from hindsight_client import Hindsight
from pydantic import BaseModel

from seed_data import SEED_INCIDENTS, format_incident_memory

load_dotenv()

HINDSIGHT_API_KEY = os.getenv("HINDSIGHT_API_KEY", "")
HINDSIGHT_BASE_URL = os.getenv("HINDSIGHT_BASE_URL", "https://api.hindsight.ai")
HINDSIGHT_BANK_ID = os.getenv("HINDSIGHT_BANK_ID", "prod-core")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

app = FastAPI(title="Kedge API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_hindsight() -> Hindsight:
    if not HINDSIGHT_API_KEY:
        raise HTTPException(status_code=500, detail="HINDSIGHT_API_KEY not configured")
    return Hindsight(base_url=HINDSIGHT_BASE_URL, api_key=HINDSIGHT_API_KEY)


def get_groq() -> Groq:
    if not GROQ_API_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not configured")
    return Groq(api_key=GROQ_API_KEY)


class AnalyzeRequest(BaseModel):
    diff_text: str
    use_memory: bool = True


class IncidentRequest(BaseModel):
    title: str
    error_log: str
    diff_summary: str = ""
    fix: str = ""


class FetchPRRequest(BaseModel):
    pr_url: str


class ParseIncidentRequest(BaseModel):
    raw_log: str


def extract_signals(diff_text: str) -> List[str]:
    signals = []
    seen = set()

    def add(item: str):
        clean = item.strip()
        if clean and clean not in seen:
            seen.add(clean)
            signals.append(clean)

    # 1. File paths & extensions touched in the diff
    for f in re.findall(r"[\w./-]+\.(?:py|ts|tsx|js|jsx|json|tf|yaml|yml|env|sql|dockerfile)", diff_text, re.I):
        add(f.split("/")[-1])

    # 2. AST parsing on added/context Python lines to capture functions, classes, imports & calls
    py_lines = []
    for line in diff_text.splitlines():
        if line.startswith(("+++", "---", "@@", "diff ", "index ")):
            continue
        if line.startswith(("+", " ")):
            py_lines.append(line[1:])
    if py_lines:
        try:
            tree = ast.parse("\n".join(py_lines))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    add(node.name)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    add(node.module.split(".")[0])
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        add(alias.name.split(".")[0])
        except SyntaxError:
            pass

    # 3. Uppercase env vars / constants
    for env_var in re.findall(r"\b[A-Z][A-Z0-9_]{3,}\b", diff_text):
        add(env_var)

    # 4. General production-risk & infra patterns (SQL, HTTP timeouts, auth, Docker, DNS, serverless)
    pattern_map = {
        "sql_migration": r"\b(ALTER\s+TABLE|DROP\s+COLUMN|CREATE\s+INDEX|MIGRATE)\b",
        "missing_timeout": r"\b(requests\.(get|post|put)|httpx\.|fetch\(|timeout)\b",
        "auth_middleware": r"\b(jwt|oauth|bearer|hmac|signature|middleware|cors|allow_origins)\b",
        "db_pool": r"\b(pool_size|max_connections|sessionmaker|redis|maxmemory)\b",
        "infra_config": r"\b(webhook|render|zoho|spf|TXT|vercel|edge|runtime|dockerfile)\b",
    }
    for label, pattern in pattern_map.items():
        if re.search(pattern, diff_text, re.I):
            add(label)

    return signals[:10]


@app.get("/health")
def health():
    return {"status": "ok", "bank_id": HINDSIGHT_BANK_ID, "model": GROQ_MODEL}


@app.get("/api/memories")
def list_retained_memories():
    client = get_hindsight()
    res = client.list_memories(bank_id=HINDSIGHT_BANK_ID, limit=15)
    items = []
    for m in getattr(res, "items", []) or []:
        raw_entities = getattr(m, "entities", "") or ""
        entities = [e.strip() for e in raw_entities.split(",") if e.strip()][:4]
        raw_date = str(getattr(m, "var_date", "") or "")
        items.append(
            {
                "id": str(getattr(m, "id", "")),
                "text": str(getattr(m, "text", "")),
                "date": raw_date[:10] if raw_date else "recent",
                "entities": entities,
            }
        )
    return {"total": getattr(res, "total", len(items)), "memories": items}


@app.post("/api/seed")
def seed_incidents():
    client = get_hindsight()
    for inc in SEED_INCIDENTS:
        client.retain(bank_id=HINDSIGHT_BANK_ID, content=format_incident_memory(inc))
    return {"seeded": len(SEED_INCIDENTS)}


@app.post("/api/incidents")
def log_incident(payload: IncidentRequest):
    client = get_hindsight()
    t0 = time.perf_counter()
    memory_text = format_incident_memory(
        {
            "id": f"inc-{int(time.time())}",
            "date": "Just now",
            "title": payload.title,
            "error_log": payload.error_log,
            "diff_summary": payload.diff_summary,
            "fix": payload.fix,
        }
    )
    client.retain(bank_id=HINDSIGHT_BANK_ID, content=memory_text)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    return {"status": "retained", "latency_ms": latency_ms}


@app.get("/api/local-diff")
def get_local_repo_diff():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        out = subprocess.check_output(
            ["git", "diff", "HEAD"], cwd=repo_root, stderr=subprocess.DEVNULL
        ).decode("utf-8", errors="ignore").strip()
        source = "working_tree"
        if not out:
            out = subprocess.check_output(
                ["git", "show", "HEAD", "--format=", "--unified=3"],
                cwd=repo_root,
                stderr=subprocess.DEVNULL,
            ).decode("utf-8", errors="ignore").strip()
            source = "latest_commit"
        return {"diff_text": out[:12000], "source": source}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not read local git diff: {exc}")


@app.post("/api/parse-incident")
def parse_incident_log(payload: ParseIncidentRequest):
    groq = get_groq()
    system_prompt = (
        "Extract a structured production incident from the raw error log or stack trace. "
        "Return ONLY valid JSON with keys: "
        '{"title": "short incident title", "error_log": "concise key error line", '
        '"diff_summary": "likely code/config change that caused it", '
        '"fix": "actionable pre-flight fix or checklist item"}'
    )
    completion = groq.chat.completions.create(
        model=GROQ_MODEL,
        temperature=0.1,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": payload.raw_log[:4000]},
        ],
    )
    parsed = json.loads(completion.choices[0].message.content or "{}")
    return {
        "title": parsed.get("title", "Production Incident"),
        "error_log": parsed.get("error_log", payload.raw_log[:200]),
        "diff_summary": parsed.get("diff_summary", ""),
        "fix": parsed.get("fix", "Verify config and staging smoke test before deploy"),
    }


@app.post("/api/fetch-pr")
def fetch_github_pr(payload: FetchPRRequest):
    url = payload.pr_url.strip().rstrip("/")
    match = re.match(r"^https://github\.com/([^/]+/[^/]+)/pull/(\d+)$", url)
    if not match:
        raise HTTPException(
            status_code=400,
            detail="Enter a valid public GitHub PR URL (e.g. https://github.com/owner/repo/pull/123)",
        )
    diff_url = f"https://github.com/{match.group(1)}/pull/{match.group(2)}.diff"
    try:
        resp = httpx.get(diff_url, follow_redirects=True, timeout=12.0)
        if resp.status_code != 200:
            raise HTTPException(
                status_code=400,
                detail=f"Could not fetch PR diff (HTTP {resp.status_code}). Is the repo public?",
            )
        diff_text = resp.text[:12000]
        return {"diff_text": diff_text, "title": f"{match.group(1)}#{match.group(2)}"}
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"GitHub fetch error: {exc}")


@app.post("/api/analyze")
def analyze_diff(payload: AnalyzeRequest):
    signals = extract_signals(payload.diff_text)
    raw_memories: List[str] = []
    recall_latency_ms = 0
    pattern_insight = ""
    reflect_latency_ms = 0

    if payload.use_memory:
        hindsight = get_hindsight()
        query = (
            f"Past production incidents, outages, or broken deployments involving: "
            f"{', '.join(signals)}. Diff snippet:\n{payload.diff_text[:600]}"
        )
        t0 = time.perf_counter()
        result = hindsight.recall(bank_id=HINDSIGHT_BANK_ID, query=query)
        recall_latency_ms = int((time.perf_counter() - t0) * 1000)
        raw_memories = [m.text for m in getattr(result, "results", []) if getattr(m, "text", None)][:5]

        try:
            t1 = time.perf_counter()
            reflect_res = hindsight.reflect(
                bank_id=HINDSIGHT_BANK_ID,
                query=(
                    f"In at most 2 concise plain-text sentences (no markdown headers, no bullets, no asterisks), "
                    f"summarize recurring failure patterns and blast radius for signals: {', '.join(signals)}"
                ),
                budget="low",
            )
            reflect_latency_ms = int((time.perf_counter() - t1) * 1000)
            raw_reflect = getattr(reflect_res, "text", "") or ""
            cleaned = re.sub(r"[#*`]+", "", raw_reflect)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            pattern_insight = cleaned[:420]
        except Exception:
            pattern_insight = ""

    memory_block = (
        "\n".join(f"- {m}" for m in raw_memories)
        if raw_memories
        else "None (stateless review — no organizational incident memory provided)."
    )

    system_prompt = (
        "You are Kedge, a pre-flight release risk analyzer. "
        "Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "risk_level": "CRITICAL" | "HIGH" | "MEDIUM" | "LOW",\n'
        '  "risk_score": integer 0-100,\n'
        '  "headline": "concise 1-line warning",\n'
        '  "explanation": "2-sentence explanation referencing past incidents if provided",\n'
        '  "blast_radius": ["Service or system 1", "Service or system 2"],\n'
        '  "checklist": ["actionable step 1", "actionable step 2"],\n'
        '  "cited_incidents": [{"id": "inc-01", "date": "14 days ago", "title": "...", "match_reason": "..."}]\n'
        "}\n"
        "If no past incident memory is provided, give a standard stateless linter/code review (usually LOW risk unless obvious syntax bug) with cited_incidents: [] and blast_radius: []."
    )

    user_prompt = (
        f"PR Diff:\n```\n{payload.diff_text}\n```\n\n"
        f"Recalled Hindsight Incident Memories:\n{memory_block}\n\n"
        f"Hindsight Reflect Pattern Synthesis:\n{pattern_insight or 'N/A'}"
    )

    groq = get_groq()
    completion = groq.chat.completions.create(
        model=GROQ_MODEL,
        temperature=0.1,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )

    content = completion.choices[0].message.content or "{}"
    parsed = json.loads(content)

    return {
        "risk_level": parsed.get("risk_level", "LOW"),
        "risk_score": parsed.get("risk_score", 20),
        "headline": parsed.get("headline", "Pre-flight check completed"),
        "explanation": parsed.get("explanation", ""),
        "blast_radius": parsed.get("blast_radius", []),
        "pattern_insight": pattern_insight,
        "checklist": parsed.get("checklist", []),
        "cited_incidents": parsed.get("cited_incidents", []),
        "inspector": {
            "signals_extracted": signals,
            "recall_latency_ms": recall_latency_ms,
            "reflect_latency_ms": reflect_latency_ms,
            "memories_matched": len(raw_memories),
            "raw_memories": raw_memories,
        },
    }
