SEED_INCIDENTS = [
    {
        "id": "inc-01",
        "date": "14 days ago",
        "title": "Render 502 Outage on /webhook",
        "error_log": "KeyError: 'WEBHOOK_SECRET' in backend/auth.py line 46 during gunicorn worker boot",
        "diff_summary": "Added strict os.environ['WEBHOOK_SECRET'] HMAC check in backend/auth.py",
        "fix": "Confirm WEBHOOK_SECRET is provisioned in Render Dashboard -> Environment and use os.environ.get() with startup validation",
    },
    {
        "id": "inc-02",
        "date": "21 days ago",
        "title": "Zoho Mail Delivery Drop (SPF TXT Collision)",
        "error_log": "550 5.7.26 SPF validation failed: include:zoho.com missing from root TXT record",
        "diff_summary": "Replaced root TXT record in infra/dns.tf with Mailgun SPF only",
        "fix": "Merge SPF mechanisms into a single TXT record: v=spf1 include:zoho.com include:mailgun.org ~all",
    },
    {
        "id": "inc-03",
        "date": "9 days ago",
        "title": "Vercel Edge Runtime 25s Timeout & Node Crypto Crash",
        "error_log": "504 GATEWAY_TIMEOUT / ReferenceError: fs is not defined on /api/export",
        "diff_summary": "Switched src/app/api/export/route.ts runtime to edge in vercel.json",
        "fix": "Keep /api/export on Node.js runtime with maxDuration: 60 and avoid edge runtime for heavy exports",
    },
    {
        "id": "inc-04",
        "date": "31 days ago",
        "title": "Groq Rate-Limit Cascade Without Fallback",
        "error_log": "groq.RateLimitError: 429 Too Many Requests on qwen/qwen3-32b during traffic spike",
        "diff_summary": "Removed fallback model retry loop in llm_client.py",
        "fix": "Enable exponential backoff and fallback to openai/gpt-oss-120b on HTTP 429",
    },
    {
        "id": "inc-05",
        "date": "42 days ago",
        "title": "CORS Preflight 403 After Preview Domain Change",
        "error_log": "Access-Control-Allow-Origin missing for *.vercel.app preview deployment",
        "diff_summary": "Hardcoded production origin in FastAPI CORSMiddleware allow_origins",
        "fix": "Include allow_origin_regex for preview URLs or configure CORS_ORIGINS env var",
    },
]


def format_incident_memory(inc: dict) -> str:
    return (
        f"[Incident {inc.get('id', 'live')} | {inc.get('date', 'recent')}] "
        f"Title: {inc['title']} | "
        f"Diff: {inc.get('diff_summary', '')} | "
        f"Error: {inc['error_log']} | "
        f"Verified Fix: {inc.get('fix', '')}"
    )
