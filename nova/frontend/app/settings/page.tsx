"use client";

import { useState } from "react";
import Link from "next/link";

import { useAuth } from "@/hooks/use-auth";

type Theme = "light" | "dark" | "system";

export default function SettingsPage() {
  const { user, isLoading, signOut } = useAuth();
  const [theme, setTheme] = useState<Theme>("light");
  const [saved, setSaved] = useState(false);

  if (isLoading) {
    return <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">Loading...</main>;
  }

  if (!user) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <div className="text-center">
          <p className="text-slate-500">Please sign in to access settings.</p>
          <Link href="/login" className="mt-4 inline-block rounded-xl bg-ink px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800">
            Sign in
          </Link>
        </div>
      </main>
    );
  }

  const handleSave = () => {
    // Apply theme preference
    if (theme === "dark") {
      document.documentElement.classList.add("dark");
    } else {
      document.documentElement.classList.remove("dark");
    }
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <main className="min-h-screen bg-[radial-gradient(circle_at_top_right,_#ddd6fe,_transparent_35%),#f8fafc] px-6 py-10">
      <div className="mx-auto max-w-3xl">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Link href="/" className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-ink font-bold text-white">N</span>
              <span className="font-semibold tracking-tight text-ink">NOVA</span>
            </Link>
          </div>
          <Link href="/" className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-600 hover:border-slate-300">
            ← Back
          </Link>
        </header>

        <section className="mt-12">
          <h1 className="text-3xl font-semibold tracking-tight text-ink">Settings</h1>
          <p className="mt-2 text-sm text-slate-500">Manage your account and preferences.</p>
        </section>

        {/* Account Info */}
        <section className="mt-10 rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
          <h2 className="text-lg font-semibold text-ink">Account</h2>
          <div className="mt-4 space-y-3">
            <div className="flex items-center justify-between rounded-xl bg-slate-50 px-4 py-3">
              <span className="text-sm font-medium text-slate-600">Email</span>
              <span className="text-sm text-ink">{user.email}</span>
            </div>
            <div className="flex items-center justify-between rounded-xl bg-slate-50 px-4 py-3">
              <span className="text-sm font-medium text-slate-600">User ID</span>
              <span className="font-mono text-xs text-slate-400">{user.id}</span>
            </div>
            <div className="flex items-center justify-between rounded-xl bg-slate-50 px-4 py-3">
              <span className="text-sm font-medium text-slate-600">Role</span>
              <span className="inline-flex items-center rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-semibold text-accent">
                {user.role ?? "user"}
              </span>
            </div>
          </div>
        </section>

        {/* Theme */}
        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
          <h2 className="text-lg font-semibold text-ink">Appearance</h2>
          <p className="mt-1 text-sm text-slate-500">Choose your preferred theme.</p>
          <div className="mt-4 flex gap-3">
            {(["light", "dark", "system"] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTheme(t)}
                className={`rounded-xl border px-4 py-2 text-sm font-semibold capitalize transition ${
                  theme === t
                    ? "border-accent bg-accent/10 text-accent"
                    : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </section>

        {/* Memory Settings Link */}
        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
          <h2 className="text-lg font-semibold text-ink">Memory & Privacy</h2>
          <p className="mt-1 text-sm text-slate-500">Control what NOVA remembers about you.</p>
          <Link
            href="/memory"
            className="mt-4 inline-flex rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-slate-300"
          >
            Manage Memory →
          </Link>
        </section>

        {/* Actions */}
        <section className="mt-6 flex items-center justify-between">
          <button
            onClick={handleSave}
            className="rounded-xl bg-ink px-6 py-3 text-sm font-semibold text-white hover:bg-slate-800 transition"
          >
            {saved ? "✓ Saved" : "Save changes"}
          </button>
          <button
            onClick={() => void signOut()}
            className="rounded-xl border border-red-200 bg-white px-4 py-2 text-sm font-semibold text-red-600 hover:border-red-300 hover:bg-red-50 transition"
          >
            Sign out
          </button>
        </section>
      </div>
    </main>
  );
}
