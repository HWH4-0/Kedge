"use client";

import { useState } from "react";
import { parseRawIncident } from "@/lib/api";
import { IncidentInput } from "@/lib/types";

interface LogIncidentModalProps {
  open: boolean;
  useMock: boolean;
  onClose: () => void;
  onSubmit: (incident: IncidentInput) => Promise<void>;
}

export function LogIncidentModal({
  open,
  useMock,
  onClose,
  onSubmit,
}: LogIncidentModalProps) {
  const [rawLog, setRawLog] = useState("");
  const [extracting, setExtracting] = useState(false);

  const [title, setTitle] = useState("Redis OOM Crash on Bulk Export");
  const [errorLog, setErrorLog] = useState(
    "redis.exceptions.OutOfMemoryError: command not allowed when used memory > 'maxmemory'"
  );
  const [diffSummary, setDiffSummary] = useState(
    "Added unbounded cache.set() loop in export_worker.py without TTL"
  );
  const [fix, setFix] = useState(
    "Set ex=3600 TTL on all Redis keys in export_worker.py and stream batches"
  );
  const [saving, setSaving] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  if (!open) return null;

  async function handleAutoExtract() {
    if (!rawLog.trim() || extracting) return;
    setExtracting(true);
    setModalError(null);
    try {
      const parsed = await parseRawIncident(rawLog, useMock);
      setTitle(parsed.title);
      setErrorLog(parsed.error_log);
      setDiffSummary(parsed.diff_summary);
      setFix(parsed.fix);
    } catch (err) {
      setModalError(
        err instanceof Error ? err.message : "Failed to auto-extract incident fields."
      );
    } finally {
      setExtracting(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !errorLog.trim() || saving) return;
    setSaving(true);
    setModalError(null);
    try {
      await onSubmit({
        title: title.trim(),
        error_log: errorLog.trim(),
        diff_summary: diffSummary.trim(),
        fix: fix.trim(),
      });
      onClose();
    } catch (err) {
      setModalError(
        err instanceof Error ? err.message : "Failed to retain incident."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/25 backdrop-blur-[1px] p-4">
      <div className="w-full max-w-lg rounded-xl border border-zinc-200 bg-white shadow-xl overflow-hidden max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4 shrink-0">
          <div>
            <h3 className="text-sm font-semibold text-zinc-900">
              Log Production Incident
            </h3>
            <p className="text-xs text-zinc-500">
              Paste a raw stack trace to auto-extract, or fill fields directly.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md px-2 py-1 text-xs text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
          >
            Esc
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 overflow-y-auto">
          {modalError && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              {modalError}
            </div>
          )}
          {/* Smart Stack-Trace Auto-Parser */}
          <div className="rounded-lg border border-orange-200 bg-orange-50/50 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-orange-800">
                Smart Stack-Trace Auto-Parser (Groq)
              </span>
              <button
                type="button"
                onClick={handleAutoExtract}
                disabled={extracting || !rawLog.trim()}
                className="rounded-md bg-orange-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-orange-500 disabled:opacity-50 transition"
              >
                {extracting ? "Extracting..." : "Auto-Extract Fields"}
              </button>
            </div>
            <textarea
              rows={2}
              value={rawLog}
              onChange={(e) => setRawLog(e.target.value)}
              placeholder="Paste any raw Sentry trace, Render log, or Slack error..."
              className="w-full rounded-md border border-orange-200/80 bg-white px-2.5 py-1.5 font-mono text-[11px] text-zinc-800 placeholder:text-zinc-400 focus:border-orange-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              Incident Title
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-orange-500 focus:outline-none"
              required
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              Error Log / Stack Trace
            </label>
            <textarea
              rows={2}
              value={errorLog}
              onChange={(e) => setErrorLog(e.target.value)}
              className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs font-mono text-zinc-800 focus:border-orange-500 focus:outline-none"
              required
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              Diff Summary
            </label>
            <input
              type="text"
              value={diffSummary}
              onChange={(e) => setDiffSummary(e.target.value)}
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-orange-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              Verified Fix / Checklist Item
            </label>
            <input
              type="text"
              value={fix}
              onChange={(e) => setFix(e.target.value)}
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-orange-500 focus:outline-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-200 px-3.5 py-2 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-zinc-900 px-4 py-2 text-xs font-semibold text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              {saving ? "Retaining..." : "Retain Incident"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
