"""
Incredible Market Terminal - pooled edge calibration for the entry-candle scanner.

Why this exists
---------------
`scanner_engine.detect` produces a TechnicalScore (an evidence score, not a probability). To know whether
a score of 65 on a 15m LONG has actually paid in the past, this module replays the SAME engine over the
history that was already downloaded for the scan, pools the trades of every symbol, and reports for each
(direction, score band):

    EdgeN        number of past trades in that bucket
    EdgeWinPct   % of trades that finished above 0R after costs
    EdgeAvgR     average result in R (1R = the setup's own stop distance), after 0.10% round-trip cost

The replay is look-ahead-free (`scanner_engine.backtest_entries`: signal on bar close, entry at the next
bar's open, stop assumed first when a bar touches both levels, intraday trades flattened at session end).
The setup that is on screen right now is never part of its own statistics (its entry bar does not exist yet).

How it is used
--------------
  * columns EdgeN / EdgeWinPct / EdgeAvgR are attached to every shortlisted setup;
  * the PrecisionScore receives a small, shrunk bonus/penalty (+/-6 points at most) so setups whose bucket
    has really paid rank above those that have not;
  * an optional filter hides setups whose bucket has a NEGATIVE average R over a large enough sample.

Limits (stated on purpose)
--------------------------
This is an in-sample replay of fixed rules on the data window of the scan (5 days of 5m bars, 1 year of daily
bars, ...). Symbols move together, so trades are not fully independent. Small buckets are shown but never
used to rank or to filter (see MIN_N_*). It is evidence, not a guarantee.
"""
from __future__ import annotations

import threading
import time
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

import scanner_engine

MIN_N_BAND = 30          # a score band needs this many past trades to be quoted on its own
MIN_N_RANK = 15          # below this the bucket does not move the ranking at all
SHRINK_K = 40            # shrinkage strength: weight = n / (n + K)
MAX_POINTS = 6.0         # largest ranking bonus / penalty
POINTS_PER_R = 15.0      # avg R (after shrinkage) -> ranking points
FILTER_MIN_N = 60        # negative-expectancy filter only acts on buckets with at least this many trades

_BANDS = (("50-59", 0.0, 60.0), ("60-69", 60.0, 70.0), ("70+", 70.0, 1000.0))


def band_of(score) -> np.ndarray:
    s = np.asarray(pd.to_numeric(pd.Series(score), errors="coerce"), dtype=float)
    out = np.full(s.shape, "", dtype=object)
    for name, lo, hi in _BANDS:
        out[(s >= lo) & (s < hi)] = name
    return out


def base_score(row_scores: pd.Series, evidence: pd.Series) -> pd.Series:
    """Undo the +/-10 daily-trend adjustment so the score matches what the replay (no daily bias) produced."""
    ev = evidence.fillna("").astype(str)
    adj = np.where(ev.str.contains("Daily trend agrees", regex=False), -10.0,
                   np.where(ev.str.contains("Against daily trend", regex=False), 10.0, 0.0))
    return pd.to_numeric(row_scores, errors="coerce") + adj


_CACHE: Dict[tuple, tuple] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL = 900          # seconds; the replay only changes when a new bar closes
_CACHE_MAX = 24


def _frames_key(frames: Dict[str, pd.DataFrame], tf: str, target: str, min_score: float) -> tuple:
    sig = []
    for sym in sorted(frames or {}):
        df = frames[sym]
        if df is None or len(df) == 0:
            continue
        sig.append((sym, int(len(df)), int(pd.Timestamp(df.index[-1]).value), round(float(df["Close"].iloc[-1]), 4)))
    return (tf, target, float(min_score), tuple(sig))


def pooled_trades(frames: Dict[str, pd.DataFrame], tf: str, target: str = "T1",
                  min_score: float = scanner_engine.MIN_SCORE) -> pd.DataFrame:
    """Replay the engine on every symbol's CLOSED bars and stack the trades (columns: Symbol, Direction,
    Score, Band, R, ExitReason ...). `frames` must already be completed-bar frames in IST.
    Results are cached for 15 minutes per (timeframe, universe, last bar), so repeat scans are instant."""
    key = _frames_key(frames, tf, target, min_score)
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < _CACHE_TTL:
            return hit[1].copy()
    out = _pooled_trades_uncached(frames, tf, target, min_score)
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            for k in sorted(_CACHE, key=lambda k_: _CACHE[k_][0])[: _CACHE_MAX // 2]:
                _CACHE.pop(k, None)
        _CACHE[key] = (now, out)
    return out.copy()


def _pooled_trades_uncached(frames: Dict[str, pd.DataFrame], tf: str, target: str, min_score: float) -> pd.DataFrame:
    parts = []
    for sym, df in (frames or {}).items():
        if df is None or len(df) < scanner_engine.MIN_BARS + 10:
            continue
        try:
            _, trades = scanner_engine.backtest_entries(df, tf, min_score=min_score, target=target)
        except Exception:
            continue
        if trades is not None and not trades.empty:
            t = trades.copy()
            t.insert(0, "Symbol", sym)
            parts.append(t)
    if not parts:
        return pd.DataFrame(columns=["Symbol", "Direction", "Score", "Band", "R", "ExitReason"])
    out = pd.concat(parts, ignore_index=True)
    out["Band"] = band_of(out["Score"])
    return out


def _bucket_stats(t: pd.DataFrame) -> Dict[str, float]:
    r = t["R"].astype(float)
    return {"n": int(len(r)), "win_pct": round(float((r > 0).mean() * 100), 1),
            "avg_r": round(float(r.mean()), 3),
            "target_pct": round(float((t["ExitReason"] == "Target").mean() * 100), 1)}


def edge_lookup(trades: pd.DataFrame) -> Dict[Tuple[str, str], Dict[str, float]]:
    """{(direction, band): stats, (direction, 'ALL'): stats}"""
    lut: Dict[Tuple[str, str], Dict[str, float]] = {}
    if trades is None or trades.empty:
        return lut
    for side, g in trades.groupby("Direction"):
        lut[(side, "ALL")] = _bucket_stats(g)
        for band, gb in g.groupby("Band"):
            lut[(side, band)] = _bucket_stats(gb)
    return lut


def edge_points(avg_r: float, n: int) -> float:
    """Shrunk ranking points: tiny samples contribute nothing, big ones at most +/-MAX_POINTS."""
    if not np.isfinite(avg_r) or n < MIN_N_RANK:
        return 0.0
    w = n / (n + SHRINK_K)
    return float(np.clip(avg_r * w * POINTS_PER_R, -MAX_POINTS, MAX_POINTS))


def attach_edge(result: pd.DataFrame, trades: pd.DataFrame) -> pd.DataFrame:
    """Add EdgeN / EdgeWinPct / EdgeAvgR / EdgeScope / EdgePoints to the shortlisted setups."""
    if result is None or result.empty or "Direction" not in result.columns:
        return result
    out = result.copy()
    lut = edge_lookup(trades)
    base = base_score(out["TechnicalScore"], out.get("TechnicalEvidence", pd.Series("", index=out.index)))
    bands = band_of(base)
    rows = []
    for side, band in zip(out["Direction"].astype(str).str.upper(), bands):
        st = lut.get((side, band))
        scope = f"{side.title()} {band}"
        if st is None or st["n"] < MIN_N_BAND:
            wide = lut.get((side, "ALL"))
            if wide is not None and (st is None or wide["n"] > st["n"]):
                st, scope = wide, f"All {side.title()} setups"
        if st is None:
            rows.append((0, np.nan, np.nan, "no history", 0.0))
        else:
            rows.append((st["n"], st["win_pct"], st["avg_r"], scope, edge_points(st["avg_r"], st["n"])))
    out["EdgeN"] = [r[0] for r in rows]
    out["EdgeWinPct"] = [r[1] for r in rows]
    out["EdgeAvgR"] = [r[2] for r in rows]
    out["EdgeScope"] = [r[3] for r in rows]
    out["EdgePoints"] = [round(r[4], 2) for r in rows]
    return out


def drop_negative_edge(result: pd.DataFrame, min_n: int = FILTER_MIN_N) -> Tuple[pd.DataFrame, int]:
    """Hide setups whose bucket has a negative average R over at least `min_n` past trades."""
    if result is None or result.empty or "EdgeAvgR" not in result.columns:
        return result, 0
    bad = (pd.to_numeric(result["EdgeN"], errors="coerce") >= min_n) & (pd.to_numeric(result["EdgeAvgR"], errors="coerce") < 0)
    return result.loc[~bad].reset_index(drop=True), int(bad.sum())


def apply_edge_ranking(result: pd.DataFrame) -> pd.DataFrame:
    """Add EdgePoints to PrecisionScore (when present) and re-rank. Order: PrecisionScore, TechnicalScore."""
    if result is None or result.empty or "EdgePoints" not in result.columns:
        return result
    out = result.copy()
    if "PrecisionScore" in out.columns:
        out["PrecisionScore"] = (pd.to_numeric(out["PrecisionScore"], errors="coerce").fillna(0)
                                 + out["EdgePoints"]).clip(0, 100).round(1)
        keys = ["PrecisionScore"] + (["TechnicalScore"] if "TechnicalScore" in out.columns else [])
        out = out.sort_values(keys, ascending=False, na_position="last").reset_index(drop=True)
        out["PrecisionRank"] = np.arange(1, len(out) + 1)
    return out


def calibrate(result: pd.DataFrame, frames: Dict[str, pd.DataFrame], tf: str,
              hide_negative: bool = True) -> Tuple[pd.DataFrame, Dict[str, object]]:
    """One call: replay, attach, (optionally) filter. Returns (result, diagnostics)."""
    trades = pooled_trades(frames, tf)
    out = attach_edge(result, trades)
    dropped = 0
    if hide_negative:
        out, dropped = drop_negative_edge(out)
    diag = {"edge_trades": int(len(trades)), "edge_symbols": int(trades["Symbol"].nunique()) if len(trades) else 0,
            "edge_hidden": dropped}
    return out, diag
