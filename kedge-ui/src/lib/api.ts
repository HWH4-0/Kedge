import {
  AnalyzeResponse,
  IncidentInput,
  IncidentResponse,
  MemoriesResponse,
  SeedResponse,
} from "./types";
import { SEEDED_INCIDENTS_SUMMARY } from "./presets";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export class ApiRequestError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
  }
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit = {},
  timeoutMs = 15000
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function parseJsonResponse<T>(res: Response, fallbackError: string): Promise<T> {
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      if (body && typeof body === "object") {
        detail = String(
          (body as { detail?: unknown; message?: unknown }).detail ??
            (body as { message?: unknown }).message ??
            ""
        ).trim();
      }
    } catch {
      // Non-JSON error body
    }
    throw new ApiRequestError(
      res.status,
      detail || `${fallbackError} (${res.status})`
    );
  }

  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiRequestError(
      res.status,
      `${fallbackError}: invalid JSON response from backend`
    );
  }
}

// In-memory store for custom incidents logged during offline/mock mode
const customMockIncidents: IncidentInput[] = [];

function extractSignals(diff: string): string[] {
  const signals = new Set<string>();

  const fileMatches = diff.match(/[\w./-]+\.(py|ts|tsx|js|json|tf|yaml|yml|env)/g);
  if (fileMatches) {
    fileMatches.slice(0, 4).forEach((f) => signals.add(f.split("/").pop() || f));
  }

  const envMatches = diff.match(/\b[A-Z][A-Z0-9_]{3,}\b/g);
  if (envMatches) {
    envMatches.slice(0, 4).forEach((e) => signals.add(e));
  }

  const keywords = ["webhook", "render", "zoho", "spf", "TXT", "vercel", "edge", "CORS", "groq", "429"];
  for (const kw of keywords) {
    if (diff.toLowerCase().includes(kw.toLowerCase())) {
      signals.add(kw);
    }
  }

  return Array.from(signals).slice(0, 6);
}

function runMockAnalyzeInner(diffText: string, useMemory: boolean): AnalyzeResponse {
  const lower = diffText.toLowerCase();
  const signals = extractSignals(diffText);

  if (!useMemory) {
    return {
      risk_level: "LOW",
      risk_score: 18,
      headline: "No obvious syntax or lint issues detected",
      explanation:
        "The diff looks syntactically valid. Ensure you have unit tests covering the updated branch and verify error handling in staging.",
      checklist: [
        "Run unit tests and linter before merging",
        "Confirm environment variables are documented in README",
      ],
      cited_incidents: [],
      memory_impact: {
        has_impact: false,
        impact_label: "Stateless baseline",
        assessment_change: "Memory disabled",
        score_delta: 0,
        baseline_risk_level: "LOW",
        baseline_risk_score: 18,
      },
      inspector: {
        signals_extracted: signals,
        recall_latency_ms: 0,
        memories_matched: 0,
        raw_memories: [],
        total_retrieved: 0,
        relevant_count: 0,
        direct_count: 0,
        indirect_count: 0,
        excluded_count: 0,
        supporting_incident_ids: [],
        recalled_memories: [],
      },
    };
  }

  // Check custom incidents logged live during demo first
  for (let i = customMockIncidents.length - 1; i >= 0; i--) {
    const inc = customMockIncidents[i];
    const terms = `${inc.title} ${inc.diff_summary} ${inc.error_log}`
      .toLowerCase()
      .split(/\W+/)
      .filter((w) => w.length > 3);
    const hit = terms.find((t) => lower.includes(t));
    if (hit) {
      return {
        risk_level: "CRITICAL",
        risk_score: 94,
        headline: `Matches newly logged incident: ${inc.title}`,
        explanation: `Hindsight recalled an incident you just ingested matching "${hit}". ${inc.error_log}`,
        checklist: [
          inc.fix || "Apply verified fix from recent incident",
          "Re-run pre-flight check after updating config",
        ],
        cited_incidents: [
          {
            id: `inc-live-${i + 1}`,
            date: "Just now",
            title: inc.title,
            match_reason: `Matched live memory signal: ${hit}`,
          },
        ],
        inspector: {
          signals_extracted: signals,
          recall_latency_ms: 98,
          memories_matched: 1,
          raw_memories: [
            `[LIVE RETAIN] ${inc.title} | Error: ${inc.error_log} | Fix: ${inc.fix}`,
          ],
          total_retrieved: 1,
          relevant_count: 1,
          direct_count: 1,
          indirect_count: 0,
          excluded_count: 0,
          supporting_incident_ids: [`inc-live-${i + 1}`],
          recalled_memories: [
            {
              memory_id: `inc-live-${i + 1}`,
              incident_id: `inc-live-${i + 1}`,
              text: `[LIVE RETAIN] ${inc.title} | Error: ${inc.error_log} | Fix: ${inc.fix}`,
              relevance: "direct",
              relevance_reason: `Matched live memory signal: ${hit}`,
              score: null,
              included_in_analysis: true,
            },
          ],
        },
      };
    }
  }

  if (lower.includes("webhook_secret") || lower.includes("auth.py")) {
    return {
      risk_level: "CRITICAL",
      risk_score: 93,
      headline: "Touches webhook handler without verifying WEBHOOK_SECRET in Render",
      explanation:
        "14 days ago, introducing os.environ['WEBHOOK_SECRET'] in backend/auth.py caused a 40-minute 502 outage in Render because the secret was not synced in the Render environment group.",
      blast_radius: ["Render Workers", "Stripe Webhook", "Auth Service"],
      pattern_insight:
        "Recurring pattern across 2 past incidents: environment secret changes in auth.py fail in Render when deployment env groups are not synced prior to merge.",
      checklist: [
        "Confirm WEBHOOK_SECRET is set in Render Dashboard -> Environment",
        "Use os.environ.get('WEBHOOK_SECRET') with graceful startup check",
        "Smoke-test POST /webhook against staging before promoting",
      ],
      cited_incidents: [
        {
          id: "inc-01",
          date: "14 days ago",
          title: "Render 502 Outage on /webhook",
          match_reason: "auth.py + WEBHOOK_SECRET + Render",
        },
      ],
      inspector: {
        signals_extracted: signals.length ? signals : ["auth.py", "WEBHOOK_SECRET", "Render"],
        recall_latency_ms: 134,
        memories_matched: 2,
        raw_memories: [
          "[inc-01 · 14d ago] KeyError: 'WEBHOOK_SECRET' crashed gunicorn workers on Render deploy. Fix: sync Render env group & guard os.environ.",
          "[inc-05 · 42d ago] auth.py deployment checklist requires staging webhook replay before prod.",
        ],
        total_retrieved: 2,
        relevant_count: 2,
        direct_count: 1,
        indirect_count: 1,
        excluded_count: 0,
        supporting_incident_ids: ["inc-01", "inc-05"],
        recalled_memories: [
          {
            memory_id: "inc-01",
            incident_id: "inc-01",
            text: "[inc-01 · 14d ago] KeyError: 'WEBHOOK_SECRET' crashed gunicorn workers on Render deploy. Fix: sync Render env group & guard os.environ.",
            relevance: "direct",
            relevance_reason: "Matched anchors: auth.py, WEBHOOK_SECRET; shared failure domain: missing or unvalidated environment secrets",
            score: null,
            included_in_analysis: true,
          },
          {
            memory_id: "inc-05",
            incident_id: "inc-05",
            text: "[inc-05 · 42d ago] auth.py deployment checklist requires staging webhook replay before prod.",
            relevance: "indirect",
            relevance_reason: "Matched anchor: auth.py",
            score: null,
            included_in_analysis: true,
          },
        ],
      },
    };
  }

  if (lower.includes("spf1") || lower.includes("zoho") || lower.includes("dns.tf")) {
    return {
      risk_level: "HIGH",
      risk_score: 86,
      headline: "Overwrites root TXT record — will drop Zoho Mail SPF authorization",
      explanation:
        "21 days ago, replacing the root TXT record instead of appending include:zoho.com broke outbound Zoho Mail delivery for 3 hours.",
      checklist: [
        "Merge into a single SPF record: v=spf1 include:zoho.com include:mailgun.org ~all",
        "Verify with dig TXT after apply",
      ],
      cited_incidents: [
        {
          id: "inc-02",
          date: "21 days ago",
          title: "Zoho Mail Delivery Drop (SPF TXT Collision)",
          match_reason: "dns.tf + TXT + v=spf1",
        },
      ],
      inspector: {
        signals_extracted: signals.length ? signals : ["dns.tf", "TXT", "zoho.com"],
        recall_latency_ms: 118,
        memories_matched: 1,
        raw_memories: [
          "[inc-02 · 21d ago] Replacing root TXT record removed include:zoho.com. RFC 7208 allows only one SPF TXT record per domain.",
        ],
        total_retrieved: 1,
        relevant_count: 1,
        direct_count: 1,
        indirect_count: 0,
        excluded_count: 0,
        supporting_incident_ids: ["inc-02"],
        recalled_memories: [
          {
            memory_id: "inc-02",
            incident_id: "inc-02",
            text: "[inc-02 · 21d ago] Replacing root TXT record removed include:zoho.com. RFC 7208 allows only one SPF TXT record per domain.",
            relevance: "direct",
            relevance_reason: "Matched anchors: dns.tf, TXT, zoho; shared failure domain: DNS / SPF TXT record configuration",
            score: null,
            included_in_analysis: true,
          },
        ],
      },
    };
  }

  if (lower.includes("edge") || lower.includes("vercel.json") || lower.includes("export")) {
    return {
      risk_level: "HIGH",
      risk_score: 84,
      headline: "Moving /api/export to Vercel Edge previously caused 504 timeouts",
      explanation:
        "9 days ago, switching /api/export to Edge runtime failed on Node stream dependencies and timed out on >10MB payloads.",
      checklist: [
        "Keep /api/export on Node.js runtime with maxDuration: 60",
        "Verify no fs/Buffer Node APIs are imported in edge bundle",
      ],
      cited_incidents: [
        {
          id: "inc-03",
          date: "9 days ago",
          title: "Vercel Edge Runtime 25s Timeout & Node Crypto Crash",
          match_reason: "vercel.json + edge + api/export",
        },
      ],
      inspector: {
        signals_extracted: signals.length ? signals : ["vercel.json", "edge", "api/export"],
        recall_latency_ms: 122,
        memories_matched: 1,
        raw_memories: [
          "[inc-03 · 9d ago] Edge runtime lacks full Node stream support and enforces 25s initial response limit.",
        ],
        total_retrieved: 1,
        relevant_count: 1,
        direct_count: 1,
        indirect_count: 0,
        excluded_count: 0,
        supporting_incident_ids: ["inc-03"],
        recalled_memories: [
          {
            memory_id: "inc-03",
            incident_id: "inc-03",
            text: "[inc-03 · 9d ago] Edge runtime lacks full Node stream support and enforces 25s initial response limit.",
            relevance: "direct",
            relevance_reason: "Matched anchors: vercel.json, edge, api/export; shared failure domain: Vercel Edge runtime compatibility & timeouts",
            score: null,
            included_in_analysis: true,
          },
        ],
      },
    };
  }

  return {
    risk_level: "LOW",
    risk_score: 18,
    headline: "No matching past incidents found in Hindsight",
    explanation:
      "Kedge queried Hindsight with extracted signals from your diff and found no high-risk historical outages tied to these files or configs.",
    checklist: ["Proceed with normal PR review and staging smoke test"],
    cited_incidents: [],
    memory_impact: {
      has_impact: false,
      impact_label: "No impact",
      assessment_change: "Score unchanged (18/100)",
      score_delta: 0,
      baseline_risk_level: "LOW",
      baseline_risk_score: 18,
    },
    inspector: {
      signals_extracted: signals,
      recall_latency_ms: 95,
      memories_matched: 0,
      raw_memories: [],
      total_retrieved: 0,
      relevant_count: 0,
      direct_count: 0,
      indirect_count: 0,
      excluded_count: 0,
      supporting_incident_ids: [],
      recalled_memories: [],
    },
  };
}

export function runMockAnalyze(diffText: string, useMemory: boolean): AnalyzeResponse {
  const result = runMockAnalyzeInner(diffText, useMemory);
  if (useMemory) {
    const baseline = runMockAnalyzeInner(diffText, false);
    const usedIds = result.cited_incidents.map((c) => c.id);
    const scoreDelta = result.risk_score - baseline.risk_score;
    const levelChanged = result.risk_level !== baseline.risk_level;
    const relevantCount = result.inspector.relevant_count ?? result.inspector.memories_matched;
    const retrievedCount = result.inspector.total_retrieved ?? result.inspector.memories_matched;
    const hasInfluence = relevantCount > 0 && usedIds.length > 0 && (scoreDelta !== 0 || levelChanged);
    const levelTransition = levelChanged ? ` (${baseline.risk_level} → ${result.risk_level})` : "";

    return {
      ...result,
      inspector: {
        ...result.inspector,
        memories_used: usedIds.length,
        used_incident_ids: usedIds,
        hindsight_status: "ok",
      },
      memory_impact: {
        has_impact: hasInfluence,
        impact_label:
          scoreDelta > 0
            ? "Increased risk"
            : scoreDelta < 0
            ? "Reduced risk"
            : "No impact",
        assessment_change:
          scoreDelta > 0
            ? `Risk increased by +${scoreDelta} pts${levelTransition}`
            : scoreDelta < 0
            ? `Risk reduced by -${Math.abs(scoreDelta)} pts${levelTransition}`
            : `Score unchanged (${result.risk_score}/100)`,
        influence_status: hasInfluence
          ? "MEMORY-INFLUENCED"
          : relevantCount > 0
          ? "MEMORY-RETRIEVED, NO MATERIAL IMPACT"
          : "NO RELEVANT MEMORY",
        influence_reason: hasInfluence
          ? `Relevant mock incident evidence (${usedIds.join(", ")}) adjusted risk score by ${scoreDelta >= 0 ? `+${scoreDelta}` : scoreDelta} pts${levelTransition}.`
          : relevantCount > 0
          ? "Historical incident evidence was retrieved, but it did not provide sufficient additional risk evidence to change the baseline score."
          : "No relevant historical incident evidence matched this PR; baseline score preserved.",
        score_delta: scoreDelta,
        baseline_risk_level: baseline.risk_level,
        baseline_risk_score: baseline.risk_score,
        memories_retrieved_count: retrievedCount,
        memories_relevant_count: relevantCount,
        memories_used_count: usedIds.length,
        used_incident_ids: usedIds,
      },
      stateless_assessment: baseline,
    };
  }
  return result;
}

export async function analyzeDiff(
  diffText: string,
  useMemory: boolean,
  useMock: boolean
): Promise<AnalyzeResponse> {
  if (useMock) {
    await new Promise((r) => setTimeout(r, useMemory ? 380 : 260));
    return runMockAnalyze(diffText, useMemory);
  }

  const res = await fetchWithTimeout(
    `${API_BASE}/api/analyze`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ diff_text: diffText, use_memory: useMemory }),
    },
    40000
  );

  return parseJsonResponse<AnalyzeResponse>(res, "Analyze failed");
}

export async function seedIncidents(useMock: boolean): Promise<SeedResponse> {
  if (useMock) {
    await new Promise((r) => setTimeout(r, 350));
    return { seeded: 10 };
  }

  const res = await fetchWithTimeout(
    `${API_BASE}/api/seed`,
    { method: "POST" },
    25000
  );
  return parseJsonResponse<SeedResponse>(res, "Seed failed");
}

export async function logIncident(
  incident: IncidentInput,
  useMock: boolean
): Promise<IncidentResponse> {
  if (useMock) {
    await new Promise((r) => setTimeout(r, 300));
    customMockIncidents.push(incident);
    return { status: "retained", latency_ms: 108 };
  }

  const res = await fetchWithTimeout(
    `${API_BASE}/api/incidents`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(incident),
    },
    20000
  );
  return parseJsonResponse<IncidentResponse>(res, "Log incident failed");
}

export async function fetchGitHubPR(
  prUrl: string,
  useMock: boolean
): Promise<{ diff_text: string; title: string }> {
  if (useMock) {
    throw new Error("Switch to Live API mode to fetch live GitHub PR diffs");
  }
  const res = await fetchWithTimeout(
    `${API_BASE}/api/fetch-pr`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pr_url: prUrl }),
    },
    18000
  );
  return parseJsonResponse<{ diff_text: string; title: string }>(
    res,
    "Failed to fetch PR"
  );
}

export async function fetchMemories(useMock: boolean): Promise<MemoriesResponse> {
  if (useMock) {
    return {
      total: SEEDED_INCIDENTS_SUMMARY.length + customMockIncidents.length,
      memories: SEEDED_INCIDENTS_SUMMARY.map((inc) => ({
        id: inc.id,
        text: `${inc.title} — ${inc.summary}`,
        date: inc.date,
        entities: inc.tags,
      })),
    };
  }
  const res = await fetchWithTimeout(`${API_BASE}/api/memories`, {}, 15000);
  return parseJsonResponse<MemoriesResponse>(res, "Failed to load memories");
}

export async function parseRawIncident(
  rawLog: string,
  useMock: boolean
): Promise<IncidentInput> {
  if (useMock) {
    await new Promise((r) => setTimeout(r, 250));
    const firstLine = rawLog.trim().split("\n")[0]?.slice(0, 80) || "Production Error";
    return {
      title: "Auto-Extracted Production Incident",
      error_log: firstLine,
      diff_summary: "Detected config or runtime change from stack trace",
      fix: "Add startup validation and verify environment config in staging",
    };
  }
  const res = await fetchWithTimeout(
    `${API_BASE}/api/parse-incident`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_log: rawLog }),
    },
    25000
  );
  return parseJsonResponse<IncidentInput>(res, "Auto-extract failed");
}

export async function fetchLocalDiff(
  useMock: boolean
): Promise<{ diff_text: string; source: string }> {
  if (useMock) {
    throw new Error("Switch to Live API mode to scan local git diff");
  }
  const res = await fetchWithTimeout(`${API_BASE}/api/local-diff`, {}, 15000);
  return parseJsonResponse<{ diff_text: string; source: string }>(
    res,
    "Failed to read local diff"
  );
}
