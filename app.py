from datetime import datetime
import base64
from io import BytesIO
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from PIL import Image
from pathlib import Path
from firebase_login import render_firebase_login, logout_firebase_user
import yfinance as yf
from bs4 import BeautifulSoup
from numpy.lib.stride_tricks import sliding_window_view

from fin1 import (
    DEFAULT_FNO_TICKERS,
    render_daily_scanner_tab,
    render_latest_financial_news_tab,
    render_paid_fno_and_index_tab,
    render_paid_swing_trading_tab,
    render_paid_investment_tab,
)

# =========================================================
# APP CONFIGURATION & PRO TERMINAL STYLING
# =========================================================

st.set_page_config(
    # Browser-tab title. WhatsApp link-preview metadata (og:title, og:description, og:image) must be configured in the hosting/reverse-proxy HTML response, not here.
    page_title="Incredible Market Terminal | NSE Market Intelligence",
    page_icon=Image.open(Path(__file__).with_name("logo.png")),
    layout="wide",
    initial_sidebar_state="collapsed",
)

IST = ZoneInfo("Asia/Kolkata")
PATTERN_LENGTH = 60
TOP_MATCHES = 10
DTW_SHORTLIST = 30
HORIZONS = [5, 10, 20, 40, 60]

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Manrope:wght@500;600;700;800&display=swap');

:root {
    --bg: #07111f;
    --panel: #0d1b2b;
    --panel-2: #11243a;
    --line: rgba(148, 163, 184, .18);
    --muted: #9fb0c5;
    --text: #edf4fc;
    --green: #19c995;
    --blue: #60a5fa;
}

html, body, [class*="css"] {
    font-family: 'DM Sans', sans-serif;
}
.stApp {
    background:
        radial-gradient(ellipse at 8% 0%, rgba(16, 105, 125, .20), transparent 34%),
        radial-gradient(ellipse at 94% 8%, rgba(37, 99, 235, .16), transparent 30%),
        linear-gradient(180deg, #07111f 0%, #091522 55%, #07111f 100%);
    color: var(--text);
}
[data-testid="stHeader"] { background: rgba(7, 17, 31, .72); }
[data-testid="stToolbar"] { right: 1rem; }
.block-container {
    padding-top: 1.35rem;
    padding-bottom: 3rem;
    max-width: 1500px;
}
.pro-hero {
    position: relative;
    overflow: hidden;
    background: linear-gradient(115deg, rgba(13, 34, 53, .98), rgba(13, 48, 62, .94) 58%, rgba(12, 68, 65, .88));
    color: #f8fafc;
    padding: 1.7rem 1.9rem;
    border-radius: 22px;
    border: 1px solid rgba(125, 211, 252, .20);
    margin: .25rem 0 1.35rem;
    box-shadow: 0 18px 55px rgba(0, 0, 0, .28), inset 0 1px 0 rgba(255,255,255,.06);
}
.pro-hero:after {
    content: "";
    position: absolute;
    width: 290px; height: 290px;
    right: -85px; top: -150px;
    border-radius: 50%;
    border: 1px solid rgba(110, 231, 183, .22);
    box-shadow: 0 0 0 28px rgba(110,231,183,.035), 0 0 0 58px rgba(110,231,183,.025);
}
.pro-eyebrow {
    color: #7dd3fc;
    text-transform: uppercase;
    letter-spacing: .16em;
    font-size: .70rem;
    font-weight: 800;
    margin-bottom: .55rem;
}
.pro-hero-title {
    font-family: 'Manrope', sans-serif;
    font-size: clamp(1.55rem, 3vw, 2.25rem);
    line-height: 1.16;
    font-weight: 800;
    letter-spacing: -.045em;
    margin: 0;
    color: #ffffff;
}
.pro-hero-sub {
    max-width: 850px;
    font-size: .94rem;
    color: #c4d5e5;
    margin-top: .6rem;
    line-height: 1.55;
}
.pro-meta-row {
    display: flex;
    flex-wrap: wrap;
    gap: .55rem;
    margin-top: 1.05rem;
}
.pro-pill {
    display: inline-flex;
    align-items: center;
    gap: .35rem;
    background: rgba(4, 18, 30, .45);
    color: #b8f5e2;
    border: 1px solid rgba(110, 231, 183, .24);
    padding: .35rem .72rem;
    border-radius: 999px;
    font-size: .74rem;
    font-weight: 700;
}
div[data-testid="stVerticalBlock"] > div:has(> div[data-testid="stMetric"]) {
    background: linear-gradient(145deg, rgba(17, 36, 58, .95), rgba(11, 27, 44, .95));
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: .55rem .7rem;
}
[data-testid="stMetric"] {
    background: transparent;
    border: 0;
    padding: .45rem .55rem;
    border-radius: 12px;
}
[data-testid="stMetricLabel"] { color: #a9bdd2 !important; font-weight: 600; }
[data-testid="stMetricValue"] {
    color: #f2f8ff !important;
    font-variant-numeric: tabular-nums;
    font-weight: 800;
}
[data-testid="stMetricDelta"] { font-weight: 700; }
[data-testid="stDataFrame"], [data-testid="stTable"] {
    border: 1px solid var(--line);
    border-radius: 14px;
    overflow: hidden;
    background: #0c1a2a;
}
.stTabs [data-baseweb="tab-list"] {
    gap: .45rem;
    background: rgba(12, 27, 44, .88);
    border: 1px solid var(--line);
    border-radius: 15px;
    padding: .45rem;
    margin: .25rem 0 1.2rem;
    flex-wrap: wrap;
}
.stTabs [data-baseweb="tab"] {
    height: auto;
    border-radius: 10px;
    padding: .68rem .95rem;
    color: #aebed0;
    font-weight: 700;
    border: 1px solid transparent;
    background: transparent;
    transition: all .18s ease;
}
.stTabs [data-baseweb="tab"]:hover {
    color: #ffffff;
    background: rgba(96, 165, 250, .10);
    border-color: rgba(96, 165, 250, .20);
}
.stTabs [aria-selected="true"] {
    color: #dffcf2 !important;
    background: linear-gradient(135deg, rgba(5, 150, 105, .28), rgba(14, 116, 144, .22)) !important;
    border: 1px solid rgba(52, 211, 153, .32) !important;
}
.stTabs [data-baseweb="tab-highlight"] { background: #34d399; height: 0; }
.stButton button, .stDownloadButton button {
    min-height: 2.75rem;
    border-radius: 11px;
    font-weight: 800;
    letter-spacing: .01em;
    border: 1px solid rgba(148, 163, 184, .22);
    transition: transform .16s ease, box-shadow .16s ease, border-color .16s ease;
}
.stButton button:hover, .stDownloadButton button:hover {
    transform: translateY(-1px);
    border-color: rgba(52, 211, 153, .55);
    box-shadow: 0 8px 22px rgba(0,0,0,.18);
}
button[kind="primary"], .stButton button[kind="primary"] {
    background: linear-gradient(135deg, #059669, #0f766e);
    color: white;
    border: 1px solid rgba(110, 231, 183, .35);
}
div[data-baseweb="select"] > div, div[data-baseweb="input"] > div,
div[data-baseweb="textarea"] > div {
    background: #0d1c2d;
    border-color: rgba(148, 163, 184, .28);
    border-radius: 10px;
}
input, textarea { color: #edf4fc !important; }
.stSelectbox label, .stMultiSelect label, .stDateInput label,
.stTextInput label, .stSlider label, .stRadio label, .stCheckbox label {
    color: #c5d4e3 !important;
    font-weight: 700;
}
.stAlert {
    border-radius: 13px;
    border: 1px solid var(--line);
    background: rgba(17, 36, 58, .82);
}
div[data-testid="stExpander"] {
    border: 1px solid var(--line);
    border-radius: 13px;
    background: rgba(13, 27, 43, .72);
    overflow: hidden;
}
div[data-testid="stExpander"] summary { font-weight: 700; }
hr { border-color: rgba(148, 163, 184, .16); }
h1, h2, h3 { font-family: 'Manrope', sans-serif !important; color: #f1f7ff !important; letter-spacing: -.025em; }
p, li, label, .stMarkdown { color: #d5e1ee; }
[data-testid="stCaptionContainer"] { color: #91a6bc; }
[data-testid="stProgressBar"] > div > div { background: linear-gradient(90deg, #10b981, #38bdf8); }
@media (max-width: 760px) {
    .block-container { padding-left: 1rem; padding-right: 1rem; }
    .pro-hero { padding: 1.25rem; border-radius: 16px; }
    .stTabs [data-baseweb="tab-list"] { gap: .25rem; }
    .stTabs [data-baseweb="tab"] { padding: .55rem .62rem; font-size: .78rem; }
}
</style>
""",
    unsafe_allow_html=True,
)

# Light, high-contrast terminal theme. This overrides presentation only.
st.markdown(
    """
    <style>
    :root {
        --imt-ink: #172033;
        --imt-muted: #667085;
        --imt-line: #e4e7ec;
        --imt-surface: #ffffff;
        --imt-soft: #f5f7fb;
        --imt-green: #087f5b;
        --imt-blue: #2457c5;
    }
    html, body, [class*="css"] { color: var(--imt-ink) !important; }
    .stApp {
        background: #f4f6fa !important;
        color: var(--imt-ink) !important;
    }
    [data-testid="stHeader"] { background: rgba(244,246,250,.92) !important; }
    .block-container { max-width: 1600px; padding-top: 1.1rem; }
    .pro-hero {
        background: linear-gradient(115deg, #ffffff 0%, #eef5ff 58%, #eaf8f2 100%) !important;
        color: #172033 !important;
        border: 1px solid #dce5f2 !important;
        box-shadow: 0 8px 28px rgba(16,24,40,.07) !important;
    }
    .pro-eyebrow { color: #2457c5 !important; }
    .pro-hero-title { color: #172033 !important; }
 .pro-hero-brand {
        display: flex; align-items: center; gap: 14px;
        position: relative; z-index: 1; flex-wrap: wrap;
    }
    .pro-hero-logo {
        width: 76px; height: 76px; object-fit: contain;
        border-radius: 12px; flex: 0 0 auto;
        border: 1px solid #dce5f2;
        background: #071b2d;
    }
    .pro-hero-brand .pro-hero-title { margin: 0; }
    .pro-hero-sub { color: #475467 !important; }
    .pro-pill {
        background: #ffffff !important; color: #087f5b !important;
        border: 1px solid #cfe8dd !important;
    }
    h1, h2, h3, h4, p, li, label, .stMarkdown, .stCaption,
    [data-testid="stCaptionContainer"] { color: #344054 !important; }
    [data-testid="stMetric"] {
        background: #ffffff !important; border: 1px solid #e4e7ec !important;
        border-radius: 12px !important;
    }
    [data-testid="stMetricLabel"] { color: #667085 !important; }
    [data-testid="stMetricValue"] { color: #172033 !important; }
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        background: #ffffff !important; border: 1px solid #e4e7ec !important;
    }
    div[data-testid="stVerticalBlock"] > div:has(> div[data-testid="stMetric"]) {
        background: #ffffff !important; border: 1px solid #e4e7ec !important;
    }
    div[data-baseweb="select"] > div, div[data-baseweb="input"] > div,
    div[data-baseweb="textarea"] > div {
        background: #ffffff !important; border-color: #d0d5dd !important;
    }
    input, textarea { color: #172033 !important; }
    .stSelectbox label, .stMultiSelect label, .stDateInput label,
    .stTextInput label, .stSlider label, .stRadio label, .stCheckbox label {
        color: #344054 !important;
    }
    .stButton button, .stDownloadButton button {
        border-radius: 10px !important; font-weight: 700 !important;
        border: 1px solid #d0d5dd !important;
    }
    button[kind="primary"], .stButton button[kind="primary"] {
        background: #087f5b !important; color: #ffffff !important;
        border-color: #087f5b !important;
    }
    div[data-testid="stExpander"] {
        background: #ffffff !important; border: 1px solid #e4e7ec !important;
        border-radius: 12px !important;
    }
    .imt-account-card {
        background: #ffffff; border: 1px solid #e4e7ec;
        border-radius: 14px; padding: 16px; box-shadow: 0 4px 14px rgba(16,24,40,.04);
    }
    [data-testid="stSidebar"] {
        background: #ffffff !important; border-right: 1px solid #e4e7ec;
    }
    [data-testid="stSidebar"] * { color: #344054 !important; }
    [data-testid="stSidebar"] [data-testid="stRadio"] label {
        padding: 7px 9px; border-radius: 8px;
    }
    .stAlert { border-radius: 11px !important; }
    hr { border-color: #e4e7ec !important; }
    @media (max-width: 760px) {
        .block-container { padding-left: .8rem; padding-right: .8rem; }
        .pro-hero { padding: 1.1rem !important; }
        .pro-hero-logo { width: 58px; height: 58px; }
    }

    /* Horizontal scanner menu: scroll sideways on narrow screens. */
    div[data-testid="stRadio"] [role="radiogroup"] {
        display: flex !important;
        flex-wrap: nowrap !important;
        overflow-x: auto !important;
        white-space: nowrap !important;
        gap: .4rem !important;
        padding: .35rem 0 .65rem !important;
        scrollbar-width: thin;
    }
    div[data-testid="stRadio"] [role="radiogroup"] label {
        flex: 0 0 auto !important;
        white-space: nowrap !important;
        border: 1px solid #d0d5dd !important;
        border-radius: 9px !important;
        padding: .42rem .7rem !important;
        background: #ffffff !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {
        background: #e8f5ef !important;
        border-color: #087f5b !important;
    }
    /* Keep the subscriber card compact on desktop and full-width on phones. */
    .imt-account-card { max-width: 440px; }
    @media (max-width: 760px) {
        div[data-testid="stRadio"] [role="radiogroup"] {
            max-width: calc(100vw - 1.5rem) !important;
        }
        [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
        }
    }

    /* Mobile layout: use the full viewport and prevent narrow account columns. */
    @media (max-width: 760px) {
        [data-testid="stMainBlockContainer"] {
            padding-left: .75rem !important;
            padding-right: .75rem !important;
            max-width: 100% !important;
        }
        [data-testid="stVerticalBlock"] {
            min-width: 0 !important;
        }
        .pro-hero {
            width: 100% !important;
            box-sizing: border-box !important;
        }
        iframe[title*="imt_passwordless_otp_login"],
        [data-testid="stCustomComponentV1"] {
            width: 100% !important;
            max-width: 100% !important;
        }
        [data-testid="stSidebar"] {
            min-width: 0 !important;
        }
    }
    /* Hide selected Streamlit interface branding */
    #MainMenu {
        visibility: hidden !important;
    }
    footer {
        visibility: hidden !important;
    }
    [data-testid="stStatusWidget"] {
        display: none !important;
    }
    [data-testid="stDecoration"] {
        display: none !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# NSE F&O STOCK LIST
# =========================================================

@st.cache_data(ttl=86400, show_spinner=False)
def get_fno_symbols():
    url = (
        "https://www.nseindia.com/static/"
        "products-services/equity-derivatives-contract-information"
    )
    headers = {
        "User-Agent": "Mozilla/5.0 Chrome/130.0 Safari/537.36",
        "Referer": "https://www.nseindia.com/",
    }
    session = requests.Session()
    session.headers.update(headers)

    response = session.get(url, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    links = [
        a["href"]
        for a in soup.find_all("a", href=True)
        if "fo_mktlots" in a["href"].lower()
    ]
    if not links:
        raise RuntimeError("NSE F&O stock list was not found.")

    csv_url = links[0]
    if csv_url.startswith("/"):
        csv_url = "https://www.nseindia.com" + csv_url
    elif csv_url.startswith("//"):
        csv_url = "https:" + csv_url

    raw = session.get(csv_url, timeout=30)
    raw.raise_for_status()

    table = pd.read_csv(BytesIO(raw.content))
    table.columns = [str(c).strip().upper() for c in table.columns]
    symbol_col = next(c for c in table.columns if "SYMBOL" in c)

    section = table.apply(
        lambda row: row.astype(str).str.contains("Individual Securities", case=False).any(),
        axis=1,
    )
    if not section.any():
        raise RuntimeError("NSE file format changed.")

    start = section[section].index[0]
    rows = table.loc[start:].iloc[1:]
    symbols = rows[symbol_col].dropna().astype(str).str.strip()

    return sorted(
        set(s for s in symbols if s and s.upper() not in ("NAN", "SYMBOL"))
    )


def get_fno_symbols_safe():
    try:
        return get_fno_symbols(), True
    except Exception:
        fallback = sorted(set(t.replace(".NS", "") for t in DEFAULT_FNO_TICKERS))
        return fallback, False


# =========================================================
# HISTORICAL OHLC DATA
# =========================================================

@st.cache_data(ttl=3600, max_entries=80, show_spinner=False)
def load_history(symbol):
    df = yf.download(
        symbol + ".NS",
        period="5y",
        interval="1d",
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if df.empty:
        return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    required = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in required):
        return pd.DataFrame()

    df = df[required].copy()
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.dropna()
    df = df[~df.index.duplicated(keep="last")]
    df = df.sort_index()
    return df


def clean_index(df):
    out = df.copy()
    out.index = pd.to_datetime(out.index)
    if out.index.tz is not None:
        out.index = out.index.tz_localize(None)
    return out.sort_index()


def make_timeframes(df):
    df = clean_index(df)
    aggregation = {
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    }
    return {
        "1D": df,
        "1W": df.resample("W-FRI").agg(aggregation).dropna(),
        "1M": df.resample("ME").agg(aggregation).dropna(),
    }


# =========================================================
# REFERENCE PATTERN
# =========================================================

def get_reference_pattern(df, timeframe, end_date=None):
    df = clean_index(df)
    today = pd.Timestamp.now().normalize()

    if end_date is not None:
        df = df[df.index.normalize() <= pd.Timestamp(end_date)]

    if timeframe == "1D":
        df = df[df.index.normalize() < today]
    elif timeframe == "1W":
        week_start = today - pd.Timedelta(days=today.weekday())
        df = df[df.index < week_start]
    elif timeframe == "1M":
        df = df[
            (df.index.year < today.year)
            | ((df.index.year == today.year) & (df.index.month < today.month))
        ]

    if len(df) < PATTERN_LENGTH:
        raise ValueError("Not enough completed candles for this timeframe.")

    return df.tail(PATTERN_LENGTH).copy()


# =========================================================
# DTW MATCHING
# =========================================================

def dtw_distance(a, b, window=8):
    n = len(a)
    m = len(b)
    w = max(window, abs(n - m))

    matrix = np.full((n + 1, m + 1), np.inf)
    matrix[0, 0] = 0

    for i in range(1, n + 1):
        for j in range(max(1, i - w), min(m, i + w) + 1):
            cost = abs(a[i - 1] - b[j - 1])
            matrix[i, j] = cost + min(
                matrix[i - 1, j],
                matrix[i, j - 1],
                matrix[i - 1, j - 1],
            )

    return matrix[n, m] / (n + m)


# =========================================================
# HISTORICAL PATTERN SCANNER
# =========================================================

def scan_timeframe(timeframe, reference, all_data, reference_pattern):
    target = reference_pattern[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
    if len(target) != PATTERN_LENGTH:
        raise ValueError("Invalid reference pattern.")
    if target[0, 3] <= 0:
        raise ValueError("Invalid reference price.")

    target_norm = target / target[0, 3] - 1
    target_close = target_norm[:, 3]
    target_start = reference_pattern.index[0]

    candidates = []
    total_windows = 0

    for symbol, frames in all_data.items():
        df = clean_index(frames[timeframe])
        if len(df) < PATTERN_LENGTH:
            continue

        values = df[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
        if not np.isfinite(values).all():
            continue

        windows = sliding_window_view(values, window_shape=PATTERN_LENGTH, axis=0).transpose(0, 2, 1)
        starts = np.arange(len(windows))
        ends = starts + PATTERN_LENGTH - 1

        eligible = np.asarray(df.index[PATTERN_LENGTH - 1 :] < target_start)
        windows = windows[eligible]
        starts = starts[eligible]
        ends = ends[eligible]

        if len(windows) == 0:
            continue

        total_windows += len(windows)
        base = windows[:, :1, 3:4]
        valid = base[:, 0, 0] != 0
        normalized = (windows / np.where(base == 0, np.nan, base)) - 1
        valid &= np.isfinite(normalized).all(axis=(1, 2))

        if not valid.any():
            continue

        normalized = normalized[valid]
        starts = starts[valid]
        ends = ends[valid]

        target_z = (target_close - target_close.mean()) / (target_close.std() + 1e-9)
        window_close = normalized[:, :, 3]
        window_z = (window_close - window_close.mean(axis=1, keepdims=True)) / (
            window_close.std(axis=1, keepdims=True) + 1e-9
        )

        structure_error = np.mean(np.abs(window_z - target_z[None, :]), axis=1)
        candle_error = np.mean(np.abs(normalized - target_norm[None, :, :]), axis=(1, 2))

        fast_score = 0.40 * structure_error + 0.30 * candle_error
        shortlist = np.argsort(fast_score)[:DTW_SHORTLIST]

        for ix in shortlist:
            candidates.append(
                {
                    "Stock": symbol,
                    "Start_Index": int(starts[ix]),
                    "End_Index": int(ends[ix]),
                    "Structure_Error": float(structure_error[ix]),
                    "Candle_Error": float(candle_error[ix]),
                }
            )

    if not candidates:
        return pd.DataFrame(), total_windows

    candidates = sorted(
        candidates,
        key=lambda x: 0.40 * x["Structure_Error"] + 0.30 * x["Candle_Error"],
    )[:DTW_SHORTLIST]

    results = []
    for item in candidates:
        symbol = item["Stock"]
        df = clean_index(all_data[symbol][timeframe])
        start = item["Start_Index"]
        end = item["End_Index"]

        historical = df.iloc[start : end + 1]
        hist_values = historical[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
        hist_norm = (hist_values / hist_values[0, 3]) - 1
        dtw_error = dtw_distance(target_close, hist_norm[:, 3])

        score = 0.40 * item["Structure_Error"] + 0.30 * item["Candle_Error"] + 0.30 * dtw_error
        entry = float(historical["Close"].iloc[-1])

        row = {
            "Stock": symbol,
            "Pattern_Start": str(historical.index[0].date()),
            "Pattern_End": str(historical.index[-1].date()),
            "Similarity_Score": round(score, 6),
            "Structure_Error": round(item["Structure_Error"], 6),
            "Candle_Error": round(item["Candle_Error"], 6),
            "DTW_Error": round(dtw_error, 6),
            "_Start_Index": start,
            "_End_Index": end,
        }

        for horizon in HORIZONS:
            future_index = end + horizon
            if future_index < len(df) and entry > 0:
                future_close = float(df["Close"].iloc[future_index])
                row[f"After_{horizon}"] = round((future_close / entry - 1) * 100, 2)
            else:
                row[f"After_{horizon}"] = np.nan

        results.append(row)

    result = (
        pd.DataFrame(results)
        .sort_values("Similarity_Score", ascending=True)
        .head(TOP_MATCHES)
        .reset_index(drop=True)
    )
    return result, total_windows


# =========================================================
# VISUALIZATION HELPERS
# =========================================================

def normalized_ohlc(df):
    out = df.copy()
    base = float(out["Close"].iloc[0])
    if base <= 0:
        return out
    for column in ["Open", "High", "Low", "Close"]:
        out[column] = (out[column] / base - 1) * 100
    return out


def candle_chart(df, title):
    chart_data = normalized_ohlc(df)
    fig = go.Figure()
    fig.add_trace(
        go.Candlestick(
            x=chart_data.index,
            open=chart_data["Open"],
            high=chart_data["High"],
            low=chart_data["Low"],
            close=chart_data["Close"],
            name="OHLC",
            increasing_line_color="#059669",
            increasing_fillcolor="#10b981",
            decreasing_line_color="#dc2626",
            decreasing_fillcolor="#ef4444",
        )
    )
    fig.update_layout(
        title=title,
        height=380,
        xaxis_title="Date",
        yaxis_title="Change from first close (%)",
        xaxis_rangeslider_visible=False,
        template="plotly_white",
        margin=dict(l=12, r=12, t=50, b=12),
    )
    return fig


def overlay_chart(reference_df, historical_df, title):
    ref = (reference_df["Close"] / reference_df["Close"].iloc[0] - 1) * 100
    hist = (historical_df["Close"] / historical_df["Close"].iloc[0] - 1) * 100

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=list(range(len(ref))), y=ref, mode="lines", name="Reference pattern", line=dict(color="#0f172a", width=2.4)))
    fig.add_trace(go.Scatter(x=list(range(len(hist))), y=hist, mode="lines", name="Historical pattern", line=dict(color="#059669", width=2.2)))
    fig.update_layout(
        title=title,
        height=330,
        xaxis_title="Candle number",
        yaxis_title="Change from first close (%)",
        template="plotly_white",
        margin=dict(l=12, r=12, t=50, b=12),
    )
    return fig


def future_chart(df, end_index, title):
    start = end_index - PATTERN_LENGTH + 1
    segment = df.iloc[start : min(len(df), end_index + 61)]
    if segment.empty:
        return go.Figure()

    base = float(segment["Close"].iloc[0])
    change = (segment["Close"] / base - 1) * 100
    x = np.arange(len(change))

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=change, mode="lines", name="Historical close movement", line=dict(color="#2563eb", width=2.2)))
    fig.add_vline(x=PATTERN_LENGTH - 1, line_dash="dash", line_color="#64748b", annotation_text="Historical pattern ends")
    fig.update_layout(
        title=title,
        height=300,
        xaxis_title="Candles",
        yaxis_title="Change from pattern start (%)",
        template="plotly_white",
        margin=dict(l=12, r=12, t=50, b=12),
    )
    return fig


# =========================================================
# HEADER & TABS
# =========================================================

now_ist = datetime.now(IST)
logo_path = Path(__file__).with_name("logo.png")
if not logo_path.exists():
    raise FileNotFoundError(
        "logo.png was not found beside app.py. Upload the IMT logo as logo.png."
    )
logo_base64 = base64.b64encode(logo_path.read_bytes()).decode("ascii")
st.markdown(
    f"""
<div class="pro-hero">
    <div class="pro-eyebrow">Market intelligence workspace</div>
    <div class="pro-hero-brand">
        <img class="pro-hero-logo" src="data:image/png;base64,{logo_base64}" alt="Incredible Market Terminal logo">
        <span class="pro-hero-title">Incredible Market Terminal</span>
    </div>
    <div class="pro-hero-sub">A unified workspace for historical pattern research, daily market scans, F&amp;O opportunities, swing setups, investment screening and financial headlines.</div>
    <div class="pro-meta-row">
        <span class="pro-pill">● IST {now_ist.strftime('%d %b %Y • %H:%M:%S')}</span>
        <span class="pro-pill">NSE market workspace</span>
        <span class="pro-pill">6 integrated modules</span>
    </div>
</div>
""",
    unsafe_allow_html=True,
)


st.caption(
    "Choose a workspace below. Each scanner runs independently, "
    "so you can explore results without leaving the terminal."
)

# =========================================================
# TOP HORIZONTAL SCANNER NAVIGATION
# =========================================================

scanner_options = [
    "Historical Pattern Scanner",
    "Daily Live Scanner",
    "Paid F&O Stocks & Index Scanner",
    "Paid Swing Trading Scanner",
    "Paid Investment Scanner",
    "Latest Financial News",
]

st.markdown("### SCANNER MODULES")
selected_module = st.radio(
    "SCANNER MODULES",
    scanner_options,
    index=0,
    horizontal=True,
    label_visibility="collapsed",
    key="imt_top_navigation",
)

# =========================================================
# COMPACT SUBSCRIBER ACCOUNT PANEL — LEFT ALIGNED
# =========================================================

account_left, account_space = st.columns([1.15, 2.4], gap="medium")
with account_left:
    with st.container(border=True):
        # The account label is intentionally neutral before authentication.
        is_admin_cached = st.session_state.get("imt_is_admin") is True
        account_label = "Admin Account" if is_admin_cached else ("Subscriber Account" if st.session_state.get("imt_firebase_auth") else "Subscriber/Admin Account")
        st.markdown(f"#### 🔐 {account_label}")
        st.caption("Email Login / Mobile Login")
        # Keep the Firebase component mounted while signed in as well.
        # Its own Logout control signs out Firebase in the browser and
        # updates Streamlit session state through the auth-state listener.
        auth_data = render_firebase_login()
        if auth_data and isinstance(auth_data, dict):
            token = auth_data.get("idToken") or auth_data.get("id_token")
            if token:
                try:
                    role_resp = requests.get(
                        "https://imt-payment-api.onrender.com/subscription-status",
                        headers={"Authorization": f"Bearer {token}"}, timeout=10,
                    )
                    if role_resp.ok:
                        role_data = role_resp.json()
                        is_admin = role_data.get("is_admin") is True
                        st.session_state["imt_is_admin"] = is_admin
                        account_label = "Admin Account" if is_admin else "Subscriber Account"
                        st.markdown(f"**{account_label}**")
                        if is_admin:
                            st.success("🛡️ ADMIN ACCOUNT — verified")
                            with st.expander("Admin Dashboard", expanded=False):
                                st.write("Administrator access is enabled for F&O, Swing and Investment modules.")
                                st.caption("Open any paid module to access its private Admin Review Centre.")
                        else:
                            st.caption("Standard subscriber access")
                    elif role_resp.status_code == 401:
                        st.warning("Login session is refreshing. Please wait and retry.")
                except requests.RequestException:
                    st.caption("Account role verification is temporarily unavailable.")

st.markdown(f"### {selected_module}")
st.caption("Select a scanner from the horizontal menu above.")

st.divider()


if selected_module == "Historical Pattern Scanner":
    st.caption("Historical NSE F&O pattern matching using real OHLC data")
    st.info(
        "The scanner compares 60 completed candles against earlier historical NSE F&O patterns. "
        "Historical similarity is not a prediction."
    )

    symbols, is_live_nse = get_fno_symbols_safe()
    if is_live_nse:
        st.success(f"NSE F&O stocks loaded: {len(symbols)}")
    else:
        st.caption(f"Using built-in F&O universe ({len(symbols)} stocks)")

    c1, c2 = st.columns(2)
    with c1:
        default_index = symbols.index("SBICARD") if "SBICARD" in symbols else 0
        reference = st.selectbox("Reference stock", symbols, index=default_index)
    with c2:
        selected_history_timeframe = st.selectbox(
            "Select one timeframe per scan", ["1D", "1W", "1M"], index=0,
            help="Run one timeframe at a time to keep memory and CPU usage predictable."
        )
        timeframes = [selected_history_timeframe]

    end_date = st.date_input("Reference pattern ending date (optional)", value=None)
    st.caption("Leave the date empty to use the latest completed candles.")

    run = st.button("🔍 FIND HISTORICAL MATCHES", type="primary", width='stretch')

    if run:
        if not timeframes:
            st.error("Please select at least one timeframe.")
            st.stop()

        all_data = {}
        errors = []
        progress = st.progress(0)
        status = st.empty()

        with st.spinner("Downloading historical OHLC data..."):
            for i, symbol in enumerate(symbols):
                status.write(f"Downloading {symbol} ({i + 1}/{len(symbols)})")
                try:
                    data = load_history(symbol)
                    if not data.empty and len(data) >= 100:
                        frames = make_timeframes(data)
                        all_data[symbol] = {selected_history_timeframe: frames[selected_history_timeframe]}
                        del frames
                    del data
                except Exception as error:
                    errors.append(f"{symbol}: {str(error)[:100]}")
                progress.progress((i + 1) / len(symbols))

        status.empty()

        if reference not in all_data:
            st.error(f"No usable historical data for {reference}.")
            st.stop()

        st.success(f"Historical data ready for {len(all_data)} stocks.")
        if errors:
            st.warning(f"{len(errors)} stocks could not be downloaded. Results may not include every F&O stock.")

        combined_results = []

        for timeframe in timeframes:
            st.divider()
            st.header(f"{timeframe} Historical Pattern Results")

            try:
                reference_pattern = get_reference_pattern(all_data[reference][timeframe], timeframe, end_date)
                st.subheader(f"Current reference: {reference}")
                st.caption(
                    f"{reference_pattern.index[0].date()} to {reference_pattern.index[-1].date()} "
                    f"| {len(reference_pattern)} candles"
                )
                st.plotly_chart(
                    candle_chart(reference_pattern, f"{reference} — Current 60-Candle Pattern ({timeframe})"),
                    width='stretch',
                )

                with st.spinner(f"Searching historical {timeframe} patterns..."):
                    result, total = scan_timeframe(timeframe, reference, all_data, reference_pattern)

                st.metric("Historical windows screened", f"{total:,}")

                if result.empty:
                    st.warning("No eligible historical matches found.")
                    continue

                st.subheader(f"Top {len(result)} Historical Matches (maximum {TOP_MATCHES})")
                display_columns = [
                    "Stock",
                    "Pattern_Start",
                    "Pattern_End",
                    "Similarity_Score",
                    "Structure_Error",
                    "Candle_Error",
                    "DTW_Error",
                ] + [f"After_{h}" for h in HORIZONS]

                st.dataframe(result[display_columns], width='stretch', hide_index=True)

                st.download_button(
                    f"Download {timeframe} results CSV",
                    result[display_columns].to_csv(index=False).encode("utf-8"),
                    file_name=f"{reference}_{timeframe}_matches.csv",
                    mime="text/csv",
                    key=f"download_{timeframe}",
                )

                combined_results.append(result.assign(Timeframe=timeframe))

                st.divider()
                st.header(f"📊 Visual Comparison — {timeframe}")
                st.caption("Detailed charts are limited to the top 3 matches to protect service memory. The table and CSV retain up to 10 matches.")

                for rank, row in result.head(3).iterrows():
                    symbol = row["Stock"]
                    historical_df = clean_index(all_data[symbol][timeframe])
                    start = int(row["_Start_Index"])
                    end = int(row["_End_Index"])
                    match_pattern = historical_df.iloc[start : end + 1].copy()

                    label = (
                        f"Match {rank + 1}: {symbol} | "
                        f"Error {row['Similarity_Score']:.6f} | "
                        f"{row['Pattern_Start']} to {row['Pattern_End']}"
                    )

                    with st.expander(label, expanded=(rank == 0)):
                        left, right = st.columns(2)
                        with left:
                            st.plotly_chart(
                                candle_chart(reference_pattern, f"Reference: {reference}"),
                                width='stretch',
                                key=f"ref_{timeframe}_{rank}",
                            )
                        with right:
                            st.plotly_chart(
                                candle_chart(match_pattern, f"Historical: {symbol}"),
                                width='stretch',
                                key=f"hist_{timeframe}_{rank}",
                            )

                        st.plotly_chart(
                            overlay_chart(reference_pattern, match_pattern, "Normalized Pattern Shape Comparison"),
                            width='stretch',
                            key=f"overlay_{timeframe}_{rank}",
                        )

                        st.plotly_chart(
                            future_chart(historical_df, end, f"{symbol} — Historical Pattern and Following Movement"),
                            width='stretch',
                            key=f"future_{timeframe}_{rank}",
                        )

                        st.subheader("Historical subsequent price movement")
                        outcomes = pd.DataFrame(
                            [{"After candles": h, "Close return (%)": row[f"After_{h}"]} for h in HORIZONS]
                        )
                        st.dataframe(outcomes, width='stretch', hide_index=True)

            except Exception as error:
                st.error(f"{timeframe} scan failed: {error}")

        if combined_results:
            final_results = pd.concat(combined_results, ignore_index=True)
            st.divider()
            st.header("Complete Historical Results")
            st.download_button(
                "⬇️ Download all timeframe results",
                final_results.drop(columns=["_Start_Index", "_End_Index"], errors="ignore").to_csv(index=False).encode("utf-8"),
                file_name=f"{reference}_complete_history.csv",
                mime="text/csv",
            )

elif selected_module == "Daily Live Scanner":
    render_daily_scanner_tab()

elif selected_module == "Latest Financial News":
    render_latest_financial_news_tab(DEFAULT_FNO_TICKERS[:8])

elif selected_module == "Paid F&O Stocks & Index Scanner":
    render_paid_fno_and_index_tab()

elif selected_module == "Paid Swing Trading Scanner":
    render_paid_swing_trading_tab()

elif selected_module == "Paid Investment Scanner":
    render_paid_investment_tab()

# =========================================================
# FOOTER
# =========================================================

st.divider()
st.caption("Data source: Yahoo Finance OHLC & open financial news RSS feeds (Moneycontrol, Business Standard, Mint).")
st.caption("Historical pattern similarity and automated news aggregation are for research only, not investment advice.")
