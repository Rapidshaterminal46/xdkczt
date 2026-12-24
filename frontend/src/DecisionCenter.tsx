// 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
import { useEffect, useMemo, useState } from "react";

import { loadAiDecisionReport } from "./api";
import type { AiDecisionReport, AiDecisionSnapshot, StrategyDecision } from "./types";

interface DecisionCenterProps {
  ai: AiDecisionSnapshot;
  ruleDecision?: StrategyDecision;
  busy: boolean;
  onStart: () => void;
  onStop: () => void;
}

const evidenceLabels: Record<string, string> = {
  market: "市场分析",
  bull: "多方研究",
  bear: "空方研究",
  research_manager: "研究经理",
  trader: "交易计划",
  aggressive: "激进风控",
  conservative: "保守风控",
  neutral: "中性风控",
  portfolio: "组合经理"
};

function directionLabel(value?: string): string {
  return ({ Buy: "买入", Overweight: "偏多", Hold: "观望", Underweight: "偏空", Sell: "卖出" } as Record<string, string>)[value ?? ""] ?? value ?? "—";
}

function riskLabel(value?: string): string {
  return ({ LOW: "较低", MEDIUM: "中等", HIGH: "较高", REVIEW: "需复核", OBSERVE: "观察" } as Record<string, string>)[value ?? ""] ?? value ?? "—";
}

function formatNumber(value?: string | null): string {
  if (!value || Number.isNaN(Number(value))) return "—";
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 4 }).format(Number(value));
}

function fusionLabel(aiRating?: string, rule?: StrategyDecision): string {
  if (!aiRating) return "等待 AI 研究";
  if (rule?.decision === "BLOCKED") return "硬风控阻断";
  if (aiRating === "Hold") return "保持观望";
  const aiLong = aiRating === "Buy" || aiRating === "Overweight";
  const aiShort = aiRating === "Sell" || aiRating === "Underweight";
  if ((aiLong && rule?.decision === "LONG") || (aiShort && rule?.decision === "SHORT")) return "方向共识";
  if (rule?.decision === "WAIT" || !rule) return "等待规则入场信号";
  return "观点分歧，人工复核";
}

export default function DecisionCenter({ ai, ruleDecision, busy, onStart, onStop }: DecisionCenterProps) {
  const latest = ai.latest;
  const [report, setReport] = useState<AiDecisionReport | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);
  const [section, setSection] = useState("portfolio");

  useEffect(() => {
    setReport(null);
    setReportError(null);
    if (!latest) return;
    void loadAiDecisionReport(latest.run_id)
      .then(setReport)
      .catch((cause) => setReportError(cause instanceof Error ? cause.message : "报告读取失败"));
  }, [latest?.run_id]);

  const sections = useMemo(() => Object.keys(report?.sections ?? {}), [report]);
  useEffect(() => {
    if (sections.length > 0 && !sections.includes(section)) setSection(sections[0]);
  }, [section, sections]);

  return (
    <section className="ai-decision-page">
      <div className="section-header ai-decision-header">
        <div><span className="eyebrow">TRADINGAGENTS · 多智能体投研</span><h1>AI 决策中心</h1></div>
        <div className="ai-header-actions">
          <span className={`ai-state state-${ai.state.toLowerCase()}`}>{ai.phase}</span>
          {ai.state === "RUNNING" ? <button className="secondary-button" disabled={busy} onClick={onStop}>停止分析</button> : <button className="run-button" disabled={!ai.available || busy} onClick={onStart}>{busy ? "正在启动…" : "生成新分析"}</button>}
        </div>
      </div>

      {!ai.available && <div className="ai-unavailable"><b>TradingAgents 运行环境尚未就绪</b><span>完成可选 AI 依赖安装后即可启用；行情、模拟交易和固定策略不受影响。</span></div>}

      {ai.state === "RUNNING" && <article className="panel ai-progress-panel"><div className="ai-progress-head"><div><span className="eyebrow">后台任务</span><h2>{ai.phase}</h2></div><b>{ai.progress}%</b></div><div className="ai-progress-track"><i style={{ width: `${ai.progress}%` }} /></div><div className="ai-live-logs">{ai.logs.slice(-4).map((line, index) => <span key={`${index}-${line}`}>{line}</span>)}</div></article>}

      {ai.error && <div className="ai-error"><b>本次分析未完成</b><span>{ai.error}</span></div>}

      {latest ? <>
        <div className="ai-metrics">
          <article><span>组合评级</span><strong>{directionLabel(latest.rating)}</strong><small>{latest.rating}</small></article>
          <article><span>交易动作</span><strong>{directionLabel(latest.action)}</strong><small>AI 建议，不是订单</small></article>
          <article><span>风险等级</span><strong>{riskLabel(latest.risk_level)}</strong><small>按止损距离确定性计算</small></article>
          <article><span>决策合并</span><strong>{fusionLabel(latest.rating, ruleDecision)}</strong><small>固定策略：{ruleDecision?.decision ?? "WAIT"}</small></article>
        </div>

        <div className="ai-decision-grid">
          <article className="panel ai-thesis-panel">
            <div className="panel-title"><div><span className="eyebrow">组合经理结论</span><h2>{latest.symbol} · {directionLabel(latest.rating)}</h2></div><span className="ai-source">{latest.source}</span></div>
            <p className="ai-executive">{latest.executive_summary}</p>
            <div className="ai-plan-grid">
              <div><span>计划入场</span><b>{formatNumber(latest.entry_price)}</b></div>
              <div><span>止损参考</span><b>{formatNumber(latest.stop_loss)}</b></div>
              <div><span>目标价参考</span><b>{formatNumber(latest.target_price)}</b></div>
              <div><span>建议仓位</span><b>{latest.position_sizing ?? "—"}</b></div>
              <div><span>时间范围</span><b>{latest.time_horizon ?? "—"}</b></div>
              <div><span>数据完整度</span><b>{latest.data_completeness === "PARTIAL" ? "部分数据" : "有限数据"}</b></div>
            </div>
            <div className="ai-safety-note"><b>执行边界</b><span>TradingAgents 不拥有下单权限；行情时效、账户回撤、仓位上限和固定策略硬门槛均可否决 AI 建议。</span></div>
          </article>

          <aside className="panel ai-run-panel">
            <span className="eyebrow">运行元数据</span><h2>{latest.run_id}</h2>
            <div className="health-list">
              <div><span>模型</span><b>{latest.models.join(" / ") || "—"}</b></div>
              <div><span>耗时</span><b>{latest.elapsed_seconds ? `${latest.elapsed_seconds}s` : "—"}</b></div>
              <div><span>Token</span><b>{(latest.tokens_in + latest.tokens_out).toLocaleString()}</b></div>
              <div><span>证据章节</span><b>{latest.evidence_available.length}</b></div>
            </div>
            <p className="ai-run-note">标的映射：{latest.provider_symbol} → {latest.venue_symbol}。结论基于日线研究，与软件内 1H/4H 入场规则分开。</p>
          </aside>
        </div>

        <article className="panel ai-evidence-panel">
          <div className="panel-title"><div><span className="eyebrow">可追溯推理链</span><h2>多智能体报告与辩论</h2></div><span>{reportError ?? "所有结论保留原始证据"}</span></div>
          <div className="ai-evidence-tabs">{sections.map((key) => <button className={section === key ? "active" : ""} key={key} onClick={() => setSection(key)}>{evidenceLabels[key] ?? key}</button>)}</div>
          <pre>{report?.sections[section] ?? "正在读取完整报告…"}</pre>
        </article>

        <article className="panel ai-history-panel">
          <div className="panel-title"><div><span className="eyebrow">决策记忆</span><h2>历史分析</h2></div><span>{ai.history.length} 次记录</span></div>
          <div className="ai-history-list">{ai.history.map((item) => <div key={item.run_id}><b>{item.run_id}</b><span>{directionLabel(item.rating)}</span><small>{item.source}</small><em>{item.tokens_total.toLocaleString()} tokens</em></div>)}</div>
        </article>
      </> : <article className="panel ai-empty"><b>还没有可展示的 AI 决策</b><span>点击“生成新分析”，系统会在后台完成市场分析、多空辩论、交易计划、风险讨论和组合裁决。</span></article>}
    </section>
  );
}
