"""Run the scanner on the REAL candles you circled and show tier / pattern / checks.
Put this file next to scanner_engine.py, then:  python check_circled.py
Needs: pip install yfinance pandas numpy.  Edit CASES (ticker, window start, window end) if a date is off:
every daily bar inside the window is scored, so the circled candle will be one of the rows.
Sector context is not available for history, so Sector shows '-' (live scans do use it)."""
import sys
import pandas as pd
import yfinance as yf
import scanner_engine as se

TF = "1d"
CASES = [  # window dates read off your screenshots (approximate) - widen them if needed
    ("ICICIBANK.NS", "2025-12-30", "2026-01-06"),
    ("HINDZINC.NS",  "2026-03-27", "2026-04-07"),
    ("HINDZINC.NS",  "2026-07-30", "2026-08-08"),
    ("VEDL.NS",      "2026-03-30", "2026-04-07"),
    ("VEDL.NS",      "2025-11-28", "2025-12-05"),
    ("TECHM.NS",     "2026-10-06", "2026-10-16"),
    ("M&M.NS",       "2026-11-02", "2026-11-06"),
    ("HAL.NS",       "2026-11-20", "2026-11-28"),
]


def load(ticker: str) -> pd.DataFrame:
    df = yf.download(ticker, period="5y", interval="1d", auto_adjust=False, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna()


def main() -> None:
    pd.set_option("display.width", 250, "display.max_colwidth", 90)
    for ticker, start, end in CASES:
        try:
            df = load(ticker)
        except Exception as e:
            print(f"\n{ticker}: download failed ({e})")
            continue
        idx = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
        pos = [i for i, t in enumerate(idx) if pd.Timestamp(start) <= t <= pd.Timestamp(end)]
        print(f"\n=== {ticker}  {start} -> {end}  ({len(pos)} bars)")
        rows = {r["Timestamp_dt"]: r for r in se.detect(df, TF, positions=pos, min_score=0)}
        for i in pos:
            ts = df.index[i]
            r = rows.get(ts)
            day = idx[i].date()
            if r is None:
                print(f"{day}  no entry candle (failed the basic bullish/bearish-body gate)")
            else:
                print(f"{day}  {r['Direction']:5} Tier {r['PremiumTier']}  {r['EntryPattern'] or '-':32} "
                      f"score {r['TechnicalScore']:5}  PA {r['PriceActionScore']:>4}  Str {r['StructureScore']:>4}  {r['TierChecks']}")


if __name__ == "__main__":
    main()
