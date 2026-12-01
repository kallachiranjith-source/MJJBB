"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";

import { DataView } from "@/components/DataView";
import { MarketsView } from "@/components/MarketsView";
import { NotBuiltView } from "@/components/NotBuiltView";
import { RiskView } from "@/components/RiskView";
import { ScannerView } from "@/components/ScannerView";
import { Badge, Dot } from "@/components/ui";
import { api, usePoll } from "@/lib/api";
import type { Capabilities, MarketConfig, RiskStatus, Tickers } from "@/lib/types";

const TABS = [
  ["markets", "Markets"], ["data", "Data & Feeds"], ["scanner", "Scanner"], ["risk", "Risk Control"],
  ["brain", "AI Brain"], ["portfolio", "Portfolio"], ["trades", "Trades"],
] as const;
type Tab = (typeof TABS)[number][0];

function subscribeHash(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}
function readTab(): Tab {
  const h = window.location.hash.slice(1);
  return (TABS.find(([k]) => k === h)?.[0] ?? "markets") as Tab;
}

export function Dashboard() {
  const router = useRouter();
  const tab = useSyncExternalStore(subscribeHash, readTab, () => "markets" as Tab);
  const [me, setMe] = useState<{ username: string; role: string } | null>(null);
  const tickers = usePoll<Tickers>("/api/market/tickers", 2_000);
  const config = usePoll<MarketConfig>("/api/market/config", 60_000);
  const caps = usePoll<Capabilities>("/api/system/capabilities", 300_000);
  const risk = usePoll<RiskStatus>("/api/risk/status", 5_000);

  useEffect(() => {
    api<{ username: string; role: string }>("/api/auth/me").then(setMe).catch(() => {});
  }, []);

  function go(t: Tab) {
    window.location.assign(`#${t}`); // fires hashchange -> useSyncExternalStore
  }

  async function logout() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.replace("/login");
  }

  const feeds = Object.entries(tickers.data?.feeds ?? {});
  const quotes = tickers.data?.quotes ?? [];
  const fresh = quotes.filter((q) => q.fresh).length;
  const isAdmin = me?.role === "admin";

  return (
    <div className="flex flex-col min-h-screen">
      <header className="border-b border-line bg-char/80 backdrop-blur sticky top-0 z-10">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2">
          <div className="flex items-baseline gap-2">
            <span className="font-semibold tracking-tight">Little Learning</span>
            <span className="text-info text-sm num">2.0</span>
          </div>
          <Badge tone="warn">Phase 1 · market data only · no trading</Badge>
          <div className="flex items-center gap-3 text-xs text-mute">
            {feeds.map(([id, f]) => (
              <span key={id} className="flex items-center gap-1.5" title={f.error ?? `${f.role}, ${f.websocket ? "websocket" : "rest"}`}>
                <Dot ok={f.available && f.stale_symbols.length === 0} />{id}
              </span>
            ))}
            {quotes.length > 0 && <span className="num">{fresh}/{quotes.length} fresh</span>}
          </div>
          <div className="ml-auto flex items-center gap-2 text-xs">
            {risk.data?.kill_switch && <Badge tone="down">kill switch engaged</Badge>}
            {risk.data?.halted && <Badge tone="down">halted</Badge>}
            {me && <span className="text-mute">{me.username} · {me.role}</span>}
            <button onClick={logout} className="text-mute hover:text-text">Sign out</button>
          </div>
        </div>
        <nav className="flex gap-1 px-2 overflow-x-auto">
          {TABS.map(([k, label]) => (
            <button key={k} onClick={() => go(k)}
              className={`px-3 py-2 text-sm whitespace-nowrap border-b-2 ${tab === k ? "border-info text-text" : "border-transparent text-mute hover:text-text"}`}>
              {label}
            </button>
          ))}
        </nav>
      </header>

      <main className="flex-1 p-3 sm:p-4">
        {tab === "markets" && <MarketsView config={config.data} tickers={tickers} />}
        {tab === "data" && <DataView tickers={tickers.data} />}
        {tab === "scanner" && <ScannerView config={config.data} isAdmin={isAdmin} />}
        {tab === "risk" && <RiskView isAdmin={isAdmin} />}
        {(tab === "brain" || tab === "portfolio" || tab === "trades") && <NotBuiltView section={tab} caps={caps.data} />}
      </main>

      <footer className="px-4 py-2 text-[11px] text-dim border-t border-line">
        All figures come from live exchange APIs or this system&apos;s own records. Nothing on this terminal is simulated.
        Not financial advice; trading crypto can lose money.
      </footer>
    </div>
  );
}
