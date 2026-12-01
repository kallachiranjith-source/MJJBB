"use client";

import { useMemo, useState } from "react";

import { CandleChart } from "@/components/Chart";
import { Badge, Empty, ErrorLine, Panel, Stat, td, th } from "@/components/ui";
import { fmt, usePoll } from "@/lib/api";
import type { MarketConfig, Quote, Tickers } from "@/lib/types";

type Book = { bid: number; ask: number; mid: number; spread_bps: number; imbalance: number;
  bid_depth_1pct: number; ask_depth_1pct: number; bids: [number, number][]; asks: [number, number][]; received_at: number; fresh: boolean };
type Candles = { candles: [number, number, number, number, number, number][]; source: string | null };
type Cross = { assets: { asset: string; max_spread_bps: number; mixed_quotes: boolean; legs: { exchange: string; quote: string; mid: number; diff_bps: number }[] }[]; note: string };
type Sentiment = { value: number; label: string | null; published_at: number; ingested_at: number; source: string }[];

export function MarketsView({ config, tickers }: { config: MarketConfig | null; tickers: { data: Tickers | null; error: string | null } }) {
  const [sel, setSel] = useState<{ exchange: string; symbol: string }>({ exchange: "kraken", symbol: "BTC/USD" });
  const [tf, setTf] = useState("1h");

  const candles = usePoll<Candles>(`/api/market/candles?exchange=${sel.exchange}&symbol=${encodeURIComponent(sel.symbol)}&timeframe=${tf}&limit=500`, 30_000);
  const book = usePoll<Book>(`/api/market/orderbook?exchange=${sel.exchange}&symbol=${encodeURIComponent(sel.symbol)}`, 2_000);
  const cross = usePoll<Cross>("/api/market/cross-exchange", 5_000);
  const senti = usePoll<Sentiment>("/api/market/sentiment?limit=30", 300_000);

  const quotes = tickers.data?.quotes ?? [];
  const current = quotes.find((q) => q.exchange === sel.exchange && q.symbol === sel.symbol);
  const exCfg = config?.exchanges.find((e) => e.id === sel.exchange);

  return (
    <div className="grid gap-3 grid-cols-1 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="grid gap-3 min-w-0">
        <Panel title="Live prices" right={<span className="text-[10px] text-dim">click a row to chart it · freshness from local receive time</span>}>
          <ErrorLine error={tickers.error} />
          {quotes.length === 0 ? (
            <Empty title="Waiting for market data">No quotes received yet. Check the Data tab for feed errors.</Empty>
          ) : (
            <QuoteTable quotes={quotes} sel={sel} onSelect={setSel} />
          )}
        </Panel>

        <Panel
          title={`${sel.symbol} · ${sel.exchange}`}
          right={
            <div className="flex flex-wrap gap-1">
              {(config?.timeframes ?? []).map((t) => (
                <button key={t} onClick={() => setTf(t)}
                  className={`num text-[11px] px-2 py-0.5 rounded ${t === tf ? "bg-info text-white" : "text-mute hover:text-text hover:bg-panel-2"}`}>
                  {t}
                </button>
              ))}
            </div>
          }
        >
          <div className="flex flex-wrap gap-x-6 gap-y-2 mb-3">
            <Stat label="Last" value={fmt.price(current?.last)} />
            <Stat label="24h" value={fmt.pct(current?.change_24h_pct)} tone={(current?.change_24h_pct ?? 0) >= 0 ? "up" : "down"} />
            <Stat label="Bid / Ask" value={`${fmt.price(current?.bid)} / ${fmt.price(current?.ask)}`} />
            <Stat label="24h quote vol" value={fmt.compact(current?.quote_volume_24h)} />
            <Stat label="Data age" value={fmt.age(current?.age_ms)} />
            <div className="flex items-end gap-1">
              {exCfg && !exCfg.native_timeframes.includes(tf) && <Badge tone="info">resampled from smaller bars</Badge>}
              {current && !current.fresh && <Badge tone="down">stale</Badge>}
            </div>
          </div>
          <ErrorLine error={candles.error} />
          {candles.data && candles.data.candles.length === 0 ? (
            <Empty title="No stored candles yet">Backfill for this series may still be running. Progress is on the Data tab.</Empty>
          ) : (
            <CandleChart candles={candles.data?.candles ?? []} livePrice={current?.fresh ? current.last : null} />
          )}
          <p className="text-[11px] text-dim mt-2">Closed candles only (UTC). The dashed LIVE line is the latest fresh trade price; the forming bar is not drawn.</p>
        </Panel>

        <Panel title="Cross-exchange prices" right={<span className="text-[10px] text-dim">deviation from cross-venue mean, bps</span>}>
          <ErrorLine error={cross.error} />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead><tr><th className={th}>Asset</th><th className={th}>Venues</th><th className={`${th} text-right`}>Max spread</th></tr></thead>
              <tbody>
                {(cross.data?.assets ?? []).map((a) => (
                  <tr key={a.asset} className="border-t border-line">
                    <td className={`${td} font-semibold`}>{a.asset}</td>
                    <td className={td}>
                      <div className="flex flex-wrap gap-3">
                        {a.legs.map((l) => (
                          <span key={l.exchange} className="num">
                            <span className="text-mute">{l.exchange}/{l.quote}</span>{" "}
                            <span className={l.diff_bps >= 0 ? "text-up" : "text-down"}>{l.diff_bps >= 0 ? "+" : ""}{l.diff_bps.toFixed(1)}</span>
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className={`${td} num text-right`}>{a.max_spread_bps.toFixed(1)} bps</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {cross.data && <p className="text-[11px] text-dim mt-2">{cross.data.note}</p>}
        </Panel>
      </div>

      <div className="grid gap-3 content-start min-w-0">
        <OrderBook book={book.data} error={book.error} quote={current} />
        <SentimentPanel data={senti.data} error={senti.error} />
        <Panel title="Not yet available here">
          <ul className="text-xs text-mute space-y-1 list-disc pl-4">
            <li>Support/resistance, regime and AI predictions arrive with the Phase 2 analysis brains.</li>
            <li>Funding rates & open interest: derivatives endpoints are geo-restricted from the current server.</li>
          </ul>
        </Panel>
      </div>
    </div>
  );
}

function QuoteTable({ quotes, sel, onSelect }: { quotes: Quote[]; sel: { exchange: string; symbol: string }; onSelect: (s: { exchange: string; symbol: string }) => void }) {
  const rows = useMemo(() => [...quotes].sort((a, b) => a.symbol.split("/")[0].localeCompare(b.symbol.split("/")[0]) || a.exchange.localeCompare(b.exchange)), [quotes]);
  return (
    <div className="overflow-x-auto -mx-3">
      <table className="w-full text-xs">
        <thead>
          <tr>
            <th className={th}>Market</th><th className={th}>Venue</th><th className={`${th} text-right`}>Last</th>
            <th className={`${th} text-right`}>24h</th><th className={`${th} text-right`}>Spread bps</th>
            <th className={`${th} text-right`}>Book imb.</th><th className={`${th} text-right`}>Buy/Sell 60s</th>
            <th className={`${th} text-right`}>Age</th><th className={th}>Feed</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((q) => {
            const active = q.exchange === sel.exchange && q.symbol === sel.symbol;
            const flow = q.buy_volume_60s + q.sell_volume_60s;
            return (
              <tr key={q.exchange + q.symbol} onClick={() => onSelect({ exchange: q.exchange, symbol: q.symbol })}
                className={`border-t border-line cursor-pointer ${active ? "bg-info/10" : "hover:bg-panel-2"}`}>
                <td className={`${td} font-semibold`}>{q.symbol}</td>
                <td className={`${td} text-mute`}>{q.exchange}</td>
                <td className={`${td} num text-right`}>{fmt.price(q.last)}</td>
                <td className={`${td} num text-right ${(q.change_24h_pct ?? 0) >= 0 ? "text-up" : "text-down"}`}>{fmt.pct(q.change_24h_pct)}</td>
                <td className={`${td} num text-right`}>{fmt.bps(q.spread_bps)}</td>
                <td className={`${td} num text-right ${(q.imbalance ?? 0) >= 0 ? "text-up" : "text-down"}`}>{q.imbalance == null ? "—" : q.imbalance.toFixed(2)}</td>
                <td className={`${td} num text-right`}>{flow > 0 ? `${Math.round((q.buy_volume_60s / flow) * 100)}% buy` : "no trades"}</td>
                <td className={`${td} num text-right ${q.fresh ? "text-mute" : "text-down"}`}>{fmt.age(q.age_ms)}</td>
                <td className={td}>{q.fresh ? <Badge tone={q.transport === "websocket" ? "up" : "info"}>{q.transport === "websocket" ? "ws" : "rest"}</Badge> : <Badge tone="down">stale</Badge>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function OrderBook({ book, error, quote }: { book: Book | null; error: string | null; quote?: Quote }) {
  const maxQ = book ? Math.max(...book.bids.slice(0, 12).map((b) => b[1]), ...book.asks.slice(0, 12).map((a) => a[1])) : 1;
  const flow = quote ? quote.buy_volume_60s + quote.sell_volume_60s : 0;
  const buyPct = flow > 0 && quote ? (quote.buy_volume_60s / flow) * 100 : null;
  return (
    <Panel title="Order book" right={book && !book.fresh ? <Badge tone="down">stale</Badge> : null}>
      <ErrorLine error={error} />
      {!book ? (
        <Empty title="No order book yet" />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2 mb-3">
            <Stat label="Spread" value={`${book.spread_bps.toFixed(2)} bps`} />
            <Stat label="Imbalance ±1%" value={book.imbalance.toFixed(2)} tone={book.imbalance >= 0 ? "up" : "down"} />
            <Stat label="Bid depth −1%" value={fmt.compact(book.bid_depth_1pct)} tone="up" />
            <Stat label="Ask depth +1%" value={fmt.compact(book.ask_depth_1pct)} tone="down" />
          </div>
          <div className="text-[11px] num">
            {[...book.asks.slice(0, 12)].reverse().map(([p, q]) => (
              <Level key={"a" + p} price={p} qty={q} max={maxQ} side="ask" />
            ))}
            <div className="text-center py-1 my-1 border-y border-line text-text">{fmt.price(book.mid)} <span className="text-dim">mid</span></div>
            {book.bids.slice(0, 12).map(([p, q]) => (
              <Level key={"b" + p} price={p} qty={q} max={maxQ} side="bid" />
            ))}
          </div>
          <div className="mt-3">
            <div className="flex justify-between text-[10px] text-dim uppercase tracking-wider mb-1">
              <span>Aggressor buys (60s)</span><span>sells</span>
            </div>
            {buyPct == null ? (
              <div className="text-xs text-mute">No trades in the last 60s.</div>
            ) : (
              <div className="h-2 rounded bg-down/60 overflow-hidden"><div className="h-full bg-up" style={{ width: `${buyPct}%` }} /></div>
            )}
          </div>
        </>
      )}
    </Panel>
  );
}

function Level({ price, qty, max, side }: { price: number; qty: number; max: number; side: "bid" | "ask" }) {
  return (
    <div className="relative flex justify-between px-1 py-[1px]">
      <div className={`absolute inset-y-0 right-0 ${side === "bid" ? "bg-up/15" : "bg-down/15"}`} style={{ width: `${Math.min(100, (qty / max) * 100)}%` }} />
      <span className={`relative ${side === "bid" ? "text-up" : "text-down"}`}>{fmt.price(price)}</span>
      <span className="relative text-mute">{qty.toPrecision(4)}</span>
    </div>
  );
}

function SentimentPanel({ data, error }: { data: Sentiment | null; error: string | null }) {
  const latest = data?.[0];
  const series = [...(data ?? [])].reverse();
  const tone = (v: number) => (v < 25 ? "#ea3943" : v < 45 ? "#f08c3b" : v <= 55 ? "#8492ad" : v <= 75 ? "#7fd08a" : "#16c784");
  return (
    <Panel title="Fear & Greed index" right={<Badge>unverified 3rd-party</Badge>}>
      <ErrorLine error={error} />
      {!latest ? (
        <Empty title="No sentiment data yet" />
      ) : (
        <>
          <div className="flex items-baseline gap-2">
            <span className="num text-3xl" style={{ color: tone(latest.value) }}>{latest.value}</span>
            <span className="text-sm text-mute">{latest.label}</span>
          </div>
          <div className="flex items-end gap-[2px] h-12 mt-3" aria-label="last 30 days">
            {series.map((s) => (
              <div key={s.published_at} title={`${fmt.time(s.published_at)}: ${s.value}`} className="flex-1 rounded-sm"
                style={{ height: `${Math.max(4, s.value)}%`, background: tone(s.value) }} />
            ))}
          </div>
          <div className="text-[10px] text-dim mt-2 leading-relaxed">
            Published {fmt.time(latest.published_at)} · ingested {fmt.time(latest.ingested_at)} · source {latest.source}.
            Context only; it does not drive any decision.
          </div>
        </>
      )}
    </Panel>
  );
}
