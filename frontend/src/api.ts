// 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
import type {
  AuditEvent,
  AiDecisionReport,
  AiDecisionSnapshot,
  BacktestReport,
  ClosedKline,
  DashboardData,
  MarketOverview,
  MarketMicrostructure,
  MarketConnectionDiagnostics,
  MarketConnectionSettings,
  MarketConnectionStatus,
  ManualOrderRequest,
  ManualPaperOrder,
  ManualPaperPosition,
  ManualTerminalSnapshot,
  SystemStatus,
  TradeProposal,
  WorkbenchSnapshot
} from "./types";

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", "Content-Type": "application/json", ...init?.headers },
    cache: "no-store"
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(payload?.detail ?? `请求失败（${response.status}）`);
  }
  return (await response.json()) as T;
}

export async function loadDashboard(): Promise<DashboardData> {
  const [status, audit, market, microstructure, workbench, klines, minuteKlines, manual, connection, aiDecision] = await Promise.all([
    requestJson<SystemStatus>("/api/v1/system/status"),
    requestJson<AuditEvent[]>("/api/v1/system/audit?limit=12"),
    requestJson<MarketOverview>("/api/v1/market/overview"),
    requestJson<MarketMicrostructure>("/api/v1/market/microstructure"),
    requestJson<WorkbenchSnapshot>("/api/v1/workbench"),
    requestJson<ClosedKline[]>("/api/v1/market/klines?interval=1h&limit=500"),
    requestJson<ClosedKline[]>("/api/v1/market/klines?interval=1m&limit=500"),
    requestJson<ManualTerminalSnapshot>("/api/v1/paper/manual"),
    requestJson<MarketConnectionStatus>("/api/v1/market/connection"),
    requestJson<AiDecisionSnapshot>("/api/v1/ai/decision")
  ]);
  return { status, audit, market, microstructure, workbench, klines, minuteKlines, manual, connection, aiDecision };
}

export function startAiDecision(): Promise<AiDecisionSnapshot> {
  return requestJson("/api/v1/ai/decision/runs", { method: "POST" });
}

export function stopAiDecision(): Promise<AiDecisionSnapshot> {
  return requestJson("/api/v1/ai/decision/runs/stop", { method: "POST" });
}

export function loadAiDecisionReport(runId: string): Promise<AiDecisionReport> {
  return requestJson(`/api/v1/ai/decision/reports/${encodeURIComponent(runId)}`);
}

export function setManualCapital(equity: string): Promise<ManualTerminalSnapshot> {
  return requestJson("/api/v1/paper/manual/capital", {
    method: "PUT",
    body: JSON.stringify({ equity })
  });
}

export function submitManualOrder(payload: ManualOrderRequest): Promise<ManualPaperOrder> {
  return requestJson("/api/v1/paper/manual/orders", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export function moveManualOrder(orderId: string, price: string): Promise<ManualPaperOrder> {
  return requestJson(`/api/v1/paper/manual/orders/${orderId}/price`, {
    method: "PATCH",
    body: JSON.stringify({ price })
  });
}

export function cancelManualOrder(orderId: string): Promise<ManualPaperOrder> {
  return requestJson(`/api/v1/paper/manual/orders/${orderId}`, { method: "DELETE" });
}

export function updateManualProtection(
  takeProfit: string | null,
  stopLoss: string | null
): Promise<ManualPaperPosition> {
  return requestJson("/api/v1/paper/manual/position/protection", {
    method: "PATCH",
    body: JSON.stringify({ take_profit: takeProfit, stop_loss: stopLoss })
  });
}

export function closeManualPosition(): Promise<ManualPaperPosition> {
  return requestJson("/api/v1/paper/manual/position/close", { method: "POST" });
}

export function refreshMarket(): Promise<MarketOverview> {
  return requestJson("/api/v1/market/refresh", { method: "POST" });
}

export function testMarketConnection(
  settings: MarketConnectionSettings
): Promise<MarketConnectionDiagnostics> {
  return requestJson("/api/v1/market/connection/test", {
    method: "POST",
    body: JSON.stringify(settings)
  });
}

export function updateMarketConnection(
  settings: MarketConnectionSettings
): Promise<MarketConnectionStatus> {
  return requestJson("/api/v1/market/connection", {
    method: "PUT",
    body: JSON.stringify(settings)
  });
}

export function decideProposal(proposalId: string, approve: boolean): Promise<TradeProposal> {
  return requestJson(`/api/v1/proposals/${proposalId}/decision`, {
    method: "POST",
    body: JSON.stringify({ approve, confirmation_text: approve ? "确认模拟开仓" : null })
  });
}

export function runBacktest(): Promise<BacktestReport> {
  return requestJson("/api/v1/backtests", {
    method: "POST",
    body: JSON.stringify({ account_equity: "10000", fee_rate: "0.0005", slippage_rate: "0.001" })
  });
}
