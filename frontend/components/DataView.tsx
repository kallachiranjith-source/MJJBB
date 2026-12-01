"use client";

import { Badge, Dot, ErrorLine, Panel, td, th } from "@/components/ui";
import { fmt, usePoll } from "@/lib/api";
import type { Tickers } from "@/lib/types";

type Series = { exchange: string; symbol: string; timeframe: string; source: string; count: number; first_ts?: number;
  last_ts: number | null; bars_behind: number | null; gaps_reported: number; last_error: string | null; backfilled: boolean };
type Event = { ts: number; exchange: string; symbol: string | null; kind: string; detail: string };

const kindTone: Record<string, "down" | "warn" | "up" | "info" | "mute"> = {
  stale: "down", error: "down", reconnect: "warn", fallback_rest: "warn", gap: "warn", candle_rejected: "warn",
  clock_skew: "warn", recovered: "up",
};

export function DataView({ tickers }: { tickers: Tickers | null }) {
  const status = usePoll<{ series: Series[] }>("/api/market/data-status", 15_000);
  const events = usePoll<Event[]>("/api/market/events?limit=150", 10_000);
  const feeds = Object.entries(tickers?.feeds ?? {});

  return (
    <div className="grid gap-3">
      <Panel title="Exchange connections">
        <div className="grid gap-2 grid-cols-1 md:grid-cols-3">
          {feeds.map(([id, f]) => (
            <div key={id} className="border border-line rounded-md p-3 bg-panel-2">
              <div className="flex items-center justify-between mb-2">
                <span className="font-semibold flex items-center gap-2"><Dot ok={f.available && f.stale_symbols.length === 0} />{id}</span>
                <div className="flex gap-1"><Badge>{f.role}</Badge><Badge tone={f.websocket ? "up" : "info"}>{f.websocket ? "websocket" : "rest poll"}</Badge></div>
              </div>
              <div className="text-xs text-mute num space-y-0.5">
                <div>clock offset {f.clock_offset_ms} ms · rtt {f.clock_rtt_ms} ms</div>
                <div>stale: {f.stale_symbols.length ? <span className="text-down">{f.stale_symbols.join(", ")}</span> : "none"}</div>
                {f.error && <div className="text-down break-words">{f.error}</div>}
              </div>
            </div>
          ))}
        </div>
      </Panel>

      <Panel title="Stored candle series" right={<span className="text-[10px] text-dim">closed bars only · gaps reported, never filled</span>}>
        <ErrorLine error={status.error} />
        <div className="overflow-x-auto -mx-3 max-h-[520px]">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-panel">
              <tr>
                <th className={th}>Venue</th><th className={th}>Market</th><th className={th}>TF</th><th className={th}>Source</th>
                <th className={`${th} text-right`}>Bars</th><th className={th}>From</th><th className={th}>Latest bar</th>
                <th className={`${th} text-right`}>Behind</th><th className={`${th} text-right`}>Gaps</th><th className={th}>Status</th>
              </tr>
            </thead>
            <tbody>
              {(status.data?.series ?? []).map((s) => (
                <tr key={s.exchange + s.symbol + s.timeframe} className="border-t border-line">
                  <td className={`${td} text-mute`}>{s.exchange}</td>
                  <td className={td}>{s.symbol}</td>
                  <td className={`${td} num`}>{s.timeframe}</td>
                  <td className={td}>{s.source === "native" ? <span className="text-mute">native</span> : <Badge tone="info">{s.source}</Badge>}</td>
                  <td className={`${td} num text-right`}>{s.count.toLocaleString()}</td>
                  <td className={`${td} num text-mute`}>{fmt.time(s.first_ts).slice(0, 10)}</td>
                  <td className={`${td} num text-mute`}>{fmt.time(s.last_ts).slice(0, 16)}</td>
                  <td className={`${td} num text-right ${(s.bars_behind ?? 0) > 1 ? "text-warn" : ""}`}>{s.bars_behind ?? "—"}</td>
                  <td className={`${td} num text-right ${s.gaps_reported ? "text-warn" : "text-mute"}`}>{s.gaps_reported}</td>
                  <td className={td}>{s.last_error ? <span className="text-down" title={s.last_error}>error</span> : <span className="text-up">ok</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="Feed & data-quality events">
        <ErrorLine error={events.error} />
        <div className="overflow-x-auto -mx-3 max-h-[420px]">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-panel"><tr><th className={th}>Time (UTC)</th><th className={th}>Venue</th><th className={th}>Market</th><th className={th}>Kind</th><th className={th}>Detail</th></tr></thead>
            <tbody>
              {(events.data ?? []).map((e, i) => (
                <tr key={i} className="border-t border-line">
                  <td className={`${td} num text-mute`}>{fmt.time(e.ts)}</td>
                  <td className={td}>{e.exchange}</td>
                  <td className={td}>{e.symbol ?? "—"}</td>
                  <td className={td}><Badge tone={kindTone[e.kind] ?? "mute"}>{e.kind}</Badge></td>
                  <td className={`${td} text-mute whitespace-normal min-w-[240px]`}>{e.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
