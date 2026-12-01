"use client";

import {
  CandlestickSeries, ColorType, HistogramSeries, createChart,
  type IChartApi, type IPriceLine, type ISeriesApi, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";

type Row = [number, number, number, number, number, number];

/** Candles are closed bars from the database. The live price is drawn as a price line,
 *  never as an invented "forming" candle. */
export function CandleChart({ candles, livePrice }: { candles: Row[]; livePrice: number | null }) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const cs = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const vs = useRef<ISeriesApi<"Histogram"> | null>(null);
  const line = useRef<IPriceLine | null>(null);
  const fittedFor = useRef<string>("");

  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#0d1424" }, textColor: "#8492ad", fontSize: 11 },
      grid: { vertLines: { color: "#152038" }, horzLines: { color: "#152038" } },
      rightPriceScale: { borderColor: "#1e2a44" },
      timeScale: { borderColor: "#1e2a44", timeVisible: true, secondsVisible: false },
      crosshair: { mode: 0 },
    });
    cs.current = c.addSeries(CandlestickSeries, {
      upColor: "#16c784", downColor: "#ea3943", borderVisible: false, wickUpColor: "#16c784", wickDownColor: "#ea3943",
    });
    vs.current = c.addSeries(HistogramSeries, { priceScaleId: "", priceFormat: { type: "volume" } });
    vs.current.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    chart.current = c;
    return () => {
      c.remove();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    if (!cs.current || !vs.current) return;
    cs.current.setData(candles.map(([t, o, h, l, c]) => ({ time: (t / 1000) as UTCTimestamp, open: o, high: h, low: l, close: c })));
    vs.current.setData(
      candles.map(([t, o, , , c, v]) => ({ time: (t / 1000) as UTCTimestamp, value: v, color: c >= o ? "#16c78455" : "#ea394355" })),
    );
    const key = candles.length ? `${candles[0][0]}` : "";
    if (key && key !== fittedFor.current) {
      chart.current?.timeScale().fitContent();
      fittedFor.current = key;
    }
  }, [candles]);

  useEffect(() => {
    if (!cs.current) return;
    if (line.current) cs.current.removePriceLine(line.current);
    line.current = livePrice
      ? cs.current.createPriceLine({ price: livePrice, color: "#4c8dff", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "LIVE" })
      : null;
  }, [livePrice]);

  return <div ref={el} className="w-full h-[360px] sm:h-[420px]" />;
}
