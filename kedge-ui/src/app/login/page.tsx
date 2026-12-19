"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { signInSession } from "@/lib/auth";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("engineering@kedge.dev");
  const [workspace, setWorkspace] = useState("prod-core");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleSignIn(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    try {
      await signInSession(email, workspace);
      router.replace("/dashboard");
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Unable to sign in. Please check your details."
      );
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex flex-col bg-[#FAFAFA] text-[#111827]">
      <header className="border-b border-zinc-200 bg-white">
        <div className="mx-auto max-w-5xl px-4 sm:px-6 h-14 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2.5">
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
          <Link
            href="/"
            className="text-xs font-medium text-zinc-500 hover:text-zinc-900"
          >
            ← Back to Overview
          </Link>
        </div>
      </header>

      <main className="flex-1 flex items-center justify-center px-4 py-12">
        <div className="w-full max-w-sm rounded-xl border border-zinc-200 bg-white p-7 space-y-6">
          <div className="space-y-1.5">
            <h1 className="text-lg font-semibold tracking-tight text-zinc-900">
              Sign in to Kedge
            </h1>
            <p className="text-xs text-zinc-500">
              Connect to your team&apos;s Hindsight incident memory workspace.
            </p>
          </div>

          <form onSubmit={handleSignIn} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">
                Work Email
              </label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">
                Hindsight Bank / Workspace
              </label>
              <input
                type="text"
                value={workspace}
                onChange={(e) => setWorkspace(e.target.value)}
                required
                className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 font-mono text-xs text-zinc-800 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            {errorMsg && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                {errorMsg}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-lg bg-orange-600 py-2.5 text-xs font-semibold text-white shadow-sm shadow-orange-600/20 hover:bg-orange-500 disabled:opacity-50 transition"
            >
              {loading ? "Opening Console..." : "Enter Pre-Flight Console →"}
            </button>
          </form>

          <div className="border-t border-zinc-200 pt-4 text-center">
            <p className="text-[11px] text-zinc-500">
              Pre-configured with demo workspace <span className="font-mono text-zinc-700">prod-core</span> and 10 seeded outages.
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
