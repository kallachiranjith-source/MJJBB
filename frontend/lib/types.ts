export type Quote = {
  exchange: string;
  symbol: string;
  last: number | null;
  bid: number | null;
  ask: number | null;
  spread_bps: number | null;
  change_24h_pct: number | null;
  quote_volume_24h: number | null;
  imbalance: number | null;
  bid_depth_1pct: number | null;
  ask_depth_1pct: number | null;
  buy_volume_60s: number;
  sell_volume_60s: number;
  received_at: number;
  age_ms: number | null;
  fresh: boolean;
  transport: string;
};

export type Feed = {
  available: boolean;
  error: string | null;
  clock_offset_ms: number;
  clock_rtt_ms: number;
  websocket: boolean;
  role: string;
  stale_symbols: string[];
};

export type Tickers = { quotes: Quote[]; feeds: Record<string, Feed> };

export type MarketConfig = {
  assets: string[];
  timeframes: string[];
  exchanges: {
    id: string;
    quote: string;
    role: string;
    websocket: boolean;
    available: boolean;
    error: string | null;
    symbols: string[];
    native_timeframes: string[];
  }[];
};

export type RiskStatus = {
  kill_switch: boolean;
  halted: boolean;
  halt_kind: string | null;
  halt_reason: string | null;
  halted_at: number | null;
  halt_until: number | null;
  trading_mode: string;
  allowed_modes: string[];
  limits: Record<string, number | boolean>;
  defaults: Record<string, number | boolean>;
  hard_ceilings: Record<string, number>;
  updated_at: number;
};

export type Capabilities = {
  phase: number;
  built: string[];
  not_built: Record<string, string>;
  trading_enabled: boolean;
};
