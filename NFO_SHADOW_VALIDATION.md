# NFO WebSocket validation runbook

Status: private research only; no customer ranking or order changes.
Tested offline with synthetic packets and the existing cash/scanner regressions.
Live broker connectivity, feed completeness, commercial entitlement and parity
are not established by offline tests.

## Enable only in an authorized, isolated research runtime

- `IMT_NFO_WS_SHADOW=1`: opt-in; off by default.
- `IMT_NFO_WS_SHADOW_SYMBOLS=INDUSINDBK,JSWSTEEL,MUTHOOTFIN`: restrict
  the shadow subscription and bounded historical parity samples to these
  representative underlyings. It does not filter or alter the cash scanner.
- `IMT_NFO_WS_STORE=/var/data/imt_nfo_shadow.sqlite3`: optional retention
  path on existing durable storage, only if the data agreement permits private
  storage. Do not provision paid resources or extend data access automatically.
  The local path is durable across redeploys only when on a persistent mount.
  Leave unset if storage authorization is unavailable; in-memory validation
  remains possible.
- No production branch switch or customer rank changes are needed for a test.

## Validation

1. Verify existing cash feed remains healthy; check NSE and NFO independently.
2. Warm the contract catalog from 09:05 IST; subscribe around 09:13 as the
   existing authenticated socket becomes available. Verify prior-session close,
   listed CE/PE strike, expiry and tick timestamps. Never guess a contract.
3. Capture only complete 5m observed candles with a valid volume chain. Exact
   broker histories provide missing bars and previous same-slot activity only
   for the identical contract. Sample at most one scoped contract per 5m slot,
   after existing rank work, in the same conservative history request budget.
4. Inspect durable comparison counts and individual exact OHLCV agreement
   through the opening, mid-day and closing periods. Missing/invalid observed
   candles are not compared as successes. Keep raw broker and shadow data
   separate; no observed-only rank substitution. Confirm stability across
   reconnects and restarts; validate broker historical slot coverage.
5. Measure actual feed coverage and delay, and replay completed-candle
   observations with known-at cutoffs. Verify enough same-contract/same-slot
   history before evaluating momentum. An exact cached candle is necessary
   but not sufficient evidence of a successful trading strategy.
6. Only after representative live validation, performance/regression checks,
   applicable data-use authorization, and a safe rollback plan may a separate
   production-ranking change be considered. Do not force stock picks.

The SQLite store retains 5m records for up to 15 days and other records for up
to 45 days within its scheduled prune process. It does not preserve old versions
of corrected broker bars: as-of reads before a correction omit that bar rather
than invent a prior version. In-progress candles and observations without
verified history remain untrusted. Daily/weekly/monthly production logic is
unchanged, and this research collector does not guarantee exchange-native
OHLCV from SNAP_QUOTE snapshots.

Rollback: leave the shadow switch disabled (default), stop the research runtime,
and retain the previous production deployment. Do not delete a research store
without following the applicable retention agreement.
