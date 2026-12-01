import type { ReactNode } from "react";

export function Panel({ title, right, children, className = "" }: { title: string; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`bg-panel border border-line rounded-lg flex flex-col min-w-0 ${className}`}>
      <header className="flex items-center justify-between gap-2 px-3 py-2 border-b border-line">
        <h2 className="text-[11px] font-semibold tracking-[0.12em] uppercase text-mute">{title}</h2>
        {right}
      </header>
      <div className="p-3 min-w-0 flex-1">{children}</div>
    </section>
  );
}

const tones = {
  up: "text-up border-up/40 bg-up/10",
  down: "text-down border-down/40 bg-down/10",
  warn: "text-warn border-warn/40 bg-warn/10",
  info: "text-info border-info/40 bg-info/10",
  mute: "text-mute border-line bg-panel-2",
};

export function Badge({ tone = "mute", children }: { tone?: keyof typeof tones; children: ReactNode }) {
  return <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[10px] font-semibold uppercase tracking-wider whitespace-nowrap ${tones[tone]}`}>{children}</span>;
}

export function Dot({ ok }: { ok: boolean }) {
  return <span className={`inline-block w-1.5 h-1.5 rounded-full ${ok ? "bg-up" : "bg-down"}`} />;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="border border-dashed border-line rounded-md p-4 text-sm">
      <div className="text-text font-medium mb-1">{title}</div>
      <div className="text-mute leading-relaxed">{children}</div>
    </div>
  );
}

export function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="text-down text-xs mb-2">Error: {error}</div>;
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: "up" | "down" }) {
  return (
    <div className="min-w-0">
      <div className="text-[10px] uppercase tracking-wider text-dim">{label}</div>
      <div className={`num text-sm truncate ${tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-text"}`}>{value}</div>
    </div>
  );
}

export const th = "text-left text-[10px] uppercase tracking-wider text-dim font-medium px-2 py-1.5 whitespace-nowrap";
export const td = "px-2 py-1.5 whitespace-nowrap";
