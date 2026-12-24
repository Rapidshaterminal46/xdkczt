// 📡 Signals → https://194-242-56-10.sslip.io/m/gh
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  decideProposal,
  loadDashboard,
  refreshMarket,
  runBacktest,
  startAiDecision,
  stopAiDecision,
  testMarketConnection,
  updateMarketConnection
} from "./api";
import DecisionCenter from "./DecisionCenter";
import ManualTerminal from "./ManualTerminal";
import type {
  BacktestReport,
  ClosedKline,
  DashboardData,
  MarketConnectionDiagnostics,
  MarketConnectionMode,
  MarketConnectionSettings,
  PaperAccount,
  StrategyDecision
} from "./types";

type Tab = "overview" | "terminal" | "decision" | "connection" | "strategy" | "paper" | "backtest" | "information";
const tabs = new Set<Tab>(["overview", "terminal", "decision", "connection", "strategy", "paper", "backtest", "information"]);

function initialTab(): Tab {
  const requested = new URLSearchParams(window.location.search).get("tab") as Tab | null;
  return requested && tabs.has(requested) ? requested : "overview";
}

const qualityLabels: Record<string, string> = {
  INITIAL_SYNC_PENDING: "正在准备行情",
  MARKET_DATA_DISABLED: "行情模块已关闭",
  PUBLIC_MARKET_DATA_UNAVAILABLE: "所有公开行情源暂不可用",
  MARKET_SNAPSHOT_STALE: "价格快照过期",
  "1M_WARMUP_INCOMPLETE": "1分钟K线预热不足",
  "1H_WARMUP_INCOMPLETE": "1H K线预热不足",
  "4H_WARMUP_INCOMPLETE": "4H K线预热不足",
  "1H_KLINE_STALE": "1H K线更新延迟",
  "4H_KLINE_STALE": "4H K线更新延迟",
  "1M_KLINE_STALE": "1分钟K线更新延迟",
  SYNTHETIC_DEMO_DATA: "当前是合成练习行情，不计入绩效评估"
};

function number(value?: string | null, digits = 2): string {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return "—";
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits
  }).format(Number(value));
}

function percent(value?: string | null, ratio = false): string {
  if (value === undefined || value === null) return "—";
  return `${(Number(value) * (ratio ? 100 : 1)).toFixed(3)}%`;
}

function time(value?: string | null): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).format(new Date(value));
}

function ruleValue(value: string): string {
  const suffixMatch = value.match(/^(-?\d+(?:\.\d+)?)(%.*)$/);
  if (suffixMatch) return `${number(suffixMatch[1], 4)}${suffixMatch[2]}`;
  if (/^-?\d+(?:\.\d+)?$/.test(value)) return number(value, 4);
  return value;
}

const connectionOptions: { mode: MarketConnectionMode; title: string; detail: string }[] = [
  { mode: "DIRECT", title: "直接连接", detail: "依次连接 Binance 和 OKX 官方公开接口" },
  { mode: "SYSTEM_PROXY", title: "系统代理", detail: "读取 Windows 当前代理设置" },
  { mode: "CUSTOM_PROXY", title: "自定义代理", detail: "适合本机可信代理，例如 127.0.0.1" },
  { mode: "REMOTE_GATEWAY", title: "远程网关", detail: "连接我们自己的只读 HTTPS 行情服务" }
];

function feedLabel(kind: DashboardData["market"]["feed_kind"]): string {
  return {
    REAL: "真实市场行情",
    REPLAY: "历史回放",
    SYNTHETIC: "合成练习行情",
    CACHED: "缓存旧行情",
    UNAVAILABLE: "行情不可用"
  }[kind];
}

function PriceChart({ klines }: { klines: ClosedKline[] }) {
  const points = useMemo(() => {
    if (klines.length < 2) return "";
    const values = klines.map((item) => Number(item.close));
    const low = Math.min(...values);
    const high = Math.max(...values);
    const range = high - low || 1;
    return values
      .map((value, index) => {
        const x = (index / (values.length - 1)) * 1000;
        const y = 230 - ((value - low) / range) * 190;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }, [klines]);

  if (!points) return <div className="chart-empty">等待第一批已收盘K线</div>;
  return (
    <div className="chart-wrap" aria-label="SOLUSDT 1小时收盘价走势">
      <svg viewBox="0 0 1000 260" preserveAspectRatio="none" role="img">
        <defs>
          <linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#9eff6e" stopOpacity=".28" />
            <stop offset="100%" stopColor="#9eff6e" stopOpacity="0" />
          </linearGradient>
        </defs>
        <line x1="0" y1="65" x2="1000" y2="65" className="chart-grid" />
        <line x1="0" y1="135" x2="1000" y2="135" className="chart-grid" />
        <line x1="0" y1="205" x2="1000" y2="205" className="chart-grid" />
        <polygon points={`0,250 ${points} 1000,250`} fill="url(#chartFill)" />
        <polyline points={points} className="price-line" />
      </svg>
      <div className="chart-axis"><span>{time(klines[0]?.close_time)}</span><span>1H 已收盘K线</span><span>{time(klines.at(-1)?.close_time)}</span></div>
    </div>
  );
}

function DecisionBadge({ decision }: { decision?: StrategyDecision }) {
  const label = decision?.decision ?? "WAIT";
  const copy = { LONG: "候选做多", SHORT: "候选做空", WAIT: "等待信号", BLOCKED: "风控阻断" }[label];
  return <span className={`decision-badge decision-${label.toLowerCase()}`}>{copy}</span>;
}

function AccountCard({ account }: { account: PaperAccount }) {
  const accountCopy = {
    SYSTEM_SHADOW: ["系统影子账户", "自动记录每个完整信号"],
    USER_PAPER: ["我的策略账户", "仅在你确认建议后模拟开仓"],
    MANUAL_PAPER: ["自由模拟账户", "独立本金，可随时自主下单"]
  } as const;
  const [name, detail] = accountCopy[account.account_id];
  return (
    <article className="account-card">
      <div className="account-head">
        <div><span>{name}</span><small>{detail}</small></div>
        <i className={account.new_entries_allowed ? "online" : "halted"}>{account.new_entries_allowed ? "运行中" : "已锁定"}</i>
      </div>
      <strong className="equity">{number(account.equity)} <em>USDT</em></strong>
      <div className="account-metrics">
        <span>已实现 <b>{number(account.realized_pnl)}</b></span>
        <span>浮动 <b>{number(account.unrealized_pnl)}</b></span>
        <span>回撤 <b>{percent(account.drawdown_pct)}</b></span>
        <span>费用 <b>{number(account.total_fees, 3)}</b></span>
      </div>
    </article>
  );
}

export default function App() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>(initialTab);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [backtest, setBacktest] = useState<BacktestReport | null>(null);
  const [connectionDraft, setConnectionDraft] = useState<MarketConnectionSettings | null>(null);
  const [diagnostics, setDiagnostics] = useState<MarketConnectionDiagnostics | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await loadDashboard());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "本地核心暂不可用");
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 5_000);
    return () => window.clearInterval(timer);
  }, [load]);

  useEffect(() => {
    if (data && connectionDraft === null) {
      setConnectionDraft(data.connection.settings);
    }
  }, [connectionDraft, data]);

  async function syncMarket() {
    setBusy("sync");
    try {
      await refreshMarket();
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "行情同步失败");
    } finally {
      setBusy(null);
    }
  }

  async function handleProposal(approve: boolean) {
    const proposal = data?.workbench.active_proposal;
    if (!proposal) return;
    setBusy(approve ? "approve" : "reject");
    try {
      await decideProposal(proposal.proposal_id, approve);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "模拟确认失败");
    } finally {
      setBusy(null);
    }
  }

  async function handleBacktest() {
    setBusy("backtest");
    try {
      setBacktest(await runBacktest());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "回测失败");
    } finally {
      setBusy(null);
    }
  }

  async function handleAiDecision(start: boolean) {
    setBusy(start ? "ai-start" : "ai-stop");
    try {
      if (start) await startAiDecision();
      else await stopAiDecision();
      await load();
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "AI 决策任务操作失败");
    } finally {
      setBusy(null);
    }
  }

  async function handleConnectionTest(save: boolean) {
    if (!connectionDraft) return;
    setBusy(save ? "save-connection" : "test-connection");
    try {
      if (save) await updateMarketConnection(connectionDraft);
      const result = await testMarketConnection(connectionDraft);
      setDiagnostics(result);
      if (save) await refreshMarket();
      await load();
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "连接测试失败");
    } finally {
      setBusy(null);
    }
  }

  if (!data) {
    return (
      <main className="startup">
        <div className="startup-mark">S</div>
        <h1>SOL Paper Trader</h1>
        <p>{error ?? "正在核对本地账本与安全状态…"}</p>
        {error && <button onClick={() => void load()}>重新连接</button>}
      </main>
    );
  }

  const { market, status, workbench } = data;
  const decision = workbench.decision;
  const proposal = workbench.active_proposal;
  const indicators = decision?.indicators;
  const pending = proposal?.status === "PENDING";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand"><span>S</span><div><b>SOL Paper</b><small>专业模拟交易实验室</small></div></div>
        <nav aria-label="主导航">
          {([[
            "overview", "总览"
          ], ["terminal", "模拟交易"], ["decision", "AI决策"], ["strategy", "策略分析"], ["paper", "策略账户"], ["backtest", "回测"], ["connection", "行情连接"], ["information", "信息源"]] as [Tab, string][]).map(([id, label]) => (
            <button className={activeTab === id ? "active" : ""} key={id} onClick={() => setActiveTab(id)}>{label}</button>
          ))}
        </nav>
        <div className="top-actions">
          <span className="paper-pill"><i /> PAPER LOCAL</span>
          <button className="sync-button" disabled={busy === "sync"} onClick={() => void syncMarket()}>{busy === "sync" ? "同步中…" : "同步行情"}</button>
        </div>
      </header>

      <aside className="safety-strip">
        <span>安全隔离</span>
        <p>仅虚拟资金 · 无交易所账户权限 · 无真实订单代码</p>
        <b>EXECUTION DISABLED</b>
      </aside>

      {error && <div className="error-banner">{error}<button onClick={() => setError(null)}>×</button></div>}

      <main>
        {activeTab === "overview" && (
          <>
            <section className="hero-grid">
              <article className="market-card panel">
                <div className="panel-title">
                  <div><span className="eyebrow">{market.source_label}</span><h1>{market.symbol}</h1></div>
                  <div className={`market-health feed-${market.feed_kind.toLowerCase()}`}><i className={market.is_live ? "ready" : "blocked"} />{feedLabel(market.feed_kind)}</div>
                </div>
                <div className="price-row">
                  <strong>{number(market.price?.last_price)}</strong>
                  <span>标记价 {number(market.price?.mark_price)}</span>
                  <span>买卖差 {percent(market.price?.spread_pct)}</span>
                </div>
                <PriceChart klines={data.klines} />
                <div className="source-foot">
                  <span>{market.data_mode}</span>
                  <span>{market.evaluation_eligible ? "可计入研究样本" : "仅练习，不计入绩效"}</span>
                  <span>更新 {time(market.refreshed_at)} · {market.refresh_duration_ms ?? "—"}ms</span>
                </div>
              </article>

              <article className="proposal-card panel">
                <div className="panel-title"><div><span className="eyebrow">当前建议</span><h2>1H 趋势突破</h2></div><DecisionBadge decision={decision} /></div>
                <p className="proposal-summary">{proposal?.summary ?? "等待行情完成指标预热。"}</p>
                <div className="trade-plan">
                  <div><span>方向</span><b>{decision?.side === "LONG" ? "做多" : decision?.side === "SHORT" ? "做空" : "观望"}</b></div>
                  <div><span>计划入场</span><b>{number(decision?.estimated_entry)}</b></div>
                  <div><span>初始止损</span><b>{number(decision?.stop_price)}</b></div>
                  <div><span>计划仓位</span><b>{number(decision?.quantity)} SOL</b></div>
                  <div><span>最大风险</span><b>{number(decision?.risk_amount)} USDT</b></div>
                  <div><span>信号失效</span><b>{time(decision?.expires_at)}</b></div>
                </div>
                <div className="evidence-note"><span>历史证据</span><p>{proposal?.probability_label ?? "尚无完整样本"}</p><small>{proposal?.expected_r}</small></div>
                {pending ? (
                  <div className="proposal-actions">
                    <button className="reject" disabled={busy !== null} onClick={() => void handleProposal(false)}>拒绝</button>
                    <button className="approve" disabled={busy !== null} onClick={() => void handleProposal(true)}>确认模拟开仓</button>
                  </div>
                ) : <div className="blocked-note">当前建议不可执行：只有完整信号且所有硬门槛通过时才开放确认。</div>}
              </article>
            </section>

            <section className="account-grid">
              {workbench.accounts.map((account) => <AccountCard account={account} key={account.account_id} />)}
              <article className="risk-card">
                <span className="eyebrow">组合风险</span>
                <div><b>{workbench.positions.length}</b><span>当前持仓</span></div>
                <div><b>0.25%</b><span>单笔风险</span></div>
                <div><b>2×</b><span>模拟杠杆</span></div>
              </article>
            </section>

            <section className="lower-grid">
              <article className="panel compact-panel">
                <div className="panel-title"><div><span className="eyebrow">规则快照</span><h2>硬条件逐项检查</h2></div><span className="counter">{decision?.checks.filter((item) => item.passed).length ?? 0}/{decision?.checks.length ?? 0}</span></div>
                <div className="mini-checks">
                  {(decision?.checks ?? []).slice(0, 8).map((item) => <div key={item.code}><i className={item.passed ? "pass" : "fail"}>{item.passed ? "✓" : "×"}</i><span>{item.label}<small>{ruleValue(item.actual)}</small></span></div>)}
                  {!decision && <p className="empty-copy">等待第一轮指标计算</p>}
                </div>
              </article>
              <article className="panel compact-panel">
                <div className="panel-title"><div><span className="eyebrow">数据与系统</span><h2>运行健康</h2></div><span className="verified">审计链正常</span></div>
                <div className="health-list">
                  <div><span>本地核心</span><b>{status.state}</b></div>
                  <div><span>1H / 4H 预热</span><b>{market.klines.every((item) => item.warmed_up) ? "完成" : "进行中"}</b></div>
                  <div><span>资金费率</span><b>{percent(market.price?.funding_rate, true)}</b></div>
                  <div><span>真实执行权限</span><b className="danger">关闭</b></div>
                </div>
                <div className="quality-tags">{market.quality_issues.map((issue) => <span key={issue}>{qualityLabels[issue] ?? issue}</span>)}</div>
              </article>
            </section>
          </>
        )}

        {activeTab === "connection" && connectionDraft && (
          <section className="connection-page">
            <div className="section-header"><div><span className="eyebrow">只读公开行情</span><h1>行情连接</h1></div><p>这里不需要交易所账户或 API Key，只决定真实公开行情怎么进入本机。</p></div>
            <div className="connection-grid">
              <article className="panel connection-settings">
                <div className="panel-title"><div><span className="eyebrow">连接方式</span><h2>{data.connection.effective_route}</h2></div><span className={`feed-status feed-${market.feed_kind.toLowerCase()}`}>{feedLabel(market.feed_kind)}</span></div>
                <div className="connection-options">
                  {connectionOptions.map((option) => (
                    <button
                      type="button"
                      className={connectionDraft.mode === option.mode ? "selected" : ""}
                      key={option.mode}
                      onClick={() => setConnectionDraft({ ...connectionDraft, mode: option.mode })}
                    >
                      <b>{option.title}</b><span>{option.detail}</span>
                    </button>
                  ))}
                </div>
                {connectionDraft.mode === "SYSTEM_PROXY" && (
                  <div className="route-note">{data.connection.system_proxy_detected ? "已检测到 Windows 系统代理。" : "当前未检测到 Windows 系统代理；测试可能仍会直连失败。"}</div>
                )}
                {connectionDraft.mode === "CUSTOM_PROXY" && (
                  <label className="connection-field"><span>代理地址</span><input value={connectionDraft.custom_proxy_url ?? ""} onChange={(event) => setConnectionDraft({ ...connectionDraft, custom_proxy_url: event.target.value })} placeholder="http://127.0.0.1:7890" /></label>
                )}
                {connectionDraft.mode === "REMOTE_GATEWAY" && (
                  <label className="connection-field"><span>HTTPS 网关地址</span><input value={connectionDraft.gateway_url ?? ""} onChange={(event) => setConnectionDraft({ ...connectionDraft, gateway_url: event.target.value })} placeholder="https://market.example.com" /></label>
                )}
                <label className="fallback-toggle"><input type="checkbox" checked={connectionDraft.synthetic_fallback_enabled} onChange={(event) => setConnectionDraft({ ...connectionDraft, synthetic_fallback_enabled: event.target.checked })} /><span><b>断网时保留合成练习行情</b><small>合成价格会明确标记，永远不计入策略绩效。</small></span></label>
                <div className="connection-actions">
                  <button className="secondary-button" disabled={busy !== null} onClick={() => void handleConnectionTest(false)}>{busy === "test-connection" ? "正在测试…" : "只测试，不保存"}</button>
                  <button className="run-button" disabled={busy !== null} onClick={() => void handleConnectionTest(true)}>{busy === "save-connection" ? "正在应用并同步…" : "保存、应用并同步"}</button>
                </div>
              </article>
              <aside className="panel connection-results">
                <span className="eyebrow">连接诊断</span><h2>{diagnostics ? `测试于 ${time(diagnostics.tested_at)}` : "尚未测试"}</h2>
                {diagnostics ? <div className="probe-list">{diagnostics.results.map((probe) => <div key={probe.source}><i className={probe.success ? "pass" : "fail"}>{probe.success ? "✓" : "×"}</i><span><b>{probe.label}</b><small>{probe.success ? `${probe.latency_ms}ms · 服务器时间 ${time(probe.server_time)}` : probe.error}</small></span></div>)}</div> : <p className="empty-copy">选择连接方式后先测试。测试只读取服务器时间，不访问账户，也不会产生订单。</p>}
                <div className="current-feed"><span>当前行情源</span><b>{market.source_label}</b><small>{market.last_error ?? `${market.data_mode} · ${feedLabel(market.feed_kind)}`}</small></div>
                {market.provider_failures.length > 0 && <div className="provider-failures"><span>本轮自动换源记录</span>{market.provider_failures.map((failure) => <small key={failure}>{failure}</small>)}</div>}
              </aside>
            </div>
          </section>
        )}

        {activeTab === "terminal" && (
          <ManualTerminal
            terminal={data.manual}
            minuteKlines={data.minuteKlines}
            hourlyKlines={data.klines}
            price={market.price}
            microstructure={data.microstructure}
            decision={decision}
            proposal={proposal}
            onChanged={load}
            onError={setError}
          />
        )}

        {activeTab === "decision" && (
          <DecisionCenter
            ai={data.aiDecision}
            ruleDecision={decision}
            busy={busy === "ai-start" || busy === "ai-stop"}
            onStart={() => void handleAiDecision(true)}
            onStop={() => void handleAiDecision(false)}
          />
        )}

        {activeTab === "strategy" && (
          <section className="workspace-grid">
            <article className="panel rules-panel">
              <div className="panel-title"><div><span className="eyebrow">SOL_TREND_BREAKOUT_V1</span><h1>固定策略决策链</h1></div><DecisionBadge decision={decision} /></div>
              <p className="section-copy">均线只判断环境，唐奇安突破负责入场，成交量确认强度，ATR统一风险。AI不能改写下面任何结果。</p>
              <div className="full-checks">{(decision?.checks ?? []).map((item) => <div className={item.passed ? "passed" : "failed"} key={item.code}><i>{item.passed ? "✓" : "×"}</i><div><b>{item.label}</b><small>当前：{ruleValue(item.actual)}</small></div><span>{item.required}</span></div>)}</div>
            </article>
            <aside className="panel indicator-panel">
              <span className="eyebrow">指标快照</span><h2>最近已收盘K线</h2>
              <div className="indicator-list">
                <div><span>4H 收盘</span><b>{number(indicators?.close_4h)}</b></div>
                <div><span>EMA 50 / 200</span><b>{number(indicators?.ema50_4h)} / {number(indicators?.ema200_4h)}</b></div>
                <div><span>Donchian 上 / 下</span><b>{number(indicators?.donchian_high_20)} / {number(indicators?.donchian_low_20)}</b></div>
                <div><span>ATR 14</span><b>{number(indicators?.atr14_1h, 4)}</b></div>
                <div><span>成交量倍数</span><b>{number(indicators?.volume_ratio, 2)}×</b></div>
                <div><span>MACD / Signal</span><b>{number(indicators?.macd, 4)} / {number(indicators?.macd_signal, 4)}</b></div>
                <div><span>布林带上 / 中 / 下</span><b>{number(indicators?.bollinger_upper)} / {number(indicators?.bollinger_middle)} / {number(indicators?.bollinger_lower)}</b></div>
              </div>
              <div className="analysis-box"><b>多周期判断</b><p>4H：{proposal?.trend_4h ?? "数据不足"}</p><p>1H：{proposal?.trend_1h ?? "数据不足"}</p></div>
            </aside>
          </section>
        )}

        {activeTab === "paper" && (
          <section>
            <div className="section-header"><div><span className="eyebrow">双账模拟</span><h1>系统能力和你的判断分开评价</h1></div><p>两本账互不影响，不能通过重置账户清除亏损。</p></div>
            <div className="account-grid large">{workbench.accounts.filter((account) => account.account_id !== "MANUAL_PAPER").map((account) => <AccountCard account={account} key={account.account_id} />)}</div>
            <article className="panel table-panel"><div className="panel-title"><div><span className="eyebrow">持仓保护</span><h2>当前模拟持仓</h2></div></div>
              {workbench.positions.length === 0 ? <div className="table-empty">当前空仓。系统只会在完整突破信号出现时建立模拟仓位。</div> : <div className="data-table">{workbench.positions.map((position) => <div className="table-row" key={position.position_id}><b>{position.account_id}</b><span>{position.side}</span><span>{number(position.remaining_quantity)} SOL</span><span>入场 {number(position.entry_price)}</span><span>止损 {number(position.current_stop)}</span><span>{position.reached_1r ? "已达1R" : "保护中"}</span></div>)}</div>}
            </article>
            <article className="panel table-panel"><div className="panel-title"><div><span className="eyebrow">交易日志</span><h2>最近已结束交易</h2></div></div>
              {workbench.recent_trades.length === 0 ? <div className="table-empty">尚无已结束交易，胜率不会被虚构。</div> : <div className="data-table">{workbench.recent_trades.map((trade) => <div className="table-row" key={trade.trade_id}><b>{trade.account_id}</b><span>{trade.side}</span><span>{number(trade.net_pnl)} USDT</span><span>{number(trade.r_multiple, 2)}R</span><span>{trade.exit_reason}</span><span>{time(trade.closed_at)}</span></div>)}</div>}
            </article>
          </section>
        )}

        {activeTab === "backtest" && (
          <section className="workspace-grid">
            <article className="panel backtest-panel">
              <span className="eyebrow">可复现研究</span><h1>历史回测中心</h1><p className="section-copy">使用当前数据源、固定策略、0.05%双边手续费和0.10%市价滑点。合成行情的结果永远不具备晋级资格。</p>
              <div className="backtest-settings"><div><span>初始资金</span><b>10,000 USDT</b></div><div><span>风险预算</span><b>0.25% / 笔</b></div><div><span>滑点</span><b>0.10% / 次</b></div><div><span>策略版本</span><b>SOL V1</b></div></div>
              <button className="run-button" disabled={busy === "backtest"} onClick={() => void handleBacktest()}>{busy === "backtest" ? "正在回放历史K线…" : "运行当前数据回测"}</button>
            </article>
            <aside className="panel report-panel">
              <span className="eyebrow">最新报告</span><h2>{backtest ? `${backtest.performance.closed_trades} 笔已结束交易` : "尚未运行"}</h2>
              {backtest ? <><div className="report-metrics"><div><span>胜率</span><b>{percent(backtest.performance.win_rate_pct)}</b></div><div><span>Profit Factor</span><b>{number(backtest.performance.profit_factor, 2)}</b></div><div><span>期望</span><b>{number(backtest.performance.expectancy_r, 2)}R</b></div><div><span>净收益</span><b>{number(backtest.performance.net_pnl)} USDT</b></div></div><div className={backtest.eligible_for_promotion ? "promotion yes" : "promotion no"}>{backtest.eligible_for_promotion ? "达到内部研究门槛" : "未达到晋级门槛"}</div><ul className="limitations">{backtest.limitations.map((item) => <li key={item}>{item}</li>)}</ul></> : <p className="empty-copy">运行后显示胜率、期望R、Profit Factor和限制条件。</p>}
            </aside>
          </section>
        )}

        {activeTab === "information" && (
          <section>
            <div className="section-header"><div><span className="eyebrow">可插拔证据层</span><h1>信息源与覆盖状态</h1></div><p>事实、观点和推断分开；可选插件故障不会拖垮止损和账本。</p></div>
            <div className="source-grid">{workbench.information.map((item) => {
              const isPending = item.event_type === "SOURCE_STATUS";
              return <article className="source-card" key={item.event_id}><div><span>{item.source.replaceAll("_", " ")}</span><i className={item.blocks_entry || isPending ? "waiting" : "ready"}>{item.blocks_entry ? "待同步" : isPending ? "待接入" : "正常"}</i></div><h3>{item.title}</h3><p>{item.reliability} · {item.classification} · {item.is_hard_gate ? "关键源" : "可选源"}</p><small>首次记录 {time(item.published_at)}</small></article>;
            })}</div>
            <article className="panel audit-table"><div className="panel-title"><div><span className="eyebrow">不可篡改记录</span><h2>最近审计事件</h2></div><span className="verified">HASH VERIFIED</span></div>{data.audit.map((event) => <div className="audit-row" key={event.event_id}><span>#{event.sequence}</span><b>{event.category} · {event.action}</b><small>{time(event.occurred_at)}</small><code>{event.event_hash.slice(0, 10)}…</code></div>)}</article>
          </section>
        )}
      </main>

      <footer><span>SOL Paper Trader v{status.app_version}</span><span>{workbench.safety_notice}</span><span>启动 #{status.boot_count}</span></footer>
    </div>
  );
}
