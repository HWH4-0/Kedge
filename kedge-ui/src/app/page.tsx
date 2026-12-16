import Link from "next/link";
import { ParticleSphere } from "@/components/ParticleSphere";

const PROBLEMS = [
  {
    num: "01",
    title: "Silent Regressions",
    desc: "A rotated WEBHOOK_SECRET, overwritten SPF TXT record, or CORS origin breaks prod months later when another engineer touches the same module.",
  },
  {
    num: "02",
    title: "Context-Blind Linters",
    desc: "Static analyzers and stateless LLMs only check syntax. They don't know what broke Render, Cloudflare, or Vercel two weeks ago.",
  },
  {
    num: "03",
    title: "Post-Mortems Sit Unread",
    desc: "Incident docs get buried in Notion and Slack threads instead of surfacing at the exact moment a risky diff is about to ship.",
  },
];

const PIPELINE = [
  {
    step: "Retain",
    tag: "Hindsight Memory",
    title: "Every outage becomes institutional scar tissue",
    desc: "When production breaks, Kedge ingests the error log, git diff summary, affected services, and verified fix into Hindsight Cloud.",
  },
  {
    step: "Recall",
    tag: "Signal Extraction",
    title: "Diff signals matched against real history",
    desc: "Before you deploy, Kedge extracts touched files, env vars, and infra configs from your PR diff and recalls relevant past incidents in milliseconds.",
  },
  {
    step: "Gate",
    tag: "Groq + Band AI Desktop",
    title: "Actionable checklists before prod breaks",
    desc: "Groq synthesizes a structured risk verdict, cites the exact past outage, and generates a pre-flight checklist—locally in Band AI Desktop or on the web.",
  },
];

const STACK = [
  { name: "Hindsight Cloud", role: "Long-term incident memory (retain & recall)" },
  { name: "Groq", role: "Sub-second structured risk reasoning" },
  { name: "FastAPI", role: "Diff signal extraction & orchestration" },
  { name: "Band AI Desktop", role: "Local pre-push developer workflow" },
  { name: "Next.js + Vercel", role: "Pre-flight console & Memory Trace UI" },
];

export default function KedgeLandingPage() {
  return (
    <div className="min-h-screen flex flex-col bg-[#FAFAFA] text-[#111827]">
      {/* Top Navigation */}
      <header className="border-b border-zinc-200 bg-white/90 backdrop-blur sticky top-0 z-30">
        <div className="mx-auto max-w-5xl px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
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

          <nav className="hidden md:flex items-center gap-6 text-xs font-medium text-zinc-500">
            <a href="#problem" className="hover:text-zinc-900 transition">
              The Problem
            </a>
            <a href="#how-it-works" className="hover:text-zinc-900 transition">
              How It Works
            </a>
            <a href="#who-we-are" className="hover:text-zinc-900 transition">
              Who We Are
            </a>
          </nav>

          <div className="flex items-center gap-2.5">
            <Link
              href="/login"
              className="rounded-lg px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 transition"
            >
              Sign In
            </Link>
            <Link
              href="/dashboard"
              className="rounded-lg bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 transition"
            >
              Open Console →
            </Link>
          </div>
        </div>
      </header>

      <main className="flex-1">
        {/* Hero Section */}
        <section className="relative overflow-hidden">
          <div className="pointer-events-none absolute inset-x-0 top-0 h-80 bg-gradient-to-b from-orange-50/70 via-orange-50/20 to-transparent" />
          <div className="relative mx-auto max-w-5xl px-4 sm:px-6 pt-14 pb-16 sm:pt-20 sm:pb-20">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
              <div className="lg:col-span-7 space-y-6">
                <div className="inline-flex items-center gap-2 rounded-full border border-orange-200 bg-orange-50/80 px-3 py-1 text-xs font-medium text-orange-800">
                  <span className="h-1.5 w-1.5 rounded-full bg-orange-600" />
                  Pre-Flight Release &amp; Incident Memory
                </div>

                <h1 className="text-4xl sm:text-5xl font-semibold tracking-tight text-zinc-900 leading-[1.12]">
                  Teams don&apos;t fail from bad syntax.
                  <br />
                  <span className="text-zinc-500">
                    They fail from{" "}
                    <span className="text-orange-600">forgotten outages.</span>
                  </span>
                </h1>

                <p className="text-base sm:text-lg text-zinc-600 leading-relaxed max-w-2xl">
                  Kedge is an organizational memory layer for software releases. It
                  remembers every production scar your stack has suffered—missing
                  env vars, DNS collisions, edge timeouts—and flags them in your PR
                  diff before you ship.
                </p>

                <div className="flex flex-wrap items-center gap-3 pt-2">
                  <Link
                    href="/login"
                    className="rounded-lg bg-orange-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm shadow-orange-600/20 hover:bg-orange-500 transition"
                  >
                    Sign In to Workspace →
                  </Link>
                  <Link
                    href="/dashboard"
                    className="rounded-lg border border-zinc-200 bg-white px-5 py-2.5 text-xs font-semibold text-zinc-800 hover:border-orange-200 hover:bg-orange-50/30 transition"
                  >
                    Launch Live Demo
                  </Link>
                </div>
              </div>

              <div className="lg:col-span-5 flex flex-col items-center">
                <ParticleSphere />
                <span className="mt-1 font-mono text-[11px] text-zinc-400">
                  Hindsight Memory Graph · hover to inspect
                </span>
              </div>
            </div>

          {/* Hero Contrast Preview */}
          <div className="mt-14 rounded-xl border border-zinc-200 bg-white overflow-hidden">
            <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3 bg-zinc-50/70">
              <span className="font-mono text-xs text-zinc-600">
                PR #142 · backend/auth.py (+secret = os.environ[&quot;WEBHOOK_SECRET&quot;])
              </span>
              <span className="text-[11px] font-mono text-zinc-400">
                Before vs. After Memory
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-zinc-200">
              <div className="p-6 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                    Without Memory (Stateless LLM)
                  </span>
                  <span className="rounded-full border border-zinc-200 bg-zinc-100 px-2.5 py-0.5 text-[11px] font-mono text-zinc-600">
                    LOW · 18/100
                  </span>
                </div>
                <p className="text-sm font-medium text-zinc-700">
                  &ldquo;Syntax looks valid. Ensure unit tests pass before
                  merging.&rdquo;
                </p>
                <p className="text-xs text-zinc-500">
                  Misses that Render workers crashed for 40 minutes two weeks
                  ago when this exact env var wasn&apos;t synced.
                </p>
              </div>

              <div className="p-6 space-y-3 bg-red-50/30">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-900">
                    With Kedge (Hindsight Memory)
                  </span>
                  <span className="rounded-full border border-red-200 bg-red-50 px-2.5 py-0.5 text-[11px] font-mono font-medium text-red-700">
                    CRITICAL · 93/100
                  </span>
                </div>
                <p className="text-sm font-semibold text-zinc-900">
                  Touches webhook handler without verifying WEBHOOK_SECRET in
                  Render
                </p>
                <div className="inline-flex items-center rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-[11px] font-medium text-red-700">
                  Cited: Render 502 Outage on /webhook (#inc-01 · 14 days ago)
                </div>
              </div>
            </div>
          </div>
          </div>
        </section>

        {/* The Problem */}
        <section
          id="problem"
          className="border-t border-zinc-200 bg-white py-16 sm:py-20"
        >
          <div className="mx-auto max-w-5xl px-4 sm:px-6 space-y-10">
            <div className="max-w-xl space-y-2">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                The Problem
              </span>
              <h2 className="text-2xl font-semibold tracking-tight text-zinc-900">
                Why engineering teams repeat the same production mistakes
              </h2>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              {PROBLEMS.map((item) => (
                <div
                  key={item.num}
                  className="rounded-xl border border-zinc-200 bg-[#FAFAFA] p-6 space-y-3"
                >
                  <span className="font-mono text-xs font-semibold text-orange-600">
                    {item.num}
                  </span>
                  <h3 className="text-sm font-semibold text-zinc-900">
                    {item.title}
                  </h3>
                  <p className="text-xs text-zinc-600 leading-relaxed">
                    {item.desc}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* How It Works */}
        <section
          id="how-it-works"
          className="border-t border-zinc-200 py-16 sm:py-20"
        >
          <div className="mx-auto max-w-5xl px-4 sm:px-6 space-y-10">
            <div className="max-w-xl space-y-2">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                How It Works
              </span>
              <h2 className="text-2xl font-semibold tracking-tight text-zinc-900">
                Memory that compounds with every deployment
              </h2>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              {PIPELINE.map((item) => (
                <div
                  key={item.step}
                  className="rounded-xl border border-zinc-200 bg-white p-6 space-y-3"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-zinc-900">
                      {item.step}
                    </span>
                    <span className="rounded-md border border-orange-200 bg-orange-50 px-2 py-0.5 text-[10px] font-mono text-orange-700">
                      {item.tag}
                    </span>
                  </div>
                  <h3 className="text-sm font-semibold text-zinc-900">
                    {item.title}
                  </h3>
                  <p className="text-xs text-zinc-600 leading-relaxed">
                    {item.desc}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Who We Are & Architecture */}
        <section
          id="who-we-are"
          className="border-t border-zinc-200 bg-white py-16 sm:py-20"
        >
          <div className="mx-auto max-w-5xl px-4 sm:px-6 grid grid-cols-1 md:grid-cols-12 gap-10 items-start">
            <div className="md:col-span-6 space-y-4">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                Who We Are
              </span>
              <h2 className="text-2xl font-semibold tracking-tight text-zinc-900">
                Don&apos;t hit the same rock twice.
              </h2>
              <p className="text-sm text-zinc-600 leading-relaxed">
                In sailing, a <em>kedge</em> is a light anchor used to keep a
                ship from drifting back onto rocks it already cleared. We built
                Kedge so fast-moving engineering teams never lose another hour to
                an outage they already solved last month.
              </p>
              <p className="text-sm text-zinc-600 leading-relaxed">
                Paired with <strong>Band AI Desktop</strong> for local pre-push
                checks and <strong>Hindsight Cloud</strong> for persistent
                recall, your team&apos;s release gate gets smarter every time you
                ship.
              </p>
            </div>

            <div className="md:col-span-6 rounded-xl border border-zinc-200 bg-[#FAFAFA] divide-y divide-zinc-200 overflow-hidden">
              <div className="px-5 py-3 bg-zinc-50">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                  System Architecture
                </span>
              </div>
              {STACK.map((s) => (
                <div
                  key={s.name}
                  className="px-5 py-3 flex items-center justify-between gap-4 text-xs"
                >
                  <span className="font-mono font-medium text-zinc-900">
                    {s.name}
                  </span>
                  <span className="text-zinc-500 text-right">{s.role}</span>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Final CTA */}
        <section className="border-t border-zinc-200 py-14">
          <div className="mx-auto max-w-5xl px-4 sm:px-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-6">
            <div className="space-y-1">
              <h2 className="text-lg font-semibold tracking-tight text-zinc-900">
                Ready to test Kedge against real incidents?
              </h2>
              <p className="text-xs text-zinc-500">
                Sign in to the pre-seeded workspace and watch Hindsight memory
                trigger in real time.
              </p>
            </div>
            <Link
              href="/login"
              className="rounded-lg bg-orange-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm shadow-orange-600/20 hover:bg-orange-500 transition shrink-0"
            >
              Sign In &amp; Open Console →
            </Link>
          </div>
        </section>
      </main>

      <footer className="border-t border-zinc-200 bg-white py-6">
        <div className="mx-auto max-w-5xl px-4 sm:px-6 flex items-center justify-between text-xs text-zinc-400">
          <span>Kedge · Pre-Flight Release &amp; Incident Memory</span>
          <span className="font-mono">Hindsight × Groq × Band AI Desktop</span>
        </div>
      </footer>
    </div>
  );
}
