"use client";

import { MemoryEvent, RetainedMemoryItem } from "@/lib/types";

interface MemoryInspectorProps {
  open: boolean;
  onClose: () => void;
  events: MemoryEvent[];
  seededCount: number;
  liveMemories: RetainedMemoryItem[];
  activeSignals: string[];
  rawMemories: string[];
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
  recallLatencyMs,
}: MemoryInspectorProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/20 backdrop-blur-[1px]">
      <div className="fixed inset-0" onClick={onClose} />
      <aside className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-zinc-200 bg-white shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span className="h-2 w-2 rounded-full bg-emerald-600" />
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

            {rawMemories.length > 0 && (
              <div className="space-y-2 pt-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                  Recalled Context
                </span>
                {rawMemories.map((mem, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-xs font-mono text-emerald-950 leading-relaxed"
                  >
                    {mem}
                  </div>
                ))}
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
