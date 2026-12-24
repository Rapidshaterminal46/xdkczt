# Analysis Plugin Architecture

## Purpose

Allow new analysis methods to be added without granting them order permissions or changing the paper exchange. A plugin produces versioned evidence; a strategy combines evidence; risk and user confirmation remain separate gates.

## Contracts

```text
Market adapters
  -> normalized 1m / 1H / 4H candles and price snapshot
  -> factor plugins
  -> strategy plugin
  -> deterministic risk gates
  -> explanation / forecast
  -> user decision or paper-only manual order
```

`FactorPlugin` receives a read-only `FactorContext` and returns one `FactorOutput`. It declares a stable key, version, and required intervals. `StrategyPlugin` declares its required factor keys and returns a structured `StrategyDecision`. Registries reject duplicate keys, missing input periods, and output identity mismatches.

Neither contract exposes the database, paper exchange, network client, or any order method.

## Planned modules

| Module | Required data | Representative outputs | Main validation risk |
| --- | --- | --- | --- |
| Chan theory | 1m/1H/4H closed candles | strokes, segments, centers, divergence | ambiguous inclusion and stroke rules must be configurable and versioned |
| Fibonacci | confirmed swing points and ATR | retracement/extension levels, confluence distance | swing selection must not use future candles |
| Liquidity | best quotes, later depth/trades/open interest | spread, imbalance, liquidation clusters | best bid/ask must never be presented as full depth |
| Trend breakout | 1H/4H candles, volume, ATR | current deterministic signal checks | existing `SOL_TREND_BREAKOUT_V1` remains the baseline |
| Information sentiment | timestamped source records | reliability, direction, confidence, expiry | publication time and first-observed time must be preserved |

## Promotion rules

1. A factor begins in research-only mode with fixtures and no order capability.
2. Its version, look-ahead checks, missing-data behavior, and calculation tests must pass.
3. A strategy using it must run reproducible backtests with fees and slippage.
4. Paper-forward results remain separated by strategy version and market-data source.
5. Only after review may it contribute to a proposal; it still cannot bypass hard risk gates or user confirmation.
