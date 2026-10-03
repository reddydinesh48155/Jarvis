"use client";

import Link from "next/link";

import { useAuth } from "@/hooks/use-auth";

export default function HomePage() {
  const { user, isLoading, signOut } = useAuth();

  if (isLoading) {
    return <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">Loading NOVA...</main>;
  }

  /* ── Authenticated dashboard ────────────────────────────────── */
  if (user) {
    return (
      <main className="min-h-screen bg-[radial-gradient(circle_at_top_right,_#ddd6fe,_transparent_35%),#f8fafc] px-6 py-10">
        <div className="mx-auto max-w-5xl">
          <header className="flex items-center justify-between">
            <div className="flex items-center gap-3"><span className="flex h-10 w-10 items-center justify-center rounded-xl bg-ink font-bold text-white">N</span><span className="font-semibold tracking-tight text-ink">NOVA</span></div>
            <div className="flex items-center gap-3">
              <Link href="/settings" className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-600 hover:border-slate-300">Settings</Link>
              <button onClick={() => void signOut()} className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-600 hover:border-slate-300">Sign out</button>
            </div>
          </header>
          <section className="mt-24 max-w-2xl">
            <p className="text-sm font-semibold uppercase tracking-[0.24em] text-accent">Authenticated</p>
            <h1 className="mt-5 text-5xl font-semibold tracking-tight text-ink">Hello, {user.email}.</h1>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/voice" className="inline-flex rounded-xl bg-ink px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800">Open Voice Workspace</Link>
              <Link href="/knowledge" className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-semibold text-ink hover:border-slate-300">Manage Knowledge</Link>
              <Link href="/memory" className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-semibold text-ink hover:border-slate-300">Manage Memory</Link>
              <Link href="/security" className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-semibold text-ink hover:border-slate-300">Security &amp; Audit</Link>
              <Link href="/analytics" className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-semibold text-ink hover:border-slate-300">Analytics</Link>
              <Link href="/settings" className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-semibold text-ink hover:border-slate-300">Settings</Link>
            </div>
          </section>

          <section className="mt-14 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            <Link
              href="/voice"
              className="group rounded-3xl border border-slate-200 bg-white p-6 shadow-panel transition hover:border-slate-300 hover:shadow-md"
            >
              <span className="text-3xl">🎙️</span>
              <h2 className="mt-4 text-lg font-semibold text-ink group-hover:text-accent">Voice Workspace</h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">
                Real-time conversational AI with voice interaction, specialized agent routing, and tool execution.
              </p>
            </Link>

            <Link
              href="/knowledge"
              className="group rounded-3xl border border-slate-200 bg-white p-6 shadow-panel transition hover:border-slate-300 hover:shadow-md"
            >
              <span className="text-3xl">📚</span>
              <h2 className="mt-4 text-lg font-semibold text-ink group-hover:text-accent">Knowledge Base</h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">
                Upload and manage personal documents for grounded RAG answers with source citations.
              </p>
            </Link>

            <Link
              href="/memory"
              className="group rounded-3xl border border-slate-200 bg-white p-6 shadow-panel transition hover:border-slate-300 hover:shadow-md"
            >
              <span className="text-3xl">🧠</span>
              <h2 className="mt-4 text-lg font-semibold text-ink group-hover:text-accent">Memory Manager</h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">
                View, manage, and control what NOVA remembers about you
              </p>
            </Link>

            <Link
              href="/security"
              className="group rounded-3xl border border-slate-200 bg-white p-6 shadow-panel transition hover:border-slate-300 hover:shadow-md"
            >
              <span className="text-3xl">🔒</span>
              <h2 className="mt-4 text-lg font-semibold text-ink group-hover:text-accent">Security &amp; Audit</h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">
                View audit logs, tool executions, and security events (admin only).
              </p>
            </Link>

            <Link
              href="/analytics"
              className="group rounded-3xl border border-slate-200 bg-white p-6 shadow-panel transition hover:border-slate-300 hover:shadow-md"
            >
              <span className="text-3xl">📊</span>
              <h2 className="mt-4 text-lg font-semibold text-ink group-hover:text-accent">Analytics</h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">
                Monitor pipeline latencies, multi-agent routing, and tool reliability (admin only).
              </p>
            </Link>

            <Link
              href="/settings"
              className="group rounded-3xl border border-slate-200 bg-white p-6 shadow-panel transition hover:border-slate-300 hover:shadow-md"
            >
              <span className="text-3xl">⚙️</span>
              <h2 className="mt-4 text-lg font-semibold text-ink group-hover:text-accent">Settings</h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">
                Account preferences, theme selection, and general configuration.
              </p>
            </Link>
          </section>
        </div>
      </main>
    );
  }

  /* ── Public landing page (unauthenticated) ──────────────────── */
  return (
    <main className="min-h-screen bg-[radial-gradient(circle_at_top_right,_#ddd6fe,_transparent_35%),radial-gradient(circle_at_bottom_left,_#c4b5fd33,_transparent_40%),#f8fafc]">
      {/* Nav */}
      <nav className="mx-auto flex max-w-6xl items-center justify-between px-6 py-6">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-ink font-bold text-white">N</span>
          <span className="text-xl font-semibold tracking-tight text-ink">NOVA</span>
        </div>
        <div className="flex items-center gap-3">
          <Link href="/login" className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-slate-300">Sign in</Link>
          <Link href="/register" className="rounded-xl bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800">Get started</Link>
        </div>
      </nav>

      {/* Hero */}
      <section className="mx-auto flex max-w-5xl flex-col items-center px-6 pt-20 pb-24 text-center">
        <p className="text-sm font-semibold uppercase tracking-[0.24em] text-accent">Autonomous AI Voice Assistant</p>
        <h1 className="mt-6 max-w-4xl text-5xl font-semibold tracking-tight text-ink sm:text-7xl">
          Your intelligent voice companion, built for the future.
        </h1>
        <p className="mt-6 max-w-2xl text-lg leading-8 text-slate-500">
          NOVA combines real-time voice interaction with multi-agent AI reasoning, enterprise RAG, persistent memory,
          and human-in-the-loop safety — all in a single, privacy-first platform.
        </p>
        <div className="mt-10 flex flex-wrap justify-center gap-4">
          <Link href="/register" className="rounded-xl bg-ink px-6 py-3.5 text-sm font-semibold text-white shadow-lg shadow-slate-900/20 hover:bg-slate-800 transition">Create free account</Link>
          <Link href="/login" className="rounded-xl border border-slate-200 bg-white px-6 py-3.5 text-sm font-semibold text-ink hover:border-slate-300 transition">Sign in</Link>
        </div>
      </section>

      {/* Features */}
      <section className="mx-auto max-w-6xl px-6 pb-24">
        <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {[
            { icon: "🎙️", title: "Voice-First Interaction", desc: "Real-time STT/TTS pipeline with LiveKit transport. Interrupt the assistant naturally — just start speaking." },
            { icon: "🤖", title: "Multi-Agent Collaboration", desc: "Specialized agents for research, coding, scheduling, and creativity — automatically routed by intent." },
            { icon: "🔧", title: "Tool & MCP Integration", desc: "Built-in tools and Model Context Protocol support. File search, web lookups, report generation, and more." },
            { icon: "📚", title: "Enterprise RAG", desc: "Upload documents, auto-chunk with pgvector embeddings, and get grounded answers with source citations." },
            { icon: "🧠", title: "Persistent Memory", desc: "NOVA remembers facts across conversations. Short-term session context and long-term personal knowledge." },
            { icon: "🔒", title: "Security & Human-in-the-Loop", desc: "High-risk actions require your confirmation. Full audit logging, RBAC, rate limiting, and secure headers." },
          ].map((f) => (
            <div key={f.title} className="rounded-3xl border border-slate-200 bg-white p-6 shadow-panel">
              <span className="text-3xl">{f.icon}</span>
              <h3 className="mt-4 text-lg font-semibold text-ink">{f.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-slate-500">{f.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-slate-200 bg-white/60 py-8 text-center text-sm text-slate-400">
        NOVA &mdash; Autonomous AI Voice Assistant &middot; Built with FastAPI, Next.js, LiveKit &amp; pgvector
      </footer>
    </main>
  );
}
