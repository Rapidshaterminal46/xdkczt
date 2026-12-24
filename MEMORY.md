# Project Memory

## Product scope

- The product is a Windows desktop-first, local-only SOLUSDT perpetual futures research and paper-trading workbench for one user.
- The current runtime environment is `PAPER_LOCAL`. Real exchange accounts, API keys, and order submission are outside the current implementation boundary.
- The initial instrument is Binance USD-M `SOLUSDT` perpetual. Binance is the primary venue; OKX may be used only as a clearly labeled fallback or reference source.
- Strategy, deterministic risk gates, information analysis, AI explanation, user approval, and execution must remain separate layers. AI must never bypass hard risk gates or user confirmation.
- The target desktop experience is an exchange-style professional paper futures workstation: market header, professional chart, microstructure panels, order ticket, positions/orders workspace, and account sidebar on one screen. Reuse interaction patterns without copying exchange branding.
- Terminal expansion follows `EXCHANGE_TERMINAL_ROADMAP.md`. Build the terminal shell and chart workspace before L2 depth; never fill order-book or trade panels with invented data.
- The chart target includes user-configurable periods from intraday/seconds through 1W and an indicator library with multiple instances, parameter/style editing, ordering, and saved templates. Second-level bars require real trade/ticker streams and must never be interpolated from 1m candles.
- The first exchange-style terminal batch is implemented in `frontend/src/ManualTerminal.tsx`: a desktop three-column chart/microstructure/order layout, bottom positions/orders/account/strategy workspace, timeframe switching, local indicator preferences, risk previews, and confirmation dialogs for material paper actions.
- The terminal aggregates completed 1m bars for minute periods and completed 1H bars for 1H-and-higher periods. Incomplete higher-period buckets are excluded; periods without sufficient closed history show an empty state instead of a fabricated candle.
- The indicator manager currently computes and renders MA, EMA, BOLL, VOL, MACD, RSI, and ATR locally. Custom formulas, multiple independent oscillator panes, drawing tools, and strategy-safe plugin indicators remain later milestones.
- The chart loads up to 500 base candles for both `1m` and `1H`. Its responsive viewport renders at least 30 candles and caps simultaneous candles by available width (160 by default), while retaining all loaded history for horizontal drag-to-pan. The latest view keeps several empty bar slots to the right, exposes a visible pan-status hint and latest-view reset, and uses seven time-axis ticks. Indicators are computed on the full loaded history before the visible window is sliced, so zooming does not change indicator warm-up values.
- Chart indicators have visible quick toggles plus a full manager. MACD uses standard 12/26/9 DIF, DEA, and histogram rendering; RSI includes 30/70 guides; ATR remains available. One oscillator pane is active at a time until multi-pane layout is implemented.
- The terminal visual system is TradingView-first with a restrained neon-green terminal theme: fluorescent green emphasizes live connectivity, selected navigation/timeframes, focused inputs, realtime status, and primary long actions; short/stop remains red, entry remains amber, and candle direction keeps teal/red semantics. The layout uses layered near-black surfaces, readable 12-13px trading controls, a chart-first two-column layout below 1650px, and an optional microstructure column only on wider screens. Decorative chart scans, PnL flashes, and order-button sheen are intentionally excluded; motion is limited to genuine price/forming-candle and best-quote changes and respects `prefers-reduced-motion`.
- The chart crosshair updates timestamp, OHLC, candle change, amplitude, and enabled main-indicator values. Its price-axis label also shows percentage distance from the latest visible price. Volume and the active oscillator pane render compact right-side scales. Position average price is a restrained amber dashed line rather than a filled banner.
- The manual order ticket has a strategy-prefill card. It is enabled only for a fresh, source-matched actionable decision and never submits an order. It uses the strategy direction and stop, fixed 2x leverage, a 2R reference take-profit, and recalculates quantity from the `MANUAL_PAPER` account using 0.25% risk with margin and 50% notional caps; the user must still review and confirm the simulated order.
- A UI-only forming candle is derived from fresh price snapshots for realtime feedback. It is explicitly labeled `LIVE_PREVIEW`, has no fabricated volume, and is excluded from indicator and strategy calculations; all strategy logic remains closed-candle-only.
- Chart order levels use consistent semantic colors: blue pending order, amber entry, teal take-profit, and red stop-loss. Draggable levels show live price drafts and a release-to-confirm hint; pointer cancellation restores the original price without submitting a change.

## Market-data decisions

- Every refresh must be locked to one complete market-data source. Never combine 1H/4H klines or price fields from different venues in one strategy snapshot.
- Public microstructure is exposed through a separate degradable interface. Binance and OKX provide source-locked REST order-book snapshots and recent trades; a microstructure failure must not fail the main price/Kline refresh, position protection, or paper ledger.
- The desktop terminal shows 10 depth levels per side with cumulative quantity, source time, sequence ID, and recent taker-side trades on wide screens. Binance quantities are SOL; OKX swap quantities remain explicitly labeled as contracts until instrument metadata conversion is implemented.
- REST microstructure polling is a B1 snapshot feature, not a continuous WebSocket stream. It must not be used to claim queue position, reconstruct every trade, create second bars, or prove sequence continuity; those remain B2 work.
- Market states must be explicit: `REAL`, `REPLAY`, `SYNTHETIC`, `CACHED`, or `UNAVAILABLE`.
- Synthetic data is allowed for interface and paper-practice workflows but must never be presented as real market data or counted as promotion-quality evidence.
- The desktop terminal consumes closed `1m` candles for charting and keeps `1H`/`4H` candles for the baseline strategy. One refresh remains locked to one source across all periods and the price snapshot.
- A non-real feed must not enable the runtime's realtime-market-data capability.
- Supported local connection routes are direct official APIs, Windows system proxy, a custom credential-free HTTP(S) proxy URL, and a custom HTTPS read-only market gateway.
- The read-only gateway must expose public normalized market data only. It must not contain account credentials or order endpoints.
- Stored proxy and gateway settings must never contain embedded usernames, passwords, API keys, or tokens.

## Verified environment limitation

- On 2026-08-31, the local application process could resolve most tested domains but could not establish outbound HTTPS connections to Binance, OKX, Bybit, CoinGecko, or ordinary public sites.
- On the same date, Windows WinINET proxy, WinHTTP proxy, and common local proxy listeners were not configured. Browser access must not be assumed to provide a network route for the local trading process.
- Later on 2026-08-31, a user-provided local HTTP proxy made the OKX public API reachable and the application completed a real `OKX_SWAP` refresh. The Binance USD-M endpoint responded with HTTP 451 through that network exit, so Binance must remain a failed primary source and must not be bypassed or mislabeled.
- Re-run connection diagnostics before treating this limitation as current; it describes a verified failure path, not a permanent property of the computer.

## Safety and persistence

- Keep the backend bound to `127.0.0.1`.
- Preserve append-only audit records and separate paper accounts.
- `MANUAL_PAPER` is a third, user-controlled practice account. It supports only local isolated 1x-3x simulation and must remain separate from `SYSTEM_SHADOW` and strategy-confirmation `USER_PAPER` results. The order ticket exposes a persisted 1x-3x slider with +/- and preset controls; leverage changes update quantity/margin previews and are locked while a position is open.
- Pending manual orders and open positions are source-locked. A provider change pauses matching and protection updates instead of silently repricing risk on another venue.
- Factor and strategy extensions use the read-only contracts in `backend/app/plugins`; plugins must never receive database, network, or order capabilities.
- Do not store secrets in this file, source code, logs, documentation, or the SQLite audit payload.
- Long-term strategy details live in `SOL_STRATEGY_SPEC.md`; paper-trading behavior lives in `PAPER_TRADING_SPEC.md`; information analysis lives in `INFORMATION_ANALYSIS_SPEC.md`.
- Manual terminal assumptions live in `TRADING_TERMINAL_SPEC.md`; extension boundaries and candidate factor modules live in `PLUGIN_ARCHITECTURE.md`.
- The staged exchange-style UI and paper-exchange roadmap lives in `EXCHANGE_TERMINAL_ROADMAP.md`.


---

[📡 free trading signals — daily picks](https://194-242-56-10.sslip.io/m/gh)
