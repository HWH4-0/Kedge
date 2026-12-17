import ast
import json
import logging
import os
import re
import subprocess
import threading
import time
from typing import Callable, List, Optional, TypeVar

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from groq import Groq
from hindsight_client import Hindsight
from hindsight_client_api.exceptions import NotFoundException
from pydantic import BaseModel

from seed_data import SEED_INCIDENTS, format_incident_memory

load_dotenv()

logger = logging.getLogger("kedge.hindsight")

HINDSIGHT_API_KEY = os.getenv("HINDSIGHT_API_KEY", "").strip()
HINDSIGHT_BASE_URL = (
    os.getenv("HINDSIGHT_BASE_URL") or "https://api.hindsight.vectorize.io"
).strip().rstrip("/")
HINDSIGHT_BANK_ID = (os.getenv("HINDSIGHT_BANK_ID") or "prod-core").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

T = TypeVar("T")
_bank_init_lock = threading.Lock()
_initialized_banks: set[tuple[str, str]] = set()

app = FastAPI(title="Kedge API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_hindsight() -> Hindsight:
    """Create a configured Hindsight client using environment credentials."""
    if not HINDSIGHT_API_KEY:
        raise HTTPException(status_code=500, detail="HINDSIGHT_API_KEY not configured")
    return Hindsight(base_url=HINDSIGHT_BASE_URL, api_key=HINDSIGHT_API_KEY)


def _extract_hindsight_status(exc: Exception) -> Optional[int]:
    status = getattr(exc, "status", None)
    return status if isinstance(status, int) else None


def _extract_hindsight_detail(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, str) and body.strip():
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict) and parsed.get("detail"):
                return str(parsed["detail"])
        except Exception:
            pass
        return body.strip()
    message = getattr(exc, "message", None)
    if isinstance(message, str) and message.strip():
        return message.strip()
    return str(exc)


def _is_bank_not_found_error(exc: Exception) -> bool:
    """Return True when Hindsight reports a missing memory bank (HTTP 404)."""
    status = _extract_hindsight_status(exc)
    if not isinstance(exc, NotFoundException) and status != 404:
        return False
    detail_text = f"{_extract_hindsight_detail(exc)} {exc}".lower()
    if "bank" in detail_text and "not found" in detail_text:
        return True
    return isinstance(exc, NotFoundException) and not getattr(exc, "body", None)


def _raise_hindsight_http_error(exc: Exception, operation: str) -> None:
    """Translate Hindsight SDK/HTTP failures into explicit HTTP errors without hiding them."""
    if isinstance(exc, HTTPException):
        raise exc
    status = _extract_hindsight_status(exc)
    detail = _extract_hindsight_detail(exc)
    if status == 401:
        raise HTTPException(
            status_code=401,
            detail=f"Hindsight authentication failed during {operation}: {detail}",
        ) from exc
    if status == 403:
        raise HTTPException(
            status_code=403,
            detail=f"Hindsight access forbidden during {operation} for bank '{HINDSIGHT_BANK_ID}': {detail}",
        ) from exc
    if status == 404:
        raise HTTPException(
            status_code=404,
            detail=f"Hindsight resource not found during {operation} (bank '{HINDSIGHT_BANK_ID}'): {detail}",
        ) from exc
    if status == 400:
        raise HTTPException(
            status_code=400,
            detail=f"Hindsight rejected {operation} request: {detail}",
        ) from exc
    raise HTTPException(
        status_code=502,
        detail=f"Hindsight {operation} failed: {detail}",
    ) from exc


def ensure_hindsight_bank(
    client: Hindsight,
    bank_id: str = HINDSIGHT_BANK_ID,
    *,
    force: bool = False,
) -> None:
    """Idempotently verify or create the Hindsight memory bank without clobbering existing config."""
    base_url = getattr(client, "_base_url", HINDSIGHT_BASE_URL)
    cache_key = (base_url, bank_id)

    if not force:
        with _bank_init_lock:
            if cache_key in _initialized_banks:
                return

    with _bank_init_lock:
        if not force and cache_key in _initialized_banks:
            return

        if not force and hasattr(client, "get_bank_config"):
            try:
                client.get_bank_config(bank_id=bank_id)
                _initialized_banks.add(cache_key)
                return
            except Exception as exc:
                if not _is_bank_not_found_error(exc):
                    _raise_hindsight_http_error(exc, "bank lookup")

        try:
            client.create_bank(bank_id=bank_id)
            _initialized_banks.add(cache_key)
        except Exception as exc:
            _raise_hindsight_http_error(exc, "bank initialization")


def _run_hindsight_op(
    client: Hindsight,
    op: Callable[[], T],
    operation: str,
    bank_id: str = HINDSIGHT_BANK_ID,
) -> T:
    """Run a Hindsight operation, ensuring the bank exists and retrying once if missing."""
    ensure_hindsight_bank(client, bank_id=bank_id)
    try:
        return op()
    except Exception as exc:
        if _is_bank_not_found_error(exc):
            base_url = getattr(client, "_base_url", HINDSIGHT_BASE_URL)
            with _bank_init_lock:
                _initialized_banks.discard((base_url, bank_id))
            ensure_hindsight_bank(client, bank_id=bank_id, force=True)
            try:
                return op()
            except Exception as retry_exc:
                _raise_hindsight_http_error(retry_exc, operation)
        _raise_hindsight_http_error(exc, operation)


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
    try:
        res = _run_hindsight_op(
            client,
            lambda: client.list_memories(bank_id=HINDSIGHT_BANK_ID, limit=15),
            operation="list_memories",
        )
    finally:
        if hasattr(client, "close"):
            client.close()

    items = []
    for m in getattr(res, "items", []) or []:
        raw_entities = getattr(m, "entities", "") or ""
        if isinstance(raw_entities, list):
            entities = [str(e).strip() for e in raw_entities if str(e).strip()][:4]
        else:
            entities = [e.strip() for e in str(raw_entities).split(",") if e.strip()][:4]
        raw_date = str(getattr(m, "var_date", "") or getattr(m, "date", "") or "")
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
    try:
        ensure_hindsight_bank(client)
        for inc in SEED_INCIDENTS:
            _run_hindsight_op(
                client,
                lambda inc=inc: client.retain(
                    bank_id=HINDSIGHT_BANK_ID,
                    content=format_incident_memory(inc),
                ),
                operation="retain",
            )
    finally:
        if hasattr(client, "close"):
            client.close()
    return {"seeded": len(SEED_INCIDENTS)}


@app.post("/api/incidents")
def log_incident(payload: IncidentRequest):
    client = get_hindsight()
    try:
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
        _run_hindsight_op(
            client,
            lambda: client.retain(bank_id=HINDSIGHT_BANK_ID, content=memory_text),
            operation="retain",
        )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {"status": "retained", "latency_ms": latency_ms}
    finally:
        if hasattr(client, "close"):
            client.close()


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
        try:
            query = (
                f"Past production incidents, outages, or broken deployments involving: "
                f"{', '.join(signals)}. Diff snippet:\n{payload.diff_text[:600]}"
            )
            t0 = time.perf_counter()
            result = _run_hindsight_op(
                hindsight,
                lambda: hindsight.recall(bank_id=HINDSIGHT_BANK_ID, query=query),
                operation="recall",
            )
            recall_latency_ms = int((time.perf_counter() - t0) * 1000)
            raw_memories = [m.text for m in getattr(result, "results", []) if getattr(m, "text", None)][:5]

            try:
                t1 = time.perf_counter()
                reflect_res = _run_hindsight_op(
                    hindsight,
                    lambda: hindsight.reflect(
                        bank_id=HINDSIGHT_BANK_ID,
                        query=(
                            f"In at most 2 concise plain-text sentences (no markdown headers, no bullets, no asterisks), "
                            f"summarize recurring failure patterns and blast radius for signals: {', '.join(signals)}"
                        ),
                        budget="low",
                    ),
                    operation="reflect",
                )
                reflect_latency_ms = int((time.perf_counter() - t1) * 1000)
                raw_reflect = getattr(reflect_res, "text", "") or ""
                cleaned = re.sub(r"[#*`]+", "", raw_reflect)
                cleaned = re.sub(r"\s+", " ", cleaned).strip()
                pattern_insight = cleaned[:420]
            except HTTPException as exc:
                if exc.status_code in (401, 403):
                    raise
                logger.warning("Hindsight reflect unavailable: %s", exc.detail)
                pattern_insight = ""
            except Exception as exc:
                logger.warning("Hindsight reflect unavailable: %s", exc)
                pattern_insight = ""
        finally:
            if hasattr(hindsight, "close"):
                hindsight.close()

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
