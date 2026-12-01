"use client";

import { useState } from "react";

import { Badge, Empty, ErrorLine, Panel, td, th } from "@/components/ui";
import { api, fmt, usePoll } from "@/lib/api";
import type { RiskStatus } from "@/lib/types";

type Cred = { id: number; exchange: string; label: string; purpose: string; key_hint: string; created_at: number; rotated_at: number | null };
type Audit = { ts: number; username: string | null; action: string; ip: string | null; detail: Record<string, unknown> };

const LABELS: Record<string, string> = {
  risk_per_trade_pct: "Risk per trade %", max_risk_per_trade_pct: "Max risk per trade %",
  max_asset_allocation_pct: "Max allocation per asset %", max_total_exposure_pct: "Max total exposure %",
  max_positions: "Max simultaneous positions", daily_loss_limit_pct: "Daily loss limit %",
  weekly_loss_limit_pct: "Weekly loss limit %", max_drawdown_pct: "Max portfolio drawdown %",
  max_correlated_exposure_pct: "Max correlated exposure %", correlation_threshold: "Correlation threshold",
  max_order_notional: "Max order notional", max_spread_bps: "Max spread (bps)", min_depth_multiple: "Min depth multiple",
  min_reward_to_risk: "Min reward:risk", min_expected_net_return_bps: "Min expected net return (bps)",
  max_data_age_ms: "Max data age (ms)", consecutive_loss_limit: "Consecutive-loss limit",
  loss_cooldown_minutes: "Loss cooldown (min)", leverage_enabled: "Leverage", short_selling_enabled: "Short selling",
  futures_enabled: "Futures",
};

function TotpInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <input inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="2FA code" value={value}
      onChange={(e) => onChange(e.target.value.replace(/\D/g, ""))}
      className="num w-24 bg-ink border border-line rounded px-2 py-1 text-sm focus:outline-none focus:border-info" />
  );
}

export function RiskView({ isAdmin }: { isAdmin: boolean }) {
  const st = usePoll<RiskStatus>("/api/risk/status", 5_000);
  const creds = usePoll<Cred[]>(isAdmin ? "/api/risk/credentials" : null, 60_000);
  const audit = usePoll<Audit[]>(isAdmin ? "/api/auth/audit?limit=50" : null, 15_000);
  const [totp, setTotp] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});

  async function act(path: string, body?: unknown, ok = "Done") {
    setMsg(null);
    try {
      await api(path, { method: "POST", json: body ?? {} });
      setMsg({ ok: true, text: ok });
      setTotp("");
      setEdits({});
      st.reload();
      audit.reload();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    }
  }

  const s = st.data;
  if (!s) return <Panel title="Risk control centre"><ErrorLine error={st.error} />Loading…</Panel>;

  const changes = Object.fromEntries(Object.entries(edits).filter(([, v]) => v !== "").map(([k, v]) => [k, Number(v)]));

  return (
    <div className="grid gap-3 grid-cols-1 lg:grid-cols-2">
      <Panel title="Trading state" className="lg:col-span-2">
        <div className="flex flex-wrap items-center gap-3 mb-3">
          <Badge tone={s.kill_switch ? "down" : "up"}>{s.kill_switch ? "kill switch engaged" : "kill switch off"}</Badge>
          <Badge tone={s.halted ? "down" : "up"}>{s.halted ? `halted: ${s.halt_kind}` : "not halted"}</Badge>
          <Badge tone={s.trading_mode === "off" ? "mute" : "info"}>mode: {s.trading_mode}</Badge>
          <span className="text-xs text-mute">updated {fmt.time(s.updated_at)}</span>
        </div>
        {s.halted && (
          <div className="text-xs text-mute mb-3">
            Reason: {s.halt_reason}. {s.halt_until ? `Lifts automatically at ${fmt.time(s.halt_until)}.` : "Requires a manual reset."}
          </div>
        )}
        <p className="text-xs text-mute mb-3 leading-relaxed">
          Phase 1 has no order execution: no paper or live orders can be placed yet. These controls and their persisted state are
          already enforced by the risk engine and will gate the paper-trading and execution modules when they are added.
          Engaging the kill switch or pausing needs only your session; anything that <em>loosens</em> protection needs a fresh 2FA code.
        </p>
        {isAdmin ? (
          <div className="flex flex-wrap items-center gap-2">
            <button onClick={() => act("/api/risk/kill-switch/engage", undefined, "Kill switch engaged")}
              className="px-3 py-1.5 rounded bg-down text-white text-sm font-semibold hover:brightness-110">EMERGENCY STOP</button>
            <button onClick={() => act("/api/risk/pause", undefined, "Trading paused")}
              className="px-3 py-1.5 rounded border border-warn/50 text-warn text-sm hover:bg-warn/10">Pause new positions</button>
            <span className="w-px h-6 bg-line mx-1" />
            <TotpInput value={totp} onChange={setTotp} />
            <button disabled={totp.length !== 6 || !s.kill_switch} onClick={() => act("/api/risk/kill-switch/release", { totp }, "Kill switch released")}
              className="px-3 py-1.5 rounded border border-line text-sm disabled:opacity-40 hover:bg-panel-2">Release kill switch</button>
            <button disabled={totp.length !== 6 || !s.halted} onClick={() => act("/api/risk/halt/clear", { totp }, "Halt cleared")}
              className="px-3 py-1.5 rounded border border-line text-sm disabled:opacity-40 hover:bg-panel-2">Clear halt</button>
            <select disabled={totp.length !== 6} value="" onChange={(e) => e.target.value && act("/api/risk/mode", { totp, mode: e.target.value }, `Mode set to ${e.target.value}`)}
              className="bg-ink border border-line rounded px-2 py-1.5 text-sm disabled:opacity-40">
              <option value="">Set mode…</option>
              {s.allowed_modes.map((m) => <option key={m} value={m}>{m}</option>)}
              <option value="live" disabled>live (not available)</option>
            </select>
          </div>
        ) : (
          <div className="text-xs text-mute">Viewer role: read-only.</div>
        )}
        {msg && <div className={`text-xs mt-2 ${msg.ok ? "text-up" : "text-down"}`}>{msg.text}</div>}
      </Panel>

      <Panel title="Risk limits" right={<span className="text-[10px] text-dim">hard ceilings cannot be exceeded</span>}>
        <div className="overflow-x-auto -mx-3">
          <table className="w-full text-xs">
            <thead><tr><th className={th}>Limit</th><th className={`${th} text-right`}>Current</th><th className={`${th} text-right`}>Ceiling</th>{isAdmin && <th className={th}>New</th>}</tr></thead>
            <tbody>
              {Object.entries({ ...s.defaults, ...s.limits }).map(([k, v]) => (
                <tr key={k} className="border-t border-line">
                  <td className={td}>{LABELS[k] ?? k}</td>
                  <td className={`${td} num text-right`}>{typeof v === "boolean" ? (v ? "enabled" : <span className="text-mute">disabled</span>) : v}</td>
                  <td className={`${td} num text-right text-dim`}>{s.hard_ceilings[k] ?? (typeof v === "boolean" ? "locked" : "—")}</td>
                  {isAdmin && (
                    <td className={td}>
                      {typeof v !== "boolean" && (
                        <input value={edits[k] ?? ""} onChange={(e) => setEdits({ ...edits, [k]: e.target.value })} inputMode="decimal"
                          className="num w-20 bg-ink border border-line rounded px-1.5 py-0.5 focus:outline-none focus:border-info" />
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {isAdmin && (
          <div className="flex items-center gap-2 mt-3">
            <TotpInput value={totp} onChange={setTotp} />
            <button disabled={totp.length !== 6 || Object.keys(changes).length === 0}
              onClick={() => act("/api/risk/limits", { totp, changes }, "Limits updated")}
              className="px-3 py-1.5 rounded bg-info/20 text-info text-sm disabled:opacity-40">Save {Object.keys(changes).length || ""} change(s)</button>
          </div>
        )}
      </Panel>

      <div className="grid gap-3 content-start">
        {isAdmin && <CredentialsPanel creds={creds.data} error={creds.error} reload={creds.reload} />}
        {isAdmin && (
          <Panel title="Audit log">
            <div className="max-h-[300px] overflow-y-auto -mx-3">
              <table className="w-full text-xs">
                <tbody>
                  {(audit.data ?? []).map((a, i) => (
                    <tr key={i} className="border-t border-line">
                      <td className={`${td} num text-mute`}>{fmt.time(a.ts)}</td>
                      <td className={td}>{a.username}</td>
                      <td className={td}><Badge tone={a.action.includes("fail") ? "down" : "mute"}>{a.action}</Badge></td>
                      <td className={`${td} text-dim`}>{a.ip}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        )}
      </div>
    </div>
  );
}

function CredentialsPanel({ creds, error, reload }: { creds: Cred[] | null; error: string | null; reload: () => void }) {
  const [f, setF] = useState({ exchange: "kraken", label: "", purpose: "read", api_key: "", secret: "", passphrase: "", totp: "" });
  const [msg, setMsg] = useState<string | null>(null);

  async function add() {
    setMsg(null);
    try {
      const r = await api<{ reminder: string }>("/api/risk/credentials", { method: "POST", json: { ...f, passphrase: f.passphrase || null } });
      setMsg(r.reminder);
      setF({ ...f, label: "", api_key: "", secret: "", passphrase: "", totp: "" });
      reload();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  }
  const input = "bg-ink border border-line rounded px-2 py-1 text-sm focus:outline-none focus:border-info min-w-0";
  return (
    <Panel title="Exchange API credentials">
      <ErrorLine error={error} />
      <p className="text-xs text-mute mb-2 leading-relaxed">
        Encrypted at rest; never returned to the browser after saving. Create keys with <strong>withdrawals disabled</strong> and IP-restricted
        to this server. Use read-only keys for monitoring. Phase 1 does not use stored keys yet.
      </p>
      {creds && creds.length === 0 && <Empty title="No credentials stored" />}
      {creds?.map((c) => (
        <div key={c.id} className="flex items-center gap-2 text-xs border-t border-line py-1.5">
          <span className="font-semibold">{c.exchange}</span><span className="text-mute">{c.label}</span>
          <Badge tone={c.purpose === "trade" ? "warn" : "mute"}>{c.purpose}</Badge><span className="num text-dim">…{c.key_hint}</span>
        </div>
      ))}
      <div className="grid grid-cols-2 gap-2 mt-3">
        <select className={input} value={f.exchange} onChange={(e) => setF({ ...f, exchange: e.target.value })}>
          {["kraken", "coinbaseexchange", "binance", "bybit"].map((x) => <option key={x}>{x}</option>)}
        </select>
        <select className={input} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })}>
          <option value="read">read-only</option><option value="trade">trade (no withdrawals)</option>
        </select>
        <input className={input} placeholder="Label" value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} />
        <input className={input} placeholder="Passphrase (if any)" type="password" autoComplete="off" value={f.passphrase} onChange={(e) => setF({ ...f, passphrase: e.target.value })} />
        <input className={input} placeholder="API key" autoComplete="off" value={f.api_key} onChange={(e) => setF({ ...f, api_key: e.target.value })} />
        <input className={input} placeholder="API secret" type="password" autoComplete="off" value={f.secret} onChange={(e) => setF({ ...f, secret: e.target.value })} />
      </div>
      <div className="flex items-center gap-2 mt-2">
        <TotpInput value={f.totp} onChange={(v) => setF({ ...f, totp: v })} />
        <button disabled={f.totp.length !== 6 || !f.api_key || !f.secret || !f.label} onClick={add}
          className="px-3 py-1.5 rounded bg-info/20 text-info text-sm disabled:opacity-40">Store encrypted</button>
      </div>
      {msg && <div className="text-xs mt-2 text-mute">{msg}</div>}
    </Panel>
  );
}
