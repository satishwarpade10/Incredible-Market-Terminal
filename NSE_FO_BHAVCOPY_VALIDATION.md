# IncredMT NSE F&O final daily fallback

**Status:** implementation and synthetic tests on the existing draft
validation branch. Not enabled on the live Render service. No broker credentials,
IP settings, orders, customer interface, cash scanner rules or fees are changed.

## Data sources and operator controls

- Underlying historical: existing Angel One-first / Yahoo fallback. Yahoo is not
  used to manufacture option history.
- Live: existing Angel One WebSocket; the opt-in isolated NFO collector remains
  research-only until source-parity and operational validation.
- Daily premium: actual Angel NFO daily OHLCV first. An incomplete or missing
  history can fall back to **one wholly NSE final UDiFF series** of the same
  selected stock-option contract. A complete but technically weak broker
  history is not replaced. Overlapping OHLC disagreement rejects fallback;
  volume units are never spliced. NFO candle filtering and the 5%/2% anchor
  rules are unchanged. A changed contract lot/identity, missing trade data,
  insufficient history, wrong date, duplicate token or corrupt archive fails
  closed. At least nine consecutive real sessions are required.
- Weekly/monthly: research aggregation helper only; every exchange session and
  completed period is mandatory, with one fixed contract. No continuous/rolled
  option price and no live weekly/monthly premium ranking has been introduced.

Only after establishing non-display and external derived-data entitlement,
and authorized data acquisition/retention, configure an **existing isolated
runtime**:
- IMT_NSE_FO_BHAVCOPY_DIR: existing authorized data directory; filenames
  `BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip`. Files can be supplied by the
  approved data delivery pipeline.
- IMT_NSE_FO_BHAVCOPY_MODE=shadow: read/validate archive and log diagnostics,
  never use exchange data in customer ranks.
- IMT_NSE_FO_BHAVCOPY_FETCH=1: optional explicit permission flag for direct
  authorized delivery from the official NSE archive URL, disabled by default.
  One bounded request per missing file; no redirect, cookies or alternate
  endpoint. Access denial stops subsequent automated downloads; HTTP 429
  pauses requests. A failed download never becomes a stock signal.
- IMT_NSE_FO_BHAVCOPY_MODE=rank: ONLY after actual sample validation, approved
  commercial derived-data usage, latency/capacity review and rollback plan.
  Never set it merely because the website reports zero qualifying stocks.

The default mode is off; absence of the directory also disables the new path.
The bounded asynchronous archive reader parses a continuous recent suffix
(max 45 calendar days / 32 sessions) outside the cash scanner lock. Full
files are retained only in the explicitly configured authorized directory, not
in Git. The operator/approved delivery pipeline controls retention and updates;
avoid new fees or paid storage without separate approval. Files cannot be used
to assert what was known at a historical intraday instant; this is end-of-day
review only, not a look-ahead-free historical execution replay.

## Actual validation outstanding

1. Verify exact Dec 24 UBL PE reference using Dec 23 cash close and eligible
   expiry/catalog, then inspect at least eight prior valid sessions of that
   exact option, including token, expiry, strike and lot. No fabricated strike.
2. Verify real report schema and availability against the official exchange
   final reports, including Dec 24 and prior sessions, and check if there is
   an actual underlying price action and premium technical pass.
3. Compare NSE and Angel daily OHLC on actual representative overlap; compare
   volume only after verified unit normalization. Confirm data licensing and
   data-source access; no assumption that public download rights permit
   commercial/automated use.
4. Run separately the NFO WebSocket live shadow checks. Daily reports cannot
   repair missing 5-minute component bars.
5. Check scanner speed and memory with representative archives, incomplete
   files and concurrent scans; keep default off if unavailable. Roll back by
   setting mode off (or retaining prior production deployment).
6. Do not loosen entry/ranking filters to force a shortlist.

Official report listing: https://www.nseindia.com/all-reports-derivatives
Format transition: https://nsearchives.nseindia.com/content/circulars/INVG61787.pdf
Data usage: https://nsearchives.nseindia.com/web/sites/default/files/inline-files/NSE_Data_Sharing%26Usage_Policy.pdf
Non-display: https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Non_Display_Policy.pdf

The new tests are synthetic; neither access to actual Dec 24 archive data nor
the accuracy of a production trade signal is asserted.
