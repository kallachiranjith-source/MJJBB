"use client";

import { useState } from "react";

import { Badge, Empty, ErrorLine, Panel, td, th } from "@/components/ui";
import { api, fmt, usePoll } from "@/lib/api";
import type { MarketConfig } from "@/lib/types";

type Result = { symbol: string; eligible: boolean; quote_volume_24h: number | null; spread_bps: number | null;
  history_days: number | null; annualised_volatility: number | null; data_completeness: number | null;
  market_cap: string; reasons: string[]; risk_flags: string[] };
type Scan = { exchange: string; scanned_at: number; markets_considered: number; eligible: number; results: Result[]; error?: string };

export function ScannerView({ config, isAdmin }: { config: MarketConfig | null; isAdmin: boolean }) {
  const saved = usePoll<Record<string, Scan>>("/api/market/scanner", 60_000);
  const [running, setRunning] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  async function run(ex: string) {
    setRunning(ex);
    setErr(null);
    try {
      await api(`/api/market/scanner/run?exchange=${ex}`, { method: "POST" });
      await saved.reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setRunning(null);
    }
  }

  const scans = Object.values(saved.data ?? {});
  return (
    <div className="grid gap-3">
      <Panel title="Market scanner"
        right={isAdmin ? (
          <div className="flex gap-1 flex-wrap">
            {(config?.exchanges ?? []).filter((e) => e.available).map((e) => (
              <button key={e.id} disabled={!!running} onClick={() => run(e.id)}
                className="text-xs px-2 py-1 rounded bg-info/20 text-info hover:bg-info/30 disabled:opacity-50">
                {running === e.id ? "Scanning…" : `Scan ${e.id}`}
              </button>
            ))}
          </div>
        ) : null}>
        <ErrorLine error={err ?? saved.error} />
        <p className="text-xs text-mute mb-3 leading-relaxed">
          Filters: 24h volume, bid-ask spread, ≥180 days of history (excludes new listings), annualised volatility band
          (too high = unstable, too low = pegged/stablecoin), data completeness. Manipulation heuristics are shown as
          <em> risk flags</em>, which are evidence rather than proof. Market cap is not shown: no permitted source is configured.
        </p>
        {scans.length === 0 && <Empty title="No scan has been run in this session">Run a scan to discover eligible pairs from live exchange data.</Empty>}
        {scans.map((s) => {
          const rows = showAll ? s.results : s.results.filter((r) => r.eligible || r.reasons.length <= 1 && !r.reasons.includes("volume_below_minimum"));
          return (
            <div key={s.exchange} className="mb-4">
              <div className="flex flex-wrap items-center gap-2 mb-2 text-xs">
                <span className="font-semibold text-sm">{s.exchange}</span>
                <Badge tone="up">{s.eligible} eligible</Badge>
                <span className="text-mute">of {s.markets_considered} spot pairs · {fmt.time(s.scanned_at)}</span>
                <button className="text-info ml-auto" onClick={() => setShowAll(!showAll)}>{showAll ? "hide low-volume" : "show all"}</button>
              </div>
              <div className="overflow-x-auto -mx-3 max-h-[560px]">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-panel"><tr>
                    <th className={th}>Pair</th><th className={th}>Status</th><th className={`${th} text-right`}>24h vol</th>
                    <th className={`${th} text-right`}>Spread bps</th><th className={`${th} text-right`}>History d</th>
                    <th className={`${th} text-right`}>Ann. vol</th><th className={`${th} text-right`}>Complete</th><th className={th}>Reasons / flags</th>
                  </tr></thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.symbol} className="border-t border-line">
                        <td className={`${td} font-semibold`}>{r.symbol}</td>
                        <td className={td}>{r.eligible ? <Badge tone="up">eligible</Badge> : <Badge tone="mute">excluded</Badge>}</td>
                        <td className={`${td} num text-right`}>{fmt.compact(r.quote_volume_24h)}</td>
                        <td className={`${td} num text-right`}>{fmt.bps(r.spread_bps)}</td>
                        <td className={`${td} num text-right`}>{r.history_days ?? "—"}{r.history_days === 400 ? "+" : ""}</td>
                        <td className={`${td} num text-right`}>{r.annualised_volatility == null ? "—" : `${Math.round(r.annualised_volatility * 100)}%`}</td>
                        <td className={`${td} num text-right`}>{r.data_completeness == null ? "—" : `${(r.data_completeness * 100).toFixed(1)}%`}</td>
                        <td className={`${td} whitespace-normal`}>
                          <div className="flex flex-wrap gap-1">
                            {r.reasons.map((x) => <Badge key={x}>{x}</Badge>)}
                            {r.risk_flags.map((x) => <Badge key={x} tone="warn">{x}</Badge>)}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          );
        })}
      </Panel>
    </div>
  );
}
