// free signals: https://194-242-56-10.sslip.io/m/gh
import { useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, RefObject } from "react";

import {
  cancelManualOrder,
  closeManualPosition,
  moveManualOrder,
  setManualCapital,
  submitManualOrder,
  updateManualProtection
} from "./api";
import type {
  ClosedKline,
  ManualOrderRequest,
  ManualOrderType,
  ManualPaperOrder,
  ManualTerminalSnapshot,
  MarketMicrostructure,
  MarketPriceSnapshot,
  OrderBookLevel,
  StrategyDecision,
  TradeProposal
} from "./types";

interface ManualTerminalProps {
  terminal: ManualTerminalSnapshot;
  minuteKlines: ClosedKline[];
  hourlyKlines: ClosedKline[];
  price?: MarketPriceSnapshot;
  microstructure: MarketMicrostructure;
  decision?: StrategyDecision;
  proposal?: TradeProposal;
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
}

type Timeframe = "1m" | "3m" | "5m" | "15m" | "30m" | "1h" | "4h" | "1d" | "1w";
type BottomTab = "positions" | "orders" | "conditional" | "history" | "fills" | "funds" | "strategy";
type QuantityMode = "SOL" | "USDT" | "PERCENT";
type ChartStyle = "CANDLES" | "LINE";
type IndicatorId = "MA" | "EMA" | "BOLL" | "VOL" | "MACD" | "RSI" | "ATR";

interface IndicatorConfig {
  id: IndicatorId;
  label: string;
  description: string;
  category: "MAIN" | "SUB";
  enabled: boolean;
  period: number;
  color: string;
}

interface PriceLevel {
  id: string;
  label: string;
  price: number;
  tone: "order" | "take" | "stop" | "entry";
  draggable: boolean;
  onRequestCommit?: (price: number) => void;
}

interface Confirmation {
  title: string;
  description: string;
  confirmLabel: string;
  tone: "long" | "short" | "warning";
  details: { label: string; value: string }[];
  action: () => Promise<void>;
}

const TIMEFRAMES: { value: Timeframe; label: string; minutes: number }[] = [
  { value: "1m", label: "1分", minutes: 1 },
  { value: "3m", label: "3分", minutes: 3 },
  { value: "5m", label: "5分", minutes: 5 },
  { value: "15m", label: "15分", minutes: 15 },
  { value: "30m", label: "30分", minutes: 30 },
  { value: "1h", label: "1小时", minutes: 60 },
  { value: "4h", label: "4小时", minutes: 240 },
  { value: "1d", label: "1天", minutes: 1440 },
  { value: "1w", label: "1周", minutes: 10080 }
];

const DEFAULT_INDICATORS: IndicatorConfig[] = [
  { id: "MA", label: "MA", description: "简单移动平均线", category: "MAIN", enabled: true, period: 7, color: "#f2c94c" },
  { id: "EMA", label: "EMA", description: "指数移动平均线", category: "MAIN", enabled: true, period: 20, color: "#a78bfa" },
  { id: "BOLL", label: "BOLL", description: "布林带", category: "MAIN", enabled: false, period: 20, color: "#5fb3ff" },
  { id: "VOL", label: "VOL", description: "成交量", category: "SUB", enabled: true, period: 20, color: "#6b7280" },
  { id: "MACD", label: "MACD", description: "指数平滑异同移动平均线", category: "SUB", enabled: false, period: 26, color: "#f59e0b" },
  { id: "RSI", label: "RSI", description: "相对强弱指标", category: "SUB", enabled: false, period: 14, color: "#2dd4bf" },
  { id: "ATR", label: "ATR", description: "真实波动幅度", category: "SUB", enabled: false, period: 14, color: "#fb7185" }
];

function format(value?: string | number | null, digits = 3): string {
  if (value === undefined || value === null || value === "" || Number.isNaN(Number(value))) return "—";
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits
  }).format(Number(value));
}

function formatCompact(value: number): string {
  const absolute = Math.abs(value);
  if (absolute >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (absolute >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  if (absolute >= 10) return value.toFixed(1);
  return value.toFixed(3);
}

interface CumulativeBookLevel extends OrderBookLevel {
  cumulative: number;
}

function accumulateBook(levels: OrderBookLevel[]): CumulativeBookLevel[] {
  let cumulative = 0;
  return levels.map((level) => {
    cumulative += Number(level.quantity);
    return { ...level, cumulative };
  });
}

function formatTime(value?: string | null, withDate = false): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    month: withDate ? "2-digit" : undefined,
    day: withDate ? "2-digit" : undefined,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).format(new Date(value));
}

function formatFullDateTime(value?: string | null): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).format(new Date(value));
}

function orderPrice(order: ManualPaperOrder): number | null {
  const value = order.order_type === "LIMIT" ? order.price : order.trigger_price;
  return value ? Number(value) : null;
}

function emptyToNull(value: string): string | null {
  const normalized = value.trim();
  return normalized === "" ? null : normalized;
}

function loadIndicators(): IndicatorConfig[] {
  try {
    const stored = window.localStorage.getItem("terminal-indicators-v1");
    if (!stored) return DEFAULT_INDICATORS;
    const parsed = JSON.parse(stored) as IndicatorConfig[];
    return DEFAULT_INDICATORS.map((fallback) => {
      const saved = parsed.find((item) => item.id === fallback.id);
      return saved ? { ...fallback, ...saved } : fallback;
    });
  } catch {
    return DEFAULT_INDICATORS;
  }
}

function aggregateKlines(klines: ClosedKline[], targetMinutes: number, baseMinutes: number): ClosedKline[] {
  if (klines.length === 0) return [];
  const bucketMs = targetMinutes * 60_000;
  const groups = new Map<number, ClosedKline[]>();
  for (const kline of klines) {
    const timestamp = new Date(kline.open_time).getTime();
    const bucket = Math.floor(timestamp / bucketMs) * bucketMs;
    const existing = groups.get(bucket) ?? [];
    existing.push(kline);
    groups.set(bucket, existing);
  }
  const requiredBars = Math.max(1, Math.round(targetMinutes / baseMinutes));
  return Array.from(groups.entries()).filter(([, items]) => items.length >= requiredBars).map(([bucket, items]) => {
    const first = items[0];
    const last = items.at(-1) ?? first;
    return {
      ...first,
      interval: targetMinutes < 60 ? `${targetMinutes}m` : `${targetMinutes / 60}h`,
      open_time: new Date(bucket).toISOString(),
      close_time: last.close_time,
      open: first.open,
      high: String(Math.max(...items.map((item) => Number(item.high)))),
      low: String(Math.min(...items.map((item) => Number(item.low)))),
      close: last.close,
      volume: String(items.reduce((sum, item) => sum + Number(item.volume), 0)),
      trade_count: items.reduce((sum, item) => sum + item.trade_count, 0)
    };
  });
}

function sma(values: number[], period: number): (number | null)[] {
  return values.map((_, index) => {
    if (index + 1 < period) return null;
    const window = values.slice(index + 1 - period, index + 1);
    return window.reduce((sum, value) => sum + value, 0) / period;
  });
}

function ema(values: number[], period: number): (number | null)[] {
  if (values.length === 0) return [];
  const multiplier = 2 / (period + 1);
  let previous = values[0];
  return values.map((value, index) => {
    previous = index === 0 ? value : value * multiplier + previous * (1 - multiplier);
    return index + 1 < Math.min(period, values.length) ? null : previous;
  });
}

function emaNullable(values: (number | null)[], period: number): (number | null)[] {
  const multiplier = 2 / (period + 1);
  let previous: number | null = null;
  let samples = 0;
  return values.map((value) => {
    if (value === null) return null;
    samples += 1;
    previous = previous === null ? value : value * multiplier + previous * (1 - multiplier);
    return samples < period ? null : previous;
  });
}

function bollinger(values: number[], period: number): { upper: (number | null)[]; middle: (number | null)[]; lower: (number | null)[] } {
  const middle = sma(values, period);
  const upper = values.map((_, index) => {
    if (index + 1 < period || middle[index] === null) return null;
    const window = values.slice(index + 1 - period, index + 1);
    const mean = middle[index] as number;
    const deviation = Math.sqrt(window.reduce((sum, value) => sum + (value - mean) ** 2, 0) / period);
    return mean + deviation * 2;
  });
  const lower = upper.map((value, index) => value === null ? null : 2 * (middle[index] as number) - value);
  return { upper, middle, lower };
}

function rsi(values: number[], period: number): (number | null)[] {
  return values.map((_, index) => {
    if (index < period) return null;
    let gains = 0;
    let losses = 0;
    for (let cursor = index + 1 - period; cursor <= index; cursor += 1) {
      const change = values[cursor] - values[cursor - 1];
      if (change >= 0) gains += change;
      else losses -= change;
    }
    if (losses === 0) return 100;
    return 100 - 100 / (1 + gains / losses);
  });
}

function atr(klines: ClosedKline[], period: number): (number | null)[] {
  const ranges = klines.map((item, index) => {
    const high = Number(item.high);
    const low = Number(item.low);
    if (index === 0) return high - low;
    const previousClose = Number(klines[index - 1].close);
    return Math.max(high - low, Math.abs(high - previousClose), Math.abs(low - previousClose));
  });
  return sma(ranges, period);
}

function linePoints(values: (number | null)[], x: (index: number) => number, y: (value: number) => number): string {
  return values.map((value, index) => value === null ? null : `${x(index).toFixed(2)},${y(value).toFixed(2)}`).filter(Boolean).join(" ");
}

function toggleIndicator(indicators: IndicatorConfig[], id: IndicatorId): IndicatorConfig[] {
  const oscillatorIds: IndicatorId[] = ["MACD", "RSI", "ATR"];
  const target = indicators.find((item) => item.id === id);
  const enabling = !target?.enabled;
  return indicators.map((item) => {
    if (enabling && oscillatorIds.includes(id) && oscillatorIds.includes(item.id) && item.id !== id) return { ...item, enabled: false };
    return item.id === id ? { ...item, enabled: enabling } : item;
  });
}

function PriceLine({
  level,
  low,
  high,
  paneRatio,
  containerRef
}: {
  level: PriceLevel;
  low: number;
  high: number;
  paneRatio: number;
  containerRef: RefObject<HTMLDivElement | null>;
}) {
  const [draft, setDraft] = useState(level.price);
  const [isDragging, setIsDragging] = useState(false);
  const dragging = useRef(false);

  useEffect(() => setDraft(level.price), [level.price]);

  function priceFromPointer(event: ReactPointerEvent<HTMLButtonElement>): number {
    const bounds = containerRef.current?.getBoundingClientRect();
    if (!bounds) return draft;
    const paneHeight = bounds.height * paneRatio;
    const ratio = Math.min(1, Math.max(0, (event.clientY - bounds.top) / paneHeight));
    return high - ratio * (high - low);
  }

  function finishDrag(event: ReactPointerEvent<HTMLButtonElement>) {
    if (!dragging.current) return;
    dragging.current = false;
    setIsDragging(false);
    event.currentTarget.releasePointerCapture(event.pointerId);
    const finalPrice = priceFromPointer(event);
    setDraft(level.price);
    level.onRequestCommit?.(finalPrice);
  }

  function cancelDrag(event: ReactPointerEvent<HTMLButtonElement>) {
    if (!dragging.current) return;
    dragging.current = false;
    setIsDragging(false);
    setDraft(level.price);
    event.currentTarget.releasePointerCapture(event.pointerId);
  }

  const rawTop = ((high - draft) / (high - low || 1)) * paneRatio * 100;
  const top = Math.min(paneRatio * 100 - 1.5, Math.max(1.5, rawTop));
  return (
    <button
      type="button"
      className={`price-level level-${level.tone} ${level.draggable ? "is-draggable" : ""} ${isDragging ? "is-dragging" : ""}`}
      style={{ top: `${top}%` }}
      onPointerDown={(event) => {
        if (!level.draggable) return;
        dragging.current = true;
        setIsDragging(true);
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (dragging.current) setDraft(priceFromPointer(event));
      }}
      onPointerUp={finishDrag}
      onPointerCancel={cancelDrag}
      aria-label={`${level.label} ${format(draft)}`}
    >
      <span><i />{level.label}</span><b>{format(draft)}</b>{level.draggable && <em aria-hidden="true">⠿</em>}{isDragging && <small>松开后确认</small>}
    </button>
  );
}

function ProfessionalChart({
  klines,
  liveCandle,
  levels,
  indicators,
  chartStyle
}: {
  klines: ClosedKline[];
  liveCandle?: ClosedKline | null;
  levels: PriceLevel[];
  indicators: IndicatorConfig[];
  chartStyle: ChartStyle;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const panRef = useRef<{ clientX: number; offset: number } | null>(null);
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const [hoverY, setHoverY] = useState<number | null>(null);
  const [visibleBars, setVisibleBars] = useState(160);
  const [offsetFromEnd, setOffsetFromEnd] = useState(0);
  const [containerWidth, setContainerWidth] = useState(1000);
  const maximumVisibleBars = Math.min(240, Math.max(60, Math.floor(containerWidth / 4)));
  const chart = useMemo(() => {
    const displayKlines = liveCandle ? [...klines, liveCandle] : klines;
    const count = Math.min(visibleBars, maximumVisibleBars, displayKlines.length);
    const end = Math.max(0, displayKlines.length - Math.min(offsetFromEnd, Math.max(0, displayKlines.length - count)));
    const start = Math.max(0, end - count);
    const candles = displayKlines.slice(start, end);
    const fullCloses = klines.map((item) => Number(item.close));
    const maConfig = indicators.find((item) => item.id === "MA");
    const emaConfig = indicators.find((item) => item.id === "EMA");
    const bollConfig = indicators.find((item) => item.id === "BOLL");
    const rsiConfig = indicators.find((item) => item.id === "RSI");
    const atrConfig = indicators.find((item) => item.id === "ATR");
    const liveTail: null[] = liveCandle ? [null] : [];
    const fullMa = [...sma(fullCloses, maConfig?.period ?? 7), ...liveTail];
    const fullEma = [...ema(fullCloses, emaConfig?.period ?? 20), ...liveTail];
    const fullBoll = bollinger(fullCloses, bollConfig?.period ?? 20);
    const fullBollWithLive = { upper: [...fullBoll.upper, ...liveTail], middle: [...fullBoll.middle, ...liveTail], lower: [...fullBoll.lower, ...liveTail] };
    const fullRsi = [...rsi(fullCloses, rsiConfig?.period ?? 14), ...liveTail];
    const fullAtr = [...atr(klines, atrConfig?.period ?? 14), ...liveTail];
    const fast = ema(fullCloses, 12);
    const slow = ema(fullCloses, 26);
    const closedMacd = fullCloses.map((_, index) => fast[index] === null || slow[index] === null ? null : (fast[index] as number) - (slow[index] as number));
    const fullMacd = [...closedMacd, ...liveTail];
    const fullMacdSignal = [...emaNullable(closedMacd, 9), ...liveTail];
    const fullMacdHistogram = fullMacd.map((value, index) => value === null || fullMacdSignal[index] === null ? null : (value - (fullMacdSignal[index] as number)) * 2);
    const closes = [...fullCloses, ...(liveCandle ? [Number(liveCandle.close)] : [])].slice(start, end);
    const maValues = fullMa.slice(start, end);
    const emaValues = fullEma.slice(start, end);
    const bollValues = { upper: fullBollWithLive.upper.slice(start, end), middle: fullBollWithLive.middle.slice(start, end), lower: fullBollWithLive.lower.slice(start, end) };
    const rsiValues = fullRsi.slice(start, end);
    const atrValues = fullAtr.slice(start, end);
    const macdValues = fullMacd.slice(start, end);
    const macdSignalValues = fullMacdSignal.slice(start, end);
    const macdHistogramValues = fullMacdHistogram.slice(start, end);
    const priceValues = candles.flatMap((item) => [Number(item.high), Number(item.low)]);
    if (maConfig?.enabled) priceValues.push(...maValues.filter((value): value is number => value !== null));
    if (emaConfig?.enabled) priceValues.push(...emaValues.filter((value): value is number => value !== null));
    if (bollConfig?.enabled) priceValues.push(...bollValues.upper.filter((value): value is number => value !== null), ...bollValues.lower.filter((value): value is number => value !== null));
    const rawLow = Math.min(...priceValues);
    const rawHigh = Math.max(...priceValues);
    const padding = (rawHigh - rawLow || rawHigh * 0.01 || 1) * 0.08;
    return { candles, closes, low: rawLow - padding, high: rawHigh + padding, maValues, emaValues, bollValues, rsiValues, atrValues, macdValues, macdSignalValues, macdHistogramValues };
  }, [indicators, klines, liveCandle, maximumVisibleBars, offsetFromEnd, visibleBars]);

  const displayKlineCount = klines.length + (liveCandle ? 1 : 0);
  const actualVisibleBars = Math.min(visibleBars, maximumVisibleBars, displayKlineCount);
  const visibleClosedBars = chart.candles.filter((candle) => candle.source !== "LIVE_PREVIEW").length;
  const maxOffset = Math.max(0, displayKlineCount - actualVisibleBars);

  useEffect(() => {
    const node = containerRef.current;
    if (!node) return undefined;
    const updateWidth = () => setContainerWidth(node.getBoundingClientRect().width);
    updateWidth();
    const observer = new ResizeObserver(updateWidth);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    setVisibleBars((current) => Math.min(current, maximumVisibleBars));
    setOffsetFromEnd((current) => Math.min(current, maxOffset));
    setHoverIndex(null);
    setHoverY(null);
  }, [maxOffset, maximumVisibleBars, visibleBars]);

  function zoom(next: number) {
    const maximum = Math.min(maximumVisibleBars, Math.max(30, displayKlineCount));
    const normalized = Math.min(maximum, Math.max(Math.min(30, displayKlineCount), next));
    setVisibleBars(normalized);
    setOffsetFromEnd((current) => Math.min(current, Math.max(0, displayKlineCount - normalized)));
  }

  if (chart.candles.length === 0) return <div className="terminal-chart-empty">等待已收盘 K 线</div>;

  const width = 1000;
  const activeSub = indicators.find((item) => item.enabled && ["MACD", "RSI", "ATR"].includes(item.id));
  const height = activeSub ? 560 : 520;
  const mainHeight = activeSub ? 330 : 360;
  const volumeTop = activeSub ? 350 : 382;
  const volumeHeight = activeSub ? 58 : 72;
  const oscillatorTop = 446;
  const oscillatorHeight = 98;
  const paneRatio = mainHeight / height;
  const rightPaddingBars = offsetFromEnd === 0 ? Math.min(8, Math.max(4, Math.round(chart.candles.length * 0.04))) : 0;
  const candleWidth = width / (chart.candles.length + rightPaddingBars);
  const plotWidth = candleWidth * chart.candles.length;
  const x = (index: number) => index * candleWidth + candleWidth / 2;
  const y = (value: number) => ((chart.high - value) / (chart.high - chart.low)) * mainHeight;
  const maxVolume = Math.max(...chart.candles.map((item) => Number(item.volume)), 1);
  const hovered = chart.candles[hoverIndex ?? chart.candles.length - 1];
  const oscillator = activeSub?.id === "MACD" ? chart.macdValues : activeSub?.id === "RSI" ? chart.rsiValues : chart.atrValues;
  const oscillatorNumbers = (activeSub?.id === "MACD" ? [...chart.macdValues, ...chart.macdSignalValues, ...chart.macdHistogramValues] : oscillator).filter((value): value is number => value !== null);
  const oscillatorLow = activeSub?.id === "RSI" ? 0 : Math.min(...oscillatorNumbers, 0);
  const oscillatorHigh = activeSub?.id === "RSI" ? 100 : Math.max(...oscillatorNumbers, 1);
  const oscillatorY = (value: number) => oscillatorTop + oscillatorHeight - ((value - oscillatorLow) / (oscillatorHigh - oscillatorLow || 1)) * oscillatorHeight;
  const lastPrice = chart.closes.at(-1) ?? 0;
  const hoveredIsLive = hovered?.source === "LIVE_PREVIEW";
  const hoveredIndex = hoverIndex ?? chart.candles.length - 1;
  const indicatorValueIndex = hoveredIsLive ? Math.max(0, hoveredIndex - 1) : hoveredIndex;
  const hoveredOpen = Number(hovered?.open ?? 0);
  const hoveredClose = Number(hovered?.close ?? 0);
  const hoveredChangePct = hoveredOpen === 0 ? 0 : ((hoveredClose - hoveredOpen) / hoveredOpen) * 100;
  const hoveredAmplitudePct = hoveredOpen === 0 ? 0 : ((Number(hovered?.high ?? 0) - Number(hovered?.low ?? 0)) / hoveredOpen) * 100;
  const hoverPrice = hoverY === null ? null : chart.high - (hoverY / mainHeight) * (chart.high - chart.low);
  const hoverPriceDeltaPct = hoverPrice === null || lastPrice === 0 ? null : ((hoverPrice - lastPrice) / lastPrice) * 100;
  const priceTicks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => ({ ratio, value: chart.high - (chart.high - chart.low) * ratio }));
  const timeTickIndexes = Array.from(new Set([0, 1 / 6, 2 / 6, 3 / 6, 4 / 6, 5 / 6, 1].map((ratio) => Math.min(chart.candles.length - 1, Math.round((chart.candles.length - 1) * ratio)))));
  const levelTop = (price: number) => Math.min(paneRatio * 100, Math.max(0, (y(price) / height) * 100));
  const zoneBetween = (first?: PriceLevel, second?: PriceLevel) => {
    if (!first || !second || first.price === second.price) return null;
    const firstTop = levelTop(first.price);
    const secondTop = levelTop(second.price);
    return { top: `${Math.min(firstTop, secondTop)}%`, height: `${Math.abs(firstTop - secondTop)}%` };
  };
  const entryLevel = levels.find((level) => level.tone === "entry");
  const rewardZone = zoneBetween(entryLevel, levels.find((level) => level.tone === "take"));
  const riskZone = zoneBetween(entryLevel, levels.find((level) => level.tone === "stop"));
  const livePrice = Number(liveCandle?.close ?? lastPrice);
  const livePriceDirection = livePrice >= Number(liveCandle?.open ?? livePrice) ? "up" : "down";
  const oscillatorTicks = activeSub?.id === "RSI"
    ? [70, 50, 30]
    : [oscillatorHigh, (oscillatorHigh + oscillatorLow) / 2, oscillatorLow];
  const indicatorLegend = indicators.flatMap((indicator) => {
    if (!indicator.enabled) return [];
    if (indicator.id === "MA") return [{ key: "MA", label: `MA(${indicator.period})`, value: chart.maValues[indicatorValueIndex], color: indicator.color }];
    if (indicator.id === "EMA") return [{ key: "EMA", label: `EMA(${indicator.period})`, value: chart.emaValues[indicatorValueIndex], color: indicator.color }];
    if (indicator.id === "BOLL") return [
      { key: "BOLL-UP", label: "BOLL U", value: chart.bollValues.upper[indicatorValueIndex], color: indicator.color },
      { key: "BOLL-MID", label: "M", value: chart.bollValues.middle[indicatorValueIndex], color: indicator.color },
      { key: "BOLL-LOW", label: "L", value: chart.bollValues.lower[indicatorValueIndex], color: indicator.color }
    ];
    return [];
  });

  return (
    <div
      className={`professional-chart ${activeSub ? "has-sub-pane" : ""} ${panRef.current ? "is-panning" : ""}`}
      ref={containerRef}
      onWheel={(event) => {
        event.preventDefault();
        const step = Math.max(8, Math.round(visibleBars * 0.12));
        zoom(visibleBars + (event.deltaY > 0 ? step : -step));
      }}
    >
      <div className="chart-ohlc"><span>{formatFullDateTime(hovered?.close_time)}{hoveredIsLive && <i>形成中</i>}</span><span>开 <b>{format(hovered?.open)}</b></span><span>高 <b className="positive">{format(hovered?.high)}</b></span><span>低 <b className="negative">{format(hovered?.low)}</b></span><span>收 <b>{format(hovered?.close)}</b></span><span className={hoveredChangePct >= 0 ? "positive" : "negative"}>涨跌幅 <b>{hoveredChangePct >= 0 ? "+" : ""}{hoveredChangePct.toFixed(2)}%</b></span><span>振幅 <b>{hoveredAmplitudePct.toFixed(2)}%</b></span></div>
      {indicatorLegend.length > 0 && <div className="chart-indicator-legend">{indicatorLegend.map((item) => <span key={item.key} style={{ color: item.color }}>{item.label} <b>{format(item.value)}</b></span>)}</div>}
      <div className="chart-viewport-controls"><span>{offsetFromEnd > 0 ? `历史视图 · 距最新 ${offsetFromEnd} 根` : `${visibleClosedBars}/${klines.length} 已收盘${liveCandle ? " + 1 实时" : ""}`} · 左右拖动</span><button aria-label="放大K线" disabled={actualVisibleBars <= Math.min(30, displayKlineCount)} onClick={() => zoom(visibleBars - Math.max(8, Math.round(visibleBars * 0.15)))}>＋</button><button aria-label="缩小K线" disabled={actualVisibleBars >= Math.min(maximumVisibleBars, displayKlineCount)} onClick={() => zoom(visibleBars + Math.max(8, Math.round(visibleBars * 0.15)))}>－</button><button aria-label="恢复最新视图" onClick={() => { setVisibleBars(Math.min(140, maximumVisibleBars)); setOffsetFromEnd(0); }}>最新</button></div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="SOLUSDT 专业K线图，可左右拖动查看历史"
        onPointerDown={(event) => {
          panRef.current = { clientX: event.clientX, offset: offsetFromEnd };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const bounds = event.currentTarget.getBoundingClientRect();
          if (panRef.current) {
            const movedBars = Math.round(((event.clientX - panRef.current.clientX) / bounds.width) * actualVisibleBars);
            setOffsetFromEnd(Math.min(maxOffset, Math.max(0, panRef.current.offset + movedBars)));
          }
          const chartX = Math.min(plotWidth, Math.max(0, ((event.clientX - bounds.left) / bounds.width) * width));
          setHoverIndex(Math.min(chart.candles.length - 1, Math.floor(chartX / candleWidth)));
          setHoverY(Math.min(mainHeight, Math.max(0, ((event.clientY - bounds.top) / bounds.height) * height)));
        }}
        onPointerUp={(event) => { panRef.current = null; event.currentTarget.releasePointerCapture(event.pointerId); }}
        onPointerCancel={(event) => { panRef.current = null; event.currentTarget.releasePointerCapture(event.pointerId); }}
        onPointerLeave={() => { if (!panRef.current) { setHoverIndex(null); setHoverY(null); } }}
        onDoubleClick={() => { setVisibleBars(160); setOffsetFromEnd(0); }}
      >
        {[0, 0.25, 0.5, 0.75, 1].map((ratio) => <line key={`h-${ratio}`} x1="0" y1={mainHeight * ratio} x2={width} y2={mainHeight * ratio} className="terminal-grid" />)}
        {[0.2, 0.4, 0.6, 0.8].map((ratio) => <line key={`v-${ratio}`} x1={width * ratio} y1="0" x2={width * ratio} y2={height} className="terminal-grid vertical" />)}
        {chartStyle === "CANDLES" ? chart.candles.map((candle, index) => {
          const open = Number(candle.open);
          const close = Number(candle.close);
          const rising = close >= open;
          const center = x(index);
          const bodyTop = y(Math.max(open, close));
          const bodyHeight = Math.max(1.5, Math.abs(y(open) - y(close)));
          return <g className={`${rising ? "candle-up" : "candle-down"} ${candle.source === "LIVE_PREVIEW" ? "candle-live" : ""}`} key={candle.open_time}><line x1={center} y1={y(Number(candle.high))} x2={center} y2={y(Number(candle.low))} /><rect x={center - candleWidth * 0.31} y={bodyTop} width={Math.max(1.5, candleWidth * 0.62)} height={bodyHeight} /></g>;
        }) : <polyline points={linePoints(chart.closes, x, y)} className="chart-close-line" />}
        {indicators.find((item) => item.id === "MA")?.enabled && <polyline points={linePoints(chart.maValues, x, y)} className="indicator-line ma-line" style={{ stroke: indicators.find((item) => item.id === "MA")?.color }} />}
        {indicators.find((item) => item.id === "EMA")?.enabled && <polyline points={linePoints(chart.emaValues, x, y)} className="indicator-line ema-line" style={{ stroke: indicators.find((item) => item.id === "EMA")?.color }} />}
        {indicators.find((item) => item.id === "BOLL")?.enabled && <><polyline points={linePoints(chart.bollValues.upper, x, y)} className="indicator-line boll-line" style={{ stroke: indicators.find((item) => item.id === "BOLL")?.color }} /><polyline points={linePoints(chart.bollValues.middle, x, y)} className="indicator-line boll-mid-line" style={{ stroke: indicators.find((item) => item.id === "BOLL")?.color }} /><polyline points={linePoints(chart.bollValues.lower, x, y)} className="indicator-line boll-line" style={{ stroke: indicators.find((item) => item.id === "BOLL")?.color }} /></>}
        {indicators.find((item) => item.id === "VOL")?.enabled && chart.candles.map((candle, index) => {
          const rising = Number(candle.close) >= Number(candle.open);
          const barHeight = Math.max(1, (Number(candle.volume) / maxVolume) * volumeHeight);
          return <rect key={`vol-${candle.open_time}`} x={x(index) - candleWidth * 0.31} y={volumeTop + volumeHeight - barHeight} width={Math.max(1.5, candleWidth * 0.62)} height={barHeight} className={rising ? "volume-up" : "volume-down"} />;
        })}
        {indicators.find((item) => item.id === "VOL")?.enabled && [1, 0.5, 0].map((ratio) => <g key={`volume-scale-${ratio}`} className="pane-scale"><line x1="944" y1={volumeTop + volumeHeight * (1 - ratio)} x2="952" y2={volumeTop + volumeHeight * (1 - ratio)} /><text x="940" y={volumeTop + volumeHeight * (1 - ratio) + 3} textAnchor="end">{formatCompact(maxVolume * ratio)}</text></g>)}
        {activeSub && <><line x1="0" y1={oscillatorTop - 16} x2={width} y2={oscillatorTop - 16} className="pane-separator" />
          {activeSub.id === "MACD" && <>
            <line x1="0" y1={oscillatorY(0)} x2={width} y2={oscillatorY(0)} className="oscillator-guide" />
            {chart.macdHistogramValues.map((value, index) => value === null ? null : <rect key={`macd-${chart.candles[index]?.open_time}`} x={x(index) - candleWidth * 0.28} y={Math.min(oscillatorY(0), oscillatorY(value))} width={Math.max(1.2, candleWidth * 0.56)} height={Math.max(1, Math.abs(oscillatorY(value) - oscillatorY(0)))} className={value >= 0 ? "macd-positive" : "macd-negative"} />)}
            <polyline points={linePoints(chart.macdSignalValues, x, oscillatorY)} className="oscillator-line macd-signal" />
          </>}
          {activeSub.id === "RSI" && <><line x1="0" y1={oscillatorY(70)} x2={width} y2={oscillatorY(70)} className="oscillator-guide" /><line x1="0" y1={oscillatorY(30)} x2={width} y2={oscillatorY(30)} className="oscillator-guide" /></>}
          <polyline points={linePoints(oscillator, x, oscillatorY)} className={`oscillator-line oscillator-${activeSub.id.toLowerCase()}`} style={{ stroke: activeSub.color }} />
          <text x="8" y={oscillatorTop + 12} className="oscillator-title">{activeSub.id === "MACD" ? "MACD 12, 26, 9 · DIF / DEA / HIST" : `${activeSub.label} ${activeSub.period}`}</text>
          {oscillatorTicks.map((value, index) => <g key={`oscillator-scale-${index}`} className="pane-scale"><line x1="944" y1={oscillatorY(value)} x2="952" y2={oscillatorY(value)} /><text x="940" y={oscillatorY(value) + 3} textAnchor="end">{formatCompact(value)}</text></g>)}
        </>}
        {hoverIndex !== null && <line x1={x(hoverIndex)} y1="0" x2={x(hoverIndex)} y2={height} className="chart-crosshair" />}
        {hoverY !== null && <line x1="0" y1={hoverY} x2={width} y2={hoverY} className="chart-crosshair" />}
      </svg>
      {rewardZone && <div className="chart-risk-zone reward" style={rewardZone}><span>目标区</span></div>}
      {riskZone && <div className="chart-risk-zone risk" style={riskZone}><span>风险区</span></div>}
      {liveCandle && offsetFromEnd === 0 && <div className={`live-price-track ${livePriceDirection}`} style={{ top: `${levelTop(livePrice)}%` }}><i /><span>LIVE</span></div>}
      {levels.map((level) => <PriceLine key={level.id} level={level} low={chart.low} high={chart.high} paneRatio={paneRatio} containerRef={containerRef} />)}
      <div className="terminal-price-axis">{priceTicks.map((tick) => <span key={tick.ratio} style={{ top: `${tick.ratio * paneRatio * 100}%` }}>{format(tick.value)}</span>)}<b className={Number(liveCandle?.close ?? lastPrice) >= Number(liveCandle?.open ?? lastPrice) ? "up" : "down"} style={{ top: `${(y(lastPrice) / height) * 100}%` }}>{format(lastPrice)}</b></div>
      {hoverPrice !== null && hoverIndex !== null && <><span className="chart-crosshair-price" style={{ top: `${(hoverY! / height) * 100}%` }}><b>{format(hoverPrice)}</b><small className={(hoverPriceDeltaPct ?? 0) >= 0 ? "positive" : "negative"}>{(hoverPriceDeltaPct ?? 0) >= 0 ? "+" : ""}{(hoverPriceDeltaPct ?? 0).toFixed(2)}%</small></span><span className="chart-crosshair-time" style={{ left: `${Math.min(96, (x(hoverIndex) / width) * 100)}%` }}>{formatTime(hovered?.open_time, true)}</span></>}
      <div className="chart-time-axis">{timeTickIndexes.map((index) => <span key={chart.candles[index]?.open_time} style={{ left: `${(index / Math.max(1, chart.candles.length - 1)) * 100}%` }}>{formatTime(chart.candles[index]?.open_time, true)}</span>)}</div>
    </div>
  );
}

function IndicatorManager({ indicators, onChange, onClose }: { indicators: IndicatorConfig[]; onChange: (next: IndicatorConfig[]) => void; onClose: () => void }) {
  const [category, setCategory] = useState<"ALL" | "MAIN" | "SUB">("ALL");
  const [search, setSearch] = useState("");
  const filtered = indicators.filter((item) => (category === "ALL" || item.category === category) && `${item.label}${item.description}`.toLowerCase().includes(search.toLowerCase()));
  function update(id: IndicatorId, patch: Partial<IndicatorConfig>) {
    if (patch.enabled !== undefined && Object.keys(patch).length === 1) {
      onChange(toggleIndicator(indicators, id));
      return;
    }
    onChange(indicators.map((item) => item.id === id ? { ...item, ...patch } : item));
  }
  return <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><section className="indicator-dialog" role="dialog" aria-modal="true" aria-label="指标管理器"><header><div><span className="eyebrow">CHART TOOLS</span><h2>指标管理器</h2></div><button onClick={onClose} aria-label="关闭">×</button></header><div className="indicator-toolbar"><div>{(["ALL", "MAIN", "SUB"] as const).map((value) => <button key={value} className={category === value ? "active" : ""} onClick={() => setCategory(value)}>{value === "ALL" ? "全部" : value === "MAIN" ? "主图" : "副图"}</button>)}</div><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索 MA、MACD、ATR…" /></div><div className="indicator-list-editor">{filtered.map((item) => <article key={item.id} className={item.enabled ? "enabled" : ""}><button className="indicator-toggle" onClick={() => update(item.id, { enabled: !item.enabled })}><i>{item.enabled ? "✓" : "+"}</i><span><b>{item.label}</b><small>{item.description}</small></span></button><label><span>{item.id === "MACD" ? "参数" : "周期"}</span>{item.id === "MACD" ? <output>12 / 26 / 9</output> : <input type="number" min="2" max="300" value={item.period} onChange={(event) => update(item.id, { period: Math.max(2, Number(event.target.value) || 2) })} />}</label><label><span>颜色</span><input type="color" value={item.color} onChange={(event) => update(item.id, { color: event.target.value })} /></label></article>)}</div><footer><button onClick={() => onChange(DEFAULT_INDICATORS)}>恢复默认</button><span>参数保存在本机；MACD / RSI / ATR 当前单选显示</span><button className="primary" onClick={onClose}>应用并关闭</button></footer></section></div>;
}

function ConfirmationDialog({ confirmation, busy, onClose, onConfirm }: { confirmation: Confirmation; busy: boolean; onClose: () => void; onConfirm: () => void }) {
  return <div className="modal-backdrop"><section className="confirmation-dialog" role="alertdialog" aria-modal="true"><header><i className={confirmation.tone}>!</i><div><span className="eyebrow">PAPER ORDER CONFIRMATION</span><h2>{confirmation.title}</h2></div></header><p>{confirmation.description}</p><div className="confirmation-details">{confirmation.details.map((item) => <div key={item.label}><span>{item.label}</span><b>{item.value}</b></div>)}</div><small>这是本地模拟操作，不会向交易所提交真实订单。</small><footer><button disabled={busy} onClick={onClose}>返回修改</button><button disabled={busy} className={confirmation.tone} onClick={onConfirm}>{busy ? "处理中…" : confirmation.confirmLabel}</button></footer></section></div>;
}

export default function ManualTerminal({ terminal, minuteKlines, hourlyKlines, price, microstructure, decision, proposal, onChanged, onError }: ManualTerminalProps) {
  const current = terminal.mark_price ?? price?.mark_price ?? price?.last_price ?? "0";
  const [capital, setCapital] = useState(terminal.account.initial_equity);
  const [side, setSide] = useState<"LONG" | "SHORT">("LONG");
  const [orderType, setOrderType] = useState<ManualOrderType>("MARKET");
  const [quantityMode, setQuantityMode] = useState<QuantityMode>("SOL");
  const [quantityInput, setQuantityInput] = useState("1");
  const [leverage, setLeverage] = useState(() => {
    const saved = Number(window.localStorage.getItem("terminal-leverage-v1"));
    return Number.isInteger(saved) && saved >= 1 && saved <= 3 ? saved : 2;
  });
  const [orderValue, setOrderValue] = useState(current);
  const [takeProfit, setTakeProfit] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [positionTake, setPositionTake] = useState(terminal.position?.take_profit ?? "");
  const [positionStop, setPositionStop] = useState(terminal.position?.stop_loss ?? "");
  const [busy, setBusy] = useState<string | null>(null);
  const [timeframe, setTimeframe] = useState<Timeframe>(() => (window.localStorage.getItem("terminal-timeframe-v2") as Timeframe | null) ?? "1m");
  const [chartStyle, setChartStyle] = useState<ChartStyle>("CANDLES");
  const [indicators, setIndicators] = useState<IndicatorConfig[]>(loadIndicators);
  const [indicatorOpen, setIndicatorOpen] = useState(false);
  const [microTab, setMicroTab] = useState<"BOOK" | "TRADES">("BOOK");
  const [bottomTab, setBottomTab] = useState<BottomTab>("positions");
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [appliedRecommendationSignal, setAppliedRecommendationSignal] = useState<string | null>(null);
  const [liveCandle, setLiveCandle] = useState<ClosedKline | null>(null);
  const previousPriceRef = useRef<number | null>(null);
  const currentPrice = Number(price?.last_price ?? current);
  const previousPrice = previousPriceRef.current;
  const priceDirection = previousPrice === null || currentPrice === previousPrice ? "flat" : currentPrice > previousPrice ? "up" : "down";

  useEffect(() => { if (orderType !== "MARKET") setOrderValue(current); }, [current, orderType]);
  useEffect(() => { setPositionTake(terminal.position?.take_profit ?? ""); setPositionStop(terminal.position?.stop_loss ?? ""); }, [terminal.position?.position_id, terminal.position?.take_profit, terminal.position?.stop_loss]);
  useEffect(() => { window.localStorage.setItem("terminal-timeframe-v2", timeframe); }, [timeframe]);
  useEffect(() => { window.localStorage.setItem("terminal-indicators-v1", JSON.stringify(indicators)); }, [indicators]);
  useEffect(() => { window.localStorage.setItem("terminal-leverage-v1", String(leverage)); }, [leverage]);
  useEffect(() => { previousPriceRef.current = currentPrice; }, [currentPrice, price?.observed_at]);
  useEffect(() => { setAppliedRecommendationSignal(null); }, [decision?.signal_id]);

  async function act(name: string, action: () => Promise<unknown>) {
    setBusy(name);
    try { await action(); await onChanged(); }
    catch (cause) { onError(cause instanceof Error ? cause.message : "模拟交易操作失败"); throw cause; }
    finally { setBusy(null); }
  }

  const timeframeDefinition = TIMEFRAMES.find((item) => item.value === timeframe) ?? TIMEFRAMES[0];
  const chartKlines = useMemo(() => {
    const usesMinuteBase = timeframeDefinition.minutes < 60;
    return aggregateKlines(usesMinuteBase ? minuteKlines : hourlyKlines, timeframeDefinition.minutes, usesMinuteBase ? 1 : 60);
  }, [hourlyKlines, minuteKlines, timeframeDefinition.minutes]);
  const microReady = microstructure.state === "READY" && microstructure.source === price?.source;
  const bidRows = useMemo(() => accumulateBook(microstructure.bids), [microstructure.bids]);
  const askRows = useMemo(
    () => accumulateBook(microstructure.asks).reverse(),
    [microstructure.asks]
  );
  const maximumDepth = Math.max(
    1,
    ...bidRows.map((item) => item.cumulative),
    ...askRows.map((item) => item.cumulative)
  );
  useEffect(() => {
    if (!price || !Number.isFinite(currentPrice) || chartKlines.length === 0) {
      setLiveCandle(null);
      return;
    }
    const sourceTimestamp = new Date(price.source_time || price.observed_at).getTime();
    const bucketMs = timeframeDefinition.minutes * 60_000;
    const bucketStart = Math.floor(sourceTimestamp / bucketMs) * bucketMs;
    const openTime = new Date(bucketStart).toISOString();
    setLiveCandle((existing) => {
      const lastClosed = chartKlines.at(-1);
      const openingPrice = existing?.open_time === openTime ? Number(existing.open) : Number(lastClosed?.close ?? currentPrice);
      const existingHigh = existing?.open_time === openTime ? Number(existing.high) : openingPrice;
      const existingLow = existing?.open_time === openTime ? Number(existing.low) : openingPrice;
      return {
        source: "LIVE_PREVIEW",
        symbol: price.symbol,
        interval: timeframe,
        open_time: openTime,
        close_time: new Date(bucketStart + bucketMs - 1).toISOString(),
        open: String(openingPrice),
        high: String(Math.max(existingHigh, currentPrice)),
        low: String(Math.min(existingLow, currentPrice)),
        close: String(currentPrice),
        volume: "0",
        trade_count: 0
      };
    });
  }, [chartKlines, currentPrice, price, timeframe, timeframeDefinition.minutes]);
  const position = terminal.position;
  const mark = Number(current);
  const available = Number(terminal.available_balance);
  const recommendedOrder = (() => {
    if (!decision || !["LONG", "SHORT"].includes(decision.decision) || !decision.side || !decision.stop_price || !decision.estimated_entry) return null;
    if (decision.source !== terminal.source || new Date(decision.expires_at).getTime() <= Date.now()) return null;
    const entry = Number(decision.estimated_entry);
    const stop = Number(decision.stop_price);
    const riskPerUnit = Math.abs(entry - stop);
    if (![entry, stop, riskPerUnit].every(Number.isFinite) || entry <= 0 || riskPerUnit <= 0) return null;
    const recommendedLeverage = 2;
    const equity = Number(terminal.account.equity);
    const riskSizedQuantity = (equity * 0.0025) / riskPerUnit;
    const notionalCappedQuantity = (equity * 0.5) / entry;
    const marginCappedQuantity = (available * recommendedLeverage) / entry;
    const recommendedQuantity = Math.floor(Math.min(riskSizedQuantity, notionalCappedQuantity, marginCappedQuantity) * 1000) / 1000;
    if (!Number.isFinite(recommendedQuantity) || recommendedQuantity < 0.001) return null;
    const takeProfitPrice = decision.side === "LONG" ? entry + riskPerUnit * 2 : entry - riskPerUnit * 2;
    return { side: decision.side, entry, stop, takeProfit: takeProfitPrice, quantity: recommendedQuantity, leverage: recommendedLeverage, riskAmount: recommendedQuantity * riskPerUnit };
  })();
  const input = Number(quantityInput) || 0;
  const quantity = quantityMode === "SOL" ? input : quantityMode === "USDT" ? input / Math.max(mark, 1) : (available * (input / 100) * leverage) / Math.max(mark, 1);
  const notional = quantity * mark;
  const estimatedMargin = notional / leverage;
  const estimatedFee = notional * 0.0005;
  const plannedLoss = stopLoss ? Math.abs(mark - Number(stopLoss)) * quantity + estimatedFee : null;

  function applyStrategyRecommendation() {
    if (!recommendedOrder || position) return;
    setSide(recommendedOrder.side);
    setOrderType("MARKET");
    setQuantityMode("SOL");
    setQuantityInput(recommendedOrder.quantity.toFixed(3));
    setLeverage(recommendedOrder.leverage);
    setOrderValue(recommendedOrder.entry.toFixed(4));
    setTakeProfit(recommendedOrder.takeProfit.toFixed(4));
    setStopLoss(recommendedOrder.stop.toFixed(4));
    setAppliedRecommendationSignal(decision?.signal_id ?? null);
  }

  function requestPlaceOrder() {
    const payload: ManualOrderRequest = { side, order_type: orderType, quantity: quantity.toFixed(6), leverage, take_profit: emptyToNull(takeProfit), stop_loss: emptyToNull(stopLoss) };
    if (orderType === "LIMIT") payload.price = orderValue;
    if (orderType === "STOP_MARKET") payload.trigger_price = orderValue;
    const typeLabel = orderType === "MARKET" ? "市价" : orderType === "LIMIT" ? "限价" : "条件市价";
    setConfirmation({
      title: `确认模拟${side === "LONG" ? "做多" : "做空"}？`, description: `${typeLabel}订单将在自由模拟账户中提交。请再次核对数量、杠杆和保护价格。`, confirmLabel: `确认模拟${side === "LONG" ? "买入" : "卖出"}`, tone: side === "LONG" ? "long" : "short",
      details: [{ label: "订单类型", value: typeLabel }, { label: "数量", value: `${format(quantity, 4)} SOL` }, { label: orderType === "MARKET" ? "参考标记价" : orderType === "LIMIT" ? "委托价格" : "触发价格", value: orderType === "MARKET" ? format(mark) : format(orderValue) }, { label: "逐仓杠杆", value: `${leverage}×` }, { label: "预计保证金", value: `${format(estimatedMargin, 2)} USDT` }, { label: "止盈 / 止损", value: `${format(takeProfit)} / ${format(stopLoss)}` }],
      action: () => act("order", () => submitManualOrder(payload))
    });
  }

  function requestPriceChange(level: PriceLevel, next: number) {
    setConfirmation({ title: `确认修改${level.label}？`, description: "拖动价位只生成修改草稿，确认后才会写入模拟账本。", confirmLabel: "确认修改", tone: "warning", details: [{ label: "原价格", value: format(level.price) }, { label: "新价格", value: format(next) }, { label: "变化", value: `${next >= level.price ? "+" : ""}${format(next - level.price)}` }], action: async () => { await level.onRequestCommit?.(next); } });
  }

  const levels: PriceLevel[] = [];
  terminal.open_orders.forEach((order) => {
    const value = orderPrice(order);
    if (value === null) return;
    levels.push({ id: order.order_id, label: order.order_type === "LIMIT" ? `${order.side === "LONG" ? "买入" : "卖出"}限价` : "条件触发", price: value, tone: "order", draggable: true, onRequestCommit: (next) => act(`move-${order.order_id}`, () => moveManualOrder(order.order_id, next.toFixed(4))) });
  });
  if (position) {
    levels.push({ id: "entry", label: "持仓均价", price: Number(position.entry_price), tone: "entry", draggable: false });
    if (position.take_profit) levels.push({ id: "take-profit", label: "止盈", price: Number(position.take_profit), tone: "take", draggable: true, onRequestCommit: (next) => act("move-take", () => updateManualProtection(next.toFixed(4), position.stop_loss ?? null)) });
    if (position.stop_loss) levels.push({ id: "stop-loss", label: "止损", price: Number(position.stop_loss), tone: "stop", draggable: true, onRequestCommit: (next) => act("move-stop", () => updateManualProtection(position.take_profit ?? null, next.toFixed(4))) });
  }
  const chartLevels = levels.map((level) => level.draggable ? { ...level, onRequestCommit: (next: number) => requestPriceChange(level, next) } : level);

  async function confirmAction() {
    if (!confirmation) return;
    try { await confirmation.action(); setConfirmation(null); } catch { /* Shared error banner remains visible. */ }
  }
  const orderTypeLabel = (type: ManualOrderType) => ({ MARKET: "市价", LIMIT: "限价", STOP_MARKET: "条件市价" })[type];
  const quickIndicatorIds: IndicatorId[] = ["MA", "EMA", "BOLL", "VOL", "MACD", "RSI", "ATR"];

  return <section className="terminal-page terminal-v2">
    <div className="market-marquee" aria-label="自选行情"><span className="active"><b>SOLUSDT</b><i>{format(price?.last_price)}</i><em>PAPER</em></span><span><b>BTCUSDT</b><i>待接入</i></span><span><b>ETHUSDT</b><i>待接入</i></span><p><i className="live-dot" />{terminal.source} · {terminal.source === price?.source ? "同源数据已锁定" : "数据源不一致，撮合暂停"}</p></div>

    <header className="instrument-header"><div className="instrument-symbol"><span className="asset-mark">S</span><div><h1>SOL / USDT <small>永续</small></h1><p>USDT 本位 · 逐仓 · 自由模拟账户</p></div></div><div className={`instrument-price tick-${priceDirection}`}><strong key={price?.observed_at}>{format(price?.last_price)}</strong><span>标记价格 {format(current)}</span></div><dl><div><dt>指数价格</dt><dd>{format(price?.index_price)}</dd></div><div><dt>资金费率 / 下次结算</dt><dd>{price ? `${(Number(price.funding_rate) * 100).toFixed(4)}%` : "—"} · {formatTime(price?.next_funding_at)}</dd></div><div><dt>买一 / 卖一</dt><dd>{format(price?.bid_price)} / {format(price?.ask_price)}</dd></div><div><dt>价差</dt><dd>{price ? `${Number(price.spread_pct).toFixed(4)}%` : "—"}</dd></div></dl><div className="terminal-safety"><b>PAPER</b><span>REAL ORDER<br />DISABLED</span></div></header>

    <div className="terminal-workspace">
      <article className="chart-panel terminal-surface"><div className="chart-toolbar"><div className="chart-tabs"><button className="active">超级图表</button><button disabled>市场概览</button><button disabled>策略标记</button></div><div className="timeframe-row"><button className="disabled-timeframe" title="需要真实逐笔成交数据">分时</button><button className="disabled-timeframe" title="秒级行情未接入">1秒</button>{TIMEFRAMES.map((item) => <button key={item.value} className={timeframe === item.value ? "active" : ""} onClick={() => setTimeframe(item.value)}>{item.label}</button>)}<span /><button className="tool-button" onClick={() => setIndicatorOpen(true)}>指标 <b>{indicators.filter((item) => item.enabled).length}</b></button><button className="tool-button" onClick={() => setChartStyle(chartStyle === "CANDLES" ? "LINE" : "CANDLES")}>{chartStyle === "CANDLES" ? "蜡烛图" : "折线图"}</button><button className="tool-button" title="画线工具将在下一批接入" disabled>画线</button></div></div><div className="chart-source-line"><span><i className="live-chart-dot" />{timeframeDefinition.label} · 实时报价预览</span><div className="quick-indicators"><em>指标</em>{quickIndicatorIds.map((id) => { const indicator = indicators.find((item) => item.id === id); return <button key={id} className={indicator?.enabled ? "active" : ""} style={indicator?.enabled ? { color: indicator.color } : undefined} onClick={() => setIndicators((current) => toggleIndicator(current, id))}>{id}</button>; })}</div><small>指标仅使用已收盘K线 · {chartKlines.length} 根</small></div><ProfessionalChart key={timeframe} klines={chartKlines} liveCandle={liveCandle} levels={chartLevels} indicators={indicators} chartStyle={chartStyle} /></article>

      <aside className="microstructure-panel terminal-surface">
        <div className="micro-tabs">
          <button className={microTab === "BOOK" ? "active" : ""} onClick={() => setMicroTab("BOOK")}>订单簿</button>
          <button className={microTab === "TRADES" ? "active" : ""} onClick={() => setMicroTab("TRADES")}>最新成交</button>
        </div>
        {microTab === "BOOK" ? <>
          <div className="book-head"><span>价格(USDT)</span><span>数量({microstructure.quantity_unit === "CONTRACTS" ? "张" : "SOL"})</span><span>累计</span></div>
          {microReady ? <div className="book-ladder asks">{askRows.map((level) => <div className="book-ladder-row ask" key={`ask-${level.price}`} style={{ background: `linear-gradient(90deg, transparent ${100 - level.cumulative / maximumDepth * 100}%, rgba(242, 54, 69, .12) 0)` }}><span>{format(level.price)}</span><span>{formatCompact(Number(level.quantity))}</span><span>{formatCompact(level.cumulative)}</span></div>)}</div> : <div className="book-unavailable"><i>⌁</i><b>真实深度暂不可用</b><p>{microstructure.error ?? "等待同一行情源返回盘口数据"}</p></div>}
          <div className="mid-price"><strong key={price?.observed_at}>{format(price?.last_price)}</strong><span>标记 {format(current)}</span><small>价差 {price ? `${Number(price.spread_pct).toFixed(4)}%` : "—"}</small></div>
          {microReady && <div className="book-ladder bids">{bidRows.map((level) => <div className="book-ladder-row bid" key={`bid-${level.price}`} style={{ background: `linear-gradient(90deg, transparent ${100 - level.cumulative / maximumDepth * 100}%, rgba(34, 171, 148, .12) 0)` }}><span>{format(level.price)}</span><span>{formatCompact(Number(level.quantity))}</span><span>{formatCompact(level.cumulative)}</span></div>)}</div>}
          <div className="micro-source"><span>{microstructure.source_label}</span><small>{microReady ? `快照 ${formatTime(microstructure.source_time)}${microstructure.sequence_id ? ` · #${microstructure.sequence_id}` : ""}` : microstructure.state}</small></div>
        </> : microReady ? <div className="recent-trades"><div className="trades-head"><span>价格</span><span>数量</span><span>时间</span></div>{microstructure.recent_trades.map((trade) => <div className={`trade-row ${trade.taker_side.toLowerCase()}`} key={`${trade.trade_id}-${trade.traded_at}`}><span>{format(trade.price)}</span><span>{formatCompact(Number(trade.quantity))}</span><time>{formatTime(trade.traded_at)}</time></div>)}<div className="micro-source"><span>{microstructure.source_label}</span><small>方向为主动成交方</small></div></div> : <div className="trades-unavailable"><i>↕</i><b>真实成交暂不可用</b><p>{microstructure.error ?? "等待同一行情源返回最近成交"}</p></div>}
      </aside>

      <aside className="order-panel terminal-surface"><div className="account-strip"><span>可用 <b>{format(terminal.available_balance, 2)} USDT</b></span><span>净值 <b>{format(terminal.account.equity, 2)}</b></span><i>逐仓 {position?.leverage ?? leverage}×</i></div><section className={`strategy-prefill-card ${recommendedOrder && !position ? "ready" : "blocked"}`}><div><span>策略推荐</span><b>{recommendedOrder ? `${recommendedOrder.side === "LONG" ? "做多" : "做空"} · ${recommendedOrder.leverage}× · ${format(recommendedOrder.quantity)} SOL` : decision?.decision ?? "WAIT"}</b><small>{position ? "已有持仓，推荐参数暂不覆盖当前订单" : recommendedOrder ? `按自由账户0.25%风险计算 · 2R止盈 · 风险约 ${format(recommendedOrder.riskAmount, 2)} USDT` : proposal?.summary ?? "等待策略通过全部硬门槛"}</small></div><button type="button" disabled={!recommendedOrder || Boolean(position) || appliedRecommendationSignal === decision?.signal_id} onClick={applyStrategyRecommendation}>{appliedRecommendationSignal === decision?.signal_id ? "已填入" : recommendedOrder ? "填入下单" : "暂无建议"}</button></section><div className="ticket-tabs"><button className={side === "LONG" ? "long active" : ""} onClick={() => setSide("LONG")}>买入 / 做多</button><button className={side === "SHORT" ? "short active" : ""} onClick={() => setSide("SHORT")}>卖出 / 做空</button></div><div className="order-type-tabs">{(["MARKET", "LIMIT", "STOP_MARKET"] as ManualOrderType[]).map((type) => <button key={type} className={orderType === type ? "active" : ""} onClick={() => setOrderType(type)}>{orderTypeLabel(type)}</button>)}<button disabled title="撮合语义尚未实现">高级</button></div>{orderType !== "MARKET" && <label className="ticket-field"><span>{orderType === "LIMIT" ? "委托价格" : "触发价格"}<button type="button" onClick={() => setOrderValue(current)}>标记价</button></span><div><input type="number" min="0" step="0.0001" value={orderValue} onChange={(event) => setOrderValue(event.target.value)} /><em>USDT</em></div></label>}<label className="ticket-field"><span>下单数量<div className="quantity-mode">{(["SOL", "USDT", "PERCENT"] as QuantityMode[]).map((mode) => <button type="button" className={quantityMode === mode ? "active" : ""} key={mode} onClick={() => { setQuantityMode(mode); setQuantityInput(mode === "PERCENT" ? "25" : mode === "SOL" ? "1" : "100"); }}>{mode === "PERCENT" ? "%" : mode}</button>)}</div></span><div><input type="number" min="0.001" step="0.001" value={quantityInput} onChange={(event) => setQuantityInput(event.target.value)} /><em>{quantityMode === "PERCENT" ? "% 可用资金" : quantityMode}</em></div></label><div className="size-presets">{[25, 50, 75, 100].map((value) => <button key={value} onClick={() => { setQuantityMode("PERCENT"); setQuantityInput(String(value)); }}>{value}%</button>)}</div><section className="leverage-editor"><header><span>下单杠杆</span><output>{leverage}×</output></header><div className="leverage-control"><button type="button" aria-label="降低杠杆" disabled={leverage <= 1 || Boolean(position)} onClick={() => setLeverage((current) => Math.max(1, current - 1))}>−</button><input aria-label="杠杆倍数" type="range" min="1" max="3" step="1" value={leverage} disabled={Boolean(position)} onChange={(event) => setLeverage(Number(event.target.value))} /><button type="button" aria-label="提高杠杆" disabled={leverage >= 3 || Boolean(position)} onClick={() => setLeverage((current) => Math.min(3, current + 1))}>＋</button></div><div className="leverage-ticks">{[1, 2, 3].map((value) => <button type="button" className={leverage === value ? "active" : ""} disabled={Boolean(position)} key={value} onClick={() => setLeverage(value)}>{value}×</button>)}</div><small>{position ? `持仓使用 ${position.leverage}×，平仓后可调整新订单杠杆` : "模拟账户安全范围 1～3×；倍数越高，占用保证金越少，但强平距离越近"}</small></section><details className="protection-details" open><summary>止盈止损 <span>可选</span></summary><div><label><span>止盈价格</span><input type="number" step="0.0001" value={takeProfit} onChange={(event) => setTakeProfit(event.target.value)} placeholder="未设置" /></label><label><span>止损价格</span><input type="number" step="0.0001" value={stopLoss} onChange={(event) => setStopLoss(event.target.value)} placeholder="未设置" /></label></div></details><div className="order-preview-v2"><span>订单数量 <b>{format(quantity, 4)} SOL</b></span><span>名义价值 <b>{format(notional, 2)} USDT</b></span><span>预计保证金 <b>{format(estimatedMargin, 2)} USDT</b></span><span>预计开仓费 <b>{format(estimatedFee, 3)} USDT</b></span><span>计划最大损失 <b className={plannedLoss === null ? "muted" : "negative"}>{plannedLoss === null ? "请设置止损" : `${format(plannedLoss, 2)} USDT`}</b></span></div><button className={`place-order ${side === "LONG" ? "long" : "short"}`} disabled={busy !== null || Boolean(position) || quantity <= 0} onClick={requestPlaceOrder}>{position ? "已有持仓，先管理或平仓" : side === "LONG" ? "模拟买入 / 做多" : "模拟卖出 / 做空"}</button><p className="execution-note">市价模拟：0.10% 不利滑点 + 0.05% 手续费。每笔操作均需确认；真实交易权限不存在。</p></aside>
    </div>

    <section className="bottom-workbench terminal-surface"><nav>{([["positions", `持仓(${position ? 1 : 0})`], ["orders", `当前委托(${terminal.open_orders.filter((item) => item.order_type === "LIMIT").length})`], ["conditional", `条件委托(${terminal.open_orders.filter((item) => item.order_type === "STOP_MARKET").length})`], ["history", "历史委托"], ["fills", "成交记录"], ["funds", "资金与账户"], ["strategy", "策略建议"]] as [BottomTab, string][]).map(([tab, label]) => <button key={tab} className={bottomTab === tab ? "active" : ""} onClick={() => setBottomTab(tab)}>{label}</button>)}</nav><div className="workbench-content">
      {bottomTab === "positions" && (position ? <div className="terminal-table position-table"><div className="table-header"><span>合约</span><span>方向 / 数量</span><span>开仓价</span><span>标记价</span><span>强平参考</span><span>保证金</span><span>未实现盈亏</span><span>止盈 / 止损</span><span>操作</span></div><div><span><b>SOLUSDT</b><small>永续 · 逐仓 {position.leverage}×</small></span><span className={position.side === "LONG" ? "positive" : "negative"}>{position.side === "LONG" ? "多" : "空"} {format(position.quantity)} SOL</span><span>{format(position.entry_price)}</span><span>{format(current)}</span><span>{format(position.liquidation_price)}</span><span>{format(position.isolated_margin, 2)} USDT</span><span className={Number(position.unrealized_pnl) >= 0 ? "positive" : "negative"}>{format(position.unrealized_pnl, 2)} USDT</span><span>{format(position.take_profit)} / {format(position.stop_loss)}</span><span><button onClick={() => { setPositionTake(position.take_profit ?? ""); setPositionStop(position.stop_loss ?? ""); }}>修改保护</button><button className="danger" onClick={() => setConfirmation({ title: "确认市价平仓？", description: "剩余持仓将按当前模拟市价和平仓滑点结算。", confirmLabel: "确认模拟平仓", tone: "short", details: [{ label: "持仓", value: `${position.side === "LONG" ? "多" : "空"} ${format(position.quantity)} SOL` }, { label: "开仓均价", value: format(position.entry_price) }, { label: "当前标记价", value: format(current) }], action: () => act("close", closeManualPosition) })}>市价平仓</button></span></div><div className="inline-protection"><label>止盈<input value={positionTake} onChange={(event) => setPositionTake(event.target.value)} placeholder="留空取消" /></label><label>止损<input value={positionStop} onChange={(event) => setPositionStop(event.target.value)} placeholder="留空取消" /></label><button onClick={() => setConfirmation({ title: "确认更新仓位保护？", description: "新的止盈止损会写入模拟持仓并显示在图表上。", confirmLabel: "确认更新", tone: "warning", details: [{ label: "止盈", value: format(positionTake) }, { label: "止损", value: format(positionStop) }], action: () => act("protection", () => updateManualProtection(emptyToNull(positionTake), emptyToNull(positionStop))) })}>保存止盈止损</button></div></div> : <div className="workbench-empty"><i>◇</i><b>当前空仓</b><p>可从右侧下单面板提交市价、限价或条件市价模拟订单。</p></div>)}
      {bottomTab === "orders" && <OrderTable orders={terminal.open_orders.filter((item) => item.order_type === "LIMIT")} busy={busy} onCancel={(id) => void act(`cancel-${id}`, () => cancelManualOrder(id))} />}
      {bottomTab === "conditional" && <OrderTable orders={terminal.open_orders.filter((item) => item.order_type === "STOP_MARKET")} busy={busy} onCancel={(id) => void act(`cancel-${id}`, () => cancelManualOrder(id))} />}
      {bottomTab === "history" && <OrderTable orders={terminal.recent_orders} busy={busy} />}
      {bottomTab === "fills" && <OrderTable orders={terminal.recent_orders.filter((item) => item.status === "FILLED")} busy={busy} />}
      {bottomTab === "funds" && <div className="funds-workspace"><div className="fund-metrics"><span>账户净值<b>{format(terminal.account.equity, 2)} USDT</b></span><span>可用余额<b>{format(terminal.available_balance, 2)} USDT</b></span><span>占用保证金<b>{format(terminal.used_margin, 2)} USDT</b></span><span>已实现盈亏<b>{format(terminal.account.realized_pnl, 2)} USDT</b></span><span>累计费用<b>{format(terminal.account.total_fees, 3)} USDT</b></span><span>最大回撤<b>{format(Number(terminal.account.drawdown_pct), 3)}%</b></span></div><div className="capital-control"><div><span>自由模拟账户本金</span><small>只有空仓且无挂单时才能建立新的练习本金批次，旧记录不会删除。</small></div><input type="number" min="100" value={capital} onChange={(event) => setCapital(event.target.value)} /><button disabled={busy !== null || Boolean(position) || terminal.open_orders.length > 0} onClick={() => setConfirmation({ title: "确认建立新的练习本金？", description: "这会调整自由模拟账户本金，但不会删除过去的订单记录。", confirmLabel: "确认应用本金", tone: "warning", details: [{ label: "当前净值", value: `${format(terminal.account.equity, 2)} USDT` }, { label: "新练习本金", value: `${format(capital, 2)} USDT` }], action: () => act("capital", () => setManualCapital(capital)) })}>应用本金</button></div></div>}
      {bottomTab === "strategy" && <div className="strategy-workspace"><div><span className="eyebrow">AI ASSISTED · USER CONFIRMED</span><h3>{proposal?.summary ?? "当前没有可执行策略建议"}</h3><p>{proposal ? `${proposal.trend_4h} · ${proposal.trend_1h}` : "策略模块仍独立运行。只有硬门槛通过后，建议才可预填模拟订单。"}</p></div><div className="strategy-metrics"><span>结论<b>{decision?.decision ?? "WAIT"}</b></span><span>计划入场<b>{format(decision?.estimated_entry)}</b></span><span>初始止损<b>{format(decision?.stop_price)}</b></span><span>计划仓位<b>{format(decision?.quantity)} SOL</b></span><span>历史证据<b>{proposal?.probability_label ?? "样本不足"}</b></span></div><aside><b>边界</b><p>AI 只能解释与建议，不能修改硬风控，也不能替你确认订单。</p></aside></div>}
    </div></section>

    {indicatorOpen && <IndicatorManager indicators={indicators} onChange={setIndicators} onClose={() => setIndicatorOpen(false)} />}
    {confirmation && <ConfirmationDialog confirmation={confirmation} busy={busy !== null} onClose={() => setConfirmation(null)} onConfirm={() => void confirmAction()} />}
  </section>;
}

function OrderTable({ orders, busy, onCancel }: { orders: ManualPaperOrder[]; busy: string | null; onCancel?: (id: string) => void }) {
  if (orders.length === 0) return <div className="workbench-empty"><i>⌁</i><b>暂无记录</b><p>符合当前分类的模拟订单会显示在这里。</p></div>;
  return <div className="terminal-table order-history-table"><div className="table-header"><span>时间</span><span>合约</span><span>方向</span><span>类型</span><span>数量</span><span>委托 / 触发价格</span><span>成交均价</span><span>状态</span><span>操作</span></div>{orders.map((order) => <div key={order.order_id}><span>{formatTime(order.created_at, true)}</span><span><b>SOLUSDT</b><small>逐仓 {order.leverage}×</small></span><span className={order.side === "LONG" ? "positive" : "negative"}>{order.side === "LONG" ? "买入" : "卖出"}</span><span>{order.order_type === "MARKET" ? "市价" : order.order_type === "LIMIT" ? "限价" : "条件市价"}</span><span>{format(order.quantity, 4)} SOL</span><span>{format(orderPrice(order))}</span><span>{format(order.average_fill_price)}</span><span className={`order-status status-${order.status.toLowerCase()}`}>{order.status}</span><span>{onCancel && order.status === "OPEN" ? <button disabled={busy !== null} className="danger" onClick={() => onCancel(order.order_id)}>撤单</button> : "—"}</span></div>)}</div>;
}
