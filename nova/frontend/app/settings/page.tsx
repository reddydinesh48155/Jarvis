"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { useAuth } from "@/hooks/use-auth";
import {
  getDesktopActions,
  getDesktopAllowlist,
  getDesktopSettings,
  updateDesktopSettings,
} from "@/lib/api";
import type {
  DesktopAction,
  DesktopAllowlist,
  DesktopSettings,
} from "@/types/desktop";

type Theme = "light" | "dark" | "system";

export default function SettingsPage() {
  const { user, accessToken, isLoading, signOut } = useAuth();
  const [theme, setTheme] = useState<Theme>("light");
  const [saved, setSaved] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Desktop companion & wake-word settings
  const [desktopSettings, setDesktopSettings] = useState<DesktopSettings>({
    desktop_actions_enabled: true,
    wake_word_enabled: false,
    wake_word: "jarvis",
  });
  const [allowlist, setAllowlist] = useState<DesktopAllowlist | null>(null);
  const [recentActions, setRecentActions] = useState<DesktopAction[]>([]);
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);

  useEffect(() => {
    if (!accessToken) return;

    Promise.all([
      getDesktopSettings(accessToken).then(setDesktopSettings),
      getDesktopAllowlist(accessToken).then(setAllowlist).catch(() => null),
      getDesktopActions(accessToken, { limit: 5 })
        .then((res) => setRecentActions(res.actions))
        .catch(() => null),
    ]).catch((err) => {
      console.error("Failed to load desktop settings:", err);
    });
  }, [accessToken]);

  if (isLoading) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading...
      </main>
    );
  }

  if (!user || !accessToken) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <div className="text-center">
          <p className="text-slate-500">Please sign in to access settings.</p>
          <Link
            href="/login"
            className="mt-4 inline-block rounded-xl bg-ink px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800"
          >
            Sign in
          </Link>
        </div>
      </main>
    );
  }

  const handleCopy = (text: string, id: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedCmd(id);
    setTimeout(() => setCopiedCmd(null), 2000);
  };

  const handleSave = async () => {
    setErrorMsg(null);
    try {
      // Apply theme preference
      if (theme === "dark") {
        document.documentElement.classList.add("dark");
      } else {
        document.documentElement.classList.remove("dark");
      }

      // Save desktop & wake-word settings to backend
      const updated = await updateDesktopSettings(accessToken, {
        desktop_actions_enabled: desktopSettings.desktop_actions_enabled,
        wake_word_enabled: desktopSettings.wake_word_enabled,
        wake_word: desktopSettings.wake_word,
      });
      setDesktopSettings(updated);

      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to save settings.");
    }
  };

  return (
    <main className="min-h-screen bg-[radial-gradient(circle_at_top_right,_#ddd6fe,_transparent_35%),#f8fafc] px-6 py-10">
      <div className="mx-auto max-w-3xl">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Link href="/" className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-ink font-bold text-white">
                N
              </span>
              <span className="font-semibold tracking-tight text-ink">NOVA</span>
            </Link>
          </div>
          <Link
            href="/"
            className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-600 hover:border-slate-300"
          >
            ← Back
          </Link>
        </header>

        <section className="mt-12">
          <h1 className="text-3xl font-semibold tracking-tight text-ink">Settings</h1>
          <p className="mt-2 text-sm text-slate-500">
            Manage your account, desktop actions, and personal preferences.
          </p>
        </section>

        {errorMsg && (
          <div className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
            {errorMsg}
          </div>
        )}

        {/* Account Info */}
        <section className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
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

        {/* Desktop Companion Section (Task 4) */}
        <section id="desktop-companion" className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-semibold text-ink">Desktop Companion (JARVIS Mode)</h2>
              <p className="mt-1 text-sm text-slate-500">
                Control apps and open websites on your computer via local LiveKit RPC.
              </p>
            </div>
            <span className="rounded-full bg-indigo-50 border border-indigo-200 px-3 py-1 text-xs font-bold text-indigo-700">
              JARVIS
            </span>
          </div>

          {/* Toggle: Enable Desktop Actions */}
          <div className="mt-6 space-y-4">
            <div className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/60 p-4">
              <div>
                <label htmlFor="enable-desktop" className="text-sm font-semibold text-slate-900 cursor-pointer">
                  Enable desktop actions
                </label>
                <p className="text-xs text-slate-500 mt-0.5">
                  Server-side kill switch. When disabled, all desktop commands are refused and audited.
                </p>
              </div>
              <input
                id="enable-desktop"
                type="checkbox"
                checked={desktopSettings.desktop_actions_enabled}
                onChange={(e) =>
                  setDesktopSettings((prev) => ({
                    ...prev,
                    desktop_actions_enabled: e.target.checked,
                  }))
                }
                className="h-5 w-5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
              />
            </div>

            {/* Toggle: Wake Word (Task 5) */}
            <div className="rounded-xl border border-slate-100 bg-slate-50/60 p-4">
              <div className="flex items-center justify-between">
                <div>
                  <label htmlFor="wake-word-toggle" className="text-sm font-semibold text-slate-900 cursor-pointer">
                    Wake word detection
                  </label>
                  <p className="text-xs text-slate-500 mt-0.5">
                    When active, spoken turns without the wake word are ignored. Typed turns bypass this check.
                  </p>
                </div>
                <input
                  id="wake-word-toggle"
                  type="checkbox"
                  checked={desktopSettings.wake_word_enabled}
                  onChange={(e) =>
                    setDesktopSettings((prev) => ({
                      ...prev,
                      wake_word_enabled: e.target.checked,
                    }))
                  }
                  className="h-5 w-5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                />
              </div>

              {desktopSettings.wake_word_enabled && (
                <div className="mt-3 pt-3 border-t border-slate-200/60 flex items-center justify-between gap-4">
                  <label htmlFor="wake-word-input" className="text-xs font-semibold text-slate-700">
                    Wake word trigger:
                  </label>
                  <input
                    id="wake-word-input"
                    type="text"
                    value={desktopSettings.wake_word}
                    onChange={(e) =>
                      setDesktopSettings((prev) => ({
                        ...prev,
                        wake_word: e.target.value.toLowerCase().trim(),
                      }))
                    }
                    placeholder="jarvis"
                    className="rounded-lg border border-slate-200 px-3 py-1 text-sm font-mono text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
              )}
            </div>
          </div>

          {/* Setup Instructions */}
          <div className="mt-6 rounded-xl border border-slate-200 bg-slate-900 p-4 text-white">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold uppercase tracking-wider text-slate-400">
                Setup Instructions
              </span>
              <span className="text-xs text-indigo-400">Local PC</span>
            </div>
            <p className="mt-2 text-xs text-slate-300 leading-relaxed">
              Run the companion on your computer. It connects to your LiveKit room and executes only allow-listed actions.
            </p>
            <div className="mt-3 space-y-2">
              <div className="flex items-center justify-between rounded-lg bg-slate-800/90 px-3 py-2 text-xs font-mono">
                <span className="text-emerald-400">cd nova/desktop-companion</span>
                <button
                  type="button"
                  onClick={() => handleCopy("cd nova/desktop-companion", "cd")}
                  className="text-slate-400 hover:text-white"
                >
                  {copiedCmd === "cd" ? "✓" : "Copy"}
                </button>
              </div>
              <div className="flex items-center justify-between rounded-lg bg-slate-800/90 px-3 py-2 text-xs font-mono">
                <span className="text-emerald-400">python -m jarvis_companion</span>
                <button
                  type="button"
                  onClick={() => handleCopy("python -m jarvis_companion", "run")}
                  className="text-slate-400 hover:text-white"
                >
                  {copiedCmd === "run" ? "✓" : "Copy"}
                </button>
              </div>
            </div>
          </div>

          {/* Read-only Allow-List View */}
          {allowlist && (
            <div className="mt-6">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900 uppercase tracking-wider">
                  Read-Only Allow-List
                </h3>
                <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                  Read Only
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {allowlist.note}
              </p>

              <div className="mt-3 grid gap-3 sm:grid-cols-2 text-xs">
                <div className="rounded-xl border border-slate-200 bg-slate-50/50 p-3">
                  <span className="font-semibold text-slate-700">Supported Applications</span>
                  <ul className="mt-2 space-y-1">
                    {Object.entries(allowlist.applications).map(([key, app]) => (
                      <li key={key} className="flex items-center justify-between font-mono text-[11px] text-slate-600">
                        <span>{app.display_name}</span>
                        <span className="text-slate-400">({key})</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/50 p-3">
                  <span className="font-semibold text-slate-700">Allow-Listed Domains</span>
                  <ul className="mt-2 space-y-1">
                    {Object.entries(allowlist.sites).map(([key, site]) => (
                      <li key={key} className="flex items-center justify-between font-mono text-[11px] text-slate-600">
                        <span>{site.display_name}</span>
                        <span className="text-slate-400">{key}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>
          )}

          {/* Recent Desktop Actions History */}
          {recentActions.length > 0 && (
            <div className="mt-6">
              <h3 className="text-sm font-bold text-slate-900 uppercase tracking-wider mb-2">
                Recent Desktop Actions
              </h3>
              <div className="overflow-hidden rounded-xl border border-slate-200 text-xs">
                <table className="w-full text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600">
                    <tr>
                      <th className="p-2.5">Action</th>
                      <th className="p-2.5">Target</th>
                      <th className="p-2.5">Status</th>
                      <th className="p-2.5 text-right">Time</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {recentActions.map((act) => (
                      <tr key={act.id} className="hover:bg-slate-50/50">
                        <td className="p-2.5 font-mono text-slate-800">{act.action}</td>
                        <td className="p-2.5 text-slate-600 truncate max-w-[180px]">{act.target}</td>
                        <td className="p-2.5">
                          <span
                            className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                              act.status === "opened"
                                ? "bg-emerald-100 text-emerald-800"
                                : act.status === "companion_offline"
                                ? "bg-orange-100 text-orange-800"
                                : act.status === "denied"
                                ? "bg-rose-100 text-rose-800"
                                : "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {act.status.replace("_", " ")}
                          </span>
                        </td>
                        <td className="p-2.5 text-right text-slate-400">
                          {new Date(act.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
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
