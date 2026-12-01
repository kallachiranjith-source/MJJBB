"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { api } from "@/lib/api";

export default function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [totp, setTotp] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const router = useRouter();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/auth/login", { method: "POST", json: { username, password, totp } });
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setTotp("");
    } finally {
      setBusy(false);
    }
  }

  const input = "w-full bg-ink border border-line rounded-md px-3 py-2 text-sm focus:outline-none focus:border-info";
  return (
    <main className="flex-1 flex items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm bg-panel border border-line rounded-lg p-6 space-y-4">
        <div>
          <h1 className="text-lg font-semibold">Little Learning <span className="text-info num">2.0</span></h1>
          <p className="text-xs text-mute mt-1">Sign in with your password and authenticator code.</p>
        </div>
        <label className="block text-xs text-mute space-y-1">
          <span>Username</span>
          <input className={input} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </label>
        <label className="block text-xs text-mute space-y-1">
          <span>Password</span>
          <input className={input} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        <label className="block text-xs text-mute space-y-1">
          <span>Authenticator code</span>
          <input className={`${input} num tracking-[0.3em]`} inputMode="numeric" autoComplete="one-time-code" maxLength={6} pattern="\d{6}"
            value={totp} onChange={(e) => setTotp(e.target.value.replace(/\D/g, ""))} required />
        </label>
        {error && <div className="text-down text-xs">{error}</div>}
        <button disabled={busy} className="w-full bg-info text-white rounded-md py-2 text-sm font-semibold disabled:opacity-50">
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </main>
  );
}
