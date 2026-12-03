"""
Incredible Market Terminal - scanner engine v2: ENTRY-CANDLE scanner (all timeframes).

Built from the circled entry candles in your charts (ICICIBANK, HINDZINC, VEDL, HAL, M&M):
a strong candle that comes OUT of a base / pullback, usually bouncing from S1-S2 or
reclaiming the pivot (P).  Both directions are scanned (short = mirror image).

LONG entry candle (all must hold on the last CLOSED bar)
  1. Strong bull candle : close>open, body>=50% of range, close in top 35% of range,
                          range between 0.6 and 4.0 x ATR
  2. Trigger            : close > previous bar's high
  3. Size cap           : candle range <= 6% (1m-1d). Intraday bars also need the DAY move <= 6%.
                          (weekly/monthly use a scaled cap, see MAX_CANDLE_PCT)
  4. Context (>=1)      : tight base (prior 8 bars <= 4.5 ATR) | low near bottom 40% of the
                          prior 30-bar range | pullback (prior close below 20 EMA)
Score (0-100) = 25 + 5 x points : candle quality (0-3) + context (1-5) + pivot (0-4)
                + confluence (0-3: above 20EMA, RSI turning, volume>=1.3x)
                +/-10 for higher-timeframe (daily) agreement.
Shortlist = score >= MIN_SCORE.
Stop   = below the entry candle low (clipped 0.5-2.5 ATR).
Targets= next pivot levels (P/R1/R2/R3 or S1/S2/S3 for shorts) that give >=1R / >=2R,
         else plain 1R / 2R.

Pivots: standard pivots from the PREVIOUS period -
  5m-30m: previous day | 1h,4h: previous week | 1d: previous month | 1w,1mo: previous year
TechnicalScore is an evidence score, not a win probability.
"""
from __future__ import annotations

from typing import Dict, List, Optional
import numpy as np
import pandas as pd

IST = "Asia/Kolkata"
INTRADAY_TFS = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
MIN_BARS = 32
MIN_SCORE = 50.0

# Max candle size (high-low, % of low). 6% a day as requested; weekly/monthly candles are
# naturally bigger so they get a scaled cap (change here if you want them stricter).
MAX_CANDLE_PCT = 6.0
MAX_CANDLE_PCT_BY_TF = {"1w": 12.0, "1mo": 20.0}
MAX_DAY_MOVE_PCT = 6.0   # intraday: whole-day move from previous close must also be <= 6%

_PIVOT_PERIOD = {"1m": "D", "3m": "D", "5m": "D", "10m": "D", "15m": "D", "30m": "D",
                 "1h": "W", "4h": "W", "1d": "M", "1w": "Y", "1mo": "Y"}


# ------------------------------------------------------------------ helpers
def completed_bars(df: pd.DataFrame, tf: str, now: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Drop the still-forming last bar so signals use closed candles only."""
    if df is None or df.empty:
        return df
    now = now or pd.Timestamp.now(tz=IST)
    idx = pd.DatetimeIndex(df.index)
    idx = idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
    if tf in INTRADAY_TFS:
        keep = (idx + pd.Timedelta(minutes=INTRADAY_TFS[tf])) <= now
    elif tf == "1d":
        after_close = (now.hour, now.minute) >= (15, 30)
        keep = np.array([d < now.date() or (d == now.date() and after_close) for d in idx.date])
    elif tf == "1w":
        keep = (idx + pd.Timedelta(days=7)) <= now
    elif tf == "1mo":
        keep = (idx + pd.offsets.MonthBegin(1)) <= now
    else:
        keep = np.ones(len(idx), dtype=bool)
    return df[np.asarray(keep)]


def _ema(s, n): return s.ewm(span=n, adjust=False).mean()


def _rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def _atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(),
                    (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _rvol(v, n=20):
    base = v.rolling(n).mean()
    return (v / base.where(base > 0)).replace([np.inf, -np.inf], np.nan)


def _prior_period_pivots(d: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Standard pivots from the previous period, aligned to every bar."""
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
        lv = agg.reindex(per)
        H, L, C = lv["H"].values, lv["L"].values, lv["C"].values
        P = (H + L + C) / 3
        out = pd.DataFrame({"P": P, "R1": 2 * P - L, "R2": P + (H - L), "R3": H + 2 * (P - L),
                            "S1": 2 * P - H, "S2": P - (H - L), "S3": L - 2 * (H - P)}, index=d.index)
        return out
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


# ------------------------------------------------------------ core detector
def _features(d: pd.DataFrame, tf: str) -> Dict[str, pd.Series]:
    O, H, L, C, V = d["Open"], d["High"], d["Low"], d["Close"], d["Volume"]
    atr = _atr(d)
    rng = (H - L)
    f = dict(O=O, H=H, L=L, C=C, atr=atr, rng=rng)
    f["cpos"] = (C - L) / rng.where(rng > 0)
    f["body"] = (C - O)
    f["ema20"] = _ema(C, 20)
    f["rsi"] = _rsi(C)
    f["rvol"] = _rvol(V)
    f["hh30"] = H.shift(1).rolling(30, min_periods=20).max()
    f["ll30"] = L.shift(1).rolling(30, min_periods=20).min()
    f["hh8"] = H.shift(1).rolling(8, min_periods=6).max()
    f["ll8"] = L.shift(1).rolling(8, min_periods=6).min()
    f["piv"] = _prior_period_pivots(d, tf)
    f["day_move"] = _day_move_pct(d, tf)
    f["rng_pct"] = rng / L.where(L > 0) * 100
    return f


def _bool(x): return x.fillna(False).to_numpy(dtype=bool)


def _i(x): return _bool(x).astype(int)


def _nearest_targets(side: str, close: float, risk: float, levels: List[float]):
    """First pivot level giving >=1R, then >=2R; else plain R multiples."""
    lv = sorted([x for x in levels if np.isfinite(x)])
    if side == "LONG":
        ahead = [x for x in lv if x > close]
        t1 = next((x for x in ahead if x - close >= 1.0 * risk), None)
        t2 = next((x for x in ahead if t1 is not None and x > t1 and x - close >= 2.0 * risk), None)
        b1, b2 = (f"Pivot", "Pivot")
    else:
        ahead = sorted([x for x in lv if x < close], reverse=True)
        t1 = next((x for x in ahead if close - x >= 1.0 * risk), None)
        t2 = next((x for x in ahead if t1 is not None and x < t1 and close - x >= 2.0 * risk), None)
        b1, b2 = (f"Pivot", "Pivot")
    sign = 1 if side == "LONG" else -1
    basis = []
    if t1 is None:
        t1, b1 = close + sign * risk, "1R"
    if t2 is None:
        t2, b2 = close + sign * 2 * risk, "2R"
    basis = b1 if b1 == b2 else f"T1 {b1} / T2 {b2}"
    return t1, t2, basis


def detect(df: pd.DataFrame, tf: str, positions: Optional[List[int]] = None,
           daily_bias: Optional[str] = None, min_score: float = MIN_SCORE) -> List[Dict]:
    """Find entry candles. positions = integer bar positions to test (default: every bar)."""
    if df is None or df.empty:
        return []
    d = df[["Open", "High", "Low", "Close", "Volume"]].apply(pd.to_numeric, errors="coerce")
    d["Volume"] = d["Volume"].fillna(0)
    d = d.dropna(subset=["Open", "High", "Low", "Close"])
    if len(d) < MIN_BARS:
        return []
    f = _features(d, tf)
    O, H, L, C = f["O"], f["H"], f["L"], f["C"]
    atr, rng, cpos, body = f["atr"], f["rng"], f["cpos"], f["body"]
    piv = f["piv"]

    cap = MAX_CANDLE_PCT_BY_TF.get(tf, MAX_CANDLE_PCT)
    size_ok = (f["rng_pct"] <= cap)
    if tf in INTRADAY_TFS or tf == "1d":
        size_ok = size_ok & (f["day_move"].abs() <= MAX_DAY_MOVE_PCT).fillna(False)
    size_ok = size_ok.fillna(False)

    sized = (rng >= 0.6 * atr) & (rng <= 4.0 * atr)
    prevH, prevL = H.shift(1), L.shift(1)
    prevC = C.shift(1)
    span30 = (f["hh30"] - f["ll30"]).where(lambda s: s > 0)
    base_tight = ((f["hh8"] - f["ll8"]) <= 4.5 * atr)

    # -------- LONG
    l_candle = (C > O) & (body >= 0.5 * rng) & (cpos >= 0.65) & sized & (C > prevH) & size_ok
    l_pos = (L - f["ll30"]) / span30
    l_ctx = 2 * _i(base_tight) + 2 * _i(l_pos <= 0.40) + _i(prevC < f["ema20"].shift(1))
    l_q = _i(cpos >= 0.8) + _i(body >= 0.65 * rng) + _i(rng >= 0.9 * atr)
    s_cols = ["S1", "S2", "S3"]
    l_bounce = np.zeros(len(d), dtype=bool)
    for k in s_cols:
        l_bounce |= _bool(((L - piv[k]).abs() <= 0.5 * atr) & (C > piv[k]))
    l_piv = np.minimum(4, 2 * _i((prevC < piv["P"]) & (C >= piv["P"])) + 2 * l_bounce.astype(int)
                       + _i((prevC < piv["R1"]) & (C >= piv["R1"])))
    l_conf = _i(C > f["ema20"]) + _i((f["rsi"] > f["rsi"].shift(1)) & (f["rsi"] > 35) & (f["rsi"] < 70)) \
        + _i(f["rvol"] >= 1.3)

    # -------- SHORT (mirror)
    s_candle = (C < O) & (-body >= 0.5 * rng) & (cpos <= 0.35) & sized & (C < prevL) & size_ok
    s_pos = (H - f["ll30"]) / span30
    s_ctx = 2 * _i(base_tight) + 2 * _i(s_pos >= 0.60) + _i(prevC > f["ema20"].shift(1))
    s_q = _i(cpos <= 0.2) + _i(-body >= 0.65 * rng) + _i(rng >= 0.9 * atr)
    r_cols = ["R1", "R2", "R3"]
    s_reject = np.zeros(len(d), dtype=bool)
    for k in r_cols:
        s_reject |= _bool(((H - piv[k]).abs() <= 0.5 * atr) & (C < piv[k]))
    s_piv = np.minimum(4, 2 * _i((prevC > piv["P"]) & (C <= piv["P"])) + 2 * s_reject.astype(int)
                       + _i((prevC > piv["S1"]) & (C <= piv["S1"])))
    s_conf = _i(C < f["ema20"]) + _i((f["rsi"] < f["rsi"].shift(1)) & (f["rsi"] < 65) & (f["rsi"] > 30)) \
        + _i(f["rvol"] >= 1.3)

    l_gate, s_gate = _bool(l_candle) & (l_ctx >= 1), _bool(s_candle) & (s_ctx >= 1)
    n = len(d)
    pos_list = range(n) if positions is None else [p if p >= 0 else n + p for p in positions]
    out: List[Dict] = []
    last_pos = n - 1

    for i in pos_list:
        if i < MIN_BARS - 1 or i >= n:
            continue
        for side, gate, ctx, q, pv, cf in (("LONG", l_gate, l_ctx, l_q, l_piv, l_conf),
                                           ("SHORT", s_gate, s_ctx, s_q, s_piv, s_conf)):
            if not gate[i]:
                continue
            raw = int(q[i]) + int(ctx[i]) + int(pv[i]) + int(cf[i])
            score = 25 + 5 * raw
            if daily_bias in ("LONG", "SHORT") and i == last_pos:
                score += 10 if daily_bias == side else -10
            score = float(np.clip(score, 0, 100))
            if score < min_score:
                continue

            close, a = float(C.iloc[i]), float(atr.iloc[i])
            if not np.isfinite(a) or a <= 0:
                continue
            if side == "LONG":
                risk = float(np.clip(close - (float(L.iloc[i]) - 0.1 * a), 0.5 * a, 2.5 * a))
                levels = [float(piv[k].iloc[i]) for k in ("P", "R1", "R2", "R3")]
                stop = close - risk
            else:
                risk = float(np.clip((float(H.iloc[i]) + 0.1 * a) - close, 0.5 * a, 2.5 * a))
                levels = [float(piv[k].iloc[i]) for k in ("P", "S1", "S2", "S3")]
                stop = close + risk
            t1, t2, basis = _nearest_targets(side, close, risk, levels)

            tags = []
            if bool(base_tight.iloc[i]): tags.append("Tight base")
            if side == "LONG" and l_pos.iloc[i] <= 0.40: tags.append("Near range bottom")
            if side == "SHORT" and s_pos.iloc[i] >= 0.60: tags.append("Near range top")
            if side == "LONG" and not tags and prevC.iloc[i] < f["ema20"].iloc[i - 1]: tags.append("Pullback")
            if side == "SHORT" and not tags and prevC.iloc[i] > f["ema20"].iloc[i - 1]: tags.append("Rally")
            if side == "LONG":
                if l_bounce[i]: tags.append("Bounce from S1-S3")
                if np.isfinite(piv["P"].iloc[i]) and prevC.iloc[i] < piv["P"].iloc[i] <= close: tags.append("Reclaims pivot")
            else:
                if s_reject[i]: tags.append("Rejected at R1-R3")
                if np.isfinite(piv["P"].iloc[i]) and prevC.iloc[i] > piv["P"].iloc[i] >= close: tags.append("Loses pivot")
            if np.isfinite(f["rvol"].iloc[i]) and f["rvol"].iloc[i] >= 1.3: tags.append("Volume>=1.3x")
            if daily_bias in ("LONG", "SHORT") and i == last_pos:
                tags.append("Daily trend agrees" if daily_bias == side else "Against daily trend")

            main = "Base breakout candle" if (tags and tags[0] in ("Tight base",)) else \
                   ("Reversal candle" if tags and tags[0] in ("Near range bottom", "Near range top", "Pullback", "Rally") else "Entry candle")
            grade = "A" if score >= 70 else ("B" if score >= 55 else "C")
            hh8, ll8 = f["hh8"].iloc[i], f["ll8"].iloc[i]
            out.append({
                "Timestamp_dt": d.index[i],
                "Direction": side,
                "Pattern": f"{'Bull' if side == 'LONG' else 'Bear'} {main}",
                "Setup": f"{'Long' if side == 'LONG' else 'Short'} - {main}" + (f" ({tags[0]})" if tags else ""),
                "TechnicalScore": round(score, 1), "Grade": grade,
                "TechnicalEvidence": "; ".join(tags) if tags else "Entry candle",
                "Close": round(close, 2), "StopLoss": round(stop, 2),
                "Target1R": round(float(t1), 2), "Target2R": round(float(t2), 2), "TargetBasis": basis,
                "RiskPct": round(risk / close * 100, 2),
                "RewardRisk": round(abs(float(t1) - close) / risk, 2),
                "CandleRangePct": round(float(f["rng_pct"].iloc[i]), 2),
                "ATR14": round(a, 2),
                "RSI14": round(float(f["rsi"].iloc[i]), 2) if np.isfinite(f["rsi"].iloc[i]) else np.nan,
                "RelativeVolume20": round(float(f["rvol"].iloc[i]), 2) if np.isfinite(f["rvol"].iloc[i]) else np.nan,
                "PivotP": round(float(piv["P"].iloc[i]), 2) if np.isfinite(piv["P"].iloc[i]) else np.nan,
                "PivotS1": round(float(piv["S1"].iloc[i]), 2) if np.isfinite(piv["S1"].iloc[i]) else np.nan,
                "PivotR1": round(float(piv["R1"].iloc[i]), 2) if np.isfinite(piv["R1"].iloc[i]) else np.nan,
                "ConsolidationHigh": round(float(hh8), 2) if np.isfinite(hh8) else np.nan,
                "ConsolidationLow": round(float(ll8), 2) if np.isfinite(ll8) else np.nan,
                "ConsolRangePct": round(float((hh8 - ll8) / ll8 * 100), 2) if np.isfinite(hh8) and np.isfinite(ll8) and ll8 > 0 else np.nan,
                "StructPos": "BreakoutAboveConsol" if (np.isfinite(hh8) and close > hh8) or (side == "SHORT" and np.isfinite(ll8) and close < ll8) else "InsideOrBase",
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
