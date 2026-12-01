"use client";

import { Badge, Empty, Panel } from "@/components/ui";
import type { Capabilities } from "@/lib/types";

const SECTIONS: Record<string, { title: string; keys: string[]; shows: string[] }> = {
  portfolio: {
    title: "Portfolio overview",
    keys: ["paper_trading", "live_execution"],
    shows: ["Total value, available balance, invested capital", "Daily / weekly / monthly P&L after fees", "Total return, max drawdown, exposure, active positions"],
  },
  brain: {
    title: "AI brain monitor",
    keys: ["technical_analysis_brain", "predictive_ml_brain", "regime_detection_brain", "news_social_sentiment_nlp",
      "order_book_ai", "strategy_intelligence", "master_decision_engine", "reinforcement_learning_research", "ai_assistant"],
    shows: ["Current decision, per-model predictions with calibrated confidence", "Rejected opportunities with risk-engine reasons",
      "Model approval status, training dates, drift warnings"],
  },
  trades: {
    title: "Trading history",
    keys: ["backtesting_engine", "paper_trading", "live_execution", "notifications_reports"],
    shows: ["Entries/exits, fees, holding time, strategy, confidence", "Entry and exit explanations from stored records",
      "Backtest, paper and live results kept strictly separate"],
  },
};

export function NotBuiltView({ section, caps }: { section: keyof typeof SECTIONS; caps: Capabilities | null }) {
  const s = SECTIONS[section];
  return (
    <div className="grid gap-3 max-w-3xl">
      <Panel title={s.title} right={<Badge tone="warn">not built yet</Badge>}>
        <Empty title="No data to show, by design">
          This view is intentionally empty. It will only ever display records produced by the system itself, and the modules that
          produce them do not exist yet. Nothing here is simulated or filled with example numbers.
        </Empty>
        <div className="mt-4 text-xs">
          <div className="text-dim uppercase tracking-wider mb-1">Will show</div>
          <ul className="list-disc pl-4 text-mute space-y-0.5">{s.shows.map((x) => <li key={x}>{x}</li>)}</ul>
        </div>
        <div className="mt-4 text-xs">
          <div className="text-dim uppercase tracking-wider mb-1">Depends on</div>
          <ul className="space-y-1">
            {s.keys.map((k) => (
              <li key={k} className="flex justify-between gap-3 border-t border-line pt-1">
                <span>{k.replaceAll("_", " ")}</span>
                <span className="text-mute text-right">{caps?.not_built[k] ?? "…"}</span>
              </li>
            ))}
          </ul>
        </div>
      </Panel>
    </div>
  );
}
