import ast
import hashlib
import inspect
import json
import logging
import math
import os
import re
import secrets
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    Groq,
    PermissionDeniedError,
    RateLimitError,
)
from hindsight_client import Hindsight
from hindsight_client_api.exceptions import NotFoundException
from pydantic import BaseModel

from seed_data import SEED_INCIDENTS, format_incident_memory

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
load_dotenv()

logger = logging.getLogger("kedge.hindsight")

HINDSIGHT_API_KEY = os.getenv("HINDSIGHT_API_KEY", "").strip()
HINDSIGHT_BASE_URL = (
    os.getenv("HINDSIGHT_BASE_URL") or "https://api.hindsight.vectorize.io"
).strip().rstrip("/")
HINDSIGHT_BANK_ID = (os.getenv("HINDSIGHT_BANK_ID") or "prod-core").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = (os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b").strip()
GROQ_FALLBACK_MODELS = [
    m.strip() for m in os.getenv("GROQ_FALLBACK_MODELS", "").split(",") if m.strip()
]
ALLOWED_COMPATIBLE_GROQ_MODELS = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "moonshotai/kimi-k2-instruct",
    "qwen/qwen3-32b",
)

T = TypeVar("T")
_bank_init_lock = threading.Lock()
_initialized_banks: set[tuple[str, str]] = set()
_baseline_cache_lock = threading.Lock()
_baseline_cache: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}
_baseline_inflight: Dict[Tuple[str, str], Any] = {}
_memory_cache_lock = threading.Lock()
_memory_verdict_cache: Dict[Tuple[str, str, str, str, str], Tuple[float, Dict[str, Any]]] = {}
BASELINE_CACHE_TTL_SECONDS = 300.0
MEMORY_CACHE_TTL_SECONDS = 300.0
GROQ_TIMEOUT_SECONDS = 25.0
MAX_PROMPT_DIFF_CHARS = 8000
MAX_COMPLETION_TOKENS_ANALYZE = 700
MAX_COMPLETION_TOKENS_PARSE = 350
MAX_RATE_LIMIT_RETRIES = 2
MAX_RETRY_WAIT_SECONDS = 8.0
MAX_TRANSIENT_RETRIES = 1


def _invalidate_memory_verdict_cache() -> None:
    """Clear memory-grounded verdict cache whenever retained incidents or feedback change."""
    with _memory_cache_lock:
        _memory_verdict_cache.clear()

_auth_lock = threading.Lock()
_auth_sessions: Dict[str, Dict[str, Any]] = {}
_revoked_token_hashes: set[str] = set()
SESSION_TTL_SECONDS = 86400

app = FastAPI(title="Kedge API", version="0.1.0")


@app.middleware("http")
async def catch_unhandled_exceptions(request: Request, call_next: Callable[..., Any]) -> Any:
    """Catch unexpected errors inside CORSMiddleware so browsers still receive JSON + CORS headers."""
    try:
        return await call_next(request)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error while processing request."},
        )


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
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


VALID_RECORD_TYPES = {
    "confirmed_incident",
    "false_alarm",
    "unverified_assessment",
    "historical_feedback",
}


class AnalyzeRequest(BaseModel):
    diff_text: str
    use_memory: bool = True


class IncidentRequest(BaseModel):
    title: str
    error_log: str
    diff_summary: str = ""
    fix: str = ""
    record_type: str = "confirmed_incident"


class FetchPRRequest(BaseModel):
    pr_url: str


class ParseIncidentRequest(BaseModel):
    raw_log: str


class LoginRequest(BaseModel):
    email: str
    workspace: str = "prod-core"


class LogoutRequest(BaseModel):
    token: Optional[str] = None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def _validate_session_token(token: Optional[str]) -> Dict[str, Any]:
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    token_hash = _hash_token(token)
    now = time.time()
    with _auth_lock:
        if token_hash in _revoked_token_hashes:
            raise HTTPException(status_code=401, detail="Session has been signed out")
        session = _auth_sessions.get(token_hash)
        if not session:
            raise HTTPException(status_code=401, detail="Invalid or expired session")
        if session["expires_at"] <= now:
            _auth_sessions.pop(token_hash, None)
            raise HTTPException(status_code=401, detail="Session expired")
        return dict(session)


GENERIC_STOPWORDS = {
    "test",
    "tests",
    "py",
    "ts",
    "js",
    "json",
    "file",
    "files",
    "code",
    "line",
    "lines",
    "data",
    "type",
    "types",
    "dict",
    "list",
    "str",
    "int",
    "bool",
    "any",
    "true",
    "false",
    "none",
    "null",
    "self",
    "cls",
    "return",
    "import",
    "from",
    "def",
    "class",
    "async",
    "await",
    "value",
    "values",
    "name",
    "item",
    "items",
    "error",
    "config",
    "update",
    "change",
    "added",
    "export",
    "exports",
    "index",
    "todo",
    "note",
    "fixme",
    "http",
    "https",
    "route",
    "app",
    "src",
    "backend",
    "infra",
    "util",
    "utils",
    "main",
    "helper",
    "helpers",
    "request",
    "response",
    "client",
    "server",
    "default",
    "param",
    "params",
    "args",
    "kwargs",
    "assert",
    "pytest",
    "parametrize",
    "mark",
    "get",
    "set",
    "run",
    "call",
    "send",
    "read",
    "write",
    "load",
    "dump",
    "save",
    "open",
    "close",
    "check",
    "build",
    "parse",
    "clean",
    "clear",
    "reset",
    "start",
    "stop",
    "init",
    "__init__",
    "__repr__",
    "__str__",
    "help",
    "info",
    "warn",
    "debug",
    "wrap",
    "merge",
    "split",
    "apply",
    "fetch",
    "create",
    "delete",
    "remove",
    "insert",
    "select",
    "filter",
    "match",
    "count",
    "format",
    "handle",
    "process",
    "setup",
    "teardown",
    "option",
    "command",
    "group",
    "context",
    "echo",
    "style",
    "click",
    "version",
    "callback",
    "argument",
    "result",
}

FAILURE_DOMAINS: Dict[str, Tuple[str, str, str]] = {
    "env_secrets": (
        r"(?:os\.environ\b|os\.getenv\b|process\.env\b|\b[A-Z0-9_]*(?:SECRET|API_KEY|TOKEN|PASSWORD)\b)",
        r"(?:os\.environ|environment\s+variable|KeyError|\benv\b|missing\s+[A-Z0-9_]{3,}|secret)",
        "missing or unvalidated environment secrets",
    ),
    "dns_spf": (
        r"(?:\bv=spf1\b|\bspf\b|\bzoho\b|\bmailgun\b|(?<!\.)(?-i:TXT)\b|\btxt\s+record\b|\bcloudflare_record\b|\bdns\b)",
        r"(?:\bspf\b|(?<!\.)(?-i:TXT)\b|\btxt\s+record\b|\bzoho\b|\bmailgun\b|550\s*5\.7\.26|\bdns\b|root\s+TXT)",
        "DNS / SPF TXT record configuration",
    ),
    "serverless_edge": (
        r"(?:vercel\.json|\bruntime\b\s*[:=]\s*[\"']?edge\b|\bmaxDuration\b|\bedge\s+runtime\b)",
        r"(?:edge\s+runtime|vercel\.json|\bmaxDuration\b|504\s+GATEWAY_TIMEOUT|fs\s+is\s+not\s+defined|Node\.js\s+runtime|25s\s+timeout)",
        "Vercel Edge runtime compatibility & timeouts",
    ),
    "rate_limit_llm": (
        r"(?:\bgroq\b|\bopenai\b|\bRateLimitError\b|\b429\b|\bbackoff\b|\bfallback\b|\bretry\b)",
        r"(?:RateLimitError|\b429\b|\bgroq\b|rate[- ]limit|fallback\s+model|qwen)",
        "LLM rate-limit cascade & fallback handling",
    ),
    "cors_auth": (
        r"(?:\bCORSMiddleware\b|\ballow_origins\b|\ballow_origin_regex\b|\bjwt\b|\boauth\b|\bbearer\b|\bhmac\b|\bsignature\b|\bmiddleware\b|\bcors\b)",
        r"(?:\bCORS\b|\ballow_origins\b|\b403\b|\b401\b|\bJWT\b|\bBearer\b|auth\s+middleware|bypass|preflight)",
        "CORS / authentication middleware enforcement",
    ),
    "sql_migration": (
        r"(?:\bALTER\s+TABLE\b|\bDROP\s+COLUMN\b|\bCREATE\s+INDEX\b|\bMIGRATE\b|\.sql\b)",
        r"(?:ALTER\s+TABLE|LockNotAvailable|CONCURRENTLY|table\s+lock|migration|lock\s+timeout)",
        "SQL DDL table locking during migrations",
    ),
    "http_timeout": (
        r"(?:requests\.(?:get|post|put|delete|patch)\(|httpx\.(?:get|post|put|Client|AsyncClient)|aiohttp\.ClientSession)",
        r"(?:WorkerTimeout|WORKER\s+TIMEOUT|without\s+(?:explicit\s+)?timeout|requests\.(?:get|post)|httpx)",
        "unbounded outbound HTTP timeouts",
    ),
    "cache_oom": (
        r"(?:\bredis\b|\bmaxmemory\b|\bcache\.set\b|\bex\s*=\s*\d+|\bcache[_-]?ttl\b)",
        r"(?:\bRedis\b|OutOfMemoryError|\bmaxmemory\b|\bTTL\b|cache\.set)",
        "Redis / cache memory exhaustion without TTL",
    ),
    "db_pool": (
        r"(?:\bpool_size\b|\bmax_connections\b|\bsessionmaker\b|\bcreate_engine\b|\bQueuePool\b)",
        r"(?:QueuePool|pool_size|connection\s+pool|SQLAlchemy|TimeoutError)",
        "database connection pool exhaustion",
    ),
    "serialization_encoding": (
        r"(?:\bjsonable_encoder\b|\bENCODERS_BY_TYPE\b|\bbytearray\b|\bmemoryview\b|\bencoders\.py\b|\bdecimal_encoder\b)",
        r"(?:\bjsonable_encoder\b|\bENCODERS_BY_TYPE\b|\bbytearray\b|\bmemoryview\b|UnicodeDecodeError|serialization|encoders\.py)",
        "data serialization & binary type encoding",
    ),
}

HIGH_SPECIFICITY_TOKENS = (
    "v=spf1",
    "spf",
    "zoho",
    "mailgun",
    "cloudflare",
    "cloudflare_record",
    "vercel.json",
    "maxduration",
    "edge",
    "gunicorn",
    "render",
    "webhook",
    "hmac",
    "cors",
    "allow_origins",
    "jwt",
    "bearer",
    "oauth",
    "redis",
    "maxmemory",
    "sqlalchemy",
    "queuepool",
    "pool_size",
    "httpx",
    "ratelimiterror",
    "429",
    "bytearray",
    "memoryview",
    "jsonable_encoder",
    "encoders_by_type",
)


def extract_diff_context(diff_text: str) -> Dict[str, Any]:
    """Extract touched files, AST/code symbols, env vars, failure domains, and clean recall anchors."""
    files: List[str] = []
    file_paths: List[str] = []
    symbols: List[str] = []
    env_vars: List[str] = []
    domains: List[str] = []
    strong_anchors: List[str] = []
    secondary_anchors: List[str] = []
    signals: List[str] = []

    seen_files = set()
    seen_paths = set()
    seen_symbols = set()
    seen_envs = set()
    seen_strong = set()
    seen_secondary = set()
    seen_signals = set()

    def add_unique(target: List[str], seen: set, value: str):
        clean = value.strip()
        if clean and clean not in seen:
            seen.add(clean)
            target.append(clean)

    # 1. File paths & basenames touched in the diff (ordered longest extensions first so .json isn't truncated to .js)
    file_pattern = (
        r"(?<![A-Za-z0-9_])"
        r"([\w./-]+\.(?:dockerfile|json|yaml|yml|tsx|jsx|ts|js|py|tf|env|sql))"
        r"(?![A-Za-z0-9_])"
    )
    for full_path in re.findall(file_pattern, diff_text, re.I):
        norm_path = re.sub(r"^(?:a|b)/", "", full_path.lstrip("./"))
        basename = norm_path.split("/")[-1]
        add_unique(file_paths, seen_paths, norm_path)
        add_unique(files, seen_files, basename)
        add_unique(signals, seen_signals, basename)
        add_unique(strong_anchors, seen_strong, basename.lower())
        # Meaningful multi-segment subpaths (e.g. backend/auth.py, infra/dns.tf, api/export)
        parts = [p for p in norm_path.split("/") if p]
        if len(parts) >= 2:
            tail_two = "/".join(parts[-2:]).lower()
            if tail_two != basename.lower():
                add_unique(strong_anchors, seen_strong, tail_two)
        if len(parts) >= 3:
            parent_two = "/".join(parts[-3:-1]).lower()
            if "api/" in f"{parent_two}/" or parent_two not in GENERIC_STOPWORDS:
                add_unique(strong_anchors, seen_strong, parent_two)

    # 2. AST parsing on added/context Python lines to capture functions, classes, imports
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
                    add_unique(symbols, seen_symbols, node.name)
                    add_unique(signals, seen_signals, node.name)
                    low = node.name.lower()
                    if low not in GENERIC_STOPWORDS and len(low) >= 3:
                        if low.startswith("test_") or (len(low) < 6 and "_" not in low):
                            add_unique(secondary_anchors, seen_secondary, low)
                        else:
                            add_unique(strong_anchors, seen_strong, low)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mod = node.module.split(".")[0]
                    add_unique(symbols, seen_symbols, mod)
                    add_unique(signals, seen_signals, mod)
                    if mod.lower() not in GENERIC_STOPWORDS and len(mod) >= 3:
                        add_unique(secondary_anchors, seen_secondary, mod.lower())
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        mod = alias.name.split(".")[0]
                        add_unique(symbols, seen_symbols, mod)
                        add_unique(signals, seen_signals, mod)
                        if mod.lower() not in GENERIC_STOPWORDS and len(mod) >= 3:
                            add_unique(secondary_anchors, seen_secondary, mod.lower())
        except SyntaxError:
            pass

    # 3. Uppercase env vars / constants (excluding generic comment markers)
    for env_var in re.findall(r"\b[A-Z][A-Z0-9_]{3,}\b", diff_text):
        if env_var.lower() in GENERIC_STOPWORDS:
            continue
        add_unique(env_vars, seen_envs, env_var)
        add_unique(signals, seen_signals, env_var)
        add_unique(strong_anchors, seen_strong, env_var.lower())

    # 4. High-specificity technical tokens present in diff
    diff_lower = diff_text.lower()
    for token in HIGH_SPECIFICITY_TOKENS:
        if re.search(rf"(?<![a-z0-9_]){re.escape(token)}(?![a-z0-9_])", diff_lower):
            add_unique(strong_anchors, seen_strong, token)

    # 5. Active failure-mode domains
    for domain_name, (diff_pat, _, _) in FAILURE_DOMAINS.items():
        if re.search(diff_pat, diff_text, re.I):
            domains.append(domain_name)
            add_unique(signals, seen_signals, domain_name)

    return {
        "files": files,
        "file_paths": file_paths,
        "symbols": symbols,
        "env_vars": env_vars,
        "domains": domains,
        "strong_anchors": strong_anchors,
        "secondary_anchors": secondary_anchors,
        "signals": signals[:10],
    }


def extract_signals(diff_text: str) -> List[str]:
    return extract_diff_context(diff_text)["signals"]


def build_recall_query(ctx: Dict[str, Any]) -> str:
    """Build a focused Hindsight recall query from files, symbols, env vars, and failure domains."""
    parts: List[str] = []
    if ctx["file_paths"]:
        parts.append(f"files: {', '.join(ctx['file_paths'][:4])}")
    elif ctx["files"]:
        parts.append(f"files: {', '.join(ctx['files'][:4])}")
    key_terms = (ctx["env_vars"][:4] + ctx["symbols"][:4])[:6]
    if key_terms:
        parts.append(f"symbols/variables: {', '.join(key_terms)}")
    domain_labels = [FAILURE_DOMAINS[d][2] for d in ctx["domains"] if d in FAILURE_DOMAINS]
    if domain_labels:
        parts.append(f"failure modes: {', '.join(domain_labels[:3])}")
    if not parts:
        return f"Production incident or deployment failure related to: {', '.join(ctx['signals'][:6]) or 'code change'}"
    return "Past production incidents or deployment failures involving " + "; ".join(parts)


def extract_incident_id(text: str, metadata: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Return an explicit incident ID from metadata or memory text, or None if absent."""
    if isinstance(metadata, dict):
        meta_id = metadata.get("incident_id")
        if isinstance(meta_id, str) and meta_id.strip():
            return meta_id.strip().lower()
    match = re.search(r"\b(inc-[a-z0-9-]+)\b", text or "", re.I)
    return match.group(1).lower() if match else None


def extract_hindsight_scores(item: Any) -> Tuple[Optional[float], Optional[Dict[str, float]]]:
    """Extract genuine Hindsight recall scores if provided; reject non-finite or boolean values."""
    scores_obj = getattr(item, "scores", None)
    if scores_obj is None:
        return None, None
    breakdown: Dict[str, float] = {}
    for field in ("final", "reranker", "semantic", "keyword"):
        val = scores_obj.get(field) if isinstance(scores_obj, dict) else getattr(scores_obj, field, None)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
            breakdown[field] = round(float(val), 4)
    if not breakdown:
        return None, None
    primary = breakdown.get("reranker")
    if primary is None:
        primary = breakdown.get("final")
    return primary, breakdown


def _token_in_text(token: str, text_lower: str) -> bool:
    if "/" in token or "." in token or "=" in token:
        return token in text_lower
    return bool(re.search(rf"(?<![a-z0-9_]){re.escape(token)}(?![a-z0-9_])", text_lower))


FALSE_ALARM_PATTERNS = (
    "false alarm",
    "false-alarm",
    "false positive",
    "downrank this pattern",
    "downrank the pattern",
    "marked pre-flight warning as false alarm",
    "record type: false_alarm",
    "no operational impact",
    "deemed safe",
)

UNVERIFIED_ASSESSMENT_PATTERNS = (
    "record type: unverified_assessment",
    "confirmed risk:",
    "unverified assessment",
    "preliminary assessment",
    "pre-flight warning",
    "flagged during review",
)

FEEDBACK_PATTERNS = (
    "record type: historical_feedback",
    "feedback note",
    "review note",
    "operator note",
)


def detect_record_type(text: str, metadata: Optional[Dict[str, Any]] = None) -> str:
    """Classify memory provenance into confirmed_incident, false_alarm, unverified_assessment, or historical_feedback."""
    if isinstance(metadata, dict):
        meta_type = str(metadata.get("record_type", "")).strip().lower()
        if meta_type in VALID_RECORD_TYPES:
            return meta_type

    low = (text or "").lower()
    if any(pat in low for pat in FALSE_ALARM_PATTERNS):
        return "false_alarm"
    if any(pat in low for pat in UNVERIFIED_ASSESSMENT_PATTERNS):
        return "unverified_assessment"
    if any(pat in low for pat in FEEDBACK_PATTERNS):
        return "historical_feedback"
    return "confirmed_incident"


def classify_memory_relevance(
    item: Any,
    ctx: Dict[str, Any],
    *,
    forced_record_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Classify a single Hindsight RecallResult by both record_type and technical relevance."""
    text = str(getattr(item, "text", "") or "").strip()
    memory_id = str(getattr(item, "id", "") or "")
    metadata = getattr(item, "metadata", None)
    meta_dict = metadata if isinstance(metadata, dict) else None
    incident_id = extract_incident_id(text, meta_dict)
    record_type = forced_record_type or detect_record_type(text, meta_dict)

    raw_entities = getattr(item, "entities", None) or []
    if isinstance(raw_entities, str):
        entities_list = [e.strip() for e in raw_entities.split(",") if e.strip()]
    else:
        entities_list = [str(e).strip() for e in raw_entities if str(e).strip()]

    score, score_breakdown = extract_hindsight_scores(item)
    reranker_score = score_breakdown.get("reranker") if score_breakdown else None

    search_surface = f"{text}\n{' '.join(entities_list)}".lower()

    matched_strong = [a for a in ctx["strong_anchors"] if _token_in_text(a, search_surface)]
    matched_secondary = [a for a in ctx["secondary_anchors"] if _token_in_text(a, search_surface)]
    shared_domains = [
        d for d in ctx["domains"]
        if d in FAILURE_DOMAINS and re.search(FAILURE_DOMAINS[d][1], text, re.I)
    ]

    has_sufficient_confidence = reranker_score is None or reranker_score >= 0.20

    if (
        len(matched_strong) >= 2
        or (len(matched_strong) >= 1 and len(shared_domains) >= 1 and has_sufficient_confidence)
        or (len(matched_strong) >= 1 and reranker_score is not None and reranker_score >= 0.55)
    ):
        relevance = "direct"
    elif (
        (len(shared_domains) >= 1 and has_sufficient_confidence)
        or (len(matched_strong) >= 1 and has_sufficient_confidence)
        or (len(matched_secondary) >= 1 and reranker_score is not None and reranker_score >= 0.5)
    ):
        relevance = "indirect"
    else:
        relevance = "unrelated"

    reason_parts: List[str] = []
    if matched_strong:
        reason_parts.append(f"Matched anchors: {', '.join(matched_strong[:4])}")
    if shared_domains:
        labels = [FAILURE_DOMAINS[d][2] for d in shared_domains[:2]]
        reason_parts.append(f"Shared failure domain: {', '.join(labels)}")
    if not reason_parts and matched_secondary and relevance == "indirect":
        reason_parts.append(f"Shared symbol ({', '.join(matched_secondary[:2])}) with high semantic match")

    is_incident_evidence = (
        record_type == "confirmed_incident" and relevance in ("direct", "indirect")
    )

    if record_type == "false_alarm" and relevance in ("direct", "indirect"):
        reason_parts.append(
            "False-alarm feedback: previously marked safe / not a production outage (preserved as context only, excluded from incident citations)"
        )
    elif record_type == "false_alarm":
        reason_parts.append(
            "Excluded: false-alarm feedback note unrelated to this PR"
        )
    elif record_type == "unverified_assessment" and relevance in ("direct", "indirect"):
        reason_parts.append(
            "Unverified assessment: not a confirmed production outage (excluded from incident evidence)"
        )
    elif record_type == "historical_feedback" and relevance in ("direct", "indirect"):
        reason_parts.append(
            "Historical feedback note: not a confirmed production outage"
        )
    elif relevance == "unrelated":
        reason_parts.append(
            "Excluded: no shared changed files, technical anchors, or failure-mode domains with this PR"
        )

    return {
        "memory_id": memory_id,
        "incident_id": incident_id,
        "text": text,
        "entities": entities_list[:5],
        "record_type": record_type,
        "relevance": relevance,
        "relevance_reason": "; ".join(reason_parts),
        "score": score,
        "scores": score_breakdown,
        "included_in_analysis": is_incident_evidence,
        "included_as_incident_evidence": is_incident_evidence,
    }


def classify_memory_batch(candidates: List[Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Cross-link record_type across memory chunks sharing an incident_id before classifying relevance."""
    incident_types: Dict[str, str] = {}
    type_priority = {
        "false_alarm": 4,
        "unverified_assessment": 3,
        "historical_feedback": 2,
        "confirmed_incident": 1,
    }
    for item in candidates:
        text = str(getattr(item, "text", "") or "").strip()
        metadata = getattr(item, "metadata", None)
        meta_dict = metadata if isinstance(metadata, dict) else None
        inc_id = extract_incident_id(text, meta_dict)
        rtype = detect_record_type(text, meta_dict)
        if inc_id:
            prev = incident_types.get(inc_id)
            if prev is None or type_priority[rtype] > type_priority[prev]:
                incident_types[inc_id] = rtype

    classified: List[Dict[str, Any]] = []
    for item in candidates:
        text = str(getattr(item, "text", "") or "").strip()
        metadata = getattr(item, "metadata", None)
        meta_dict = metadata if isinstance(metadata, dict) else None
        inc_id = extract_incident_id(text, meta_dict)
        forced_type = incident_types.get(inc_id) if inc_id else None
        classified.append(classify_memory_relevance(item, ctx, forced_record_type=forced_type))
    return classified


def select_supporting_memories(
    classified: List[Dict[str, Any]],
    max_items: int = 5,
) -> List[Dict[str, Any]]:
    """Prioritize direct confirmed incidents over indirect ones and deduplicate near-identical facts."""
    ordered = [
        m for m in classified
        if m["included_as_incident_evidence"] and m["relevance"] == "direct"
    ] + [
        m for m in classified
        if m["included_as_incident_evidence"] and m["relevance"] == "indirect"
    ]
    selected: List[Dict[str, Any]] = []
    seen_fingerprints = set()
    for mem in ordered:
        norm = re.sub(r"[^a-z0-9]+", " ", mem["text"].lower()).strip()
        fingerprint = (mem["incident_id"] or "", norm[:90])
        if fingerprint in seen_fingerprints:
            continue
        seen_fingerprints.add(fingerprint)
        selected.append(mem)
        if len(selected) >= max_items:
            break
    return selected


def select_false_alarm_matches(
    classified: List[Dict[str, Any]],
    max_items: int = 3,
) -> List[Dict[str, Any]]:
    """Collect deduplicated false-alarm records matching this PR for transparent contextual display."""
    matches = [
        m for m in classified
        if m["record_type"] == "false_alarm" and m["relevance"] in ("direct", "indirect")
    ]
    selected: List[Dict[str, Any]] = []
    seen = set()
    for mem in matches:
        key = mem.get("incident_id") or mem["text"][:80].lower()
        if key in seen:
            continue
        seen.add(key)
        selected.append(mem)
        if len(selected) >= max_items:
            break
    return selected


_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I
)


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]{4,}", (text or "").lower())
        if tok not in GENERIC_STOPWORDS and tok not in {"incident", "title", "error", "verified"}
    }


def ground_cited_incidents(
    raw_citations: Any,
    supporting_memories: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Keep only cited incidents matching supporting memories, preferring inc-* IDs and deduplicating UUID chunks."""
    if not isinstance(raw_citations, list) or not supporting_memories:
        return []

    id_to_mem: Dict[str, Dict[str, Any]] = {}
    for mem in supporting_memories:
        inc_id = str(mem.get("incident_id") or "").strip()
        mem_id = str(mem.get("memory_id") or "").strip()
        if inc_id:
            id_to_mem[inc_id.lower()] = mem
        if mem_id and mem_id.lower() not in id_to_mem:
            id_to_mem[mem_id.lower()] = mem

    normalized_items: List[Tuple[bool, Dict[str, Any], Dict[str, Any]]] = []
    for item in raw_citations:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id", "")).strip()
        if not raw_id:
            continue
        mem = id_to_mem.get(raw_id.lower())
        if mem is None:
            continue
        preferred_id = str(mem.get("incident_id") or "").strip() or raw_id
        entry = dict(item)
        if preferred_id != raw_id and str(mem.get("memory_id") or "").strip():
            entry["source_memory_id"] = str(mem.get("memory_id"))
        entry["id"] = preferred_id
        is_raw_uuid = bool(_UUID_RE.match(preferred_id))
        normalized_items.append((is_raw_uuid, entry, mem))

    # Process human-readable incident IDs (inc-*) before fallback raw UUID chunks
    normalized_items.sort(key=lambda pair: pair[0])

    grounded: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    inc_token_sets: List[set[str]] = []

    for is_raw_uuid, entry, mem in normalized_items:
        cid_norm = entry["id"].lower()
        title_norm = re.sub(r"[^a-z0-9]+", " ", str(entry.get("title", "")).lower()).strip()
        if cid_norm in seen_ids:
            continue
        if title_norm and title_norm in seen_titles:
            continue

        mem_tokens = _content_tokens(f"{mem.get('text', '')} {entry.get('title', '')} {entry.get('match_reason', '')}")
        if is_raw_uuid and inc_token_sets:
            # Suppress raw-UUID chunk duplicates representing an already-cited human-readable incident
            if any(len(mem_tokens & inc_toks) >= 2 for inc_toks in inc_token_sets):
                continue

        seen_ids.add(cid_norm)
        if title_norm:
            seen_titles.add(title_norm)
        if not is_raw_uuid:
            inc_token_sets.append(mem_tokens)
        grounded.append(entry)

    return grounded


@app.get("/health")
def health():
    return {"status": "ok", "bank_id": HINDSIGHT_BANK_ID, "model": GROQ_MODEL}


@app.post("/api/auth/login")
def auth_login(payload: LoginRequest):
    email = payload.email.strip()
    workspace = payload.workspace.strip() or "prod-core"
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid work email is required")
    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", workspace):
        raise HTTPException(status_code=400, detail="Workspace must match ^[A-Za-z0-9_-]{1,64}$")

    token = secrets.token_urlsafe(32)
    token_hash = _hash_token(token)
    now = time.time()
    expires_at = now + SESSION_TTL_SECONDS
    with _auth_lock:
        _auth_sessions[token_hash] = {
            "email": email,
            "workspace": workspace,
            "created_at": now,
            "expires_at": expires_at,
        }
    return {
        "token": token,
        "email": email,
        "workspace": workspace,
        "expires_at": expires_at,
    }


@app.get("/api/auth/session")
def auth_session(authorization: Optional[str] = Header(default=None)):
    token = _extract_bearer_token(authorization)
    session = _validate_session_token(token)
    return {
        "authenticated": True,
        "email": session["email"],
        "workspace": session["workspace"],
        "expires_at": session["expires_at"],
    }


@app.post("/api/auth/logout")
def auth_logout(
    payload: Optional[LogoutRequest] = None,
    authorization: Optional[str] = Header(default=None),
):
    token = _extract_bearer_token(authorization) or (payload.token.strip() if payload and payload.token else None)
    if not token:
        return {"status": "logged_out", "invalidated": False}
    token_hash = _hash_token(token)
    with _auth_lock:
        existed = _auth_sessions.pop(token_hash, None) is not None
        _revoked_token_hashes.add(token_hash)
    return {"status": "logged_out", "invalidated": existed}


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
    _invalidate_memory_verdict_cache()
    return {"seeded": len(SEED_INCIDENTS)}


@app.post("/api/incidents")
def log_incident(payload: IncidentRequest):
    client = get_hindsight()
    try:
        t0 = time.perf_counter()
        inc_id = f"inc-{int(time.time())}"
        record_type = (
            payload.record_type
            if payload.record_type in VALID_RECORD_TYPES
            else "confirmed_incident"
        )
        memory_text = format_incident_memory(
            {
                "id": inc_id,
                "date": "Just now",
                "title": payload.title,
                "error_log": payload.error_log,
                "diff_summary": payload.diff_summary,
                "fix": payload.fix,
            }
        )
        if record_type != "confirmed_incident":
            memory_text = f"[Record Type: {record_type}] {memory_text}"
        retain_kwargs: Dict[str, Any] = {
            "bank_id": HINDSIGHT_BANK_ID,
            "content": memory_text,
        }
        try:
            sig = inspect.signature(client.retain)
            if "metadata" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                retain_kwargs["metadata"] = {
                    "incident_id": inc_id,
                    "record_type": record_type,
                    "title": payload.title[:120],
                }
        except (TypeError, ValueError):
            pass
        _run_hindsight_op(
            client,
            lambda: client.retain(**retain_kwargs),
            operation="retain",
        )
        _invalidate_memory_verdict_cache()
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "status": "retained",
            "incident_id": inc_id,
            "record_type": record_type,
            "latency_ms": latency_ms,
        }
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


def _safe_groq_detail(exc: Exception) -> str:
    msg = re.sub(r"\bgsk_[A-Za-z0-9_-]+\b", "[redacted]", str(exc)).strip()
    return msg[:300] if msg else exc.__class__.__name__


def _parse_retry_after_seconds(exc: Exception) -> Optional[float]:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if headers:
        raw_ra = headers.get("retry-after") or headers.get("Retry-After")
        if raw_ra is not None:
            try:
                val = float(str(raw_ra).strip())
                if math.isfinite(val) and val >= 0:
                    return val
            except ValueError:
                pass
    text = str(exc)
    match = re.search(
        r"try again in\s+(?:(\d+)h)?(?:(\d+)m)?(\d+(?:\.\d+)?)s",
        text,
        re.IGNORECASE,
    )
    if match:
        hours = float(match.group(1) or 0)
        mins = float(match.group(2) or 0)
        secs = float(match.group(3) or 0)
        return hours * 3600.0 + mins * 60.0 + secs
    return None


def _classify_rate_limit_error(exc: RateLimitError) -> Tuple[str, bool, Optional[float]]:
    """Return (limit_kind, is_daily_quota_exhausted, retry_after_seconds)."""
    body_text = ""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err_obj = body.get("error") if isinstance(body.get("error"), dict) else body
        body_text = str(err_obj.get("message") or err_obj or "")
    elif body:
        body_text = str(body)

    combined = f"{exc} {body_text}".lower()
    retry_after = _parse_retry_after_seconds(exc)

    if any(tok in combined for tok in ("requests per day", "(rpd)", "daily request")):
        return ("RPD", True, retry_after)
    if any(tok in combined for tok in ("tokens per day", "(tpd)", "daily token")):
        return ("TPD", True, retry_after)
    if "daily limit" in combined or "per day" in combined:
        return ("daily quota", True, retry_after)
    if any(tok in combined for tok in ("requests per minute", "(rpm)")):
        return ("RPM", False, retry_after)
    if any(tok in combined for tok in ("tokens per minute", "(tpm)")):
        return ("TPM", False, retry_after)
    return ("rate limit", False, retry_after)


def _candidate_groq_models() -> List[str]:
    models: List[str] = []
    for m in [GROQ_MODEL, *GROQ_FALLBACK_MODELS]:
        clean = m.strip()
        if clean and clean not in models:
            models.append(clean)
    return models or ["openai/gpt-oss-120b"]


def _parse_json_object(raw_content: str, operation: str) -> Dict[str, Any]:
    text = (raw_content or "").strip()
    if not text:
        raise HTTPException(
            status_code=502,
            detail=f"LLM returned an empty response during {operation}.",
        )
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            logger.warning("Malformed JSON from Groq during %s (len=%d)", operation, len(text))
            raise HTTPException(
                status_code=502,
                detail=f"LLM returned invalid JSON during {operation}.",
            )
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            logger.warning("Malformed extracted JSON from Groq during %s: %s", operation, exc)
            raise HTTPException(
                status_code=502,
                detail=f"LLM returned invalid JSON during {operation}.",
            ) from exc
    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=502,
            detail=f"LLM returned non-object JSON during {operation}.",
        )
    return parsed


def _invoke_single_groq_model(
    groq: Groq,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    *,
    operation: str,
    temperature: float,
    max_tokens: int,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {
        "model": model_name,
        "temperature": temperature,
        "max_completion_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "timeout": GROQ_TIMEOUT_SECONDS,
    }
    if "gpt-oss" in model_name.lower():
        kwargs["reasoning_effort"] = "low"

    rl_attempt = 0
    transient_attempt = 0

    while True:
        try:
            completion = groq.chat.completions.create(**kwargs)
            choices = getattr(completion, "choices", None) or []
            content = (
                getattr(getattr(choices[0], "message", None), "content", "")
                if choices
                else ""
            )
            return _parse_json_object(content or "", operation)
        except BadRequestError as exc:
            if "json_validate_failed" in str(exc).lower() and "response_format" in kwargs:
                logger.warning(
                    "Groq json_validate_failed on %s during %s, retrying without response_format",
                    model_name,
                    operation,
                )
                kwargs.pop("response_format", None)
                continue
            raise
        except RateLimitError as exc:
            limit_kind, is_daily_quota, retry_after = _classify_rate_limit_error(exc)
            if is_daily_quota:
                logger.warning(
                    "Groq daily quota exhausted (%s) on %s during %s: %s",
                    limit_kind,
                    model_name,
                    operation,
                    _safe_groq_detail(exc),
                )
                raise
            if retry_after is not None and retry_after > MAX_RETRY_WAIT_SECONDS:
                logger.warning(
                    "Groq %s Retry-After (%.1fs) exceeds bounded wait on %s during %s",
                    limit_kind,
                    retry_after,
                    model_name,
                    operation,
                )
                raise
            if rl_attempt >= MAX_RATE_LIMIT_RETRIES:
                raise
            backoff = 0.75 * (2**rl_attempt)
            wait_seconds = min(
                MAX_RETRY_WAIT_SECONDS,
                max(retry_after or 0.0, backoff),
            )
            logger.info(
                "Groq temporary %s on %s during %s; retrying in %.2fs (%d/%d)",
                limit_kind,
                model_name,
                operation,
                wait_seconds,
                rl_attempt + 1,
                MAX_RATE_LIMIT_RETRIES,
            )
            time.sleep(wait_seconds)
            rl_attempt += 1
        except (APIConnectionError, APIStatusError) as exc:
            status = getattr(exc, "status_code", None)
            is_retryable = isinstance(exc, APIConnectionError) or (
                isinstance(status, int) and status >= 500
            )
            if not is_retryable or transient_attempt >= MAX_TRANSIENT_RETRIES:
                raise
            logger.info(
                "Transient Groq error on %s during %s; retrying in 0.50s",
                model_name,
                operation,
            )
            time.sleep(0.5)
            transient_attempt += 1


def _call_groq_json(
    system_prompt: str,
    user_prompt: str,
    *,
    operation: str,
    temperature: float = 0.0,
    max_tokens: int = MAX_COMPLETION_TOKENS_ANALYZE,
) -> Dict[str, Any]:
    """Call Groq chat completions with bounded retries and explicit HTTP error mapping."""
    groq = get_groq()
    candidates = _candidate_groq_models()
    last_exc: Optional[Exception] = None
    last_model = candidates[0]

    for idx, model_name in enumerate(candidates):
        last_model = model_name
        try:
            return _invoke_single_groq_model(
                groq,
                model_name,
                system_prompt,
                user_prompt,
                operation=operation,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except RateLimitError as exc:
            last_exc = exc
            if idx < len(candidates) - 1:
                logger.warning(
                    "Falling back from rate-limited Groq model %s to %s",
                    model_name,
                    candidates[idx + 1],
                )
                continue
            _raise_groq_http_error(exc, operation, model_name=model_name)
        except Exception as exc:
            _raise_groq_http_error(exc, operation, model_name=model_name)

    assert last_exc is not None
    _raise_groq_http_error(last_exc, operation, model_name=last_model)
    return {}


def _raise_groq_http_error(
    exc: Exception, operation: str, *, model_name: str = GROQ_MODEL
) -> None:
    """Map Groq SDK failures into explicit HTTP errors without leaking credentials."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
        logger.error("Groq auth/permission failure during %s: %s", operation, _safe_groq_detail(exc))
        raise HTTPException(
            status_code=502,
            detail=f"Groq API authentication failed during {operation}. Check GROQ_API_KEY configuration.",
        ) from exc
    if isinstance(exc, RateLimitError):
        limit_kind, is_daily_quota, retry_after = _classify_rate_limit_error(exc)
        safe_reason = _safe_groq_detail(exc)
        headers = (
            {"Retry-After": str(max(1, int(math.ceil(retry_after))))}
            if retry_after is not None and retry_after > 0
            else None
        )
        if is_daily_quota:
            logger.warning(
                "Groq daily quota exhausted (%s) on %s during %s: %s",
                limit_kind,
                model_name,
                operation,
                safe_reason,
            )
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Groq daily quota exhausted ({limit_kind}) for model '{model_name}' during {operation}. "
                    f"Wait for daily reset or update GROQ_API_KEY plan/limits. ({safe_reason})"
                ),
                headers=headers,
            ) from exc

        wait_hint = (
            f"{int(math.ceil(retry_after))}s"
            if retry_after is not None and retry_after > 0
            else "a moment"
        )
        logger.warning(
            "Groq rate limit (%s) hit on %s during %s: %s",
            limit_kind,
            model_name,
            operation,
            safe_reason,
        )
        raise HTTPException(
            status_code=429,
            detail=(
                f"Groq rate limit ({limit_kind}) exceeded for model '{model_name}' during {operation}. "
                f"Retry in {wait_hint}. ({safe_reason})"
            ),
            headers=headers,
        ) from exc
    if isinstance(exc, APITimeoutError):
        logger.warning("Groq timeout during %s: %s", operation, _safe_groq_detail(exc))
        raise HTTPException(
            status_code=504,
            detail=f"LLM analysis timed out during {operation}. Please try again.",
        ) from exc
    if isinstance(exc, BadRequestError):
        logger.warning("Groq rejected request during %s: %s", operation, _safe_groq_detail(exc))
        raise HTTPException(
            status_code=400,
            detail=f"LLM rejected {operation} request: {_safe_groq_detail(exc)}",
        ) from exc
    if isinstance(exc, (APIConnectionError, APIStatusError)):
        logger.error("Groq API error during %s: %s", operation, _safe_groq_detail(exc))
        raise HTTPException(
            status_code=502,
            detail=f"LLM service error during {operation}: {_safe_groq_detail(exc)}",
        ) from exc
    logger.exception("Unexpected LLM error during %s", operation)
    raise HTTPException(
        status_code=502,
        detail=f"LLM analysis failed during {operation}: {_safe_groq_detail(exc)}",
    ) from exc


@app.post("/api/parse-incident")
def parse_incident_log(payload: ParseIncidentRequest):
    if not payload.raw_log or not payload.raw_log.strip():
        raise HTTPException(status_code=400, detail="raw_log must not be empty.")
    system_prompt = (
        "Extract a production incident JSON from the log:\n"
        '{"title":"short title","error_log":"key error line",'
        '"diff_summary":"likely trigger","fix":"actionable fix"}'
    )
    parsed = _call_groq_json(
        system_prompt,
        payload.raw_log[:4000],
        operation="incident log extraction",
        temperature=0.1,
        max_tokens=MAX_COMPLETION_TOKENS_PARSE,
    )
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


BASE_SCORING_RUBRIC = (
    "Scoring scale and criteria (use strictly and consistently):\n"
    "- LOW (0-25): Safe additive/refactor/test/type changes with no clear production outage vector.\n"
    "- MEDIUM (26-59): Moderate runtime risk, missing edge-case guard, or config concern without known outage history.\n"
    "- HIGH (60-84): Strong production risk (unvalidated critical config/secrets, breaking infra change, or verified historical match).\n"
    "- CRITICAL (85-100): Imminent outage or security bypass matching a critical historical incident.\n"
)


def _is_valid_score(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def compute_memory_impact(
    baseline_score: Any,
    memory_score: Any,
    baseline_level: Optional[str] = None,
    memory_level: Optional[str] = None,
    false_alarm_context_count: int = 0,
    *,
    hindsight_status: str = "ok",
    total_retrieved: int = 0,
    relevant_count: int = 0,
    memories_used: int = 0,
    used_incident_ids: Optional[List[str]] = None,
    false_alarm_downrank_used: bool = False,
) -> Dict[str, Any]:
    """Derive memory impact and 4-state influence status from verified evidence and score delta."""
    valid_baseline = _is_valid_score(baseline_score)
    valid_memory = _is_valid_score(memory_score)
    used_ids = list(used_incident_ids or [])

    if not valid_baseline or not valid_memory:
        status = (
            "MEMORY UNAVAILABLE" if hindsight_status == "unavailable" else "UNKNOWN"
        )
        reason = (
            "Hindsight memory service was unavailable and a risk score was missing."
            if hindsight_status == "unavailable"
            else "One or more risk scores were unavailable, so memory impact could not be computed."
        )
        return {
            "has_impact": False,
            "impact_label": "Unknown impact",
            "assessment_change": "Score unavailable",
            "influence_status": status,
            "influence_reason": reason,
            "score_delta": None,
            "baseline_risk_level": baseline_level,
            "baseline_risk_score": baseline_score if valid_baseline else None,
            "false_alarm_context_count": false_alarm_context_count,
            "memories_retrieved_count": total_retrieved,
            "memories_relevant_count": relevant_count,
            "memories_used_count": memories_used,
            "used_incident_ids": used_ids,
        }

    b_score = int(round(baseline_score)) if float(baseline_score).is_integer() else baseline_score
    m_score = int(round(memory_score)) if float(memory_score).is_integer() else memory_score
    score_delta = m_score - b_score
    if isinstance(score_delta, float) and score_delta.is_integer():
        score_delta = int(score_delta)

    level_changed = bool(baseline_level and memory_level and baseline_level != memory_level)
    level_transition = (
        f" ({baseline_level} → {memory_level})" if level_changed else ""
    )
    ids_label = ", ".join(used_ids) if used_ids else "retrieved historical evidence"

    score_impact_label = (
        "Increased risk"
        if score_delta > 0
        else "Reduced risk"
        if score_delta < 0
        else "No impact"
    )
    score_change_text = (
        f"Risk increased by +{score_delta} pts{level_transition}"
        if score_delta > 0
        else f"Risk reduced by -{abs(score_delta)} pts{level_transition}"
        if score_delta < 0
        else f"Score unchanged ({m_score}/100)"
    )

    if hindsight_status == "unavailable":
        return {
            "has_impact": False,
            "impact_label": score_impact_label,
            "assessment_change": score_change_text,
            "influence_status": "MEMORY UNAVAILABLE",
            "influence_reason": (
                "Hindsight memory service was unavailable, so this verdict reflects stateless code analysis only."
            ),
            "score_delta": score_delta,
            "baseline_risk_level": baseline_level,
            "baseline_risk_score": b_score,
            "false_alarm_context_count": false_alarm_context_count,
            "memories_retrieved_count": total_retrieved,
            "memories_relevant_count": 0,
            "memories_used_count": 0,
            "used_incident_ids": [],
        }

    material_evidence_used = (
        (relevant_count > 0 or false_alarm_downrank_used)
        and memories_used > 0
        and (score_delta != 0 or level_changed)
    )

    if material_evidence_used:
        if score_delta > 0:
            reason = (
                f"Relevant historical incident evidence ({ids_label}) increased the risk score by +{score_delta} pts{level_transition}."
            )
        elif score_delta < 0:
            reason = (
                f"Direct false-alarm feedback ({ids_label}) reduced the false-positive risk score by -{abs(score_delta)} pts{level_transition}."
                if false_alarm_downrank_used
                else f"Relevant historical evidence ({ids_label}) reduced the risk score by -{abs(score_delta)} pts{level_transition}."
            )
        else:
            reason = (
                f"Relevant historical evidence ({ids_label}) changed the risk category{level_transition}."
            )
        return {
            "has_impact": True,
            "impact_label": score_impact_label,
            "assessment_change": score_change_text,
            "influence_status": "MEMORY-INFLUENCED",
            "influence_reason": reason,
            "score_delta": score_delta,
            "baseline_risk_level": baseline_level,
            "baseline_risk_score": b_score,
            "false_alarm_context_count": false_alarm_context_count,
            "memories_retrieved_count": total_retrieved,
            "memories_relevant_count": relevant_count,
            "memories_used_count": memories_used,
            "used_incident_ids": used_ids,
        }

    if relevant_count > 0 or false_alarm_context_count > 0:
        if relevant_count > 0 and memories_used == 0:
            reason = (
                "Historical incident evidence was retrieved, but it was not cited as actionable risk evidence; the baseline score was preserved."
            )
        elif false_alarm_context_count > 0 and relevant_count == 0:
            reason = (
                "Similar historical false-alarm feedback was retrieved, and no confirmed incident evidence changed the baseline score."
            )
        else:
            reason = (
                "Historical incident evidence was retrieved, but it did not provide sufficient additional risk evidence to change the baseline score."
            )
        return {
            "has_impact": False,
            "impact_label": score_impact_label,
            "assessment_change": score_change_text,
            "influence_status": "MEMORY-RETRIEVED, NO MATERIAL IMPACT",
            "influence_reason": reason,
            "score_delta": score_delta,
            "baseline_risk_level": baseline_level,
            "baseline_risk_score": b_score,
            "false_alarm_context_count": false_alarm_context_count,
            "memories_retrieved_count": total_retrieved,
            "memories_relevant_count": relevant_count,
            "memories_used_count": memories_used,
            "used_incident_ids": used_ids,
        }

    no_rel_reason = (
        f"Retrieved {total_retrieved} historical record(s), but none matched the files or failure patterns in this PR; the baseline score was preserved."
        if total_retrieved > 0
        else "No relevant historical incident evidence was found for this PR; the baseline score was preserved."
    )
    return {
        "has_impact": False,
        "impact_label": score_impact_label,
        "assessment_change": score_change_text,
        "influence_status": "NO RELEVANT MEMORY",
        "influence_reason": no_rel_reason,
        "score_delta": score_delta,
        "baseline_risk_level": baseline_level,
        "baseline_risk_score": b_score,
        "false_alarm_context_count": false_alarm_context_count,
        "memories_retrieved_count": total_retrieved,
        "memories_relevant_count": 0,
        "memories_used_count": 0,
        "used_incident_ids": [],
    }


def _score_to_risk_level(score: int) -> str:
    if score >= 85:
        return "CRITICAL"
    if score >= 60:
        return "HIGH"
    if score >= 26:
        return "MEDIUM"
    return "LOW"


def _as_str_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _normalize_verdict(parsed: Dict[str, Any]) -> Dict[str, Any]:
    raw_score = parsed.get("risk_score", 20)
    if isinstance(raw_score, bool):
        score = 20
    else:
        try:
            f_score = float(raw_score)
            score = max(0, min(100, int(round(f_score)))) if math.isfinite(f_score) else 20
        except (TypeError, ValueError):
            score = 20
    level = _score_to_risk_level(score)
    raw_cited = parsed.get("cited_incidents")
    cited = [c for c in raw_cited if isinstance(c, dict)] if isinstance(raw_cited, list) else []
    return {
        "risk_level": level,
        "risk_score": score,
        "headline": str(parsed.get("headline") or "Pre-flight check completed"),
        "explanation": str(parsed.get("explanation") or ""),
        "blast_radius": _as_str_list(parsed.get("blast_radius")),
        "checklist": _as_str_list(parsed.get("checklist")),
        "cited_incidents": cited,
    }


class _InflightBaseline:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[Exception] = None


def run_stateless_assessment(diff_text: str) -> Dict[str, Any]:
    """Run the deterministic baseline PR assessment with singleflight sharing and safe prompt caching."""
    prompt_diff = diff_text[:MAX_PROMPT_DIFF_CHARS]
    diff_hash = hashlib.sha256(prompt_diff.encode("utf-8", errors="ignore")).hexdigest()
    cache_key = (GROQ_MODEL, diff_hash)
    inflight: Optional[_InflightBaseline] = None
    is_leader = False

    while True:
        now = time.monotonic()
        with _baseline_cache_lock:
            cached = _baseline_cache.get(cache_key)
            if cached and (now - cached[0]) < BASELINE_CACHE_TTL_SECONDS:
                return json.loads(json.dumps(cached[1]))
            existing_inflight = _baseline_inflight.get(cache_key)
            if existing_inflight is None:
                inflight = _InflightBaseline()
                _baseline_inflight[cache_key] = inflight
                is_leader = True
                break
        completed = existing_inflight.event.wait(timeout=GROQ_TIMEOUT_SECONDS + 15.0)
        if not completed:
            raise HTTPException(
                status_code=504,
                detail="Stateless risk analysis timed out waiting for concurrent baseline.",
            )
        if existing_inflight.error is not None:
            raise existing_inflight.error
        if existing_inflight.result is not None:
            return json.loads(json.dumps(existing_inflight.result))

    try:
        system_prompt = (
            "Kedge pre-flight PR analyzer (stateless). Return ONLY JSON:\n"
            '{"risk_level":"CRITICAL"|"HIGH"|"MEDIUM"|"LOW","risk_score":0-100,'
            '"headline":"concise 1-line summary","explanation":"2 concise sentences grounded in diff",'
            '"blast_radius":["service"],"checklist":["step 1"],"cited_incidents":[]}\n'
            f"{BASE_SCORING_RUBRIC}"
            "Evaluate ONLY the diff. Keep cited_incidents=[] and blast_radius=[] for LOW risk."
        )
        user_prompt = f"Diff:\n```\n{prompt_diff}\n```"
        parsed = _call_groq_json(
            system_prompt,
            user_prompt,
            operation="stateless risk analysis",
            temperature=0.0,
            max_tokens=MAX_COMPLETION_TOKENS_ANALYZE,
        )
        verdict = _normalize_verdict(parsed)
        verdict["cited_incidents"] = []
        if verdict["risk_level"] == "LOW":
            verdict["blast_radius"] = []

        with _baseline_cache_lock:
            if len(_baseline_cache) >= 64:
                _baseline_cache.clear()
            _baseline_cache[cache_key] = (time.monotonic(), json.loads(json.dumps(verdict)))

        if inflight is not None:
            inflight.result = json.loads(json.dumps(verdict))
        return verdict
    except Exception as exc:
        if inflight is not None:
            inflight.error = exc
        raise
    finally:
        if is_leader and inflight is not None:
            with _baseline_cache_lock:
                _baseline_inflight.pop(cache_key, None)
            inflight.event.set()


def run_memory_grounded_assessment(
    diff_text: str,
    baseline: Dict[str, Any],
    supporting_memories: List[Dict[str, Any]],
    pattern_insight: str,
) -> Dict[str, Any]:
    """Re-evaluate risk using baseline assessment plus verified relevant Hindsight memories."""
    prompt_diff = diff_text[:MAX_PROMPT_DIFF_CHARS]
    diff_hash = hashlib.sha256(prompt_diff.encode("utf-8", errors="ignore")).hexdigest()
    baseline_hash = hashlib.sha256(
        json.dumps(
            {
                "risk_level": baseline.get("risk_level"),
                "risk_score": baseline.get("risk_score"),
                "headline": baseline.get("headline"),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    memories_sig = [
        (m.get("incident_id") or m.get("memory_id"), m.get("relevance"), m.get("text", "")[:200])
        for m in supporting_memories
    ]
    memories_hash = hashlib.sha256(json.dumps(memories_sig).encode("utf-8")).hexdigest()
    reflect_hash = hashlib.sha256(pattern_insight.encode("utf-8")).hexdigest()
    mem_cache_key = (GROQ_MODEL, diff_hash, baseline_hash, memories_hash, reflect_hash)

    with _memory_cache_lock:
        cached = _memory_verdict_cache.get(mem_cache_key)
        if cached and (time.monotonic() - cached[0]) < MEMORY_CACHE_TTL_SECONDS:
            return json.loads(json.dumps(cached[1]))

    memory_block = "\n".join(
        f"- [{m['relevance'].upper()} | id={m.get('incident_id') or m['memory_id']}] "
        f"{m['text'][:420]} ({m['relevance_reason'][:140]})"
        for m in supporting_memories
    )
    system_prompt = (
        "Kedge pre-flight PR analyzer (memory-grounded). Return ONLY JSON:\n"
        '{"risk_level":"CRITICAL"|"HIGH"|"MEDIUM"|"LOW","risk_score":0-100,'
        '"headline":"concise warning","explanation":"2 sentences citing matched evidence (direct vs indirect)",'
        '"blast_radius":["affected service"],"checklist":["step 1"],'
        '"cited_incidents":[{"id":"inc-01","date":"14d ago","title":"...","match_reason":"..."}]}\n'
        f"{BASE_SCORING_RUBRIC}"
        "Rules: 1) Start from Baseline Assessment; increase risk ONLY for verified historical failure risk, or decrease risk when verified historical context/mitigations justify lower risk. If memory adds no material difference, keep Baseline score unchanged, keep blast_radius=[] when risk_level is LOW. "
        "2) Never treat False Alarm notes as outages. 3) Cite ONLY IDs present in Relevant Memories (prefer inc-* IDs over raw UUIDs). "
        "4) Explain any score delta from baseline using cited evidence."
    )
    user_prompt = (
        f"Diff:\n```\n{prompt_diff}\n```\n"
        f"Baseline: {baseline['risk_level']} ({baseline['risk_score']}/100) - {baseline['headline']}\n"
        f"Relevant Memories:\n{memory_block}\n"
        f"Reflect Pattern: {pattern_insight or 'N/A'}"
    )

    parsed = _call_groq_json(
        system_prompt,
        user_prompt,
        operation="memory-grounded risk analysis",
        temperature=0.0,
        max_tokens=MAX_COMPLETION_TOKENS_ANALYZE,
    )
    verdict = _normalize_verdict(parsed)
    if verdict["risk_level"] == "LOW":
        verdict["blast_radius"] = []
    verdict["cited_incidents"] = ground_cited_incidents(
        verdict.get("cited_incidents", []), supporting_memories
    )
    with _memory_cache_lock:
        if len(_memory_verdict_cache) >= 64:
            _memory_verdict_cache.clear()
        _memory_verdict_cache[mem_cache_key] = (
            time.monotonic(),
            json.loads(json.dumps(verdict)),
        )
    return verdict


def _build_stateless_response(baseline: Dict[str, Any], signals: List[str]) -> Dict[str, Any]:
    return {
        **json.loads(json.dumps(baseline)),
        "pattern_insight": "",
        "memory_impact": {
            "has_impact": False,
            "impact_label": "Stateless baseline",
            "assessment_change": "Memory disabled",
            "influence_status": "STATELESS",
            "influence_reason": "Hindsight incident memory disabled for stateless baseline.",
            "score_delta": 0,
            "baseline_risk_level": baseline["risk_level"],
            "baseline_risk_score": baseline["risk_score"],
            "false_alarm_context_count": 0,
            "memories_retrieved_count": 0,
            "memories_relevant_count": 0,
            "memories_used_count": 0,
            "used_incident_ids": [],
        },
        "inspector": {
            "signals_extracted": signals,
            "recall_latency_ms": 0,
            "reflect_latency_ms": 0,
            "memories_matched": 0,
            "memories_used": 0,
            "used_incident_ids": [],
            "raw_memories": [],
            "total_retrieved": 0,
            "relevant_count": 0,
            "direct_count": 0,
            "indirect_count": 0,
            "excluded_count": 0,
            "false_alarm_count": 0,
            "unverified_count": 0,
            "feedback_count": 0,
            "supporting_incident_ids": [],
            "false_alarm_matches": [],
            "recalled_memories": [],
            "hindsight_status": "disabled",
            "memory_error": None,
        },
    }


@app.post("/api/analyze")
def analyze_diff(payload: AnalyzeRequest):
    if not payload.diff_text or not payload.diff_text.strip():
        raise HTTPException(status_code=400, detail="Diff text cannot be empty.")
    ctx = extract_diff_context(payload.diff_text)
    signals = ctx["signals"]
    baseline = run_stateless_assessment(payload.diff_text)

    if not payload.use_memory:
        return _build_stateless_response(baseline, signals)

    raw_memories: List[str] = []
    classified_memories: List[Dict[str, Any]] = []
    supporting_memories: List[Dict[str, Any]] = []
    false_alarm_matches: List[Dict[str, Any]] = []
    recall_latency_ms = 0
    pattern_insight = ""
    reflect_latency_ms = 0
    total_retrieved = 0
    hindsight_status = "ok"
    memory_error: Optional[str] = None

    try:
        hindsight = get_hindsight()
    except HTTPException as exc:
        hindsight = None
        hindsight_status = "unavailable"
        memory_error = str(exc.detail)
        logger.warning("Hindsight client unavailable, falling back to stateless: %s", exc.detail)

    if hindsight is not None:
        try:
            query = build_recall_query(ctx)
            t0 = time.perf_counter()
            result = _run_hindsight_op(
                hindsight,
                lambda: hindsight.recall(bank_id=HINDSIGHT_BANK_ID, query=query),
                operation="recall",
            )
            recall_latency_ms = int((time.perf_counter() - t0) * 1000)
            candidates = [
                m for m in (getattr(result, "results", []) or [])
                if getattr(m, "text", None)
            ][:10]
            total_retrieved = len(candidates)

            classified_memories = classify_memory_batch(candidates, ctx)
            supporting_memories = select_supporting_memories(classified_memories, max_items=5)
            false_alarm_matches = select_false_alarm_matches(classified_memories, max_items=3)
            raw_memories = [m["text"] for m in supporting_memories]

            if supporting_memories:
                supporting_ids = sorted(
                    {m["incident_id"] for m in supporting_memories if m.get("incident_id")}
                )
                supporting_context = "\n".join(
                    f"- [{m['relevance'].upper()} | {m.get('incident_id') or m['memory_id']}] {m['text']}"
                    for m in supporting_memories
                )
                try:
                    t1 = time.perf_counter()
                    reflect_res = _run_hindsight_op(
                        hindsight,
                        lambda: hindsight.reflect(
                            bank_id=HINDSIGHT_BANK_ID,
                            query=(
                                "In at most 2 concise plain-text sentences (no markdown headers, no bullets, no asterisks), "
                                "summarize recurring failure patterns and blast radius ONLY across the directly or indirectly "
                                f"relevant confirmed incidents ({', '.join(supporting_ids) or 'matched records'}). "
                                "Distinguish direct matches from indirect patterns, and do NOT pull in unrelated infrastructure incidents or false alarms."
                            ),
                            context=f"Relevant confirmed incidents for signals ({', '.join(signals)}):\n{supporting_context}",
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
                    logger.warning("Hindsight reflect unavailable: %s", exc.detail)
                    pattern_insight = ""
                except Exception as exc:
                    logger.warning("Hindsight reflect unavailable: %s", exc)
                    pattern_insight = ""
        except HTTPException as exc:
            hindsight_status = "unavailable"
            memory_error = str(exc.detail)
            logger.warning("Hindsight recall failed, falling back to stateless: %s", exc.detail)
            classified_memories = []
            supporting_memories = []
            false_alarm_matches = []
            raw_memories = []
            total_retrieved = 0
        except Exception as exc:
            hindsight_status = "unavailable"
            memory_error = str(exc)
            logger.warning("Hindsight recall error, falling back to stateless: %s", exc)
            classified_memories = []
            supporting_memories = []
            false_alarm_matches = []
            raw_memories = []
            total_retrieved = 0
        finally:
            if hasattr(hindsight, "close"):
                hindsight.close()

    direct_count = sum(
        1 for m in classified_memories if m["included_as_incident_evidence"] and m["relevance"] == "direct"
    )
    indirect_count = sum(
        1 for m in classified_memories if m["included_as_incident_evidence"] and m["relevance"] == "indirect"
    )
    relevant_count = direct_count + indirect_count
    false_alarm_count = sum(1 for m in classified_memories if m["record_type"] == "false_alarm")
    unverified_count = sum(
        1
        for m in classified_memories
        if m["record_type"] == "unverified_assessment" and m["relevance"] in ("direct", "indirect")
    )
    feedback_count = sum(
        1
        for m in classified_memories
        if m["record_type"] == "historical_feedback" and m["relevance"] in ("direct", "indirect")
    )
    excluded_count = sum(
        1
        for m in classified_memories
        if not m["included_as_incident_evidence"] and m["record_type"] != "false_alarm"
    )
    supporting_incident_ids = []
    seen_inc_ids = set()
    for m in supporting_memories:
        cid = m.get("incident_id")
        if cid and cid not in seen_inc_ids:
            seen_inc_ids.add(cid)
            supporting_incident_ids.append(cid)

    false_alarm_downrank_used = False
    used_incident_ids: List[str] = []

    if not supporting_memories:
        # Preserve baseline assessment with zero artificial adjustment when no confirmed incidents match
        final_verdict = json.loads(json.dumps(baseline))
        fa_ids = [m["incident_id"] or m["memory_id"] for m in false_alarm_matches if m.get("incident_id") or m.get("memory_id")]
        fa_id_text = f" ({', '.join(fa_ids)})" if fa_ids else ""
        if hindsight_status == "unavailable":
            note = "Hindsight memory was unavailable, so this verdict reflects stateless analysis only."
        elif false_alarm_matches:
            note = (
                f"No confirmed production incidents matched this PR. A similar historical assessment{fa_id_text} "
                "was previously marked as a false alarm (no production outage occurred)."
            )
        else:
            note = "No confirmed production incidents matching these files or changes were retrieved from memory."

        base_expl = final_verdict["explanation"].strip()
        if note.lower() not in base_expl.lower():
            final_verdict["explanation"] = f"{base_expl} {note}".strip()
        final_verdict["cited_incidents"] = []

        # False-alarm downrank learning: if stateless flagged a false-positive warning (>25)
        # while a direct prior false alarm matched this exact pattern, reduce to LOW (15)
        has_direct_fa = any(m["relevance"] == "direct" for m in false_alarm_matches)
        if has_direct_fa and baseline["risk_score"] > 25:
            final_verdict["risk_level"] = "LOW"
            final_verdict["risk_score"] = 15
            final_verdict["blast_radius"] = []
            false_alarm_downrank_used = True
            used_incident_ids = [
                m["incident_id"] or m["memory_id"]
                for m in false_alarm_matches
                if m.get("relevance") == "direct" and (m.get("incident_id") or m.get("memory_id"))
            ]
    else:
        final_verdict = run_memory_grounded_assessment(
            payload.diff_text,
            baseline,
            supporting_memories,
            pattern_insight,
        )
        used_incident_ids = [
            str(c.get("id")).strip()
            for c in final_verdict.get("cited_incidents", [])
            if c.get("id")
        ]
        # Prevent ungrounded score drift if the LLM ignored/failed to use retrieved memories
        if not used_incident_ids:
            final_verdict["risk_level"] = baseline["risk_level"]
            final_verdict["risk_score"] = baseline["risk_score"]
            final_verdict["blast_radius"] = list(baseline.get("blast_radius") or [])
            no_use_note = (
                "Historical incident evidence was retrieved, but it was not cited as actionable risk evidence; "
                "the baseline score was preserved."
            )
            expl = final_verdict["explanation"].strip()
            if no_use_note.lower() not in expl.lower():
                final_verdict["explanation"] = f"{expl} {no_use_note}".strip()
        elif (
            final_verdict["risk_score"] == baseline["risk_score"]
            and final_verdict["risk_level"] == baseline["risk_level"]
        ):
            same_score_note = (
                "Historical incident evidence was retrieved, but it did not provide sufficient additional risk evidence to change the baseline score."
            )
            expl = final_verdict["explanation"].strip()
            if same_score_note.lower() not in expl.lower():
                final_verdict["explanation"] = f"{expl} {same_score_note}".strip()

    memories_used = len(used_incident_ids)
    memory_impact = compute_memory_impact(
        baseline.get("risk_score"),
        final_verdict.get("risk_score"),
        baseline_level=baseline.get("risk_level"),
        memory_level=final_verdict.get("risk_level"),
        false_alarm_context_count=len(false_alarm_matches),
        hindsight_status=hindsight_status,
        total_retrieved=total_retrieved,
        relevant_count=relevant_count,
        memories_used=memories_used,
        used_incident_ids=used_incident_ids,
        false_alarm_downrank_used=false_alarm_downrank_used,
    )

    return {
        **final_verdict,
        "pattern_insight": pattern_insight,
        "memory_impact": memory_impact,
        "stateless_assessment": _build_stateless_response(baseline, signals),
        "inspector": {
            "signals_extracted": signals,
            "recall_latency_ms": recall_latency_ms,
            "reflect_latency_ms": reflect_latency_ms,
            "memories_matched": len(supporting_memories),
            "memories_used": memories_used,
            "used_incident_ids": used_incident_ids,
            "raw_memories": raw_memories,
            "total_retrieved": total_retrieved,
            "relevant_count": relevant_count,
            "direct_count": direct_count,
            "indirect_count": indirect_count,
            "excluded_count": excluded_count,
            "false_alarm_count": false_alarm_count,
            "unverified_count": unverified_count,
            "feedback_count": feedback_count,
            "supporting_incident_ids": supporting_incident_ids,
            "false_alarm_matches": false_alarm_matches,
            "recalled_memories": classified_memories,
            "hindsight_status": hindsight_status,
            "memory_error": memory_error,
        },
    }
