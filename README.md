# Kedge — Pre-Flight Release & Incident Memory

> **Don't hit the same rock twice.**  
> Organizational incident memory for every software release — powered by **Hindsight Cloud**, **Groq**, **FastAPI**, **Next.js**, and **Band AI Desktop**.

🌐 **Visit:** [Kedge](https://kedge-ai.vercel.app)

---

## Live Demo & Screenshots

![Kedge Live Walkthrough](docs/demo-preview.gif)

*(Full 1080p narrated walkthrough with voiceover: [`docs/kedge_demo.mp4`](docs/kedge_demo.mp4))*

| Landing Page & 3D Memory Graph | Pre-Flight Verdict & Scar Map | Live Hindsight Memory Trace |
| :---: | :---: | :---: |
| ![Landing Page](docs/landing.png) | ![Pre-Flight Verdict](docs/dashboard-verdict.png) | ![Memory Trace Drawer](docs/memory-trace.png) |

---

## Why We Built Kedge (The Problem)

Engineering teams rarely break production because of syntax errors. They break production by repeating **historical mistakes** that already happened weeks or months ago:
* Rotating or adding `WEBHOOK_SECRET` in `auth.py` without provisioning it in Render (causing 502 worker crashes).
* Overwriting a root Cloudflare SPF `TXT` record and silently dropping Zoho Mail delivery.
* Moving a heavy export route to Vercel Edge Runtime and hitting 25s timeouts / missing Node `fs` APIs.
* Removing LLM rate-limit fallbacks and cascading `429` errors under load.

Post-mortems sit unread in Notion or Slack, and stateless linters/LLMs have zero memory of what broke your specific infrastructure before.

---

## What Kedge Does

Kedge acts as a **pre-flight safety anchor** before code ships:
1. **Codebase Scar Map (Live Hindsight Hotspots):** Aggregates live entities from Hindsight Cloud (`list_memories`) into a top-of-console fault-line strip (`auth.py`, `WEBHOOK_SECRET`, `SPF`, `Node.js`, `/api/export`) so teams immediately see where their codebase is most fragile.
2. **Smart Stack-Trace Auto-Parser (Solves Cold Start):** Paste *any* raw Sentry trace, Render log, or Slack error into `+ Log Incident` → Groq (`openai/gpt-oss-120b`) auto-extracts the structured `title`, `error_log`, `diff_summary`, and `fix` and retains it into Hindsight Cloud in one click.
3. **AST + Semantic Signal Extraction:** Combines Python `ast` parsing (functions, classes, imports) with uppercase env var detection and universal production-risk patterns (SQL DDL locks, missing HTTP timeouts, auth middleware bypasses, DB pool exhaustion, serverless/DNS configs).
4. **Proves the Memory Delta Inline:**
   * **Without Memory (Stateless LLM):** Generic code-style advice (*"Syntax looks valid, run unit tests."*).
   * **With Kedge (Hindsight Memory):** Shows an inline **Baseline vs. Kedge** score delta, cites the exact past outage, maps the downstream **Blast Radius**, synthesizes cross-incident patterns via `Hindsight.reflect()`, and generates an actionable **Pre-Flight Checklist**.
5. **Gates Local Pushes via Band AI Desktop:** Developers run `band_preflight.py` inside Band AI Desktop to catch high-risk diffs before `git push`.

---

## Full System Architecture

```mermaid
flowchart TD
    Dev["Developer / Judge"] --> UI["Next.js Console - kedge-ui"]
    Dev --> Band["Band AI Desktop - band_preflight.py"]
    GH["Public GitHub PR Diff"] -->|"POST /api/fetch-pr"| API["FastAPI Backend - kedge-api"]
    UI -->|"REST JSON"| API
    Band -->|"git diff HEAD"| API

    API --> Sig["AST + Pattern Signal Extractor"]
    Sig -->|"recall and reflect"| HS["Hindsight Cloud - prod-core"]
    UI -->|"Log Incident / Feedback"| API
    API -->|"retain and list_memories"| HS

    HS -->|"Matched Memories + Pattern Synthesis"| Groq["Groq - openai/gpt-oss-120b"]
    Groq -->|"Structured Verdict + Blast Radius + Checklist"| API
```

### Architecture Breakdown

| Layer | Directory / Tech | Responsibility |
| :--- | :--- | :--- |
| **Web Frontend** | `kedge-ui/` (Next.js 16, React 19, Tailwind) | Grand landing page (`/`) with interactive 3D Fibonacci `ParticleSphere`, `/login` workspace gate, and `/dashboard` pre-flight console with line-highlighted diff viewer, `With Kedge Memory \| Without Memory` toggle, live GitHub PR loader, Blast Radius tags, Outcome Feedback loop, and slide-over **Hindsight Memory Trace** drawer. |
| **Backend API** | `kedge-api/` (FastAPI, Python, Pydantic, `httpx`) | Extracts structured signals (filenames, uppercase env vars, infra keywords), orchestrates Hindsight `retain` / `recall` / `reflect` / `list_memories`, fetches public GitHub PR `.diff` files, and calls Groq in strict JSON mode. |
| **Memory Layer** | **Hindsight Cloud** (`hindsight-client`) | Stores time-aware incident memories (`retain`), retrieves relevant historical outages (`recall`), synthesizes cross-incident patterns (`reflect`), and serves live retained memory units (`list_memories`). |
| **Reasoning Engine** | **Groq** (`openai/gpt-oss-120b`) | Sub-second structured JSON inference producing `risk_level`, `risk_score`, `headline`, `explanation`, `blast_radius`, `cited_incidents`, and `checklist`. |
| **Local Pre-Push Gate** | **Band AI Desktop** (`kedge-api/band_preflight.py`) | Runs `git diff HEAD` locally inside Band AI Desktop, calls `POST /api/analyze`, prints Hindsight recall telemetry + cited incidents + checklist, and exits with code `1` on `CRITICAL`/`HIGH` risk. |

---

## How It Works (Step-by-Step)

1. **Seed or Retain Incidents:**
   * `POST /api/seed` loads 10 realistic production outages into Hindsight bank `prod-core` (`inc-01` Render `WEBHOOK_SECRET` 502, `inc-02` Zoho SPF TXT collision, `inc-03` Vercel Edge timeout, `inc-04` Groq 429 cascade, `inc-05` CORS preview 403, plus SQL lock, HTTP timeout, Redis OOM, Auth bypass, and DB pool incidents).
   * `POST /api/incidents` (from `+ Log Incident` or `Caught Real Issue` / `False Alarm` feedback) retains new events live into Hindsight Cloud.
2. **Ingest a Diff:**
   * Choose a preset (`Webhook Auth PR`, `Zoho DNS PR`, `Vercel Edge PR`), paste any raw `git diff`, fetch any public GitHub PR URL via `POST /api/fetch-pr`, or run `band_preflight.py` on local `git diff HEAD`.
3. **Signal Extraction + Hindsight Recall & Reflect:**
   * `extract_signals()` pulls filenames (`auth.py`, `dns.tf`, `vercel.json`), env vars (`WEBHOOK_SECRET`), and infra terms (`render`, `zoho`, `edge`, `CORS`).
   * When `use_memory=true`, FastAPI calls `hindsight.recall()` for matching incidents and `hindsight.reflect(budget="low")` for cross-incident pattern synthesis.
4. **Structured Risk Verdict:**
   * `/dashboard` issues a single `POST /api/analyze` (`use_memory=true`) request returning both the memory-grounded assessment and `stateless_assessment` baseline, along with the 4-state `influence_status` (`MEMORY-INFLUENCED`, `MEMORY-RETRIEVED, NO MATERIAL IMPACT`, `NO RELEVANT MEMORY`, or `MEMORY UNAVAILABLE`).

---

## API Reference (`kedge-api`)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Returns service status, active Hindsight `bank_id`, and Groq model. |
| `GET` | `/api/memories` | Lists live retained memories and total count from Hindsight Cloud. |
| `POST` | `/api/seed` | Seeds 10 universal & stack production incidents into Hindsight Cloud. |
| `POST` | `/api/incidents` | Retains a new incident or outcome feedback into Hindsight Cloud. |
| `POST` | `/api/parse-incident` | Auto-extracts structured incident fields from raw stack traces via Groq. |
| `POST` | `/api/fetch-pr` | Fetches the `.diff` of any public GitHub Pull Request URL. |
| `POST` | `/api/analyze` | Runs AST + pattern signal extraction, Hindsight `recall` + `reflect`, and Groq JSON verdict. |

---

## Local Setup

### 1. Backend (`kedge-api`)
```powershell
cd kedge-api
copy .env.example .env
# Add your HINDSIGHT_API_KEY and GROQ_API_KEY to .env

py -m pip install -r requirements.txt
py -m uvicorn main:app --reload --port 8000
```
Verify at `http://localhost:8000/health` and `http://localhost:8000/docs`.

### 2. Frontend (`kedge-ui`)
```powershell
cd kedge-ui
copy .env.example .env.local
# NEXT_PUBLIC_API_URL=http://localhost:8000

npm install
npm run dev
```
*(On Windows machines with Application Control policies blocking native SWC binaries, use `.\dev-local.ps1` after installing `@next/swc-wasm-nodejs`.)*

### 3. Band AI Desktop Pre-Push Gate
Open this project in **Band AI Desktop** and run:
```powershell
py kedge-api/band_preflight.py
```

---

## 60-Second Demo Flow

1. Open `http://localhost:3000/` to show the **Kedge** overview, interactive 3D Hindsight Memory Graph, and sign in via `/login`.
2. On `/dashboard`, select **Webhook Auth PR** and click **Run Pre-Flight**.
3. Toggle **Without Memory** (generic `LOW` review) vs. **With Kedge Memory** (`CRITICAL` risk, cited Render 502 outage, Blast Radius, Hindsight Reflect synthesis, and Pre-Flight Checklist).
4. Open **Memory Trace** to inspect live Hindsight `RECALL` / `RETAIN` events and live retained memories.
5. Click **+ Log Incident** to retain a new outage live, then test a matching diff and watch Kedge catch it immediately.
6. Show **Band AI Desktop** running `py kedge-api/band_preflight.py` to block a risky local push.
