"""
Incredible Market Terminal - scanner engine v3: ENTRY-CANDLE scanner (all timeframes).

Public API (unchanged, drop-in for fin1.py):
    completed_bars, detect, evaluate, daily_bias_map, MIN_BARS, MIN_SCORE
New:
    backtest_entries  - honest, look-ahead-free simulation of this engine's own signals

LONG entry candle (all must hold on the last CLOSED bar)
  1. Strong bull candle : close>open, body>=50% of range, close in top 35% of range,
                          range between 0.6 and 4.0 x ATR
  2. Trigger            : close > previous bar's high
  3. Size cap           : candle range <= 7% (weekly/monthly use a scaled cap). Intraday and
                          daily bars also need the DAY move <= 7%. A confirmed momentum spike may use a 10% candle-range cap.
  4. Context (>=1)      : tight base | low near bottom 40% of prior 30-bar range | pullback
Score (0-100) = 25 + 5 x points
    candle quality (0-3) + context (1-5) + pivot (0-4)
    + confluence (0-4: above 20EMA, RSI turning, volume>=1.3x, 20/50 EMA stack)
    - overextension penalty (0-2: >2.5 ATR from 20EMA, RSI>75 / <25)
    +/-10 for higher-timeframe (daily) agreement on the live bar.
SHORT is the exact mirror image.

What changed vs v2 (see CHANGES.md):
  * completed_bars: last 1h/4h bar of the day was treated as "still forming" until 16:15/17:15
    because the NSE session ends at 15:30. Bar end is now clipped to the session close.
    Weekly/monthly bars are complete at their last session close, not the next period start.
  * Relative volume is time-of-day matched for intraday bars (the 09:15 bar is compared to
    other 09:15 bars, not to the quiet midday average) and excludes the current bar from
    its own baseline.
  * RSI no longer returns NaN on a pure up-run (it is 100).
  * Pivots derived from a partial first period are discarded (they were silently wrong).
  * StructPos for SHORT used the LONG breakout test; fixed.
  * Pivot targets are only accepted within a sane R range (T1 1-3R, T2 2-5R); otherwise plain R.
  * Overextension penalty + EMA-stack confluence added; dead code removed.
  * backtest_entries added (next-bar-open entry, stop-first on ambiguity, costs, no overlap).

v3.1 (reference-candle ranking) - see CHANGES_v3_1 notes at the bottom of this file:
  * Strong-body ("marubozu-type") candles like the 4-Dec-2026 HCLTECH (bounce) and COFORGE
    (trend continuation) daily candles now pass the gate WITHOUT needing a base/pullback, and
    receive a quality + reference-similarity bonus so they
    rank at the top of every timeframe's scan (fin1 sorts by TechnicalScore).
  * Extra columns: CandleQuality, RefSimilarity, BodyRatioPct, ClosePosPct, AdverseWickPct,
    BodyVsAvg20, GapPct, CandleSetup.  Existing columns/API are unchanged.

v3.2 (sector move + day behaviour): sector_context_map() builds, for the SAME timeframe being
scanned, the sector's move (median of the stock's scanned peers), % of peers moving the same way,
the stock's move vs its sector, and - intraday - VWAP side and day-range position. detect/evaluate
take an optional sector_ctx and add up to +20 / -15 points (tags + Sec* columns). Backward compatible.

v3.8 (pivot-to-pivot candle, SWIGGY 10-Dec-2026 type): a candle whose body fills the space between two ADJACENT
pivot levels (opens at the lower pivot, closes at the upper pivot, both gaps small and nearly equal; mirror for
shorts) plus a same-bar momentum score. Own gate (no "close > previous high" / base needed), up to +20 score,
Tier 2 when momentum >= 60 and the usual extension / RSI / gap / volume / sector checks pass.
Tune PP_* constants at the top. New columns: PivotZoneLower/Upper, PPOpenGapPct, PPCloseGapPct, PPFillPct,
PPMomentum, PPScore.

v3.9: 7% normal range/session move limit; confirmed high-volume momentum spikes have an independent
entry gate and up to 10% range allowance, including pivot-to-pivot candles. Tier 3 remains highest.
TechnicalScore is an evidence score, not a win probability.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple
from threading import RLock

import numpy as np
import pandas as pd

from intraday_acceleration import latest_acceleration, merge_live, FIELDS as ACCELERATION_FIELDS

IST = "Asia/Kolkata"
INTRADAY_TFS = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
MIN_BARS = 32
MIN_SCORE = 50.0

MAX_CANDLE_PCT = 7.0
MAX_CANDLE_PCT_BY_TF = {"1w": 12.0, "1mo": 20.0}
MAX_DAY_MOVE_PCT = 7.0

EMA_STACK_WARMUP = 50      # bars before the 20/50 EMA stack is trusted
EXTENSION_ATR = 2.5        # chasing filter: distance from 20 EMA in ATRs
T1_RANGE_R = (1.0, 3.0)    # pivot targets must sit inside these R multiples
T2_RANGE_R = (2.0, 5.0)

# ---- v3.1: strong-body reference candles (4-Dec-2026 daily candles, open/high/low/close)
REF_CANDLES = (
    (1392.30, 1441.00, 1392.30, 1438.80),   # HCLTECH  - bounce after a dip, opened at the low
    (2076.00, 2123.70, 2069.90, 2122.00),   # COFORGE  - continuation near the 52-week high
)
PREMIUM_BODY = 0.80              # body / range
PREMIUM_CPOS = 0.90              # close within top 10% (bottom 10% for shorts) of range
PREMIUM_BODY_VS_AVG = 1.3        # body vs average body of prior 20 bars
PREMIUM_MAX_RANGE_PCT = 7.0      # same as MAX_CANDLE_PCT (4-Dec refs: HCL range 3.5%, Coforge 2.6%)
PREMIUM_MAX_DAY_MOVE_PCT = 7.0    # same as MAX_DAY_MOVE_PCT (4-Dec refs: HCL +4.4%, Coforge +2.8%)
# Momentum-spike route: proposed thresholds, subject to out-of-sample validation.
# 7% is the hard session-move ceiling; the wider range is a separate exception.
SPIKE_MAX_RANGE_PCT = 10.0
SPIKE_MIN_RVOL = 2.5
SPIKE_MIN_BODY = 0.40
SPIKE_MIN_CLOSE_POS = 0.70
SPIKE_MIN_DAILY_MOVE = 2.0
SPIKE_MIN_INTRADAY_MOVE = 0.5
SPIKE_MAX_BONUS = 20.0
MAX_REF_BONUS = 30.0             # max score points added for candle quality + reference match
GAP_EXHAUST_PCT = 2.5            # gap in trade direction above this loses 3 points
_SCORE_KNEE = 85.0               # soft ceiling so strong setups do not all tie at exactly 100

# ---- v3.7: red-leg reversal ("HCLTECH 4-Dec type"): >=2 opposite-colour candles, then a strong candle that
# recaptures the whole leg on expanding volume.  Verified on real NSE daily data:
#   HCLTECH 4-Dec-2026 : 3 red bars (1-3 Dec) -> O1392.30 H1441.00 L1392.30 C1438.80, vol 5.11M vs 2.07M on the red bars
#   TITAN   7-Dec-2026 : red/green/red (not a run), closes under the leg's open, vol 0.81M (~0.7x avg) -> NOT this type
RL_MIN_RUN = 2                   # consecutive opposite-colour candles immediately before the entry candle
RL_MAX_RUN = 6                   # longer runs are counted up to this many bars
RL_MIN_LEG_ATR = 0.6             # size of the leg (pre-run close -> last run close) in ATRs, otherwise it is noise
RL_VOL_RATIO = 1.3               # entry volume vs the average volume of the run bars (ignored when no volume data)
RL_MAX_BONUS = 12.0              # max score points added (0.12 x RedLegScore)

# ---- v3.8: pivot-to-pivot candle (SWIGGY 10-Dec-2026 type): the body fills the whole space between two
# ADJACENT pivot levels - opens at the lower pivot, closes at the upper pivot (mirror for shorts) - with momentum.
PP_EDGE_TOL = 0.15               # open / close must sit within this share of the zone height from their pivot
PP_BALANCE = 0.10                # |open-gap - close-gap| (as share of zone height) must be <= this ("nearly equal")
PP_MIN_FILL = 0.70               # body must cover at least this share of the zone height
PP_LEVEL_EPS = 0.002             # price tolerance (0.2%) when deciding which pivot the open / close belongs to
PP_GAP_ATR = (0.5, 4.0)          # zone height must be 0.5-4 ATR (tiny zones fit any candle; huge zones are not "filled")
PP_MIN_RANGE_ATR = 0.4           # candle range must be at least this many ATRs (not a doji)
PP_MIN_MOM = 40.0                # momentum score (0-100) needed for the shape to count
PP_MAX_BONUS = 20.0              # max score points added (0.20 x PPScore)

# ---- v3.2: sector move + day behaviour context (computed from the scanned universe itself)
SECTOR_MIN_PEERS = 3             # other scanned members needed in the sector (excluding the stock)
SECTOR_EXCLUDE = {"Diversified", "Unclassified", "", None}   # not real sectors -> neutral
SECTOR_ADJ_RANGE = (-15.0, 20.0)  # total sector/day score adjustment is clipped to this range

_SESSION_CLOSE = pd.Timedelta(hours=15, minutes=30)
_PIVOT_PERIOD = {"1m": "D", "3m": "D", "5m": "D", "10m": "D", "15m": "D", "30m": "D",
                 "1h": "W", "4h": "W", "1d": "M", "1w": "Y", "1mo": "Y"}
_OHLCV = ["Open", "High", "Low", "Close", "Volume"]

# Process-wide locks survive Streamlit reruns and limit simultaneous heavy scans.
SCAN_LOCK = RLock()
YAHOO_LOCK = RLock()


# ------------------------------------------------------------------ helpers
def _as_ist(index) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(index)
    return idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)


def candle_end_times(index, tf: str) -> pd.DatetimeIndex:
    """Convert provider OPEN timestamps to NSE candle CLOSE timestamps."""
    idx = _as_ist(index)
    day0 = idx.normalize()
    if tf in INTRADAY_TFS:
        nominal = idx + pd.Timedelta(minutes=INTRADAY_TFS[tf])
        sess_close = day0 + _SESSION_CLOSE
        return nominal.where(~((nominal > sess_close) & (idx < sess_close)), sess_close)
    if tf == "1d":
        return day0 + _SESSION_CLOSE
    if tf == "1w":
        return day0 + pd.to_timedelta(np.maximum(4 - idx.weekday.to_numpy(), 0), unit="D") + _SESSION_CLOSE
    if tf == "1mo":
        month_end = day0 + pd.offsets.MonthEnd(0)
        weekend = np.maximum(month_end.weekday.to_numpy() - 4, 0)
        return month_end - pd.to_timedelta(weekend, unit="D") + _SESSION_CLOSE
    return idx


def completed_bars(df: pd.DataFrame, tf: str, now: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Use the same end-time calculation for signals and display metadata."""
    if df is None or df.empty:
        return df
    now = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    now = now.tz_localize(IST) if now.tzinfo is None else now.tz_convert(IST)
    return df[np.asarray(candle_end_times(df.index, tf) <= now)]


def expected_completed_end(tf: str, now: Optional[pd.Timestamp] = None) -> Optional[pd.Timestamp]:
    """Normal NSE weekday session boundary; no fabricated holiday/provider data.

    Holidays and exceptional sessions need an exchange calendar, not assumed bars.
    """
    now = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    now = now.tz_localize(IST) if now.tzinfo is None else now.tz_convert(IST)
    day = now.normalize()
    if tf == "1w":
        friday = day + pd.Timedelta(days=4 - now.weekday()) + _SESSION_CLOSE
        return friday if now >= friday else friday - pd.Timedelta(days=7)
    if tf == "1mo":
        month_end = day + pd.offsets.MonthEnd(0)
        last_weekday = month_end - pd.Timedelta(days=max(month_end.weekday() - 4, 0)) + _SESSION_CLOSE
        if now >= last_weekday:
            return last_weekday
        month_end = day.replace(day=1) - pd.Timedelta(days=1)
        return month_end - pd.Timedelta(days=max(month_end.weekday() - 4, 0)) + _SESSION_CLOSE
    if tf not in INTRADAY_TFS and tf != "1d":
        return None
    start = day + pd.Timedelta(hours=9, minutes=15)
    close = day + _SESSION_CLOSE
    if now.weekday() < 5 and now >= close:
        return close
    if tf in INTRADAY_TFS and now.weekday() < 5 and now >= start:
        minutes = INTRADAY_TFS[tf]
        count = int((now - start) // pd.Timedelta(minutes=minutes))
        if count:
            return start + pd.Timedelta(minutes=count * minutes)
    day -= pd.Timedelta(days=1)
    while day.weekday() >= 5:
        day -= pd.Timedelta(days=1)
    return day + _SESSION_CLOSE


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    d = df[_OHLCV].apply(pd.to_numeric, errors="coerce")
    d["Volume"] = d["Volume"].fillna(0)
    d = d.dropna(subset=["Open", "High", "Low", "Close"])
    # impossible candles (bad ticks) would poison ATR/range logic
    ok = (d["High"] >= d[["Open", "Close", "Low"]].max(axis=1)) & (d["Low"] <= d[["Open", "Close", "High"]].min(axis=1))
    return d[ok & (d["Low"] > 0)]


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rsi = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    rsi = rsi.mask((dn == 0) & (up > 0), 100.0).mask((dn == 0) & (up == 0), 50.0)
    return rsi


def _atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _rvol(v: pd.Series, tf: str, n: int = 20) -> pd.Series:
    """Relative volume vs PRIOR bars. Intraday: matched to the same time-of-day slot."""
    base = v.shift(1).rolling(n, min_periods=5).mean()
    out = v / base.where(base > 0)
    if tf in INTRADAY_TFS:
        idx = pd.DatetimeIndex(v.index)
        days = idx.normalize()
        slots = (idx.hour * 60 + idx.minute).to_numpy()
        try:  # days x time-of-day grid -> rolling mean over PRIOR days for each slot (fully vectorised)
            wide = pd.Series(v.to_numpy(dtype=float), index=pd.MultiIndex.from_arrays([days, slots])).unstack()
            prior = wide.shift(1).rolling(n, min_periods=3).mean().to_numpy()
            r, c = wide.index.get_indexer(days), wide.columns.get_indexer(slots)
            slot_base = pd.Series(prior[r, c], index=v.index)
            out = (v / slot_base.where(slot_base > 0)).fillna(out)
        except Exception:
            pass  # duplicate timestamps etc.: keep the plain rolling baseline
    return out.replace([np.inf, -np.inf], np.nan)


def _prior_period_pivots(d: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Standard pivots from the previous COMPLETE period, aligned to every bar."""
    cols = ["P", "R1", "R2", "R3", "S1", "S2", "S3"]
    empty = pd.DataFrame(np.nan, index=d.index, columns=cols)
    freq = _PIVOT_PERIOD.get(tf)
    if not freq:
        return empty
    try:
        idx = pd.DatetimeIndex(d.index)
        naive = idx.tz_localize(None) if idx.tz is not None else idx
        per = naive.to_period(freq)
        g = pd.DataFrame({"H": d["High"].values, "L": d["Low"].values, "C": d["Close"].values}, index=per)
        agg = g.groupby(level=0).agg(H=("H", "max"), L=("L", "min"), C=("C", "last")).shift(1)
        if len(agg) > 1:
            agg.iloc[1] = np.nan  # first period in the sample is usually partial -> unreliable
        lv = agg.reindex(per)
        H, L, C = lv["H"].values, lv["L"].values, lv["C"].values
        P = (H + L + C) / 3
        return pd.DataFrame({"P": P, "R1": 2 * P - L, "R2": P + (H - L), "R3": H + 2 * (P - L),
                             "S1": 2 * P - H, "S2": P - (H - L), "S3": L - 2 * (H - P)}, index=d.index)
    except Exception:
        return empty


def _day_move_pct(d: pd.DataFrame, tf: str) -> pd.Series:
    """Move vs previous trading day's close, in % (intraday and daily bars)."""
    if tf == "1d":
        return (d["Close"] / d["Close"].shift(1) - 1) * 100
    if tf in INTRADAY_TFS:
        day = pd.DatetimeIndex(d.index).date
        last = d["Close"].groupby(day).last().shift(1)
        prev = pd.Series(last.reindex(day).values, index=d.index)
        return (d["Close"] / prev - 1) * 100
    return pd.Series(np.nan, index=d.index)


def _ramp(x, lo: float, hi: float) -> np.ndarray:
    """0 at <= lo, 1 at >= hi, linear in between. NaN -> 0."""
    a = np.asarray(x, dtype=float)
    return np.nan_to_num(np.clip((a - lo) / (hi - lo), 0.0, 1.0), nan=0.0)


_REF_VECS = np.array([[abs(c - o) / (h - l), (c - l) / (h - l), (h - c) / (h - l), (o - l) / (h - l)]
                      for o, h, l, c in REF_CANDLES])   # body, close-pos, adverse wick, open-edge


def _candle_quality(body_ratio, cp_dir, adverse, open_edge, body_vs_avg, rvol) -> Tuple[np.ndarray, np.ndarray]:
    """Direction-aware strong-body quality (0-100) and similarity (0-1) to the reference candles."""
    q = (_ramp(body_ratio, 0.55, 0.92) * 30 + _ramp(cp_dir, 0.70, 0.96) * 25
         + (1 - _ramp(adverse, 0.04, 0.25)) * 15 + (1 - _ramp(open_edge, 0.03, 0.25)) * 10
         + _ramp(body_vs_avg, 1.0, 2.2) * 10 + _ramp(rvol, 1.0, 2.5) * 10)
    vec = np.nan_to_num(np.column_stack([body_ratio, cp_dir, adverse, open_edge]).astype(float), nan=1.0)
    dist = np.min([np.abs(vec - r).mean(axis=1) for r in _REF_VECS], axis=0)
    sim = 1.0 - np.clip(dist / 0.25, 0.0, 1.0)
    return q, sim


def _price_action(d: pd.DataFrame, tf: str) -> Dict[str, Dict[str, np.ndarray]]:
    """v3.3 price action, identical rules on every timeframe (bars of the scanned timeframe only).
    Score 0-100 per side: breakout 25 + range expansion 20 + engulfing/inside-bar break 20
    + swing structure (higher-low / lower-high) 20 + key level (PDH/PDL intraday, 50-bar high/low otherwise) 15."""
    O, H, L, C = d["Open"], d["High"], d["Low"], d["Close"]
    rng = H - L
    pO, pH, pL, pC = O.shift(1), H.shift(1), L.shift(1), C.shift(1)
    hh20, ll20 = H.shift(1).rolling(20, min_periods=15).max(), L.shift(1).rolling(20, min_periods=15).min()
    hh8, ll8 = H.shift(1).rolling(8, min_periods=6).max(), L.shift(1).rolling(8, min_periods=6).min()
    avg_rng = rng.shift(1).rolling(10, min_periods=5).mean()
    expand = (rng / avg_rng.where(avg_rng > 0)).to_numpy(dtype=float)
    exp_pts = _ramp(expand, 1.0, 1.6) * 20
    ib = (pH <= H.shift(2)) & (pL >= L.shift(2))                       # previous bar was an inside bar
    eng_l, eng_s = (pC < pO) & (C >= pO) & (O <= pC), (pC > pO) & (C <= pO) & (O >= pC)
    ibo_l, ibo_s = ib & (C > pH), ib & (C < pL)
    st_l = L.shift(1).rolling(3, min_periods=3).min() > L.shift(4).rolling(3, min_periods=3).min()
    st_s = H.shift(1).rolling(3, min_periods=3).max() < H.shift(4).rolling(3, min_periods=3).max()
    if tf in INTRADAY_TFS:
        day = pd.DatetimeIndex(d.index).date
        lv_h = pd.Series(H.groupby(day).max().shift(1).reindex(day).values, index=d.index)
        lv_l = pd.Series(L.groupby(day).min().shift(1).reindex(day).values, index=d.index)
        lvl_name = ("prev-day high", "prev-day low")
    else:
        lv_h, lv_l = H.shift(1).rolling(50, min_periods=30).max(), L.shift(1).rolling(50, min_periods=30).min()
        lvl_name = ("50-bar high", "50-bar low")

    def b(x):
        return x.fillna(False).to_numpy(dtype=bool)
    out = {}
    for side, brk20, brk8, eng, ibo, st, lvl in (
            ("LONG", C > hh20, C > hh8, eng_l, ibo_l, st_l, C > lv_h),
            ("SHORT", C < ll20, C < ll8, eng_s, ibo_s, st_s, C < lv_l)):
        brk20, brk8, eng, ibo, st, lvl = b(brk20), b(brk8), b(eng), b(ibo), b(st), b(lvl)
        score = (25 * brk20 + 12 * (brk8 & ~brk20) + exp_pts + 20 * (eng | ibo) + 20 * st + 15 * lvl).astype(float)
        out[side] = dict(score=score, brk20=brk20, brk8=brk8, eng=eng, ibo=ibo, struct=st, level=lvl,
                         expand=expand, lvl_name=lvl_name[0] if side == "LONG" else lvl_name[1])
    return out


def _base_breakout(d: pd.DataFrame, atr: pd.Series, piv: pd.DataFrame, ema20: pd.Series, ema50: pd.Series,
                   body_ratio: np.ndarray, cp: np.ndarray, ext_up: np.ndarray, ext_dn: np.ndarray,
                   bounce_l: np.ndarray, reject_s: np.ndarray) -> Dict[str, Dict[str, np.ndarray]]:
    """v3.4 base-breakout entry candle (ICICIBANK / HINDZINC / VEDL examples), same rules on every timeframe.
    Structure score 0-100 per side:
      compression before the candle 30 (prior 6 bars smaller than ATR, tight box)
    + location 25 (base at support / range bottom, or tight base inside a trend; mirrored for shorts)
    + pivot 25 (reclaims or sits just above the prior-period pivot; just under it = 12; no pivot data = 12)
    + trigger 20 (directional candle, body>=45%, close in the outer 30%, closes beyond the prior 3 bars, 0.7-3 ATR, not extended).
    `shape` = compression + location + trigger all present."""
    O, H, L, C = d["Open"], d["High"], d["Low"], d["Close"]
    rng = H - L
    a = atr.to_numpy(dtype=float)
    mean_rng6 = rng.shift(1).rolling(6, min_periods=5).mean().to_numpy(dtype=float)
    hh8, ll8 = H.shift(1).rolling(8, min_periods=6).max(), L.shift(1).rolling(8, min_periods=6).min()
    hh30, ll30 = H.shift(1).rolling(30, min_periods=20).max(), L.shift(1).rolling(30, min_periods=20).min()
    box = (hh8 - ll8).to_numpy(dtype=float)
    comp = (mean_rng6 <= 0.9 * a) & (box <= 4.5 * a)
    comp_pts = _ramp(1 - mean_rng6 / a, 0.05, 0.40) * 30
    hi3 = H.shift(1).rolling(3, min_periods=3).max().to_numpy(dtype=float)
    lo3 = L.shift(1).rolling(3, min_periods=3).min().to_numpy(dtype=float)
    c_, pc = C.to_numpy(dtype=float), C.shift(1).to_numpy(dtype=float)
    r_ = rng.to_numpy(dtype=float)
    sized = (r_ >= 0.7 * a) & (r_ <= 3.0 * a)
    P = piv["P"].to_numpy(dtype=float)
    pk = np.isfinite(P)
    up_trend = ((C > ema20) & (ema20 > ema50)).to_numpy(dtype=bool)
    dn_trend = ((C < ema20) & (ema20 < ema50)).to_numpy(dtype=bool)
    tight_box = box <= 4.5 * a
    out = {}
    with np.errstate(invalid="ignore"):
        for side in ("LONG", "SHORT"):
            if side == "LONG":
                trig = (c_ > O.to_numpy(dtype=float)) & (body_ratio >= 0.45) & (cp >= 0.70) & (c_ > hi3) & sized & (ext_up == 0)
                loc_support = bounce_l | (((ll8.to_numpy(dtype=float) - ll30.to_numpy(dtype=float)) / a) <= 1.5)
                loc = loc_support | (up_trend & tight_box)
                reclaim = (pc < P) & (c_ >= P)
                above_near = (c_ >= P) & ((c_ - P) <= 1.5 * a)
                below_near = (c_ < P) & ((P - c_) <= 0.5 * a)
            else:
                trig = (c_ < O.to_numpy(dtype=float)) & (body_ratio >= 0.45) & (cp >= 0.70) & (c_ < lo3) & sized & (ext_dn == 0)
                loc_support = reject_s | (((hh30.to_numpy(dtype=float) - hh8.to_numpy(dtype=float)) / a) <= 1.5)
                loc = loc_support | (dn_trend & tight_box)
                reclaim = (pc > P) & (c_ <= P)
                above_near = (c_ <= P) & ((P - c_) <= 1.5 * a)
                below_near = (c_ > P) & ((c_ - P) <= 0.5 * a)
            piv_pts = np.where(~pk, 12.0, np.where(reclaim | above_near, 25.0, np.where(below_near, 12.0, 0.0)))
            comp_b, loc_b, trig_b = np.nan_to_num(comp, nan=0).astype(bool), np.nan_to_num(loc, nan=0).astype(bool), np.nan_to_num(trig, nan=0).astype(bool)
            score = np.where(trig_b, np.nan_to_num(comp_pts) * comp_b + 25 * loc_b + piv_pts + 20, 0.0)
            out[side] = dict(score=score.astype(float), shape=comp_b & loc_b & trig_b, comp=comp_b,
                             support=np.nan_to_num(loc_support, nan=0).astype(bool),
                             pivot=np.nan_to_num(reclaim | above_near, nan=0).astype(bool))
    return out


def _min_dist(x: np.ndarray, levels: np.ndarray) -> np.ndarray:
    """Distance from x to the nearest level (NaN levels ignored; inf when none is available)."""
    dist = np.abs(x[:, None] - levels)
    return np.where(np.isnan(dist), np.inf, dist).min(axis=1)


def _support_reversal(d: pd.DataFrame, atr: pd.Series, piv: pd.DataFrame, body_ratio: np.ndarray,
                      cp: np.ndarray, ext_up: np.ndarray, ext_dn: np.ndarray) -> Dict[str, Dict[str, np.ndarray]]:
    """v3.5 support-reversal entry candle (TECHM / HAL examples), same rules on every timeframe.
    Pullback into support, a rejection wick in the last 4 bars, then a directional candle that closes beyond
    the previous 2 bars and reclaims (or sits at) the prior-period pivot. Score 0-100 per side:
      support 30 (pullback >= 1.5 ATR from the 10-bar extreme, low within 1 ATR of S1-S3 / 30-bar low; mirrored for shorts)
    + rejection wick 20 + pivot 25 (reclaim / just above 25, just under 12, no pivot data 12) + trigger 25.
    `shape` = pullback + support + trigger."""
    O, H, L, C = d["Open"], d["High"], d["Low"], d["Close"]
    rng = H - L
    a = atr.to_numpy(dtype=float)
    r_ = rng.to_numpy(dtype=float)
    o_, h_, l_, c_ = (x.to_numpy(dtype=float) for x in (O, H, L, C))
    pc = C.shift(1).to_numpy(dtype=float)
    hh10, ll10 = H.shift(1).rolling(10, min_periods=8).max().to_numpy(dtype=float), L.shift(1).rolling(10, min_periods=8).min().to_numpy(dtype=float)
    hh5, ll5 = H.shift(1).rolling(8, min_periods=6).max().to_numpy(dtype=float), L.shift(1).rolling(8, min_periods=6).min().to_numpy(dtype=float)   # 8-bar swing extreme
    hh30, ll30 = H.shift(1).rolling(30, min_periods=20).max().to_numpy(dtype=float), L.shift(1).rolling(30, min_periods=20).min().to_numpy(dtype=float)
    hi2 = H.shift(1).rolling(2, min_periods=2).max().to_numpy(dtype=float)
    lo2 = L.shift(1).rolling(2, min_periods=2).min().to_numpy(dtype=float)
    P = piv["P"].to_numpy(dtype=float)
    pk = np.isfinite(P)
    sized = (r_ >= 0.7 * a) & (r_ <= 3.0 * a)
    with np.errstate(invalid="ignore", divide="ignore"):
        lw = (np.minimum(o_, c_) - l_) / np.where(r_ > 0, r_, np.nan)
        uw = (h_ - np.maximum(o_, c_)) / np.where(r_ > 0, r_, np.nan)
        rej_l = pd.Series(((lw >= 0.40) & (cp >= 0.40)).astype(float)).rolling(4, min_periods=1).max().to_numpy() > 0
        rej_s = pd.Series(((uw >= 0.40) & (cp <= 0.60)).astype(float)).rolling(4, min_periods=1).max().to_numpy() > 0
        out = {}
        for side in ("LONG", "SHORT"):
            if side == "LONG":
                depth = (hh10 - ll5) / a
                lv = np.column_stack([piv[k].to_numpy(dtype=float) for k in ("S1", "S2", "S3")])
                near_lv = _min_dist(ll5, lv) <= 1.0 * a
                sup = near_lv | ((ll5 - ll30) <= 0.5 * a)
                trig = (c_ > o_) & (body_ratio >= 0.45) & (cp >= 0.70) & (c_ > hi2) & sized & (ext_up == 0)
                rej = rej_l
                reclaim = (pc < P) & (c_ >= P)
                above_near = (c_ >= P) & ((c_ - P) <= 1.5 * a)
                below_near = (c_ < P) & ((P - c_) <= 0.5 * a)
            else:
                depth = (hh5 - ll10) / a
                lv = np.column_stack([piv[k].to_numpy(dtype=float) for k in ("R1", "R2", "R3")])
                near_lv = _min_dist(hh5, lv) <= 1.0 * a
                sup = near_lv | ((hh30 - hh5) <= 0.5 * a)
                trig = (c_ < o_) & (body_ratio >= 0.45) & (cp >= 0.70) & (c_ < lo2) & sized & (ext_dn == 0)
                rej = rej_s
                reclaim = (pc > P) & (c_ <= P)
                above_near = (c_ <= P) & ((P - c_) <= 1.5 * a)
                below_near = (c_ > P) & ((c_ - P) <= 0.5 * a)
            pb = np.nan_to_num(depth, nan=0.0) >= 1.5
            sup_b = np.nan_to_num(sup, nan=0).astype(bool)
            trig_b = np.nan_to_num(trig, nan=0).astype(bool)
            piv_pts = np.where(~pk, 12.0, np.where(reclaim | above_near, 25.0, np.where(below_near, 12.0, 0.0)))
            sup_pts = 20 * sup_b + 10 * _ramp(np.nan_to_num(depth, nan=0.0), 1.5, 3.0)
            score = np.where(trig_b, sup_pts * pb + 20 * rej + piv_pts + 25, 0.0)
            out[side] = dict(score=score.astype(float), shape=pb & sup_b & trig_b, rej=np.asarray(rej, dtype=bool),
                             pivot=np.nan_to_num(reclaim | above_near, nan=0).astype(bool))
    return out


def _red_leg_reversal(d: pd.DataFrame, atr: pd.Series, body_ratio: np.ndarray, cp: np.ndarray) -> Dict[str, Dict[str, np.ndarray]]:
    """v3.7 red-leg reversal (HCLTECH 4-Dec-2026 type), identical rules on every timeframe.

    LONG: the bars right before the entry candle are a run of >= RL_MIN_RUN RED candles (close < open);
          the entry candle is a strong green candle that recaptures the leg:
            * closes above the OPEN of the first red bar of the run          (full recapture)
            * closes above the close that preceded the run                   (pre-leg close reclaimed)
          and volume expands versus the run bars.  SHORT is the exact mirror (run of green candles).
    Score 0-100: run length 30 + leg size 25 + full recapture 25 + pre-leg close reclaimed 10 + volume expansion 10.
    `shape` = run >= RL_MIN_RUN + leg >= RL_MIN_LEG_ATR + full recapture + strong candle (body >= 65%, close in outer 20%).
    `vol_ok` is True when volume is >= RL_VOL_RATIO x the run's average (or when no volume data exists)."""
    O, H, L, C, V = d["Open"], d["High"], d["Low"], d["Close"], d["Volume"]
    n = len(d)
    o_, c_, v_ = (x.to_numpy(dtype=float) for x in (O, C, V))
    a = atr.to_numpy(dtype=float)
    out = {}
    for side in ("LONG", "SHORT"):
        opp = (c_ < o_) if side == "LONG" else (c_ > o_)          # run colour = opposite of the trade
        run = np.zeros(n, dtype=int)                              # run length ending at the PREVIOUS bar
        cnt = 0
        for i in range(n):
            run[i] = min(cnt, RL_MAX_RUN)
            cnt = cnt + 1 if opp[i] else 0
        first_open = np.full(n, np.nan)
        pre_close = np.full(n, np.nan)
        last_close = np.full(n, np.nan)
        run_vol = np.full(n, np.nan)
        for i in range(1, n):
            k = run[i]
            if k >= 1:
                first_open[i] = o_[i - k]
                last_close[i] = c_[i - 1]
                if i - k - 1 >= 0:
                    pre_close[i] = c_[i - k - 1]
                run_vol[i] = np.nanmean(v_[i - k:i])
        sg = 1.0 if side == "LONG" else -1.0
        with np.errstate(invalid="ignore", divide="ignore"):
            ref_start = np.where(np.isfinite(pre_close), pre_close, first_open)
            leg_atr = sg * (ref_start - last_close) / a                      # leg depth against the trade, in ATRs
            leg_pct = sg * (ref_start - last_close) / ref_start * 100
            full = sg * (c_ - first_open) > 0                                 # closes beyond the first run bar's open
            pre_ok = np.isfinite(pre_close) & (sg * (c_ - pre_close) > 0)     # pre-leg close reclaimed
            span = sg * (first_open - last_close)
            recapture_pct = np.where(span > 0, sg * (c_ - last_close) / span * 100, np.nan)
            vol_ratio = np.where(run_vol > 0, v_ / run_vol, np.nan)
            vol_known = np.isfinite(vol_ratio)
            vol_ok = (~vol_known) | (vol_ratio >= RL_VOL_RATIO)
            strong = (body_ratio >= 0.65) & ((cp >= 0.80) if side == "LONG" else (cp <= 0.20))
            leg_ok = np.nan_to_num(leg_atr, nan=0.0) >= RL_MIN_LEG_ATR
            shape = (run >= RL_MIN_RUN) & leg_ok & np.nan_to_num(full, nan=0).astype(bool) & np.nan_to_num(strong, nan=0).astype(bool)
            score = np.where(
                run >= RL_MIN_RUN,
                30 * _ramp(run, 1, 3) + 25 * _ramp(np.nan_to_num(leg_atr, nan=0.0), 0.5, 1.5)
                + 25 * np.nan_to_num(full, nan=0).astype(float) + 10 * pre_ok.astype(float)
                + 10 * _ramp(np.nan_to_num(vol_ratio, nan=1.0), 1.0, 2.0) * vol_known,
                0.0)
        out[side] = dict(score=score.astype(float), shape=np.asarray(shape, dtype=bool), run=run,
                         leg_pct=leg_pct, recapture=recapture_pct, vol_ratio=vol_ratio,
                         vol_ok=np.asarray(vol_ok, dtype=bool), full=np.nan_to_num(full, nan=0).astype(bool),
                         pre_ok=np.asarray(pre_ok, dtype=bool))
    return out


def _pivot_to_pivot(d: pd.DataFrame, atr: pd.Series, piv: pd.DataFrame, ema20: pd.Series,
                    rsi: pd.Series, rvol: pd.Series) -> Dict[str, Dict[str, np.ndarray]]:
    """v3.8 pivot-to-pivot candle (SWIGGY 10-Dec-2026 type), identical rules on every timeframe.

    LONG : a bullish candle whose body fills the space between two ADJACENT pivot levels
             * lower = highest pivot <= open (+0.2%), upper = lowest pivot >= close (-0.2%)
             * no other pivot level inside the zone
             * open within PP_EDGE_TOL of the zone height from the lower pivot
             * close within PP_EDGE_TOL of the zone height from the upper pivot
             * the two distances are nearly equal (|diff| <= PP_BALANCE)   <- "nearly equal upper / lower gap"
             * body covers >= PP_MIN_FILL of the zone
           SHORT is the exact mirror (opens at the upper pivot, closes at the lower pivot).
    Momentum 0-100 (same bar): close beyond previous close 20 + RSI moving with the trade and on the right side
    of 50 20 + close on the right side of the 20 EMA 20 + relative volume 1.0->1.8x 25 + 3-bar move 0->1 ATR 15.
    Score 0-100: fill 25 + open tightness 20 + close tightness 20 + balance 15 + momentum 20.
    `shape` = geometry + momentum >= PP_MIN_MOM."""
    O, H, L, C = (d[c].to_numpy(dtype=float) for c in ("Open", "High", "Low", "Close"))
    a = atr.to_numpy(dtype=float)
    n = len(d)
    rng = H - L
    lv = np.column_stack([piv[k].to_numpy(dtype=float) for k in ("P", "R1", "R2", "R3", "S1", "S2", "S3")])
    pc = np.concatenate([[np.nan], C[:-1]])
    c3 = np.concatenate([[np.nan] * 3, C[:-3]]) if n > 3 else np.full(n, np.nan)
    e20 = ema20.to_numpy(dtype=float)
    r_ = rsi.to_numpy(dtype=float)
    r_prev = np.concatenate([[np.nan], r_[:-1]])
    rv = rvol.to_numpy(dtype=float)
    out: Dict[str, Dict[str, np.ndarray]] = {}
    nan_v = np.full(n, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        for side in ("LONG", "SHORT"):
            sg = 1.0 if side == "LONG" else -1.0
            bottom, top = (O, C) if side == "LONG" else (C, O)          # body bottom / body top
            body_dir = (C > O) if side == "LONG" else (C < O)
            below = np.where(lv <= (bottom * (1 + PP_LEVEL_EPS))[:, None], lv, -np.inf)
            above = np.where(lv >= (top * (1 - PP_LEVEL_EPS))[:, None], lv, np.inf)
            lower, upper = below.max(axis=1), above.min(axis=1)
            ok_lv = np.isfinite(lower) & np.isfinite(upper) & (upper > lower)
            lower, upper = np.where(ok_lv, lower, np.nan), np.where(ok_lv, upper, np.nan)
            gap = upper - lower
            inside = ((lv > (lower * (1 + 1e-6))[:, None]) & (lv < (upper * (1 - 1e-6))[:, None])).any(axis=1)
            start_d = np.abs((O - lower) if side == "LONG" else (upper - O)) / gap     # opening edge -> its pivot
            end_d = np.abs((upper - C) if side == "LONG" else (C - lower)) / gap       # closing edge -> its pivot
            fill = np.abs(C - O) / gap
            diff = np.abs(start_d - end_d)
            gap_ok = (gap >= PP_GAP_ATR[0] * a) & (gap <= PP_GAP_ATR[1] * a)
            geo = (ok_lv & ~inside & gap_ok & body_dir & (rng >= PP_MIN_RANGE_ATR * a)
                   & (start_d <= PP_EDGE_TOL) & (end_d <= PP_EDGE_TOL)
                   & (diff <= PP_BALANCE) & (fill >= PP_MIN_FILL))
            mom = (20 * (sg * (C - pc) > 0)
                   + 20 * ((sg * (r_ - r_prev) > 0) & ((r_ > 50) if side == "LONG" else (r_ < 50)))
                   + 20 * (sg * (C - e20) > 0)
                   + 25 * _ramp(rv, 1.0, 1.8)
                   + 15 * _ramp(sg * (C - c3) / a, 0.0, 1.0)).astype(float)
            score = (25 * _ramp(fill, 0.60, 0.90) + 20 * (1 - _ramp(start_d, 0.03, PP_EDGE_TOL))
                     + 20 * (1 - _ramp(end_d, 0.03, PP_EDGE_TOL)) + 15 * (1 - _ramp(diff, 0.02, PP_BALANCE))
                     + 20 * mom / 100.0)
            geo = np.nan_to_num(geo, nan=0).astype(bool)
            shape = geo & (mom >= PP_MIN_MOM)
            out[side] = dict(score=np.where(geo, score, 0.0).astype(float), shape=shape, geo=geo, mom=mom,
                             lower=lower, upper=upper, start_d=start_d, end_d=end_d, fill=fill)
    return out


def explain_bar(df: pd.DataFrame, tf: str, pos: int = -1, sector_ctx: Optional[Dict] = None) -> List[Dict]:
    """Debug helper: why a specific (circled) candle is / is not an entry. Returns the signal rows for that
    bar with min_score=0 (both sides). Empty list = the candle failed the basic entry-candle gate
    (bullish/bearish body>=50%, close in outer 35%, 0.6-4 ATR, closes beyond the previous bar)."""
    return detect(df, tf, positions=[pos], min_score=0, sector_ctx=sector_ctx)


def rank_scan(df: pd.DataFrame) -> pd.DataFrame:
    """Final scanner order: Tier 3 red-leg reversal first; momentum spikes preferred within each tier; then score and volume."""
    if df is None or df.empty or "TechnicalScore" not in df.columns:
        return df
    # The new live 5m route is a separate priority; existing tier order is unchanged for all other rows.
    keys = [k for k in ("PremiumTier", "MomentumSpike", "TechnicalScore", "RelativeVolume20") if k in df.columns]
    if "AccelerationPriority" in df.columns:
        priority = pd.to_numeric(df["AccelerationPriority"], errors="coerce").fillna(0)
        if priority.gt(0).any():
            df = df.copy()
            df["_accel_priority_sort"] = priority
            df["_accel_score_sort"] = pd.to_numeric(df.get("AccelerationScore", pd.Series(0, index=df.index)), errors="coerce").where(priority.gt(0), 0).fillna(0)
            order = ["_accel_priority_sort", "_accel_score_sort"] + keys
            return df.sort_values(order, ascending=False, na_position="last", kind="stable").drop(columns=order[:2]).reset_index(drop=True)
    return df.sort_values(by=keys, ascending=[False] * len(keys), na_position="last").reset_index(drop=True)


def _soft_cap(s: float) -> float:
    """Identity up to the knee, then smoothly approaches 100 (keeps ordering, avoids 100-ties)."""
    if s <= _SCORE_KNEE:
        return s
    span = 100.0 - _SCORE_KNEE
    return _SCORE_KNEE + span * float(np.tanh((s - _SCORE_KNEE) / span))


def _bar_stats(df: pd.DataFrame, tf: str, now) -> Optional[Dict]:
    """Small summary of the last COMPLETED bar: bar move, day move, VWAP/day-range position, gap."""
    if df is None or len(df) < 3:
        return None
    if tf in INTRADAY_TFS:
        tail = 2 * int(np.ceil(375 / INTRADAY_TFS[tf])) + 5      # today + previous session
    else:
        tail = 12
    d = completed_bars(df.tail(tail), tf, now)
    if d is None or d.empty:
        return None
    d = _clean(d)
    if len(d) < 2:
        return None
    c, pc = float(d["Close"].iloc[-1]), float(d["Close"].iloc[-2])
    out = dict(bar=(c / pc - 1) * 100, day=np.nan, vwap=np.nan, pos=np.nan, gap=np.nan)
    if tf in INTRADAY_TFS:
        days = pd.DatetimeIndex(d.index).normalize()
        m = np.asarray(days == days[-1])
        td, prior = d[m], d[~m]
        if len(prior):
            pdc = float(prior["Close"].iloc[-1])
            out["day"] = (c / pdc - 1) * 100                      # move vs previous session close
            out["gap"] = (float(td["Open"].iloc[0]) / pdc - 1) * 100
        vol = td["Volume"].to_numpy(float)
        tp = ((td["High"] + td["Low"] + td["Close"]) / 3).to_numpy(float)
        if vol.sum() > 0:
            out["vwap"] = (c / ((tp * vol).sum() / vol.sum()) - 1) * 100
        hi, lo = float(td["High"].max()), float(td["Low"].min())
        if hi > lo:
            out["pos"] = (c - lo) / (hi - lo)                     # 1 = at the day high so far
    else:
        out["day"] = out["bar"]                                   # daily/weekly/monthly: the bar is the period
    return out


def sector_context_map(frames: Dict[str, pd.DataFrame], tf: str, now, sector_of: Dict[str, str],
                       skip=(), daily_bias: Optional[Dict[str, str]] = None) -> Dict[str, Dict]:
    """
    Per-ticker sector context for the SAME timeframe being scanned, built from the scanned frames
    (no extra API calls). Sector move = median of the stock's PEERS (leave-one-out, so a stock never
    confirms itself). Also returns the stock's own day behaviour and, if daily_bias is given, the share
    of sector members whose daily trend is LONG / SHORT (higher-timeframe sector trend).
    """
    stats: Dict[str, Tuple[str, Dict]] = {}
    for t, df in frames.items():
        sec = sector_of.get(t)
        if t in skip or sec in SECTOR_EXCLUDE:
            continue
        try:
            st = _bar_stats(df, tf, now)
        except Exception:
            st = None
        if st:
            stats[t] = (sec, st)
    by_sec: Dict[str, List[str]] = {}
    for t, (sec, _) in stats.items():
        by_sec.setdefault(sec, []).append(t)
    out: Dict[str, Dict] = {}
    for sec, members in by_sec.items():
        if len(members) < SECTOR_MIN_PEERS + 1:
            continue
        for t in members:
            peers = [m for m in members if m != t]
            bars = np.array([stats[m][1]["bar"] for m in peers], float)
            days = np.array([stats[m][1]["day"] for m in peers], float)
            bars, days = bars[np.isfinite(bars)], days[np.isfinite(days)]
            if len(bars) < SECTOR_MIN_PEERS or len(days) < SECTOR_MIN_PEERS:
                continue
            s_ = stats[t][1]
            ctx = dict(sector=sec, peers=len(peers),
                       sec_bar=float(np.median(bars)), sec_day=float(np.median(days)),
                       br_bar=float((bars > 0).mean()), br_day=float((days > 0).mean()),
                       stock_bar=s_["bar"], stock_day=s_["day"], vwap_rel=s_["vwap"],
                       day_pos=s_["pos"], gap=s_["gap"])
            if daily_bias:
                ctx["htf_long"] = sum(daily_bias.get(m) == "LONG" for m in members) / len(members)
                ctx["htf_short"] = sum(daily_bias.get(m) == "SHORT" for m in members) / len(members)
            out[t] = ctx
    return out


def _sector_adjust(side: str, ctx: Dict) -> Tuple[float, List[str], Dict]:
    """Direction-aware score adjustment + evidence tags + output fields from the sector/day context."""
    sg = 1.0 if side == "LONG" else -1.0
    fin = np.isfinite
    pts, tags = 0.0, []
    sd = sg * ctx.get("sec_day", np.nan)                 # sector day move in trade direction (%)
    sb = sg * ctx.get("sec_bar", np.nan)                 # sector same-timeframe bar move in trade direction
    br = ctx.get("br_day", np.nan)
    br = br if sg > 0 else (1 - br if fin(br) else br)  # share of peers moving in trade direction
    name = ctx.get("sector", "Sector")
    if fin(sd) and fin(br):
        if sd > 0:
            pts += 10 * float(_ramp(sd, 0.15, 1.0)) * float(_ramp(br, 0.45, 0.75))
            if sd >= 0.15 and br >= 0.5:
                tags.append(f"Sector {'up' if sg > 0 else 'down'}-move ({name} {ctx['sec_day']:+.2f}%, {br * 100:.0f}% peers aligned)")
        elif sd < 0:
            pts -= 8 * float(_ramp(-sd, 0.10, 0.80))
            if sd <= -0.10:
                tags.append(f"Sector against trade ({name} {ctx['sec_day']:+.2f}%)")
    if fin(sb):
        if sb > 0.03:
            pts += 4
        elif sb < -0.03:
            pts -= 4
    st_day, sc_day = ctx.get("stock_day", np.nan), ctx.get("sec_day", np.nan)
    rs = sg * (st_day - sc_day) if fin(st_day) and fin(sc_day) else np.nan
    if fin(rs):
        if rs >= 0.5:
            pts += 4
            tags.append("Leader vs sector")
        elif fin(sd) and sd > 0.3 and rs < 0:
            tags.append("Follows sector (not leading)")
    vw, dp = ctx.get("vwap_rel", np.nan), ctx.get("day_pos", np.nan)
    if fin(vw):
        if sg * vw > 0:
            pts += 3
            tags.append("Above VWAP" if sg > 0 else "Below VWAP")
        else:
            pts -= 3
            tags.append("Wrong side of VWAP")
    if fin(dp):
        pd_ = dp if sg > 0 else 1 - dp
        if pd_ >= 0.75:
            pts += 2
            tags.append("Closing near day " + ("high" if sg > 0 else "low"))
    hl, hs = ctx.get("htf_long"), ctx.get("htf_short")
    if hl is not None and hs is not None:
        al, op = (hl, hs) if sg > 0 else (hs, hl)
        if al >= 0.6:
            pts += 4
            tags.append("Sector daily trend agrees")
        elif op >= 0.6:
            pts -= 4
            tags.append("Sector daily trend against")
    pts = float(np.clip(pts, *SECTOR_ADJ_RANGE))
    fields = dict(
        ScanSector=name, SecContextStatus="Available",
        SecDayMovePct=round(float(sc_day), 2) if fin(sc_day) else np.nan,
        SecBarMovePct=round(float(ctx["sec_bar"]), 2) if fin(ctx.get("sec_bar", np.nan)) else np.nan,
        SecBreadthPct=round(float(ctx["br_day"]) * 100, 1) if fin(ctx.get("br_day", np.nan)) else np.nan,
        StockVsSecDayPct=round(float(st_day - sc_day), 2) if fin(st_day) and fin(sc_day) else np.nan,
        VwapRelPct=round(float(vw), 2) if fin(vw) else np.nan,
        DayRangePosPct=round(float(dp) * 100, 1) if fin(dp) else np.nan,
        SecScoreAdj=round(pts, 1))
    return pts, tags, fields


def _i(x) -> np.ndarray:
    if isinstance(x, pd.Series):
        x = x.fillna(False).to_numpy()
    return np.asarray(x, dtype=bool).astype(int)


def _nearest_targets(side: str, close: float, risk: float, levels: List[float]) -> Tuple[float, float, str]:
    """Nearest pivot giving a sane T1 (1-3R) then T2 (2-5R, beyond T1); otherwise plain R multiples."""
    sign = 1 if side == "LONG" else -1
    lv = sorted({x for x in levels if np.isfinite(x)}, reverse=(side == "SHORT"))
    dist = [(x, sign * (x - close) / risk) for x in lv if sign * (x - close) > 0]  # levels ahead of price
    t1 = next((x for x, r in dist if T1_RANGE_R[0] <= r <= T1_RANGE_R[1]), None)
    t2 = next((x for x, r in dist if T2_RANGE_R[0] <= r <= T2_RANGE_R[1]
               and t1 is not None and sign * (x - t1) > 0), None)
    b1 = b2 = "Pivot"
    if t1 is None:
        t1, b1 = close + sign * risk, "1R"
    if t2 is None:
        t2, b2 = close + sign * 2 * risk, "2R"
    return float(t1), float(t2), (b1 if b1 == b2 else f"T1 {b1} / T2 {b2}")


def _day_keys(index) -> np.ndarray:
    return pd.DatetimeIndex(index).date


# ------------------------------------------------------------ core detector
def detect(df: pd.DataFrame, tf: str, positions: Optional[List[int]] = None,
           daily_bias: Optional[str] = None, min_score: float = MIN_SCORE,
           sector_ctx: Optional[Dict] = None) -> List[Dict]:
    """Find entry candles. positions = integer bar positions to test (default: every bar)."""
    if df is None or df.empty:
        return []
    d = _clean(df)
    n = len(d)
    if n < MIN_BARS:
        return []

    O, H, L, C, V = (d[c] for c in _OHLCV)
    atr = _atr(d)
    rng = H - L
    cpos = (C - L) / rng.where(rng > 0)
    body = C - O
    day_move = _day_move_pct(d, tf)
    rng_pct = rng / L * 100

    cap = MAX_CANDLE_PCT_BY_TF.get(tf, MAX_CANDLE_PCT)
    size_ok = rng_pct <= cap
    if tf in INTRADAY_TFS or tf == "1d":
        size_ok = size_ok & (day_move.abs() <= MAX_DAY_MOVE_PCT).fillna(False)
    size_ok = size_ok.fillna(False)

    sized = (rng >= 0.6 * atr) & (rng <= 4.0 * atr)
    prevH, prevL, prevC = H.shift(1), L.shift(1), C.shift(1)

    # v3.1: strong-body ("premium") candle shape = the 4-Dec HCLTECH / COFORGE type
    absb = body.abs()
    body_ratio = absb / rng.where(rng > 0)
    avg_body = absb.shift(1).rolling(20, min_periods=8).mean()
    body_vs_avg = absb / avg_body.where(avg_body > 0)
    prem_l = ((C > O) & (body_ratio >= PREMIUM_BODY) & (cpos >= PREMIUM_CPOS)
              & (body_vs_avg >= PREMIUM_BODY_VS_AVG)).fillna(False)
    prem_s = ((C < O) & (body_ratio >= PREMIUM_BODY) & (cpos <= 1 - PREMIUM_CPOS)
              & (body_vs_avg >= PREMIUM_BODY_VS_AVG)).fillna(False)
    if tf in INTRADAY_TFS or tf == "1d":
        size_ok_prem = ((rng_pct <= PREMIUM_MAX_RANGE_PCT) & (day_move.abs() <= PREMIUM_MAX_DAY_MOVE_PCT)).fillna(False)
    else:
        size_ok_prem = size_ok

    l_gate = ((C > O) & (body >= 0.5 * rng) & (cpos >= 0.65) & sized & (C > prevH)
              & (size_ok | (prem_l & size_ok_prem))).fillna(False).to_numpy()
    s_gate = ((C < O) & (-body >= 0.5 * rng) & (cpos <= 0.35) & sized & (C < prevL)
              & (size_ok | (prem_s & size_ok_prem))).fillna(False).to_numpy()
    ema20, ema50 = _ema(C, 20), _ema(C, 50)
    rsi = _rsi(C)
    rvol = _rvol(V, tf)
    piv = _prior_period_pivots(d, tf)
    # v3.8: pivot-to-pivot candle has its own gate - it does NOT need "close > previous high" (the Swiggy
    # example need not close beyond the previous bar) nor a base/pullback context.
    PP = _pivot_to_pivot(d, atr, piv, ema20, rsi, rvol)
    spike_l = pd.Series(False, index=d.index)
    spike_s = pd.Series(False, index=d.index)
    if tf in INTRADAY_TFS or tf == "1d":
        macd = _ema(C, 12) - _ema(C, 26)
        hist = macd - _ema(macd, 9)
        sma20 = C.rolling(20, min_periods=20).mean()
        min_move = SPIKE_MIN_DAILY_MOVE if tf == "1d" else SPIKE_MIN_INTRADAY_MOVE
        # Prior ATR normalizes the size of the actual close-to-close impulse.
        impulse = C - prevC
        common = ((rng_pct <= SPIKE_MAX_RANGE_PCT) & sized &
                  (day_move.abs() <= MAX_DAY_MOVE_PCT) &
                  (rvol >= SPIKE_MIN_RVOL) & (body_ratio >= SPIKE_MIN_BODY) &
                  (impulse.abs() >= 0.5 * atr.shift(1)))
        spike_l = (common & (C > O) & ( (C > prevH) | PP["LONG"]["shape"] ) &
                   (cpos >= SPIKE_MIN_CLOSE_POS) & (day_move >= min_move) &
                   (C > sma20) & (rsi >= 45) & (rsi <= 70) & (hist > 0)).fillna(False)
        spike_s = (common & (C < O) & ( (C < prevL) | PP["SHORT"]["shape"] ) &
                   (cpos <= 1 - SPIKE_MIN_CLOSE_POS) & (day_move <= -min_move) &
                   (C < sma20) & (rsi >= 30) & (rsi <= 55) & (hist < 0)).fillna(False)
    spike = {"LONG": spike_l.to_numpy(dtype=bool), "SHORT": spike_s.to_numpy(dtype=bool)}
    size_pp = size_ok.to_numpy(dtype=bool)
    pp_gate = {side: PP[side]["shape"] & (size_pp | spike[side]) for side in ("LONG", "SHORT")}
    if positions is not None and list(positions) == [-1] and not (
            l_gate[-1] or s_gate[-1] or pp_gate["LONG"][-1] or pp_gate["SHORT"][-1]
            or spike["LONG"][-1] or spike["SHORT"][-1]):
        return []
    hh30, ll30 = H.shift(1).rolling(30, min_periods=20).max(), L.shift(1).rolling(30, min_periods=20).min()
    hh8, ll8 = H.shift(1).rolling(8, min_periods=6).max(), L.shift(1).rolling(8, min_periods=6).min()
    prev_ema20 = ema20.shift(1)
    span30 = (hh30 - ll30).where(lambda s: s > 0)
    base_tight = (hh8 - ll8) <= 4.5 * atr
    warm = np.arange(n) >= EMA_STACK_WARMUP
    rsi_prev = rsi.shift(1)
    vol_ok = _i(rvol >= 1.3)
    ext_up = _i((C - ema20) / atr > EXTENSION_ATR)
    ext_dn = _i((ema20 - C) / atr > EXTENSION_ATR)
    PA = _price_action(d, tf)                                 # v3.3 price action on THIS timeframe
    prem_arr = {"LONG": prem_l.to_numpy(), "SHORT": prem_s.to_numpy()}

    # -------- LONG
    l_pos = (L - ll30) / span30
    l_ctx = 2 * _i(base_tight) + 2 * _i(l_pos <= 0.40) + _i(prevC < prev_ema20)
    l_q = _i(cpos >= 0.8) + _i(body >= 0.65 * rng) + _i(rng >= 0.9 * atr)
    l_bounce = np.zeros(n, dtype=bool)
    for k in ("S1", "S2", "S3"):
        l_bounce |= _i(((L - piv[k]).abs() <= 0.5 * atr) & (C > piv[k])).astype(bool)
    l_reclaimP = _i((prevC < piv["P"]) & (C >= piv["P"]))
    l_piv = np.minimum(4, 2 * l_reclaimP + 2 * l_bounce.astype(int) + _i((prevC < piv["R1"]) & (C >= piv["R1"])))
    l_conf = (_i(C > ema20) + _i((rsi > rsi_prev) & (rsi > 35) & (rsi < 70)) + vol_ok
              + _i(ema20 > ema50) * warm)
    l_pen = ext_up + _i(rsi > 75)

    # -------- SHORT (mirror)
    s_pos = (H - ll30) / span30
    s_ctx = 2 * _i(base_tight) + 2 * _i(s_pos >= 0.60) + _i(prevC > prev_ema20)
    s_q = _i(cpos <= 0.2) + _i(-body >= 0.65 * rng) + _i(rng >= 0.9 * atr)
    s_reject = np.zeros(n, dtype=bool)
    for k in ("R1", "R2", "R3"):
        s_reject |= _i(((H - piv[k]).abs() <= 0.5 * atr) & (C < piv[k])).astype(bool)
    s_loseP = _i((prevC > piv["P"]) & (C <= piv["P"]))
    s_piv = np.minimum(4, 2 * s_loseP + 2 * s_reject.astype(int) + _i((prevC > piv["S1"]) & (C <= piv["S1"])))
    s_conf = (_i(C < ema20) + _i((rsi < rsi_prev) & (rsi < 65) & (rsi > 30)) + vol_ok
              + _i(ema20 < ema50) * warm)
    s_pen = ext_dn + _i(rsi < 25)

    # v3.1: a strong-body candle no longer needs a base/pullback. Trend-continuation breakouts
    # (price above a rising 20/50 EMA stack) are allowed when the candle itself is strong.
    l_trend = ((C > ema20) & (ema20 > ema50)).to_numpy() & warm
    s_trend = ((C < ema20) & (ema20 < ema50)).to_numpy() & warm
    strong_l = ((body_ratio >= 0.65) & (cpos >= 0.80)).fillna(False).to_numpy()
    strong_s = ((body_ratio >= 0.65) & (cpos <= 0.20)).fillna(False).to_numpy()
    l_cont = l_trend & strong_l
    s_cont = s_trend & strong_s
    bra_g, cp_g = body_ratio.to_numpy(dtype=float), cpos.to_numpy(dtype=float)
    BB = _base_breakout(d, atr, piv, ema20, ema50, bra_g, cp_g, ext_up, ext_dn,
                        np.asarray(l_bounce, dtype=bool), np.asarray(s_reject, dtype=bool))      # v3.4
    SR = _support_reversal(d, atr, piv, bra_g, cp_g, ext_up, ext_dn)                            # v3.5
    RL = _red_leg_reversal(d, atr, bra_g, cp_g)                                                  # v3.7
    l_gate = l_gate & ((l_ctx >= 1) | prem_l.to_numpy() | l_cont | BB["LONG"]["shape"] | SR["LONG"]["shape"] | RL["LONG"]["shape"])
    s_gate = s_gate & ((s_ctx >= 1) | prem_s.to_numpy() | s_cont | BB["SHORT"]["shape"] | SR["SHORT"]["shape"] | RL["SHORT"]["shape"])
    l_gate = l_gate | pp_gate["LONG"] | spike["LONG"]                     # v3.8 pivot-to-pivot candle
    s_gate = s_gate | pp_gate["SHORT"] | spike["SHORT"]

    # v3.1: quality / reference similarity / gap (direction-aware)
    rvol_a = rvol.to_numpy(dtype=float)
    bra, bva = body_ratio.to_numpy(dtype=float), body_vs_avg.to_numpy(dtype=float)
    cp_a = cpos.to_numpy(dtype=float)
    oe_l = ((O - L) / rng.where(rng > 0)).to_numpy(dtype=float)
    oe_s = ((H - O) / rng.where(rng > 0)).to_numpy(dtype=float)
    gap_a = ((O / prevC - 1) * 100).to_numpy(dtype=float)
    q_l, sim_l = _candle_quality(bra, cp_a, 1 - cp_a, oe_l, bva, rvol_a)
    q_s, sim_s = _candle_quality(bra, 1 - cp_a, cp_a, oe_s, bva, rvol_a)
    bonus_l = _ramp(q_l, 55, 95) * (0.8 * MAX_REF_BONUS + 0.2 * MAX_REF_BONUS * sim_l)
    bonus_s = _ramp(q_s, 55, 95) * (0.8 * MAX_REF_BONUS + 0.2 * MAX_REF_BONUS * sim_s)
    extra = {"LONG": dict(q=q_l, sim=sim_l, bonus=bonus_l, cp=cp_a, adv=1 - cp_a, gap=gap_a, cont=l_cont),
             "SHORT": dict(q=q_s, sim=sim_s, bonus=bonus_s, cp=1 - cp_a, adv=cp_a, gap=-gap_a, cont=s_cont)}

    sides = (("LONG", l_gate, l_ctx + l_q + l_piv + l_conf - l_pen, l_ctx, l_pos.to_numpy(dtype=float)),
             ("SHORT", s_gate, s_ctx + s_q + s_piv + s_conf - s_pen, s_ctx, s_pos.to_numpy(dtype=float)))

    pos_list = range(n) if positions is None else [p if p >= 0 else n + p for p in positions]
    last_pos = n - 1
    A = {k: v.to_numpy(dtype=float) for k, v in dict(
        O=O, H=H, L=L, C=C, atr=atr, rsi=rsi, rvol=rvol, hh8=hh8, ll8=ll8, rng_pct=rng_pct,
        ema20=ema20, prevC=prevC).items()}
    PV = {k: piv[k].to_numpy(dtype=float) for k in piv.columns}
    ts_index = d.index
    out: List[Dict] = []

    def _r(x, nd=2):
        return round(float(x), nd) if np.isfinite(x) else np.nan

    for i in pos_list:
        if i < MIN_BARS - 1 or i >= n:
            continue
        for side, gate, raw_arr, ctx_arr, pos_arr in sides:
            if not gate[i]:
                continue
            ex = extra[side]
            score = 25 + 5 * int(raw_arr[i])
            score += float(ex["bonus"][i])                       # v3.1 quality + reference match
            is_spike = bool(spike[side][i])
            spike_bonus = min(SPIKE_MAX_BONUS, 10.0 + 10.0 * float(_ramp(rvol_a[i], SPIKE_MIN_RVOL, 5.0))) if is_spike else 0.0
            score += spike_bonus
            pa = PA[side]
            pa_i = float(pa["score"][i])
            score += 0.10 * pa_i                                 # v3.3 price action: up to +10
            bb, sr = BB[side], SR[side]
            bb_i, sr_i = float(bb["score"][i]), float(sr["score"][i])
            bb_shape, sr_shape = bool(bb["shape"][i]), bool(sr["shape"][i])
            str_i = max(bb_i if bb_shape else 0.0, sr_i if sr_shape else 0.0)
            score += 0.06 * str_i                                # v3.4/3.5 structure (base breakout / support reversal): up to +6
            rl = RL[side]
            rl_i = float(rl["score"][i])
            rl_shape = bool(rl["shape"][i])
            if rl_shape:
                score += RL_MAX_BONUS * rl_i / 100.0             # v3.7 red-leg reversal: up to +12
            pp = PP[side]
            pp_i, pp_shape = float(pp["score"][i]), bool(pp["shape"][i]) and bool(pp_gate[side][i])
            if pp_shape:
                score += PP_MAX_BONUS * pp_i / 100.0             # v3.8 pivot-to-pivot candle: up to +20
            if np.isfinite(ex["gap"][i]) and ex["gap"][i] > GAP_EXHAUST_PCT:
                score -= 3                                       # exhaustion gap in trade direction
            if daily_bias in ("LONG", "SHORT") and i == last_pos:
                score += 10 if daily_bias == side else -10
            sec_pts, sec_tags, sec_f = 0.0, [], {}
            if sector_ctx and i == last_pos:                     # v3.2 sector move + day behaviour
                sec_pts, sec_tags, sec_f = _sector_adjust(side, sector_ctx)
                score += sec_pts
            score = float(np.clip(_soft_cap(score), 0, 100))
            if score < min_score:
                continue
            close, a = A["C"][i], A["atr"][i]
            if not np.isfinite(a) or a <= 0:
                continue
            if side == "LONG":
                risk = float(np.clip(close - (A["L"][i] - 0.1 * a), 0.5 * a, 2.5 * a))
                levels = [PV[k][i] for k in ("P", "R1", "R2", "R3")]
                stop = close - risk
            else:
                risk = float(np.clip((A["H"][i] + 0.1 * a) - close, 0.5 * a, 2.5 * a))
                levels = [PV[k][i] for k in ("P", "S1", "S2", "S3")]
                stop = close + risk
            t1, t2, basis = _nearest_targets(side, close, risk, levels)

            tight = bool(base_tight.iloc[i])
            extreme = bool(pos_arr[i] <= 0.40) if side == "LONG" else bool(pos_arr[i] >= 0.60)
            ema_prev = A["ema20"][i - 1] if i > 0 else np.nan
            pullback = (A["prevC"][i] < ema_prev) if side == "LONG" else (A["prevC"][i] > ema_prev)
            Pi = PV["P"][i]
            tags = []
            if tight: tags.append("Tight base")
            if extreme: tags.append("Near range bottom" if side == "LONG" else "Near range top")
            if not tags and pullback: tags.append("Pullback" if side == "LONG" else "Rally")
            if side == "LONG":
                if l_bounce[i]: tags.append("Bounce from S1-S3")
                if np.isfinite(Pi) and A["prevC"][i] < Pi <= close: tags.append("Reclaims pivot")
            else:
                if s_reject[i]: tags.append("Rejected at R1-R3")
                if np.isfinite(Pi) and A["prevC"][i] > Pi >= close: tags.append("Loses pivot")
            rv = A["rvol"][i]
            if np.isfinite(rv) and rv >= 1.3: tags.append("Volume>=1.3x")
            if (ext_up[i] if side == "LONG" else ext_dn[i]): tags.append("Extended (chasing risk)")
            if daily_bias in ("LONG", "SHORT") and i == last_pos:
                tags.append("Daily trend agrees" if daily_bias == side else "Against daily trend")

            main = ("Base breakout candle" if tags and tags[0] == "Tight base" else
                    "Reversal candle" if tags and tags[0] in ("Near range bottom", "Near range top", "Pullback", "Rally")
                    else "Entry candle")
            qv, sv = float(ex["q"][i]), float(ex["sim"][i])
            if not tags and bool(ex["cont"][i]):
                tags.append("Trend continuation")
            if qv >= 70:
                tags.append("Strong-body candle")
                if main == "Entry candle":
                    main = "Strong-body candle"
            if qv >= 70 and sv >= 0.70:
                tags.append("Matches 4-Dec HCL/Coforge candle")
            up = side == "LONG"
            if pa["brk20"][i]: tags.append("Breaks 20-bar " + ("high" if up else "low"))
            elif pa["brk8"][i]: tags.append("Breaks 8-bar " + ("high" if up else "low"))
            if pa["eng"][i]: tags.append("Engulfs previous candle")
            if pa["ibo"][i]: tags.append("Inside-bar breakout" if up else "Inside-bar breakdown")
            if pa["struct"][i]: tags.append("Higher-low structure" if up else "Lower-high structure")
            if pa["level"][i]: tags.append("Beyond " + pa["lvl_name"])
            if np.isfinite(pa["expand"][i]) and pa["expand"][i] >= 1.3: tags.append("Range expansion")
            # ---- v3.6 unified Tier-2 confluence: every pattern, every timeframe, same factor checks
            rv_ok = (not np.isfinite(rv)) or rv >= 1.0                                  # volume
            sec_known = bool(sector_ctx) and i == last_pos
            sec_ok = True                                                               # sector not against the trade
            if sec_known:
                sec_ok = sec_pts >= 0 and not any(t.startswith("Sector against") for t in sec_tags)
            vwap_known = any(t in ("Above VWAP", "Below VWAP", "Wrong side of VWAP") for t in sec_tags)
            vwap_ok = "Wrong side of VWAP" not in sec_tags                              # intraday VWAP side
            ext_ok = not bool(ext_up[i] if up else ext_dn[i])                           # not extended
            rsi_i = A["rsi"][i]
            rsi_ok = (not np.isfinite(rsi_i)) or (rsi_i <= 75 if up else rsi_i >= 25)   # RSI not exhausted
            gap_ok = not (np.isfinite(ex["gap"][i]) and ex["gap"][i] > GAP_EXHAUST_PCT)  # no exhaustion gap
            tier, names = 0, []
            ref_top = False
            if bool(prem_arr[side][i]):
                tier = 1
                names.append("Reference candle")
                tags.append("Premium candle")
                ref_top = sv >= 0.70
            top_struct = False
            if bb_shape and bb_i >= 55:
                names.append("Base breakout")
                tags.append("Compression before entry")
                tags.append("Base at support" if bb["support"][i] else "Base inside trend")
                if bb["pivot"][i]: tags.append("At/over pivot")
                tier = max(tier, 1)
                top_struct |= bb_i >= 70
            if sr_shape and sr_i >= 55:
                names.append("Support reversal")
                tags.append("Pullback to support" if up else "Rally to resistance")
                if sr["rej"][i]: tags.append("Rejection wick")
                if sr["pivot"][i] and "At/over pivot" not in tags: tags.append("At/over pivot")
                tier = max(tier, 1)
                top_struct |= sr_i >= 80     # stricter than base breakout: pullback reversals are more common
            if pp_shape:
                names.append("Pivot-to-pivot")
                tags.append(f"Pivot-to-pivot candle ({pp['fill'][i] * 100:.0f}% of zone filled)")
                tags.append(f"Opens at lower pivot {pp['lower'][i]:.2f}, closes at upper pivot {pp['upper'][i]:.2f}" if up
                            else f"Opens at upper pivot {pp['upper'][i]:.2f}, closes at lower pivot {pp['lower'][i]:.2f}")
                tags.append(f"Momentum {pp['mom'][i]:.0f}/100")
                tier = max(tier, 1)
            has_struct = any(nm not in ("Reference candle", "Pivot-to-pivot") for nm in names)
            core_ok = rv_ok and sec_ok and vwap_ok                  # needed by every Tier-2 path
            struct_ok = ext_ok and rsi_ok and gap_ok                # extra for base / support entries
            ref_pass = ref_top and pa_i >= 40
            struct_pass = top_struct and pa_i >= 25 and struct_ok
            if core_ok and (ref_pass or struct_pass):
                tier = 2
                if ref_pass: tags.append("TOP: reference candle + price action")
                if struct_pass: tags.append("TOP: structure entry (base/support + PA + sector)")
            if pp_shape and core_ok and ext_ok and rsi_ok and gap_ok and float(pp["mom"][i]) >= 60:
                tier = max(tier, 2)
                tags.append("TOP: pivot-to-pivot candle + momentum")
            # ---- v3.7 TIER 3 (top priority, every timeframe): HCLTECH-type red-leg reversal
            rl_type = False
            if rl_shape:
                names.append("Red-leg reversal")
                tags.append(f"{int(rl['run'][i])} {'red' if up else 'green'} candles before entry")
                if rl["pre_ok"][i]: tags.append("Pre-leg close reclaimed")
                if np.isfinite(rl["recapture"][i]): tags.append(f"Recaptures {rl['recapture'][i]:.0f}% of leg")
                if np.isfinite(rl["vol_ratio"][i]) and rl["vol_ratio"][i] >= RL_VOL_RATIO:
                    tags.append(f"Volume {rl['vol_ratio'][i]:.1f}x the {'red' if up else 'green'} bars")
                tier = max(tier, 1)
                # no price-action gate here: a V-bounce does not break a 20-bar high, so the breakout-biased PA score
                # would reject the very candle this tier is meant to rank first (RedLegScore replaces it).
                rl_type = bool(bool(prem_arr[side][i]) and rl["vol_ok"][i] and core_ok and ext_ok and rsi_ok and gap_ok)
                if rl_type:
                    tier = 3
                    tags.append("TOP-1: HCLTECH-type red-leg reversal")
            if is_spike:
                names.append("Momentum spike")
                tags.append(f"Momentum spike: {rv:.2f}x prior volume; pivot-to-pivot or breakout confirmation")
                tier = max(tier, 2 if core_ok and struct_ok else 1)
                if not (rl_shape or pp_shape):
                    main = "Momentum spike"
            pattern = "+".join(dict.fromkeys(names))
            htf = "-"
            if daily_bias in ("LONG", "SHORT") and i == last_pos:
                htf = "\u2713" if daily_bias == side else "\u2717"
            def _ck(name, ok, known=True):
                return f"{name}{'\u2713' if ok else '\u2717'}" if known else f"{name}-"
            tier_checks = " ".join([
                _ck("PA", rl_shape or pp_shape or is_spike or pa_i >= (25 if has_struct else 40)), _ck("Vol", rv_ok, np.isfinite(rv)),
                _ck("Sector", sec_ok, sec_known), _ck("VWAP", vwap_ok, vwap_known),
                _ck("Ext", ext_ok), _ck("RSI", rsi_ok), _ck("Gap", gap_ok), f"HTF{htf}",
                _ck("Leg", rl_shape and bool(rl["vol_ok"][i]), rl_shape)])
            if np.isfinite(ex["gap"][i]) and ex["gap"][i] > GAP_EXHAUST_PCT:
                tags.append("Large gap (exhaustion risk)")
            if rl_shape:
                cset = "Red-leg reversal"
            elif pp_shape:
                cset = "Pivot-to-pivot"
            elif is_spike:
                cset = "Momentum spike"
            elif main in ("Reversal candle",) or (tags and tags[0] in ("Near range bottom", "Near range top", "Pullback", "Rally")):
                cset = "Bounce"
            elif tags and tags[0] == "Tight base":
                cset = "Base breakout"
            elif bool(ex["cont"][i]):
                cset = "Continuation"
            else:
                cset = "Momentum"
            tags.extend(sec_tags)
            grade = "A" if score >= 70 else ("B" if score >= 55 else "C")
            h8, l8 = A["hh8"][i], A["ll8"][i]
            broke = (np.isfinite(h8) and close > h8) if side == "LONG" else (np.isfinite(l8) and close < l8)
            out.append({
                "Timestamp_dt": ts_index[i],
                "Direction": side,
                "Pattern": f"{'Bull' if side == 'LONG' else 'Bear'} {main}",
                "Setup": f"{'Long' if side == 'LONG' else 'Short'} - {main}" + (f" ({tags[0]})" if tags else ""),
                "TechnicalScore": round(score, 1), "Grade": grade,
                "TechnicalEvidence": "; ".join(tags) if tags else "Entry candle",
                "Close": round(close, 2), "StopLoss": round(stop, 2),
                "Target1R": round(t1, 2), "Target2R": round(t2, 2), "TargetBasis": basis,
                "RiskPct": round(risk / close * 100, 2),
                "RewardRisk": round(abs(t1 - close) / risk, 2),
                "PremiumTier": tier, "PriceActionScore": _r(pa_i, 0),
                "MomentumSpike": int(is_spike), "MomentumSpikeBonus": _r(spike_bonus),
                "EntryPattern": pattern, "StructureScore": _r(str_i, 0),
                "TierChecks": tier_checks,
                "PriorRedRun": int(rl["run"][i]), "RedLegScore": _r(rl_i, 0),
                "RedLegPct": _r(rl["leg_pct"][i]), "RecapturePct": _r(rl["recapture"][i], 0),
                "VolVsRunBars": _r(rl["vol_ratio"][i]),
                "PivotZoneLower": _r(pp["lower"][i]) if pp_shape else np.nan,
                "PivotZoneUpper": _r(pp["upper"][i]) if pp_shape else np.nan,
                "PPOpenGapPct": _r(pp["start_d"][i] * 100, 1) if pp_shape else np.nan,
                "PPCloseGapPct": _r(pp["end_d"][i] * 100, 1) if pp_shape else np.nan,
                "PPFillPct": _r(pp["fill"][i] * 100, 1) if pp_shape else np.nan,
                "PPMomentum": _r(pp["mom"][i], 0) if pp_shape else np.nan,
                "PPScore": _r(pp_i, 0) if pp_shape else np.nan,
                "CandleQuality": _r(qv, 1), "RefSimilarity": _r(sv * 100, 1), "CandleSetup": cset,
                "BodyRatioPct": _r(bra[i] * 100, 1), "ClosePosPct": _r(ex["cp"][i] * 100, 1),
                "AdverseWickPct": _r(ex["adv"][i] * 100, 1), "BodyVsAvg20": _r(bva[i]),
                "GapPct": _r(gap_a[i]),
                **(sec_f or {"ScanSector": np.nan, "SecContextStatus": "Unavailable (no sector peers / not provided)",
                             "SecDayMovePct": np.nan, "SecBarMovePct": np.nan, "SecBreadthPct": np.nan,
                             "StockVsSecDayPct": np.nan, "VwapRelPct": np.nan, "DayRangePosPct": np.nan,
                             "SecScoreAdj": 0.0}),
                "CandleRangePct": _r(A["rng_pct"][i]),
                "ATR14": round(a, 2),
                "RSI14": _r(A["rsi"][i]),
                "RelativeVolume20": _r(rv),
                "PivotP": _r(Pi), "PivotS1": _r(PV["S1"][i]), "PivotR1": _r(PV["R1"][i]),
                "ConsolidationHigh": _r(h8), "ConsolidationLow": _r(l8),
                "ConsolRangePct": _r((h8 - l8) / l8 * 100) if np.isfinite(h8) and np.isfinite(l8) and l8 > 0 else np.nan,
                "StructPos": "BreakoutAboveConsol" if (broke and side == "LONG") else
                             ("BreakdownBelowConsol" if broke else "InsideOrBase"),
            })
            break  # one side per bar
    return out


def evaluate(df: pd.DataFrame, tf: str, kind: str = "swing",
             daily_bias: Optional[str] = None, sector_ctx: Optional[Dict] = None,
             live_cutoff=None) -> Optional[Dict]:
    """Original setup plus optional 5m live research route. Historical/backtest detect is unchanged."""
    acceleration = None
    if tf == "5m" and kind == "intraday" and live_cutoff is not None:
        acceleration = latest_acceleration(df, tf, live_cutoff)
        df = completed_bars(df, tf, live_cutoff)
    rows = detect(df, tf, positions=[-1], daily_bias=daily_bias, sector_ctx=sector_ctx)
    r = merge_live(rows[0] if rows else None, acceleration)
    if r is None:
        return None
    r.pop("Timestamp_dt", None)
    return r


def daily_bias_map(daily_frames: Dict[str, pd.DataFrame]) -> Dict[str, str]:
    """Higher-timeframe direction per ticker: price vs 50 EMA and 20/50 EMA stack."""
    out: Dict[str, str] = {}
    for t, df in (daily_frames or {}).items():
        try:
            d = completed_bars(df, "1d")
            if d is None or len(d) < 55:
                continue
            c = pd.to_numeric(d["Close"], errors="coerce").dropna()
            e20, e50 = _ema(c, 20), _ema(c, 50)
            if c.iloc[-1] > e50.iloc[-1] and e20.iloc[-1] > e50.iloc[-1]:
                out[t] = "LONG"
            elif c.iloc[-1] < e50.iloc[-1] and e20.iloc[-1] < e50.iloc[-1]:
                out[t] = "SHORT"
        except Exception:
            continue
    return out


# --------------------------------------------------------------- backtest
def backtest_entries(df: pd.DataFrame, tf: str, min_score: float = MIN_SCORE,
                     target: str = "T1", max_hold: Optional[int] = None,
                     cost_pct: float = 0.10, no_overlap: bool = True,
                     flatten_intraday: bool = True) -> Tuple[Dict, pd.DataFrame]:
    """
    Replay this engine's signals over history, with realistic execution:
      * signal on bar i's CLOSE -> entry at bar i+1's OPEN (the first price you can actually get)
      * stop / target from the signal; if a bar touches both, the STOP is assumed to hit first
      * gaps through the stop exit at the (worse) open
      * costs: cost_pct is the round-trip % of entry price (default 0.10%)
      * intraday trades are flattened at the session end; no overlapping trades per symbol
    Returns (summary dict, trades DataFrame). Results in R multiples (1R = initial risk).
    """
    empty = pd.DataFrame()
    d = _clean(df) if df is not None and not df.empty else pd.DataFrame()
    if len(d) < MIN_BARS + 10:
        return {"status": "insufficient_data", "trades": 0}, empty
    intraday = tf in INTRADAY_TFS
    max_hold = max_hold or (40 if intraday else 15)
    sigs = detect(d, tf, positions=None, min_score=min_score)
    if not sigs:
        return {"status": "no_signals", "trades": 0}, empty

    n = len(d)
    Oa, Ha, La, Ca = (d[c].to_numpy(float) for c in ("Open", "High", "Low", "Close"))
    days = _day_keys(d.index)
    pos_of = {ts: k for k, ts in enumerate(d.index)}
    rows, next_free = [], 0
    tkey = "Target1R" if target.upper() == "T1" else "Target2R"

    for s in sorted(sigs, key=lambda x: x["Timestamp_dt"]):
        i = pos_of[s["Timestamp_dt"]]
        e = i + 1
        if e >= n or (no_overlap and e < next_free):
            continue
        if intraday and days[e] != days[i]:
            continue  # signal on the last bar of a session: nothing to trade
        side = 1 if s["Direction"] == "LONG" else -1
        entry, stop, tgt = Oa[e], s["StopLoss"], s[tkey]
        risk, reward = (entry - stop) * side, (tgt - entry) * side
        if risk <= 0 or reward <= 0:
            continue  # opening gap already invalidated the setup
        exit_px, exit_k, reason = Ca[min(n - 1, e + max_hold)], min(n - 1, e + max_hold), "Time"
        for k in range(e, min(n - 1, e + max_hold) + 1):
            if intraday and flatten_intraday and days[k] != days[e]:
                exit_px, exit_k, reason = Ca[k - 1], k - 1, "SessionEnd"
                break
            if k > e and ((Oa[k] - stop) * side <= 0):          # gap through the stop
                exit_px, exit_k, reason = Oa[k], k, "StopGap"
                break
            hit_stop = (La[k] <= stop) if side == 1 else (Ha[k] >= stop)
            hit_tgt = (Ha[k] >= tgt) if side == 1 else (La[k] <= tgt)
            if hit_stop:                                        # stop wins ties (conservative)
                exit_px, exit_k, reason = stop, k, "Stop"
                break
            if hit_tgt:
                exit_px, exit_k, reason = tgt, k, "Target"
                break
        r_mult = (exit_px - entry) * side / risk - (cost_pct / 100 * entry) / risk
        rows.append({"SignalTime": s["Timestamp_dt"], "Direction": s["Direction"], "Score": s["TechnicalScore"],
                     "Grade": s["Grade"], "Entry": round(entry, 2), "Stop": stop, "Target": tgt,
                     "Exit": round(float(exit_px), 2), "ExitReason": reason, "Bars": exit_k - e + 1,
                     "R": round(float(r_mult), 3)})
        next_free = exit_k + 1

    if not rows:
        return {"status": "no_tradeable_signals", "trades": 0}, empty
    t = pd.DataFrame(rows)
    r = t["R"]
    wins, losses = r[r > 0], r[r < 0]
    curve = r.cumsum()
    summary = {
        "status": "evaluated", "trades": int(len(t)),
        "win_rate_pct": round(float((r > 0).mean() * 100), 1),
        "avg_R": round(float(r.mean()), 3), "median_R": round(float(r.median()), 3),
        "total_R": round(float(r.sum()), 2),
        "profit_factor": round(float(wins.sum() / -losses.sum()), 2) if len(losses) and losses.sum() < 0 else None,
        "max_drawdown_R": round(float((curve - curve.cummax()).min()), 2),
        "target_mode": target.upper(), "cost_pct_round_trip": cost_pct,
        "by_grade": t.groupby("Grade")["R"].agg(trades="count", avg_R="mean").round(3).to_dict("index"),
        "by_side": t.groupby("Direction")["R"].agg(trades="count", avg_R="mean").round(3).to_dict("index"),
        "note": ("Fewer than 30 trades: not statistically meaningful." if len(t) < 30 else
                 "Single-symbol in-sample replay with fixed rules; pool many symbols and test out-of-sample before trusting."),
    }
    return summary, t


# ---------------------------------------------------------------------------
# CHANGES_v3_1 (reference-candle ranking) - only this file changed; fin1.py, precision_engine.py,
# app.py and the public API (completed_bars, detect, evaluate, daily_bias_map, backtest_entries)
# are untouched and fin1 still sorts by TechnicalScore, so no other file needs editing.
#
#  1. Strong-body gate: body/range >= 0.80, close in the top (bottom) 10% of range and body >= 1.3x the
#     20-bar average body no longer needs a base/pullback context, (historical v3.1 caps: range and day move <= 6%; now 7%).
#  2. Trend-continuation entries (above a rising 20/50 EMA stack) pass when body >= 65% of range and the
#     close is in the top (bottom) 20%.  This is the Coforge-type candle the old context gate rejected.
#  3. CandleQuality (0-100): body ratio, close position, opposite wick, open-at-extreme, body vs average,
#     relative volume.  RefSimilarity: closeness to the 4-Dec HCLTECH / COFORGE shapes (REF_CANDLES).
#     Up to MAX_REF_BONUS (30) points are added to the score; a >2.5% gap in trade direction costs 3.
#  4. Soft score ceiling (knee 85) keeps the best setups ordered instead of all clipping to 100.
#  5. New columns: CandleQuality, RefSimilarity, CandleSetup, BodyRatioPct, ClosePosPct, AdverseWickPct,
#     BodyVsAvg20, GapPct.  Tags: "Strong-body candle", "Matches 4-Dec HCL/Coforge candle",
#     "Trend continuation", "Large gap (exhaustion risk)".
# Tune REF_CANDLES, PREMIUM_* and MAX_REF_BONUS at the top of the file after backtesting on your data.

#
# CHANGES_v3_2 (sector move + day behaviour; needs the matching fin1.py change)
#  * sector_context_map(): same-timeframe sector move (leave-one-out median of scanned peers), peer breadth,
#    stock vs sector, VWAP side / day-range position (intraday) and daily-trend share of sector members.
#  * Score: sector up-move in trade direction up to +10 (scaled by move and breadth), sector against
#    up to -8, same-timeframe sector bar +/-4, leader vs sector +4, VWAP side +3/-3, near day extreme +2,
#    sector daily trend +/-4; total clipped to [-15, +20].
#  * Sectors with fewer than 4 scanned members (and "Diversified"/"Unclassified") get NO adjustment.
#  * New columns: ScanSector, SecContextStatus, SecDayMovePct, SecBarMovePct, SecBreadthPct,
#    StockVsSecDayPct, VwapRelPct, DayRangePosPct, SecScoreAdj.


# ---- independent institutional-style shadow research; original ranking unchanged ----
def institutional_observation(df, tf, cutoff, *, investment=False, sector_ctx=None):
    """Strict latest completed candle, same boundary as the scheduled scanner."""
    from institutional_quant import trading_observation, investment_observation
    if df is None or df.empty or (investment and tf != "1d"):
        return None
    try:
        d = completed_bars(df, tf, cutoff)
        expected = expected_completed_end(tf, cutoff)
        if d.empty or expected is None or candle_end_times(d.index[-1:], tf)[0] != expected:
            return None
        if not d.index.is_monotonic_increasing or d.index.has_duplicates:
            return None
        # At most 21 sessions for same-slot baseline; avoid duplicating long histories.
        if tf in INTRADAY_TFS:
            days = _as_ist(d.index).normalize()
            d = d.loc[days >= days.unique()[-min(21,len(days.unique()))]]
        else:
            d = d.tail(127 if investment else 21)
        return investment_observation(d) if investment else trading_observation(d, tf, sector_ctx)
    except (TypeError, ValueError, KeyError, OverflowError):
        return None

def rank_with_institutional_context(frame, trading_rows, investment_rows, *, timeframe, horizon):
    """Merge independent research evidence only after original eligibility/enrichment."""
    from institutional_quant import hybrid_rank
    return hybrid_rank(frame, trading_rows, investment_rows, timeframe=timeframe, horizon=horizon)

# ---- horizon-specific follow-through research. Existing entry logic and
# option alert lifecycle are not changed by these evidence scores.
def forward_observation(df, tf, cutoff, direction):
    from forward_momentum import observe
    if direction not in ("LONG","SHORT") or df is None or df.empty:return None
    try:
        d=completed_bars(df,tf,cutoff)
        expected=expected_completed_end(tf,cutoff)
        if d.empty or expected is None or candle_end_times(d.index[-1:],tf)[0]!=expected:return None
        return observe(d,tf,1 if direction=="LONG" else -1)
    except (TypeError,ValueError,KeyError,OverflowError):
        return None


def rank_forward_candidates(frame,tf):
    from forward_momentum import rank_forward
    return rank_forward(frame,tf)


def backtest_forward_horizon(df,tf,cutoff=None):
    """Historical research on original completed-candle signals; labels use the
    next open, target-before-adverse ordering and fixed timeframe window.
    No statement of actual fills, options returns, or profitability.
    """
    from forward_momentum import replay_completed_signals,HORIZONS
    if tf not in HORIZONS or df is None or df.empty:return {"status":"insufficient_data"},pd.DataFrame()
    d=completed_bars(df,tf,cutoff)
    if len(d)<MIN_BARS+2:return {"status":"insufficient_data"},pd.DataFrame()
    sigs=detect(d,tf,positions=None)
    rows=replay_completed_signals(d,tf,sigs)
    if not rows:return {"status":"no_matured_signals","signals":len(sigs)},pd.DataFrame()
    out=pd.DataFrame(rows)
    return {"status":"evaluated","signals":len(sigs),"matured_nonoverlap":len(out),
            "follow_through_pct":round(float(out.follow_through.mean()*100),2),
            "target_first_pct":round(float(out.target_first.mean()*100),2),
            "median_mfe_pct":round(float(out.mfe_pct.median()),3),
            "median_mae_pct":round(float(out.mae_pct.median()),3),
            "note":"Original signal research, not combined-model out-of-sample or executed option returns."},out
