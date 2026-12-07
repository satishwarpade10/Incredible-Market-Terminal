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
  3. Size cap           : candle range <= 6% (weekly/monthly use a scaled cap). Intraday and
                          daily bars also need the DAY move <= 6%.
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

TechnicalScore is an evidence score, not a win probability.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple
from threading import RLock

import numpy as np
import pandas as pd

IST = "Asia/Kolkata"
INTRADAY_TFS = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
MIN_BARS = 32
MIN_SCORE = 50.0

MAX_CANDLE_PCT = 6.0
MAX_CANDLE_PCT_BY_TF = {"1w": 12.0, "1mo": 20.0}
MAX_DAY_MOVE_PCT = 6.0

EMA_STACK_WARMUP = 50      # bars before the 20/50 EMA stack is trusted
EXTENSION_ATR = 2.5        # chasing filter: distance from 20 EMA in ATRs
T1_RANGE_R = (1.0, 3.0)    # pivot targets must sit inside these R multiples
T2_RANGE_R = (2.0, 5.0)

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
           daily_bias: Optional[str] = None, min_score: float = MIN_SCORE) -> List[Dict]:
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
    l_gate = ((C > O) & (body >= 0.5 * rng) & (cpos >= 0.65) & sized & (C > prevH) & size_ok).fillna(False).to_numpy()
    s_gate = ((C < O) & (-body >= 0.5 * rng) & (cpos <= 0.35) & sized & (C < prevL) & size_ok).fillna(False).to_numpy()
    if positions is not None and list(positions) == [-1] and not (l_gate[-1] or s_gate[-1]):
        return []
    ema20, ema50 = _ema(C, 20), _ema(C, 50)
    rsi = _rsi(C)
    rvol = _rvol(V, tf)
    hh30, ll30 = H.shift(1).rolling(30, min_periods=20).max(), L.shift(1).rolling(30, min_periods=20).min()
    hh8, ll8 = H.shift(1).rolling(8, min_periods=6).max(), L.shift(1).rolling(8, min_periods=6).min()
    piv = _prior_period_pivots(d, tf)
    prev_ema20 = ema20.shift(1)
    span30 = (hh30 - ll30).where(lambda s: s > 0)
    base_tight = (hh8 - ll8) <= 4.5 * atr
    warm = np.arange(n) >= EMA_STACK_WARMUP
    rsi_prev = rsi.shift(1)
    vol_ok = _i(rvol >= 1.3)
    ext_up = _i((C - ema20) / atr > EXTENSION_ATR)
    ext_dn = _i((ema20 - C) / atr > EXTENSION_ATR)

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

    l_gate = l_gate & (l_ctx >= 1)
    s_gate = s_gate & (s_ctx >= 1)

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
            score = 25 + 5 * int(raw_arr[i])
            if daily_bias in ("LONG", "SHORT") and i == last_pos:
                score += 10 if daily_bias == side else -10
            score = float(np.clip(score, 0, 100))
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
             daily_bias: Optional[str] = None) -> Optional[Dict]:
    """Entry-candle setup on the LAST closed bar, or None. (kind kept for compatibility.)"""
    rows = detect(df, tf, positions=[-1], daily_bias=daily_bias)
    if not rows:
        return None
    r = rows[0]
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
