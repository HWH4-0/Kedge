"use client";

import { useState } from "react";
import { IncidentInput } from "@/lib/types";

interface LogIncidentModalProps {
  open: boolean;
  onClose: () => void;
  onSubmit: (incident: IncidentInput) => Promise<void>;
}

export function LogIncidentModal({ open, onClose, onSubmit }: LogIncidentModalProps) {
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

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !errorLog.trim()) return;
    setSaving(true);
    try {
      await onSubmit({
        title: title.trim(),
        error_log: errorLog.trim(),
        diff_summary: diffSummary.trim(),
        fix: fix.trim(),
      });
      onClose();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/25 backdrop-blur-[1px] p-4">
      <div className="w-full max-w-lg rounded-xl border border-zinc-200 bg-white shadow-xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4">
          <div>
            <h3 className="text-sm font-semibold text-zinc-900">
              Log Production Incident
            </h3>
            <p className="text-xs text-zinc-500">
              Retains this failure pattern in Hindsight for future pre-flight checks.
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

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              Incident Title
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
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
              className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs font-mono text-zinc-800 focus:border-zinc-900 focus:outline-none"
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
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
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
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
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
