"use client";

import { formatIncidentId } from "@/lib/memoryImpact";
import { MemoryEvent, RecalledMemoryDetail, RetainedMemoryItem } from "@/lib/types";

interface MemoryInspectorProps {
  open: boolean;
  onClose: () => void;
  events: MemoryEvent[];
  seededCount: number;
  liveMemories: RetainedMemoryItem[];
  activeSignals: string[];
  rawMemories: string[];
  recalledMemories?: RecalledMemoryDetail[];
  totalRetrieved?: number;
  relevantCount?: number;
  usedCount?: number;
  excludedCount?: number;
  supportingIncidentIds?: string[];
  usedIncidentIds?: string[];
  falseAlarmCount?: number;
  unverifiedCount?: number;
  falseAlarmMatches?: RecalledMemoryDetail[];
  hindsightStatus?: string;
  memoryError?: string | null;
  recallLatencyMs: number | null;
}

export function MemoryInspector({
  open,
  onClose,
  events,
  seededCount,
  liveMemories,
  activeSignals,
  rawMemories,
  recalledMemories = [],
  totalRetrieved,
  relevantCount,
  usedCount,
  excludedCount,
  supportingIncidentIds = [],
  usedIncidentIds = [],
  falseAlarmCount = 0,
  unverifiedCount = 0,
  falseAlarmMatches = [],
  hindsightStatus,
  memoryError,
  recallLatencyMs,
}: MemoryInspectorProps) {
  if (!open) return null;

  const hasClassified = recalledMemories.length > 0 || totalRetrieved !== undefined;
  const retrievedTotal = totalRetrieved ?? recalledMemories.length ?? rawMemories.length;
  const relevantTotal =
    relevantCount ??
    (recalledMemories.length > 0
      ? recalledMemories.filter(
          (m) => (m.included_as_incident_evidence ?? m.included_in_analysis)
        ).length
      : rawMemories.length);
  const falseAlarmTotal =
    falseAlarmCount ||
    recalledMemories.filter((m) => m.record_type === "false_alarm").length;
  const unverifiedTotal =
    unverifiedCount ||
    recalledMemories.filter(
      (m) => m.record_type === "unverified_assessment" && m.relevance !== "unrelated"
    ).length;
  const excludedTotal =
    excludedCount ??
    (recalledMemories.length > 0
      ? recalledMemories.filter(
          (m) =>
            !(m.included_as_incident_evidence ?? m.included_in_analysis) &&
            m.record_type !== "false_alarm"
        ).length
      : 0);
  const usedTotal = usedCount ?? usedIncidentIds.length;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/20 backdrop-blur-[1px]">
      <div className="fixed inset-0" onClick={onClose} />
      <aside className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-zinc-200 bg-white shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span
              className={`h-2 w-2 rounded-full ${
                hindsightStatus === "unavailable"
                  ? "bg-amber-500"
                  : hindsightStatus === "ok"
                  ? "bg-emerald-600"
                  : "bg-zinc-400"
              }`}
            />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-900">
              Hindsight Memory Trace
            </h2>
            <span className="rounded-full border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-mono text-zinc-600">
              {seededCount} retained
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md px-2 py-1 text-xs font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
          >
            Close
          </button>
        </div>

        <div className="flex-1 overflow-y-auto divide-y divide-zinc-200">
          {/* Extracted Diff Signals & Recall */}
          <div className="p-5 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                Extracted Diff Signals
              </span>
              {recallLatencyMs !== null && (
                <span className="text-[11px] font-mono text-emerald-700">
                  recall · {recallLatencyMs}ms
                </span>
              )}
            </div>

            {activeSignals.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {activeSignals.map((sig) => (
                  <span
                    key={sig}
                    className="rounded-md border border-orange-200 bg-orange-50/70 px-2 py-0.5 text-xs font-mono text-orange-800"
                  >
                    {sig}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-xs text-zinc-500">
                Run a pre-flight check to inspect extracted entities and recall hits.
              </p>
            )}

            {(hasClassified || rawMemories.length > 0) && (
              <div className="space-y-2.5 pt-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                    Recall Relevance & Filtering
                  </span>
                  <span className="text-[11px] font-mono text-zinc-500">
                    {retrievedTotal} retrieved · {relevantTotal} relevant · {usedTotal} used · {falseAlarmTotal} false alarm{falseAlarmTotal === 1 ? "" : "s"} · {excludedTotal} excluded
                    {unverifiedTotal > 0 ? ` · ${unverifiedTotal} unverified` : ""}
                  </span>
                </div>

                {hindsightStatus === "unavailable" && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
                    Hindsight unavailable — stateless baseline preserved
                    {memoryError ? `: ${memoryError}` : "."}
                  </div>
                )}

                {falseAlarmMatches.length > 0 && (
                  <div className="rounded-lg border border-sky-200 bg-sky-50/70 px-3 py-2 text-[11px] text-sky-900 space-y-1">
                    <span className="font-semibold block">
                      False-Alarm Feedback Preserved ({falseAlarmMatches.length})
                    </span>
                    <p className="text-sky-800">
                      Similar historical assessment(s) marked as false alarm — preserved as context and never cited as a production outage.
                    </p>
                  </div>
                )}

                {supportingIncidentIds.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
                      Confirmed Incident IDs:
                    </span>
                    {supportingIncidentIds.map((id) => (
                      <span
                        key={id}
                        title={id}
                        className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-mono font-semibold text-emerald-800"
                      >
                        {formatIncidentId(id)}
                      </span>
                    ))}
                  </div>
                )}

                {recalledMemories.length > 0 ? (
                  <div className="space-y-2">
                    {recalledMemories.map((mem, idx) => {
                      const rtype = mem.record_type || "confirmed_incident";
                      const isFalseAlarm = rtype === "false_alarm";
                      const isUnverified = rtype === "unverified_assessment";
                      const isFeedback = rtype === "historical_feedback";

                      let badgeClass = "border-zinc-200 bg-zinc-100 text-zinc-600";
                      let cardClass = "border-zinc-200 bg-zinc-50/60 text-zinc-500";
                      let tierLabel = "UNRELATED · EXCLUDED";

                      if (isFalseAlarm) {
                        badgeClass = "border-sky-200 bg-sky-100 text-sky-800";
                        cardClass = "border-sky-200 bg-sky-50/50 text-sky-950";
                        tierLabel =
                          mem.relevance === "unrelated"
                            ? "FALSE ALARM · UNRELATED"
                            : "FALSE ALARM FEEDBACK";
                      } else if (isUnverified && mem.relevance !== "unrelated") {
                        badgeClass = "border-violet-200 bg-violet-100 text-violet-800";
                        cardClass = "border-violet-200 bg-violet-50/40 text-violet-950";
                        tierLabel = "UNVERIFIED ASSESSMENT";
                      } else if (isFeedback && mem.relevance !== "unrelated") {
                        badgeClass = "border-zinc-300 bg-zinc-100 text-zinc-700";
                        cardClass = "border-zinc-200 bg-zinc-50 text-zinc-800";
                        tierLabel = "HISTORICAL FEEDBACK";
                      } else if (mem.relevance === "direct") {
                        badgeClass = "border-emerald-200 bg-emerald-100 text-emerald-800";
                        cardClass = "border-emerald-200 bg-emerald-50/70 text-emerald-950";
                        tierLabel = "CONFIRMED · DIRECT";
                      } else if (mem.relevance === "indirect") {
                        badgeClass = "border-amber-200 bg-amber-100 text-amber-800";
                        cardClass = "border-amber-200 bg-amber-50/60 text-amber-950";
                        tierLabel = "CONFIRMED · INDIRECT";
                      }

                      return (
                        <div
                          key={`${mem.memory_id || "mem"}-${idx}`}
                          className={`rounded-lg border p-3 text-xs space-y-1.5 ${cardClass}`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[10px] font-mono font-semibold ${badgeClass}`}
                              >
                                {tierLabel}
                              </span>
                              {mem.incident_id && (
                                <span className="rounded bg-white/80 px-1.5 py-0.5 text-[10px] font-mono text-zinc-700 border border-zinc-200">
                                  {mem.incident_id}
                                </span>
                              )}
                            </div>
                            {typeof mem.score === "number" && (
                              <span className="text-[10px] font-mono text-zinc-500">
                                score {mem.score.toFixed(3)}
                              </span>
                            )}
                          </div>
                          <p className="font-mono leading-relaxed">{mem.text}</p>
                          <p className="text-[11px] opacity-80">{mem.relevance_reason}</p>
                        </div>
                      );
                    })}
                  </div>
                ) : rawMemories.length > 0 ? (
                  rawMemories.map((mem, idx) => (
                    <div
                      key={idx}
                      className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-xs font-mono text-emerald-950 leading-relaxed"
                    >
                      {mem}
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-zinc-500">
                    No relevant historical memories matched this diff
                    {excludedTotal > 0 ? ` (${excludedTotal} unrelated candidate(s) excluded).` : "."}
                  </p>
                )}
              </div>
            )}
          </div>

          {/* Live Operation Stream */}
          <div className="p-5 space-y-3">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
              Live Operations
            </span>
            {events.length === 0 ? (
              <p className="text-xs text-zinc-500">
                No Hindsight calls yet. Click Seed or Run Pre-Flight.
              </p>
            ) : (
              <div className="space-y-2">
                {events.map((ev) => (
                  <div
                    key={ev.id}
                    className="rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`font-mono font-semibold text-[10px] px-1.5 py-0.5 rounded ${
                          ev.operation === "RECALL"
                            ? "bg-zinc-900 text-white"
                            : ev.operation === "RETAIN"
                            ? "bg-red-100 text-red-800"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {ev.operation}
                      </span>
                      <span className="font-mono text-[11px] text-zinc-500">
                        {ev.latency_ms}ms · {ev.timestamp}
                      </span>
                    </div>
                    <p className="mt-1 text-zinc-800 truncate">{ev.query_or_title}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Live Retained Memories from Hindsight Cloud */}
          <div className="p-5 space-y-2.5">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
              Retained Memories (Live · {seededCount})
            </span>
            {liveMemories.length === 0 ? (
              <p className="text-xs text-zinc-500">
                No memories loaded yet. Click Seed or + Log Incident.
              </p>
            ) : (
              <div className="space-y-2">
                {liveMemories.map((mem) => (
                  <div
                    key={mem.id}
                    className="rounded-lg border border-zinc-200 bg-white p-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs text-zinc-900 leading-relaxed">
                        {mem.text}
                      </span>
                      <span className="text-[10px] font-mono text-zinc-400 shrink-0">
                        {mem.date}
                      </span>
                    </div>
                    {mem.entities.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {mem.entities.map((t) => (
                          <span
                            key={t}
                            className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-mono text-zinc-600"
                          >
                            {t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
}
