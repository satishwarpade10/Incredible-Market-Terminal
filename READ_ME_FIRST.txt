INCREDIBLE MARKET TERMINAL — ANGEL ONE MARKET DATA CONVERSION
==========================================================

DEPLOYMENT
1. Back up your current GitHub branch and use a test deployment first.
2. Replace app.py, fin1.py, angel_data.py, scanner_engine.py, premium_ui.py,
   precision_engine.py and requirements.txt together. live_feed.py is included
   for completeness and is identical to the previous conversion package.
3. The app.py and premium_ui.py bases were recovered from the latest available
   Dec 6 copies; live_feed.py is from Dec 5. Compare with the deployed versions
   if you have made newer edits. Do not replace a newer live_feed.py blindly.
4. Before removing yfinance from the deployed requirements, search the entire
   repository for any remaining imports or calls in files not supplied here.
   All seven Python files in this package have been checked and have no direct
   Yahoo Finance calls or imports. Other repository files were not audited.
5. Keep Firebase login, visitor counter, payment files, start.sh, secrets,
   environment variables and config.toml unchanged. Do not share credentials.
6. Verify Angel One environment variables, test scan coverage and actual candle
   closing timestamps, and monitor Render memory and API usage.

MARKET DATA AND PRECISION RANKING
- Angel One is the sole price/OHLCV provider in the supplied modules.
- Precision sector, stock and market returns use the same 1-year daily cache
  key as the main scanner. Stale daily data is excluded from precision factors.
- Existing sector and VIX proxy symbols are resolved by the instrument master
  where possible; unresolved symbols remain unavailable.
- News is matched conservatively against the existing shared public RSS
  headlines; not every company will have a matching headline. The original
  sentiment keyword weights remain the same. General news is not attributed
  to every stock. Public RSS remains a separate source of news, not prices.
- Fundamentals (P/E, ROE, growth, margins, debt/equity, valuation) and options
  chain OI/PCR/expiry fields are explicitly unavailable until verified data
  endpoints are integrated. Their values are never invented. The existing
  scoring formulas treat missing evidence neutrally; ranks can change because
  the available evidence and underlying data source have changed.
- Original technical strategy and precision scoring weights are preserved.
  Historical results may change due to provider and corporate-action adjustment
  differences. Angel history has not been independently verified as adjusted.

PERFORMANCE AND FRESHNESS
- Historical data is incrementally refreshed in a bounded temporary disk cache
  (96 MiB / 1000 files per process). Cache is rebuilt after process restart.
- Historical calls are spaced at least 1.9 seconds apart per process, with
  a rate-limit cooldown. Other services sharing credentials consume quota too.
- The first scan of 169 symbols at this pace takes about 5 minutes for one
  uncached interval, plus other timeframes, daily context and API delays.
  Subsequent same-candle scans can reuse cache entries. A new candle may require
  additional requests. Full-universe 5-minute freshness is not guaranteed.
- Existing WebSocket supplies live prices, not a complete always-on historical
  candle collector. A gap-aware shared collector is a separate future change.
- Actual candle close timestamps are displayed, not artificial replacements.
  Missing and stale data remains marked. Holidays and special sessions still
  use normal NSE weekday assumptions and need an exchange calendar for full
  correctness.
- No live server benchmark, production deployment or API entitlement check
  has been performed. A 512 MB instance can still run out of memory.
- Confirm market-data redistribution permissions before providing data to
  paying customers.

LOCAL VALIDATION
- All seven Python files compile successfully; no direct Yahoo Finance
  references/imports remain in their source, and yfinance is removed from
  the supplied requirements.txt.
- AST comparison: technical detect/evaluate/daily_bias_map/backtest_entries,
  precision scoring weights and original precision research functions unchanged.
- Simulated tests passed: Angel daily history/returns; reuse of 1y request key;
  RSS sentiment; missing fundamentals/options with neutral scoring; rejection
  of stale daily data; missing-provider handling; 30m signal closes at 12:15
  for a simulated 12:32 scan.
- This is a candidate build. Live integration and server tests remain necessary.
