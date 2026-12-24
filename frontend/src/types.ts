// 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
export type SystemState = "STOPPED" | "STARTING" | "RECONCILING" | "READY" | "DEGRADED" | "HALTED" | "STOPPING";

export interface CapabilityStatus {
  local_persistence: boolean;
  audit_chain: boolean;
  realtime_market_data: boolean;
  paper_broker: boolean;
  ai_analysis: boolean;
  mobile_remote_access: boolean;
  exchange_account_access: boolean;
  exchange_order_submission: boolean;
}

export interface SystemStatus {
  environment: "PAPER_LOCAL";
  state: SystemState;
  execution_mode: "DISABLED";
  boot_id: string;
  boot_count: number;
  started_at: string;
  updated_at: string;
  app_version: string;
  blockers: string[];
  capabilities: CapabilityStatus;
}

export interface AuditEvent {
  sequence: number;
  event_id: string;
  occurred_at: string;
  category: string;
  action: string;
  entity_type: string;
  entity_id: string;
  actor_type: string;
  actor_id: string;
  payload: Record<string, unknown>;
  previous_hash: string;
  event_hash: string;
}

export interface KlineReadiness {
  interval: string;
  stored_closed_count: number;
  required_count: number;
  warmed_up: boolean;
  latest_close_time?: string;
}

export interface MarketPriceSnapshot {
  source: string;
  symbol: string;
  observed_at: string;
  source_time: string;
  last_price: string;
  mark_price: string;
  index_price: string;
  funding_rate: string;
  next_funding_at: string;
  bid_price: string;
  ask_price: string;
  spread_pct: string;
}

export interface OrderBookLevel {
  price: string;
  quantity: string;
  order_count?: number | null;
}

export interface PublicTrade {
  trade_id: string;
  price: string;
  quantity: string;
  taker_side: "BUY" | "SELL";
  traded_at: string;
}

export interface MarketMicrostructure {
  symbol: string;
  source: string;
  source_label: string;
  state: "READY" | "UNAVAILABLE" | "UNSUPPORTED";
  is_live: boolean;
  refreshed_at: string;
  source_time?: string | null;
  sequence_id?: number | null;
  quantity_unit: "SOL" | "CONTRACTS";
  bids: OrderBookLevel[];
  asks: OrderBookLevel[];
  recent_trades: PublicTrade[];
  error?: string | null;
}

export interface MarketOverview {
  symbol: string;
  state: "DISABLED" | "SYNCING" | "READY" | "DEGRADED";
  signals_allowed: boolean;
  source_label: string;
  data_mode: string;
  feed_kind: "REAL" | "REPLAY" | "SYNTHETIC" | "CACHED" | "UNAVAILABLE";
  is_live: boolean;
  evaluation_eligible: boolean;
  refreshed_at?: string;
  refresh_duration_ms?: number;
  last_error?: string;
  provider_failures: string[];
  quality_issues: string[];
  price?: MarketPriceSnapshot;
  klines: KlineReadiness[];
}

export type MarketConnectionMode = "DIRECT" | "SYSTEM_PROXY" | "CUSTOM_PROXY" | "REMOTE_GATEWAY";

export interface MarketConnectionSettings {
  mode: MarketConnectionMode;
  custom_proxy_url?: string | null;
  gateway_url?: string | null;
  synthetic_fallback_enabled: boolean;
}

export interface MarketConnectionStatus {
  settings: MarketConnectionSettings;
  effective_route: string;
  system_proxy_detected: boolean;
  restart_required: boolean;
}

export interface MarketConnectionProbe {
  source: string;
  label: string;
  success: boolean;
  latency_ms?: number;
  server_time?: string;
  error?: string;
}

export interface MarketConnectionDiagnostics {
  status: MarketConnectionStatus;
  tested_at: string;
  results: MarketConnectionProbe[];
}

export interface ClosedKline {
  source: string;
  symbol: string;
  interval: string;
  open_time: string;
  close_time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  trade_count: number;
}

export interface RuleCheck {
  code: string;
  label: string;
  passed: boolean;
  actual: string;
  required: string;
  hard_gate: boolean;
}

export interface IndicatorSnapshot {
  signal_close_time: string;
  close_1h: string;
  close_4h: string;
  ema50_4h: string;
  ema200_4h: string;
  donchian_high_20: string;
  donchian_low_20: string;
  atr14_1h: string;
  volume_ratio: string;
  macd: string;
  macd_signal: string;
  bollinger_upper: string;
  bollinger_middle: string;
  bollinger_lower: string;
}

export interface StrategyDecision {
  strategy_version: string;
  signal_id: string;
  source: string;
  symbol: string;
  decision: "LONG" | "SHORT" | "WAIT" | "BLOCKED";
  side?: "LONG" | "SHORT";
  created_at: string;
  expires_at: string;
  estimated_entry?: string;
  breakout_level?: string;
  stop_price?: string;
  initial_r?: string;
  quantity?: string;
  notional?: string;
  risk_amount?: string;
  evaluation_eligible: boolean;
  indicators?: IndicatorSnapshot;
  checks: RuleCheck[];
  blockers: string[];
}

export interface TradeProposal {
  proposal_id: string;
  signal_id: string;
  status: "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED" | "BLOCKED";
  created_at: string;
  expires_at: string;
  decision: StrategyDecision;
  summary: string;
  trend_4h: string;
  trend_1h: string;
  supporting_reasons: string[];
  opposing_reasons: string[];
  probability_label: string;
  expected_r: string;
  evidence_mode: string;
  approved_at?: string;
}

export interface PaperAccount {
  account_id: "SYSTEM_SHADOW" | "USER_PAPER" | "MANUAL_PAPER";
  initial_equity: string;
  cash_balance: string;
  equity: string;
  high_water_mark: string;
  realized_pnl: string;
  unrealized_pnl: string;
  total_fees: string;
  total_funding: string;
  drawdown_pct: string;
  daily_pnl_pct: string;
  new_entries_allowed: boolean;
  halt_reason?: string;
}

export type ManualOrderType = "MARKET" | "LIMIT" | "STOP_MARKET";
export type ManualOrderStatus = "OPEN" | "FILLED" | "CANCELLED" | "REJECTED";

export interface ManualPaperOrder {
  order_id: string;
  account_id: "MANUAL_PAPER";
  source: string;
  symbol: string;
  side: "LONG" | "SHORT";
  order_type: ManualOrderType;
  status: ManualOrderStatus;
  quantity: string;
  leverage: number;
  price?: string | null;
  trigger_price?: string | null;
  take_profit?: string | null;
  stop_loss?: string | null;
  average_fill_price?: string | null;
  filled_quantity: string;
  fee_paid: string;
  reject_reason?: string | null;
  created_at: string;
  updated_at: string;
  filled_at?: string | null;
}

export interface ManualPaperPosition {
  position_id: string;
  account_id: "MANUAL_PAPER";
  source: string;
  symbol: string;
  side: "LONG" | "SHORT";
  status: "OPEN" | "CLOSED";
  quantity: string;
  entry_price: string;
  leverage: number;
  isolated_margin: string;
  liquidation_price: string;
  take_profit?: string | null;
  stop_loss?: string | null;
  unrealized_pnl: string;
  realized_pnl: string;
  fees_paid: string;
  opened_at: string;
  updated_at: string;
  closed_at?: string | null;
  close_price?: string | null;
  close_reason?: string | null;
}

export interface ManualTerminalSnapshot {
  generated_at: string;
  account: PaperAccount;
  available_balance: string;
  used_margin: string;
  source: string;
  mark_price?: string | null;
  position?: ManualPaperPosition | null;
  open_orders: ManualPaperOrder[];
  recent_orders: ManualPaperOrder[];
  notice: string;
}

export interface ManualOrderRequest {
  side: "LONG" | "SHORT";
  order_type: ManualOrderType;
  quantity: string;
  leverage: number;
  price?: string | null;
  trigger_price?: string | null;
  take_profit?: string | null;
  stop_loss?: string | null;
}

export interface PaperPosition {
  position_id: string;
  account_id: string;
  source: string;
  side: "LONG" | "SHORT";
  quantity: string;
  remaining_quantity: string;
  entry_price: string;
  initial_stop: string;
  current_stop: string;
  initial_r: string;
  opened_at: string;
  reached_1r: boolean;
  reduced_at_2r: boolean;
}

export interface PaperTrade {
  trade_id: string;
  account_id: string;
  side: "LONG" | "SHORT";
  quantity: string;
  entry_price: string;
  exit_price: string;
  closed_at: string;
  net_pnl: string;
  r_multiple: string;
  exit_reason: string;
}

export interface PerformanceSummary {
  closed_trades: number;
  wins: number;
  losses: number;
  win_rate_pct: string;
  profit_factor?: string;
  expectancy_r: string;
  net_pnl: string;
  max_drawdown_pct: string;
  sample_status: string;
}

export interface InformationItem {
  event_id: string;
  source: string;
  title: string;
  event_type: string;
  published_at: string;
  reliability: string;
  impact: string;
  classification: string;
  url?: string;
  is_hard_gate: boolean;
  blocks_entry: boolean;
}

export interface WorkbenchSnapshot {
  generated_at: string;
  decision?: StrategyDecision;
  active_proposal?: TradeProposal;
  accounts: PaperAccount[];
  positions: PaperPosition[];
  recent_trades: PaperTrade[];
  performance: Record<string, PerformanceSummary>;
  information: InformationItem[];
  safety_notice: string;
}

export interface BacktestReport {
  run_id: string;
  source: string;
  strategy_version: string;
  bar_count: number;
  performance: PerformanceSummary;
  eligible_for_promotion: boolean;
  limitations: string[];
}

export type AiDecisionState = "UNAVAILABLE" | "IDLE" | "RUNNING" | "COMPLETED" | "FAILED" | "STOPPED";

export interface AiDecisionResult {
  run_id: string;
  completed_at: string;
  symbol: string;
  provider_symbol: string;
  venue_symbol: string;
  source: string;
  rating: string;
  action: string;
  executive_summary: string;
  investment_thesis: string;
  entry_price?: string | null;
  stop_loss?: string | null;
  target_price?: string | null;
  position_sizing?: string | null;
  time_horizon?: string | null;
  risk_level: string;
  data_completeness: string;
  models: string[];
  elapsed_seconds?: string | null;
  tokens_in: number;
  tokens_out: number;
  evidence_available: string[];
}

export interface AiDecisionHistoryItem {
  run_id: string;
  completed_at: string;
  rating: string;
  source: string;
  elapsed_seconds?: string | null;
  tokens_total: number;
}

export interface AiDecisionSnapshot {
  available: boolean;
  state: AiDecisionState;
  phase: string;
  progress: number;
  started_at?: string | null;
  error?: string | null;
  logs: string[];
  latest?: AiDecisionResult | null;
  history: AiDecisionHistoryItem[];
  safety_notice: string;
}

export interface AiDecisionReport {
  run_id: string;
  complete_report: string;
  sections: Record<string, string>;
}

export interface DashboardData {
  status: SystemStatus;
  audit: AuditEvent[];
  market: MarketOverview;
  microstructure: MarketMicrostructure;
  workbench: WorkbenchSnapshot;
  klines: ClosedKline[];
  minuteKlines: ClosedKline[];
  manual: ManualTerminalSnapshot;
  connection: MarketConnectionStatus;
  aiDecision: AiDecisionSnapshot;
}
