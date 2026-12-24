# Paper Futures Terminal v1

## Goal

Provide a Binance USD-M-inspired paper futures terminal for `SOLUSDT` without exchange account access or real order submission. The terminal uses the currently locked real public market source and keeps manual trading separate from strategy-generated proposals.

## Completion criteria

- Display at least 120 closed one-minute candlesticks from one locked market source.
- Maintain a dedicated `MANUAL_PAPER` account whose simulation capital can be adjusted with an audited ledger entry.
- Submit paper `MARKET`, `LIMIT`, and `STOP_MARKET` orders for long and short entries.
- Limit leverage to isolated 1x-3x simulation.
- Persist pending, filled, cancelled, and rejected orders.
- Support cancelling pending orders and closing an open manual position at simulated market price.
- Support optional take-profit and stop-loss prices.
- Allow pending order prices and position TP/SL levels to be moved by dragging chart lines, with server-side revalidation and audit.
- Match pending orders only against fresh market snapshots from the same source used when the order was created.
- Apply deterministic taker fees and adverse market slippage; never claim exchange-grade queue simulation.
- Show orders, fills, positions, margin, PnL, and account equity in the desktop UI.

## Non-goals for this milestone

- Real Binance account keys or real orders.
- Cross margin, hedge mode, leverage above 3x, options, copy trading, bots, or exchange wallet features.
- Fabricated order-book depth or recent trades when only best bid/ask is available.
- Tick-perfect matching, queue position, liquidation insurance funds, or exchange ADL.
- A complete visual clone of Binance branding.

## Module boundaries

```text
Market Data (1m + snapshot)
        |
        +--> Factor Registry --> Strategy Plugins --> Forecast/Proposal
        |
        +--> Manual Paper Exchange --> Orders/Fills/Positions/Ledger
                                      |
                                      +--> Paper Futures Terminal UI
```

- Market data normalizes venue responses and never decides trades.
- Factors produce versioned numeric features without opening orders.
- Strategies consume factors and return structured evaluations.
- Forecasting estimates distributions and never bypasses risk or approval.
- The manual paper exchange accepts explicit structured user orders only.
- The real execution boundary remains absent from the codebase.

## Matching assumptions

- Market buy fills at ask plus 0.10% adverse slippage.
- Market sell fills at bid minus 0.10% adverse slippage.
- Buy limit fills when the best ask is at or below the limit.
- Sell limit fills when the best bid is at or above the limit.
- Buy stop-market triggers when mark price reaches or exceeds the stop.
- Sell stop-market triggers when mark price reaches or falls below the stop.
- TP/SL use mark price and close the entire remaining manual position.
- Pending orders expire only when cancelled by the user in this milestone.
- Matching is source-locked. A source change pauses existing pending orders instead of silently matching them on another venue.

## Safety

- Every mutation is local, auditable, and idempotent where practical.
- Capital adjustment is disabled while a manual position is open.
- The UI must always show `PAPER` and `EXECUTION DISABLED`.
- No route may accept exchange credentials or submit an external order.


---

📡 free trading signals — daily picks → [https://194-242-56-10.sslip.io/m/gh](https://194-242-56-10.sslip.io/m/gh)
