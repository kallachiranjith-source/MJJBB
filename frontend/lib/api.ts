"use client";

import { useCallback, useEffect, useState } from "react";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const res = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    ...rest,
    headers: { ...(json !== undefined ? { "content-type": "application/json" } : {}), ...(rest.headers ?? {}) },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    window.location.replace("/login"); // hard navigation clears all in-memory state
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

/** Poll an endpoint. Errors are surfaced, never replaced with placeholder data. */
type PollState<T> = { path: string | null; data: T | null; error: string | null; updatedAt: number | null };

export function usePoll<T>(path: string | null, intervalMs: number) {
  const [state, setState] = useState<PollState<T>>({ path, data: null, error: null, updatedAt: null });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    const load = async () => {
      try {
        const d = await api<T>(path);
        if (!cancelled) setState({ path, data: d, error: null, updatedAt: Date.now() });
      } catch (e) {
        if (!cancelled) setState((s) => ({ ...s, path, error: e instanceof Error ? e.message : String(e) }));
      }
    };
    load();
    const id = setInterval(load, intervalMs);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [path, intervalMs, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  // Never show data that belongs to a previously selected path.
  const current = state.path === path;
  return { data: current ? state.data : null, error: current ? state.error : null, updatedAt: current ? state.updatedAt : null, reload };
}

export const fmt = {
  price(v: number | null | undefined) {
    if (v == null) return "—";
    const d = v >= 1000 ? 2 : v >= 1 ? 3 : 5;
    return v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  },
  pct(v: number | null | undefined, d = 2) {
    return v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(d)}%`;
  },
  bps(v: number | null | undefined) {
    return v == null ? "—" : `${v.toFixed(2)}`;
  },
  compact(v: number | null | undefined) {
    if (v == null) return "—";
    return Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(v);
  },
  time(ms: number | null | undefined) {
    if (!ms) return "—";
    return new Date(ms).toISOString().replace("T", " ").slice(0, 19) + "Z";
  },
  age(ms: number | null | undefined) {
    if (ms == null) return "—";
    if (ms < 1000) return `${ms}ms`;
    if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
    return `${Math.round(ms / 60_000)}m`;
  },
};
