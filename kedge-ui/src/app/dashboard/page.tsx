"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  analyzeDiff,
  ApiRequestError,
  fetchGitHubPR,
  fetchLocalDiff,
  fetchMemories,
  logIncident,
  seedIncidents,
} from "@/lib/api";
import { clearStoredSession, getStoredSession, signOutSession, verifyActiveSession } from "@/lib/auth";
import { computeMemoryImpact, formatIncidentId } from "@/lib/memoryImpact";
import { PRESET_DIFFS } from "@/lib/presets";
import {
  AnalyzeResponse,
  IncidentInput,
  MemoryEvent,
  RetainedMemoryItem,
  RiskLevel,
} from "@/lib/types";
import { MemoryInspector } from "@/components/MemoryInspector";
import { LogIncidentModal } from "@/components/LogIncidentModal";

function riskBadgeStyle(level: RiskLevel) {
  switch (level) {
    case "CRITICAL":
    case "HIGH":
      return "border-red-200 bg-red-50 text-red-700";
    case "MEDIUM":
      return "border-amber-200 bg-amber-50 text-amber-700";
    case "LOW":
      return "border-zinc-200 bg-zinc-100 text-zinc-700";
  }
}

function extractFileName(diff: string, fallback: string) {
  const match = diff.match(/\+\+\+\s+b\/([^\s\n]+)/);
  return match ? match[1] : fallback;
}

export default function KedgeDashboard() {
  const router = useRouter();
  const [authState, setAuthState] = useState<"checking" | "authenticated" | "unauthenticated">("checking");
  const [sessionEmail, setSessionEmail] = useState<string>("");
  const [signingOut, setSigningOut] = useState(false);

  const [selectedPresetId, setSelectedPresetId] = useState(PRESET_DIFFS[0].id);
  const [diffText, setDiffText] = useState(PRESET_DIFFS[0].diff);
  const [prUrl, setPrUrl] = useState("");
  const [fetchingPr, setFetchingPr] = useState(false);
  const [scanningLocal, setScanningLocal] = useState(false);
  const [isEditingDiff, setIsEditingDiff] = useState(false);
  const [useMock, setUseMock] = useState(false);

  const [loading, setLoading] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [seededCount, setSeededCount] = useState(0);
  const [liveMemories, setLiveMemories] = useState<RetainedMemoryItem[]>([]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [viewMode, setViewMode] = useState<"memory" | "baseline">("memory");
  const [withoutMemory, setWithoutMemory] = useState<AnalyzeResponse | null>(null);
  const [withMemory, setWithMemory] = useState<AnalyzeResponse | null>(null);
  const [checkedItems, setCheckedItems] = useState<Record<number, boolean>>({});
  const [feedbackSent, setFeedbackSent] = useState<"confirmed" | "false_alarm" | null>(null);
  const [feedbackSubmitting, setFeedbackSubmitting] = useState(false);
  const [events, setEvents] = useState<MemoryEvent[]>([]);
  const [memoryTraceStatus, setMemoryTraceStatus] = useState<
    "idle" | "ok" | "degraded" | "error" | "mock"
  >("idle");
  const analyzingRef = useRef(false);
  const feedbackSubmittingRef = useRef(false);

  const resetAuthenticatedState = useCallback(() => {
    setSessionEmail("");
    setSeededCount(0);
    setLiveMemories([]);
    setWithoutMemory(null);
    setWithMemory(null);
    setEvents([]);
    setMemoryTraceStatus("idle");
    setDrawerOpen(false);
    setModalOpen(false);
    setErrorMsg(null);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function enforceAuth() {
      const session = getStoredSession();
      if (!session) {
        if (!cancelled) {
          resetAuthenticatedState();
          setAuthState("unauthenticated");
          router.replace("/login");
        }
        return;
      }
      if (!cancelled) {
        setSessionEmail(session.email);
        setAuthState("authenticated");
      }
      const check = await verifyActiveSession(session.token);
      if (!cancelled && check.unauthorized) {
        clearStoredSession();
        resetAuthenticatedState();
        setAuthState("unauthenticated");
        router.replace("/login");
      }
    }

    void enforceAuth();

    function onPageShow() {
      if (!getStoredSession()) {
        resetAuthenticatedState();
        setAuthState("unauthenticated");
        router.replace("/login");
      }
    }

    function onStorage(e: StorageEvent) {
      if (e.key === "kedge_session" && !getStoredSession()) {
        resetAuthenticatedState();
        setAuthState("unauthenticated");
        router.replace("/login");
      }
    }

    window.addEventListener("pageshow", onPageShow);
    window.addEventListener("storage", onStorage);
    return () => {
      cancelled = true;
      window.removeEventListener("pageshow", onPageShow);
      window.removeEventListener("storage", onStorage);
    };
  }, [resetAuthenticatedState, router]);

  async function handleSignOut() {
    if (signingOut) return;
    setSigningOut(true);
    resetAuthenticatedState();
    await signOutSession();
    setAuthState("unauthenticated");
    router.replace("/login");
  }

  const refreshMemories = useCallback(async () => {
    if (authState !== "authenticated") return;
    try {
      const data = await fetchMemories(useMock);
      setSeededCount(data.total);
      setLiveMemories(data.memories);
      setMemoryTraceStatus(useMock ? "mock" : "ok");
    } catch {
      if (!useMock) {
        setMemoryTraceStatus("error");
      }
    }
  }, [authState, useMock]);

  useEffect(() => {
    if (authState !== "authenticated") return;
    let cancelled = false;
    fetchMemories(useMock)
      .then((data) => {
        if (!cancelled) {
          setSeededCount(data.total);
          setLiveMemories(data.memories);
          setMemoryTraceStatus(useMock ? "mock" : "ok");
        }
      })
      .catch(() => {
        if (!cancelled && !useMock) {
          setMemoryTraceStatus("error");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [authState, useMock]);

  function nowLabel() {
    return new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  function handleSelectPreset(presetId: string) {
    const found = PRESET_DIFFS.find((p) => p.id === presetId);
    if (!found) return;
    setSelectedPresetId(found.id);
    setDiffText(found.diff);
    setIsEditingDiff(false);
    setWithoutMemory(null);
    setWithMemory(null);
    setCheckedItems({});
    setFeedbackSent(null);
    setErrorMsg(null);
  }

  async function handleFetchPR(e: React.FormEvent) {
    e.preventDefault();
    if (fetchingPr || !prUrl.trim()) return;
    setFetchingPr(true);
    setErrorMsg(null);
    try {
      const res = await fetchGitHubPR(prUrl.trim(), useMock);
      setDiffText(res.diff_text);
      setIsEditingDiff(false);
      setWithoutMemory(null);
      setWithMemory(null);
      setCheckedItems({});
      setFeedbackSent(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to fetch GitHub PR");
    } finally {
      setFetchingPr(false);
    }
  }

  async function handleScanLocal() {
    if (scanningLocal) return;
    setScanningLocal(true);
    setErrorMsg(null);
    try {
      const res = await fetchLocalDiff(useMock);
      if (!res.diff_text) {
        setErrorMsg("No local git changes found.");
        return;
      }
      setDiffText(res.diff_text);
      setIsEditingDiff(false);
      setWithoutMemory(null);
      setWithMemory(null);
      setCheckedItems({});
      setFeedbackSent(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to scan local repo");
    } finally {
      setScanningLocal(false);
    }
  }

  async function handleRunCheck() {
    if (analyzingRef.current || !diffText.trim()) return;
    analyzingRef.current = true;
    setLoading(true);
    setErrorMsg(null);
    setWithoutMemory(null);
    setWithMemory(null);
    setCheckedItems({});
    setFeedbackSent(null);
    setIsEditingDiff(false);

    try {
      // Single /api/analyze (use_memory=true) returns both memory-grounded and stateless_assessment
      const remembered = await analyzeDiff(diffText, true, useMock);
      const baseline =
        remembered.stateless_assessment ??
        (await analyzeDiff(diffText, false, useMock));
      setWithoutMemory(baseline);
      setWithMemory(remembered);
      setViewMode("memory");

      if (useMock) {
        setMemoryTraceStatus("mock");
      } else if (remembered.inspector.hindsight_status === "unavailable") {
        setMemoryTraceStatus("degraded");
      } else {
        setMemoryTraceStatus("ok");
      }

      const relevantCount = remembered.inspector.relevant_count ?? remembered.inspector.memories_matched;
      const excludedCount = remembered.inspector.excluded_count ?? 0;
      const signalSummary = remembered.inspector.signals_extracted.join(", ") || "diff_scan";
      setEvents((prev) => [
        {
          id: `ev-${Date.now()}`,
          timestamp: nowLabel(),
          operation: "RECALL",
          query_or_title:
            excludedCount > 0
              ? `${signalSummary} (${relevantCount} relevant, ${excludedCount} excluded)`
              : signalSummary,
          latency_ms: remembered.inspector.recall_latency_ms,
          matched_count: relevantCount,
        },
        ...prev.slice(0, 14),
      ]);
    } catch (err) {
      setMemoryTraceStatus("error");
      if (err instanceof ApiRequestError) {
        setErrorMsg(err.message);
      } else if (err instanceof Error) {
        const isNetworkError = /failed to fetch|networkerror|load failed/i.test(
          err.message
        );
        setErrorMsg(
          isNetworkError
            ? `${err.message}. Check backend availability (NEXT_PUBLIC_API_URL) or switch to Mock Mode.`
            : err.message
        );
      } else {
        setErrorMsg("Failed to run pre-flight check.");
      }
    } finally {
      analyzingRef.current = false;
      setLoading(false);
    }
  }

  async function handleSeed() {
    if (seeding) return;
    setSeeding(true);
    setErrorMsg(null);
    try {
      const res = await seedIncidents(useMock);
      await refreshMemories();
      setEvents((prev) => [
        {
          id: `seed-${Date.now()}`,
          timestamp: nowLabel(),
          operation: "SEED",
          query_or_title: `Loaded ${res.seeded} historical incidents into Hindsight`,
          latency_ms: 145,
        },
        ...prev.slice(0, 14),
      ]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to seed incidents.");
    } finally {
      setSeeding(false);
    }
  }

  async function handleLogIncident(incident: IncidentInput) {
    setErrorMsg(null);
    const res = await logIncident(incident, useMock);
    await refreshMemories();
    setEvents((prev) => [
      {
        id: `retain-${Date.now()}`,
        timestamp: nowLabel(),
        operation: "RETAIN",
        query_or_title: incident.title,
        latency_ms: res.latency_ms,
      },
      ...prev.slice(0, 14),
    ]);
  }

  const activePreset = PRESET_DIFFS.find((p) => p.id === selectedPresetId);
  const fileName = extractFileName(diffText, activePreset?.service || "release.diff");
  const activeVerdict = viewMode === "memory" ? withMemory : withoutMemory;
  const diffLines = diffText.split("\n");

  // Compute top recurring fault-line hotspots from live Hindsight memories
  const hotspotCounts: Record<string, number> = {};
  for (const mem of liveMemories) {
    for (const ent of mem.entities) {
      if (ent && !ent.startsWith("inc-")) {
        hotspotCounts[ent] = (hotspotCounts[ent] || 0) + 1;
      }
    }
  }
  const topHotspots = Object.entries(hotspotCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5);

  if (authState !== "authenticated") {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#FAFAFA] text-zinc-500 text-xs font-mono">
        {authState === "checking"
          ? "Verifying workspace session..."
          : "Redirecting to sign in..."}
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col bg-[#FAFAFA] text-[#111827]">
      {/* Minimal Top Bar */}
      <header className="border-b border-zinc-200 bg-white/90 backdrop-blur sticky top-0 z-30">
        <div className="mx-auto max-w-5xl px-4 sm:px-6 min-h-14 py-2 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="flex items-center gap-2.5 hover:opacity-80 transition"
              title="Back to Kedge overview"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-orange-200 bg-orange-50 text-orange-600">
                <svg
                  width="15"
                  height="15"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="h-3.5 w-3.5"
                >
                  <circle cx="12" cy="5" r="3" />
                  <line x1="12" y1="22" x2="12" y2="8" />
                  <path d="M5 12H2a10 10 0 0 0 20 0h-3" />
                </svg>
              </span>
              <span className="text-sm font-semibold tracking-tight text-zinc-900">
                Kedge
              </span>
            </Link>
            <span className="text-zinc-300">/</span>
            <span className="text-xs font-medium text-zinc-500">Console</span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setUseMock((m) => !m);
                setWithoutMemory(null);
                setWithMemory(null);
                setErrorMsg(null);
                setCheckedItems({});
                setFeedbackSent(null);
                setMemoryTraceStatus("idle");
              }}
              className={`rounded-lg border px-2.5 py-1.5 text-xs font-mono transition ${
                useMock
                  ? "border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100"
                  : "border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-50"
              }`}
              title="Toggle between offline Mock Mode demo data and FastAPI Live API"
            >
              {useMock ? "Mock Mode" : "Live API"}
            </button>

            <button
              type="button"
              onClick={handleSeed}
              disabled={seeding}
              className="rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
            >
              {seeding ? "Seeding..." : `Seed (${seededCount})`}
            </button>

            <button
              type="button"
              onClick={() => setModalOpen(true)}
              className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
            >
              + Log Incident
            </button>

            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              className="flex items-center gap-2 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50"
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  memoryTraceStatus === "ok"
                    ? "bg-emerald-600"
                    : memoryTraceStatus === "error"
                    ? "bg-red-500"
                    : memoryTraceStatus === "degraded" ||
                      memoryTraceStatus === "mock"
                    ? "bg-amber-500"
                    : "bg-zinc-400"
                }`}
              />
              <span>
                Memory Trace
                {withMemory
                  ? ` · ${withMemory.inspector.recall_latency_ms}ms`
                  : memoryTraceStatus === "error"
                  ? " · Offline"
                  : memoryTraceStatus === "mock"
                  ? " · Mock"
                  : ""}
              </span>
            </button>

            <button
              type="button"
              onClick={handleSignOut}
              disabled={signingOut}
              title={sessionEmail ? `Signed in as ${sessionEmail}` : "Sign out of Kedge"}
              aria-label="Sign Out"
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-600 hover:border-red-200 hover:bg-red-50/70 hover:text-red-700 focus:outline-none focus:ring-2 focus:ring-orange-500/40 disabled:opacity-50 transition"
            >
              <svg
                width="13"
                height="13"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="h-3.5 w-3.5 shrink-0"
              >
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
              <span>{signingOut ? "Signing out..." : "Sign Out"}</span>
            </button>
          </div>
        </div>
      </header>

      {/* Centered Single-Column Workspace */}
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 sm:px-6 py-8 flex flex-col gap-6">
        {useMock && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900">
            <span>
              <strong>Mock Mode Active</strong> — displaying offline demonstration scenarios (not live Groq or Hindsight results).
            </span>
            <button
              type="button"
              onClick={() => {
                setUseMock(false);
                setWithoutMemory(null);
                setWithMemory(null);
                setErrorMsg(null);
                setCheckedItems({});
                setFeedbackSent(null);
                setMemoryTraceStatus("idle");
              }}
              className="rounded-md border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100 transition"
            >
              Switch to Live API
            </button>
          </div>
        )}

        {/* Repo Scar Map Strip (Live from Hindsight) */}
        <div className="rounded-xl border border-zinc-200 bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mr-1">
              Codebase Scar Map
            </span>
            {topHotspots.length > 0 ? (
              topHotspots.map(([entity, count]) => (
                <span
                  key={entity}
                  className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-mono text-zinc-700"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-orange-500" />
                  {entity}
                  <span className="text-zinc-400">×{count}</span>
                </span>
              ))
            ) : (
              <span className="text-xs text-zinc-400">
                {memoryTraceStatus === "error"
                  ? "Hindsight unavailable — check backend connection"
                  : "Loading Hindsight fault hotspots..."}
              </span>
            )}
          </div>
          <span className="text-[11px] font-mono text-zinc-500">
            {seededCount} memories active
          </span>
        </div>

        {/* Preset Tabs + Primary Action */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-0">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            {PRESET_DIFFS.map((preset) => {
              const active = selectedPresetId === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => handleSelectPreset(preset.id)}
                  className={`pb-3 text-xs font-medium transition border-b-2 -mb-px ${
                    active
                      ? "border-orange-600 text-zinc-900"
                      : "border-transparent text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>

          <div className="pb-2">
            <button
              type="button"
              onClick={handleRunCheck}
              disabled={loading || !diffText.trim()}
              className="rounded-lg bg-orange-600 px-4 py-2 text-xs font-semibold text-white shadow-sm shadow-orange-600/20 hover:bg-orange-500 disabled:opacity-50 transition"
            >
              {loading ? "Checking..." : "Run Pre-Flight"}
            </button>
          </div>
        </div>

        {/* Live GitHub PR Loader */}
        <form onSubmit={handleFetchPR} className="flex flex-wrap items-center gap-2">
          <input
            type="url"
            value={prUrl}
            onChange={(e) => setPrUrl(e.target.value)}
            placeholder="Paste any public GitHub PR URL (e.g. https://github.com/owner/repo/pull/123)..."
            className="flex-1 min-w-[240px] rounded-lg border border-zinc-200 bg-white px-3 py-2 font-mono text-xs text-zinc-800 placeholder:text-zinc-400 focus:border-orange-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={fetchingPr || !prUrl.trim()}
            className="rounded-lg border border-zinc-200 bg-white px-3.5 py-2 text-xs font-medium text-zinc-700 hover:border-orange-200 hover:bg-orange-50/40 disabled:opacity-50 transition"
          >
            {fetchingPr ? "Fetching Diff..." : "Fetch GitHub PR"}
          </button>
          <button
            type="button"
            onClick={handleScanLocal}
            disabled={scanningLocal}
            className="rounded-lg border border-zinc-200 bg-white px-3.5 py-2 text-xs font-medium text-zinc-700 hover:border-orange-200 hover:bg-orange-50/40 disabled:opacity-50 transition"
          >
            {scanningLocal ? "Scanning..." : "Scan Local Repo"}
          </button>
        </form>

        {/* Code Diff Card */}
        <div className="rounded-xl border border-zinc-200 bg-white overflow-hidden">
          <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-2.5 bg-zinc-50/70">
            <span className="font-mono text-xs text-zinc-700">{fileName}</span>
            <button
              type="button"
              onClick={() => setIsEditingDiff((v) => !v)}
              className="text-xs font-medium text-zinc-500 hover:text-zinc-900"
            >
              {isEditingDiff ? "Done Editing" : "Edit Diff"}
            </button>
          </div>

          {isEditingDiff ? (
            <textarea
              value={diffText}
              onChange={(e) => {
                setDiffText(e.target.value);
                setWithoutMemory(null);
                setWithMemory(null);
                setCheckedItems({});
                setFeedbackSent(null);
              }}
              rows={10}
              spellCheck={false}
              placeholder="Paste any git diff, vercel.json, or DNS config..."
              className="w-full bg-white p-4 font-mono text-xs leading-relaxed text-zinc-800 focus:outline-none resize-y"
            />
          ) : (
            <div className="max-h-[380px] overflow-x-auto overflow-y-auto py-3 font-mono text-xs leading-6">
              {diffLines.map((line, i) => {
                const isAdded = line.startsWith("+") && !line.startsWith("+++");
                const isRemoved = line.startsWith("-") && !line.startsWith("---");
                const isFlagged =
                  isAdded &&
                  withMemory &&
                  (withMemory.risk_level === "CRITICAL" ||
                    withMemory.risk_level === "HIGH");

                return (
                  <div
                    key={i}
                    className={`flex px-4 ${
                      isFlagged
                        ? "bg-red-50 border-l-2 border-red-500 text-zinc-900"
                        : isAdded
                        ? "bg-emerald-50/60 text-zinc-900"
                        : isRemoved
                        ? "bg-zinc-50 text-zinc-400"
                        : "text-zinc-600"
                    }`}
                  >
                    <span className="w-8 shrink-0 select-none text-zinc-400">
                      {i + 1}
                    </span>
                    <span className="whitespace-pre">{line || " "}</span>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {errorMsg && (
          <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800 flex flex-wrap items-center justify-between gap-3">
            <span className="break-words">{errorMsg}</span>
            {!useMock && (
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={handleRunCheck}
                  disabled={loading || !diffText.trim()}
                  className="rounded-md border border-red-200 bg-white px-2.5 py-1 text-[11px] font-medium text-red-700 hover:bg-red-100 disabled:opacity-50 transition"
                >
                  Retry Check
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setUseMock(true);
                    setErrorMsg(null);
                    setWithoutMemory(null);
                    setWithMemory(null);
                    setMemoryTraceStatus("mock");
                  }}
                  className="rounded-md bg-amber-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-amber-500 transition"
                >
                  Switch to Mock Mode
                </button>
              </div>
            )}
          </div>
        )}

        {/* Single In-Place Verdict Card */}
        <div className="rounded-xl border border-zinc-200 bg-white p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Segmented Toggle */}
            <div className="inline-flex rounded-lg bg-zinc-100 p-1">
              <button
                type="button"
                onClick={() => setViewMode("memory")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  viewMode === "memory"
                    ? "bg-orange-600 text-white shadow-xs"
                    : "text-zinc-600 hover:text-zinc-900"
                }`}
              >
                With Kedge Memory
              </button>
              <button
                type="button"
                onClick={() => setViewMode("baseline")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  viewMode === "baseline"
                    ? "bg-zinc-900 text-white shadow-xs"
                    : "text-zinc-600 hover:text-zinc-900"
                }`}
              >
                Without Memory
              </button>
            </div>

            {activeVerdict && (
              <span
                className={`rounded-full border px-3 py-1 text-xs font-mono font-medium ${riskBadgeStyle(
                  activeVerdict.risk_level
                )}`}
              >
                {activeVerdict.risk_level} · {activeVerdict.risk_score}/100
              </span>
            )}
          </div>

          {!activeVerdict ? (
            <div className="py-8 text-center space-y-1">
              <p className="text-sm font-medium text-zinc-700">
                {loading ? "Running pre-flight analysis..." : "Ready for pre-flight check"}
              </p>
              <p className="text-xs text-zinc-500">
                {loading ? (
                  "Comparing stateless baseline against Hindsight incident memory..."
                ) : (
                  <>
                    Click <span className="font-medium text-zinc-700">Run Pre-Flight</span>{" "}
                    to compare a stateless LLM review against Hindsight incident memory.
                  </>
                )}
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {withoutMemory && withMemory && (() => {
                const {
                  impactLabel,
                  assessmentChange,
                  influenceStatus,
                  influenceReason,
                  retrievedCount,
                  relevantCount,
                  usedCount,
                  usedIncidentIds,
                  scoreDelta,
                } = computeMemoryImpact(withoutMemory, withMemory);
                const falseAlarmCount = withMemory.inspector.false_alarm_count ?? 0;
                const unverifiedCount = withMemory.inspector.unverified_count ?? 0;
                const excludedCount = withMemory.inspector.excluded_count ?? 0;
                const supportingIds = withMemory.inspector.supporting_incident_ids ?? [];
                const falseAlarmMatches = withMemory.inspector.false_alarm_matches ?? [];
                const baselineScoreText = Number.isFinite(withoutMemory.risk_score)
                  ? `${withoutMemory.risk_score}/100`
                  : "N/A";
                const memoryScoreText = Number.isFinite(withMemory.risk_score)
                  ? `${withMemory.risk_score}/100`
                  : "N/A";
                const deltaText =
                  scoreDelta === null
                    ? "N/A"
                    : scoreDelta > 0
                    ? `+${scoreDelta}`
                    : `${scoreDelta}`;
                const statusBadgeStyle =
                  influenceStatus === "MEMORY-INFLUENCED"
                    ? "border-orange-200 bg-orange-100 text-orange-800"
                    : influenceStatus === "MEMORY-RETRIEVED, NO MATERIAL IMPACT"
                    ? "border-sky-200 bg-sky-100 text-sky-800"
                    : influenceStatus === "MEMORY UNAVAILABLE"
                    ? "border-amber-200 bg-amber-100 text-amber-800"
                    : "border-zinc-200 bg-zinc-200/70 text-zinc-700";

                return (
                  <div className="rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-3 space-y-2.5 text-xs">
                    <div className="grid gap-2.5 sm:grid-cols-2">
                      <div className="rounded-md border border-zinc-200 bg-white px-3 py-2 space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                            Stateless Baseline
                          </span>
                          <span className="font-mono font-semibold text-zinc-800">
                            {withoutMemory.risk_level} ({baselineScoreText})
                          </span>
                        </div>
                        <p className="text-[11px] font-medium text-zinc-800 break-words">
                          {withoutMemory.headline}
                        </p>
                        <p className="text-[11px] text-zinc-500 font-mono break-words">
                          Signals:{" "}
                          {withoutMemory.inspector.signals_extracted.slice(0, 4).join(", ") ||
                            "diff scan"}{" "}
                          · No memory used
                        </p>
                      </div>

                      <div className="rounded-md border border-orange-200 bg-white px-3 py-2 space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-orange-700">
                            With Kedge Memory
                          </span>
                          <span className="font-mono font-semibold text-orange-700">
                            {withMemory.risk_level} ({memoryScoreText})
                          </span>
                        </div>
                        <p className="text-[11px] font-medium text-zinc-800 break-words">
                          {withMemory.headline}
                        </p>
                        <p className="text-[11px] text-zinc-500 font-mono break-words">
                          {usedIncidentIds.length > 0
                            ? `Incidents used: ${usedIncidentIds.map(formatIncidentId).join(", ")}`
                            : supportingIds.length > 0
                            ? `Relevant IDs: ${supportingIds.map(formatIncidentId).join(", ")}`
                            : "No material memory influence"}
                        </p>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-600">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${statusBadgeStyle}`}
                        >
                          {influenceStatus}
                        </span>
                        <span>
                          Score delta:{" "}
                          <strong className="font-mono font-medium text-zinc-800">
                            {deltaText}
                          </strong>
                          {" · "}
                          <strong className="font-medium text-zinc-700">{impactLabel}</strong>
                          {" · "}
                          <span>{assessmentChange}</span>
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-zinc-500">
                        {retrievedCount} retrieved · {relevantCount} relevant · {usedCount} used
                        {falseAlarmCount > 0 ? ` · ${falseAlarmCount} false alarm` : ""}
                        {unverifiedCount > 0 ? ` · ${unverifiedCount} unverified` : ""}
                        {excludedCount > 0 ? ` · ${excludedCount} excluded` : ""}
                      </span>
                    </div>
                    <p className="text-[11px] text-zinc-600 leading-relaxed">
                      {influenceReason}
                    </p>
                    {(usedIncidentIds.length > 0 || supportingIds.length > 0) && (
                      <div className="flex flex-wrap items-center gap-3 text-[11px] font-mono text-zinc-700">
                        {usedIncidentIds.length > 0 && (
                          <span>
                            Used Incident IDs: {usedIncidentIds.map(formatIncidentId).join(", ")}
                          </span>
                        )}
                        {supportingIds.length > 0 && (
                          <span className="text-zinc-500">
                            Relevant IDs: {supportingIds.map(formatIncidentId).join(", ")}
                          </span>
                        )}
                      </div>
                    )}
                    {falseAlarmMatches.length > 0 && relevantCount === 0 && (
                      <div className="text-[11px] text-sky-800 bg-sky-50 border border-sky-200 rounded px-2.5 py-1.5">
                        False-alarm context: {falseAlarmMatches
                          .map((m) => m.incident_id || "prior record")
                          .join(", ")}{" "}
                        previously marked as a false alarm — preserved as feedback and not cited as a production outage.
                      </div>
                    )}
                  </div>
                );
              })()}

              <div className="space-y-1.5">
                <h2 className="text-base font-semibold tracking-tight text-zinc-900">
                  {activeVerdict.headline}
                </h2>
                <p className="text-sm text-zinc-600 leading-relaxed">
                  {activeVerdict.explanation}
                </p>
              </div>

              {viewMode === "memory" && activeVerdict.blast_radius && activeVerdict.blast_radius.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mr-1">
                    Blast Radius:
                  </span>
                  {activeVerdict.blast_radius.map((svc) => (
                    <span
                      key={svc}
                      className="rounded-md border border-orange-200 bg-orange-50 px-2 py-0.5 text-[11px] font-mono text-orange-800"
                    >
                      {svc}
                    </span>
                  ))}
                </div>
              )}

              {viewMode === "memory" && activeVerdict.pattern_insight && (
                <div className="rounded-lg border border-orange-200/80 bg-orange-50/50 px-3.5 py-2.5 space-y-1">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-orange-700">
                    Hindsight Reflect · Cross-Incident Pattern
                  </span>
                  <p className="text-xs text-zinc-700 leading-relaxed">
                    {activeVerdict.pattern_insight}
                  </p>
                </div>
              )}

              <div className="border-t border-zinc-200 pt-4 space-y-2.5">
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                  Pre-Flight Checklist
                </span>
                <div className="space-y-2">
                  {activeVerdict.checklist.map((item, idx) => (
                    <label
                      key={idx}
                      className="flex items-start gap-2.5 text-sm text-zinc-800 cursor-pointer select-none"
                    >
                      <input
                        type="checkbox"
                        checked={!!checkedItems[idx]}
                        onChange={() =>
                          setCheckedItems((prev) => ({
                            ...prev,
                            [idx]: !prev[idx],
                          }))
                        }
                        className="mt-1 h-3.5 w-3.5 rounded border-zinc-300 accent-zinc-900"
                      />
                      <span
                        className={
                          checkedItems[idx] ? "line-through text-zinc-400" : ""
                        }
                      >
                        {item}
                      </span>
                    </label>
                  ))}
                </div>
              </div>

              {activeVerdict.cited_incidents.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {activeVerdict.cited_incidents.map((inc) => (
                    <span
                      key={inc.id}
                      title={inc.id}
                      className="inline-flex items-center rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium text-red-700"
                    >
                      Cited: {inc.title} (#{formatIncidentId(inc.id)} · {inc.date})
                    </span>
                  ))}
                </div>
              )}

              {viewMode === "memory" && (
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-200 pt-3">
                  <span className="text-xs text-zinc-500">
                    Outcome feedback reinforces Hindsight recall
                  </span>
                  {feedbackSent ? (
                    <span className="text-xs font-medium text-emerald-700">
                      {feedbackSent === "confirmed"
                        ? "Confirmed — pattern reinforced in memory"
                        : "Marked false alarm — downranked"}
                    </span>
                  ) : (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={feedbackSubmitting}
                        onClick={async () => {
                          if (feedbackSubmittingRef.current || feedbackSent) return;
                          feedbackSubmittingRef.current = true;
                          setFeedbackSubmitting(true);
                          try {
                            const res = await logIncident(
                              {
                                title: `Confirmed Risk: ${activeVerdict.headline}`,
                                error_log: activeVerdict.explanation,
                                diff_summary: diffText.slice(0, 240),
                                fix: activeVerdict.checklist[0] || "Verified pre-flight warning",
                                record_type: "unverified_assessment",
                              },
                              useMock
                            );
                            setFeedbackSent("confirmed");
                            setSeededCount((c) => c + 1);
                            setEvents((prev) => [
                              {
                                id: `fb-${Date.now()}`,
                                timestamp: nowLabel(),
                                operation: "RETAIN",
                                query_or_title: `Confirmed risk: ${activeVerdict.headline}`,
                                latency_ms: res.latency_ms,
                              },
                              ...prev.slice(0, 14),
                            ]);
                          } catch (err) {
                            setErrorMsg(
                              err instanceof Error
                                ? `Failed to record feedback: ${err.message}`
                                : "Failed to record feedback."
                            );
                          } finally {
                            feedbackSubmittingRef.current = false;
                            setFeedbackSubmitting(false);
                          }
                        }}
                        className="rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
                      >
                        {feedbackSubmitting ? "Saving..." : "Caught Real Issue"}
                      </button>
                      <button
                        type="button"
                        disabled={feedbackSubmitting}
                        onClick={async () => {
                          if (feedbackSubmittingRef.current || feedbackSent) return;
                          feedbackSubmittingRef.current = true;
                          setFeedbackSubmitting(true);
                          try {
                            const res = await logIncident(
                              {
                                title: `False Alarm Note: ${activeVerdict.headline}`,
                                error_log: "User marked pre-flight warning as false alarm",
                                diff_summary: diffText.slice(0, 240),
                                fix: "Downrank this pattern for similar diffs",
                                record_type: "false_alarm",
                              },
                              useMock
                            );
                            setFeedbackSent("false_alarm");
                            setSeededCount((c) => c + 1);
                            setEvents((prev) => [
                              {
                                id: `fb-${Date.now()}`,
                                timestamp: nowLabel(),
                                operation: "RETAIN",
                                query_or_title: `Downranked false alarm: ${activeVerdict.headline}`,
                                latency_ms: res.latency_ms,
                              },
                              ...prev.slice(0, 14),
                            ]);
                          } catch (err) {
                            setErrorMsg(
                              err instanceof Error
                                ? `Failed to record false-alarm feedback: ${err.message}`
                                : "Failed to record false-alarm feedback."
                            );
                          } finally {
                            feedbackSubmittingRef.current = false;
                            setFeedbackSubmitting(false);
                          }
                        }}
                        className="rounded-md px-2.5 py-1 text-xs text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 disabled:opacity-50"
                      >
                        {feedbackSubmitting ? "Saving..." : "False Alarm"}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </main>

      <MemoryInspector
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        events={events}
        seededCount={seededCount}
        liveMemories={liveMemories}
        activeSignals={withMemory?.inspector.signals_extracted || []}
        rawMemories={withMemory?.inspector.raw_memories || []}
        recalledMemories={withMemory?.inspector.recalled_memories || []}
        totalRetrieved={withMemory?.inspector.total_retrieved}
        relevantCount={withMemory?.inspector.relevant_count}
        usedCount={withMemory?.inspector.memories_used}
        excludedCount={withMemory?.inspector.excluded_count}
        supportingIncidentIds={withMemory?.inspector.supporting_incident_ids || []}
        usedIncidentIds={withMemory?.inspector.used_incident_ids || []}
        falseAlarmCount={withMemory?.inspector.false_alarm_count}
        unverifiedCount={withMemory?.inspector.unverified_count}
        falseAlarmMatches={withMemory?.inspector.false_alarm_matches || []}
        hindsightStatus={withMemory?.inspector.hindsight_status}
        memoryError={withMemory?.inspector.memory_error}
        recallLatencyMs={
          withMemory ? withMemory.inspector.recall_latency_ms : null
        }
      />

      <LogIncidentModal
        open={modalOpen}
        useMock={useMock}
        onClose={() => setModalOpen(false)}
        onSubmit={handleLogIncident}
      />
    </div>
  );
}
