from datetime import datetime
from io import BytesIO
import base64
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
    fetch_open_financial_news,
    render_paid_fno_and_index_tab,
    render_paid_swing_trading_tab,
    render_paid_investment_tab,
)

# =========================================================
# APP CONFIGURATION & PRO TERMINAL STYLING
# =============================================# Load the official IMT logo from common repository locations. The embedded
# fallback prevents a missing/misplaced GitHub asset from showing the old emoji.
LOGO_CANDIDATES = [
    Path(__file__).resolve().with_name("logo.png"),
    Path(__file__).resolve().parent / "assets" / "logo.png",
    Path(__file__).resolve().parent / "static" / "logo.png",
]
LOGO_IMAGE = None
for _logo_path in LOGO_CANDIDATES:
    try:
        if _logo_path.is_file():
            LOGO_IMAGE = Image.open(_logo_path).convert("RGBA")
            break
    except Exception:
        pass
if LOGO_IMAGE is None:
    _embedded_logo = base64.b64decode(
        "UklGRkSAAABXRUJQVlA4IDiAAABQuQGdASpYAlgCPj0cjEQiIaMSiUXIMAPEo6X++eFEaQHPSlptyUVGom6CC4geL/N/w/1V/yHh"
        "tyT82/LflP/lP2f+f7kXwk81eB/7h/2f9N9wv+H/sfkB6ke6/9//kfdH8Inmn7F/k/8X+339+////8+6v/T/zf94/br5u/2D/X/6"
        "v/CfAb+k/+M/wf+b/6H98////68P39/9BH9M/q//A/v/75/LT/4f9v/uvel/cf9H/2/9f/lvkC/mP9c/3/5+d8F+9PsFf1L/Nf/L"
        "1wP/d/lP+B///pf/aH/w/6T/d//v6Gf55/c/+L+fP+5+gD1tv4B06/hv/C/uX94/Yz4BfE/4r+w/3L9s/69/4fMv9i/dP2O/1n9m"
        "/7XW67E/8vof/F/sx+B/t37df3j9sPnz/hfkb6L/Jf/F/w37j/AL+N/yX/H/2L9o/7t+zfKNAC/XP6R/nf8D/lv/H/hvTr/sf8t+"
        "Knwl+o/4j/I/cr9gP8z/n/+f/wX9//8n+c////y+KrxLPwn/M/63uA/zD+zf8/+8/5f4cf57/z/5X/hfuL7tvz3/Kf+P/Nf7L9tv"
        "sW/mv9g/4f+F/zn/o/z//////lo9I/95jFk0UNw72S1XNVv/5DOZpF63VjX31rpKejHlPM7pQzqOGwphfssMmGwpykmMduCtPRkd"
        "MskI3LhJtKLpD469M3aFrrDzl883//qiMXWdsotfy6POwFBCFsFybcUGP/mN7XWtmVoAGGipj5DJp7RxODd/nN2l41RO4vdqCMdV"
        "dUrq8Rgc5BwSAwvgmfXiOI/aZ6ZTvSEXGZ+r6cSkxq+CNknrSpya666qr9NzXAy1GGmntSV5efcMUHlOjaGYUx4fmL7aJnR2xJvg"
        "s0iH2wx8KX3PAjRb2F9/34MVHCK/zDRfznGy/sGDr5ItXzt0tcAAywUZJGFXicVE82D//L9vOFauYHKCUIx1vX5mZx66ru9AQd32"
        "uBF1URWSon9o8rzznAGjATCPzGoXd3x3YIhjCKr9MHLKygtJrwHF3A70wfD6yb375ToLEiNjEBjQAvMYQyBzaGfTZzIZdFbSR2lo"
        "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"
    )
    LOGO_IMAGE = Image.open(BytesIO(_embedded_logo)).convert("RGBA")
APP_PAGE_ICON = LOGO_IMAGE
GE_ICON = "📈"

st.set_page_config(
    page_title="Incredible Market Terminal | NSE Market Intelligence",
    page_icon=APP_PAGE_ICON,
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
.st-key-imt_hero [data-testid="stImage"] {
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    width: 100% !important;
}
.st-key-imt_hero [data-testid="stImage"] img {
    width: auto !important;
    height: auto !important;
    max-width: 140px !important;
    max-height: 110px !important;
    object-fit: contain !important;
    display: block !important;
    margin: 0 auto !important;
    border-radius: 10px;
}
.st-key-imt_hero {
    background: linear-gradient(115deg, #ffffff 0%, #eef5ff 58%, #eaf8f2 100%);
    border: 1px solid #dce5f2;
    border-radius: 22px;
    padding: 1.35rem 1.5rem;
    margin: .25rem 0 1.35rem;
    box-shadow: 0 8px 28px rgba(16,24,40,.07);
}
.imt-main-title {
    color: #172033 !important;
    font-family: 'Manrope', sans-serif !important;
    font-size: clamp(1.45rem, 3.5vw, 2.35rem) !important;
    line-height: 1.18 !important;
    font-weight: 800 !important;
    letter-spacing: -.035em !important;
    margin: .15rem 0 .45rem !important;
    overflow-wrap: anywhere;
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

@media (max-width: 760px) {
        .st-key-imt_hero { padding: .85rem !important; }
        .st-key-imt_hero [data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap !important;
            align-items: center !important;
            gap: .75rem !important;
        }
        .st-key-imt_hero [data-testid="stImage"] img {
            width: auto !important;
            height: auto !important;
            max-width: 84px !important;
            max-height: 84px !important;
            object-fit: contain !important;
        }
        .imt-main-title { font-size: 1.3rem !important; line-height: 1.18 !important; }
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

# Final brand-header refinements. These rules intentionally come last so they
# override earlier generic/mobile image sizing without changing any copy.
st.markdown(
    """
    <style>
    .st-key-imt_hero {
        box-sizing: border-box !important;
        padding: 1.2rem 1.45rem !important;
        border: 1px solid #dce5ee !important;
        border-radius: 20px !important;
        background: linear-gradient(112deg, #ffffff 0%, #f5f9ff 62%, #eff9f5 100%) !important;
        box-shadow: 0 10px 30px rgba(25, 45, 70, .075) !important;
    }
    .st-key-imt_hero [data-testid="stHorizontalBlock"] {
        align-items: center !important;
        gap: 1.25rem !important;
    }
    .st-key-imt_hero [data-testid="stImage"] {
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        width: 100% !important;
        margin: 0 !important;
    }
    .st-key-imt_hero [data-testid="stImage"] img {
        display: block !important;
        width: 112px !important;
        height: 112px !important;
        max-width: 100% !important;
        max-height: 112px !important;
        object-fit: contain !important;
        padding: 5px !important;
        box-sizing: border-box !important;
        border-radius: 19px !important;
        background: #071a2b !important;
        border: 1px solid rgba(7, 26, 43, .12) !important;
        box-shadow: 0 5px 14px rgba(7, 26, 43, .16) !important;
        margin: 0 auto !important;
    }
    .st-key-imt_hero [data-testid="stCaptionContainer"] {
        margin-bottom: .35rem !important;
    }
    .st-key-imt_hero [data-testid="stCaptionContainer"] p {
        color: #64748b !important;
        font-size: .66rem !important;
        font-weight: 700 !important;
        letter-spacing: .13em !important;
        line-height: 1.35 !important;
    }
    .imt-main-title {
        color: #142238 !important;
        font-size: clamp(1.35rem, 2.6vw, 2.05rem) !important;
        line-height: 1.14 !important;
        font-weight: 800 !important;
        letter-spacing: -.035em !important;
        margin: .12rem 0 .5rem !important;
        overflow-wrap: normal !important;
    }
    .st-key-imt_hero [data-testid="stMarkdownContainer"] p {
        color: #526174 !important;
        font-size: .86rem !important;
        line-height: 1.55 !important;
        margin-bottom: .55rem !important;
    }
    .st-key-imt_hero [data-testid="stHorizontalBlock"] [data-testid="stCaptionContainer"] p {
        color: #718096 !important;
        font-size: .65rem !important;
        letter-spacing: 0 !important;
        font-weight: 500 !important;
    }
    @media (max-width: 760px) {
        .st-key-imt_hero {
            padding: .95rem .85rem !important;
            border-radius: 16px !important;
        }
        .st-key-imt_hero [data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap !important;
            align-items: center !important;
            gap: .7rem !important;
        }
        .st-key-imt_hero [data-testid="stImage"] img {
            width: 78px !important;
            height: 78px !important;
            max-height: 78px !important;
            padding: 4px !important;
            border-radius: 15px !important;
        }
        .imt-main-title {
            font-size: 1.22rem !important;
            line-height: 1.16 !important;
            letter-spacing: -.03em !important;
            margin: .1rem 0 .38rem !important;
        }
        .st-key-imt_hero [data-testid="stCaptionContainer"] p {
            font-size: .57rem !important;
            letter-spacing: .09em !important;
        }
        .st-key-imt_hero [data-testid="stMarkdownContainer"] p {
            font-size: .72rem !important;
            line-height: 1.42 !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# FINAL RESPONSIVE UI POLISH — PRESENTATION ONLY
# Keeps scanner logic, labels, authentication and module order unchanged.
# =========================================================
st.markdown(
    """
    <style>
    :root {
        --imt-ink: #142238;
        --imt-muted: #66758a;
        --imt-border: #dfe7ef;
        --imt-green: #07845f;
        --imt-green-dark: #066b4e;
        --imt-surface: #ffffff;
        --imt-canvas: #f3f6fa;
    }

    .stApp {
        background: linear-gradient(180deg, #f7f9fc 0%, #f1f5f9 100%) !important;
        color: var(--imt-ink) !important;
    }
    [data-testid="stMainBlockContainer"] {
        width: 100% !important;
        max-width: 1480px !important;
        padding-top: 1.25rem !important;
        padding-bottom: 3rem !important;
    }
    [data-testid="stHeader"] { background: rgba(247,249,252,.94) !important; }

    /* Branded hero: one aligned logo-and-title row with consistent rhythm. */
    .st-key-imt_hero {
        width: 100% !important;
        box-sizing: border-box !important;
        border: 1px solid #dce7ee !important;
        border-left: 4px solid var(--imt-green) !important;
        border-radius: 18px !important;
        padding: 1.15rem 1.35rem !important;
        margin: .15rem 0 1.2rem !important;
        background: linear-gradient(112deg, #fff 0%, #f6faff 58%, #eff9f4 100%) !important;
        box-shadow: 0 8px 26px rgba(24, 48, 74, .055) !important;
    }
    .st-key-imt_hero [data-testid="stHorizontalBlock"] {
        align-items: center !important;
        gap: 1.2rem !important;
    }
    .st-key-imt_hero [data-testid="stImage"] {
        display: flex !important;
        justify-content: center !important;
        align-items: center !important;
        width: 100% !important;
    }
    .st-key-imt_hero [data-testid="stImage"] img {
        width: 112px !important;
        height: 112px !important;
        max-width: 100% !important;
        max-height: 112px !important;
        object-fit: contain !important;
        padding: 4px !important;
        border-radius: 17px !important;
        background: #071a2b !important;
        box-shadow: 0 5px 14px rgba(7,26,43,.14) !important;
    }
    .imt-main-title {
        color: #142238 !important;
        font-size: clamp(1.45rem, 2.8vw, 2.15rem) !important;
        line-height: 1.15 !important;
        letter-spacing: -.035em !important;
        margin: .12rem 0 .42rem !important;
        overflow-wrap: normal !important;
    }
    .st-key-imt_hero [data-testid="stMarkdownContainer"] p {
        color: #526174 !important;
        line-height: 1.5 !important;
    }

    /* Scanner navigation: a true single horizontal strip, scrollable on phones. */
    div[data-testid="stRadio"] {
        width: 100% !important;
        max-width: 100% !important;
        margin: .25rem 0 1.2rem !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] {
        display: flex !important;
        flex-flow: row nowrap !important;
        align-items: stretch !important;
        justify-content: flex-start !important;
        gap: .55rem !important;
        width: 100% !important;
        max-width: 100% !important;
        overflow-x: auto !important;
        overflow-y: hidden !important;
        padding: .35rem .1rem .65rem !important;
        scrollbar-width: thin;
        scrollbar-color: #a8cbbb transparent;
        -webkit-overflow-scrolling: touch;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label {
        display: inline-flex !important;
        flex: 0 0 auto !important;
        align-items: center !important;
        justify-content: center !important;
        min-height: 42px !important;
        white-space: nowrap !important;
        padding: .58rem .92rem !important;
        margin: 0 !important;
        border: 1px solid #d8e1e9 !important;
        border-radius: 10px !important;
        background: #fff !important;
        color: #34445a !important;
        box-shadow: 0 2px 6px rgba(20,34,56,.035) !important;
        font-size: .84rem !important;
        font-weight: 650 !important;
        line-height: 1.2 !important;
        transition: border-color .16s ease, background .16s ease, box-shadow .16s ease;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label:hover {
        border-color: #8fcbb3 !important;
        background: #f4fbf7 !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label:has(input:checked) {
        color: #066b4e !important;
        border-color: #07845f !important;
        background: linear-gradient(180deg, #eaf8f1, #f5fcf8) !important;
        box-shadow: inset 0 0 0 1px rgba(7,132,95,.08) !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] label p {
        color: inherit !important;
        white-space: nowrap !important;
        font-weight: inherit !important;
        margin: 0 !important;
    }

    /* Preserve the login panel's existing position; refine only its appearance. */
    div[data-testid="stVerticalBlock"] > div:has(> div[data-testid="stBorder"]),
    [data-testid="stVerticalBlockBorderWrapper"] {
        border-color: var(--imt-border) !important;
        border-radius: 14px !important;
    }
    .imt-account-card { max-width: 440px !important; }

    /* Workspace title and separator hierarchy. */
    h1, h2, h3, h4 {
        color: #17283e !important;
        letter-spacing: -.025em !important;
    }
    h3 {
        margin-top: .45rem !important;
        margin-bottom: .5rem !important;
    }
    hr, [data-testid="stDivider"] {
        border-color: #e1e8ef !important;
    }
    [data-testid="stCaptionContainer"] p {
        color: #718096 !important;
        line-height: 1.45 !important;
    }

    /* Inputs and action buttons: consistent height, radius and contrast. */
    div[data-baseweb="select"] > div,
    div[data-baseweb="input"] > div,
    div[data-baseweb="textarea"] > div {
        min-height: 42px !important;
        border-radius: 9px !important;
        border-color: #d7e0e8 !important;
        background: #fff !important;
    }
    .stSelectbox label, .stDateInput label, .stTextInput label,
    .stMultiSelect label, .stSlider label {
        color: #34445a !important;
        font-size: .84rem !important;
        font-weight: 700 !important;
    }
    .stButton button, .stDownloadButton button {
        min-height: 2.8rem !important;
        border-radius: 10px !important;
        font-weight: 750 !important;
        letter-spacing: .01em !important;
    }
    .stButton button[kind="primary"] {
        background: linear-gradient(110deg, #07845f, #07966b) !important;
        border: 1px solid #07845f !important;
        box-shadow: 0 4px 12px rgba(7,132,95,.13) !important;
    }
    [data-testid="stAlert"] {
        border-radius: 11px !important;
        border-color: #dce7ef !important;
    }
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        border: 1px solid #dfe7ef !important;
        border-radius: 12px !important;
        overflow: hidden !important;
    }

    @media (max-width: 760px) {
        [data-testid="stMainBlockContainer"] {
            padding-left: .72rem !important;
            padding-right: .72rem !important;
            padding-top: .7rem !important;
        }
        .st-key-imt_hero {
            padding: .85rem .72rem !important;
            border-radius: 14px !important;
            margin-bottom: .9rem !important;
        }
        .st-key-imt_hero [data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap !important;
            gap: .65rem !important;
        }
        .st-key-imt_hero [data-testid="column"]:first-child {
            flex: 0 0 88px !important;
            min-width: 88px !important;
            width: 88px !important;
        }
        .st-key-imt_hero [data-testid="stImage"] img {
            width: 82px !important;
            height: 82px !important;
            max-height: 82px !important;
            border-radius: 14px !important;
        }
        .imt-main-title {
            font-size: clamp(1.05rem, 4.2vw, 1.32rem) !important;
            line-height: 1.16 !important;
            letter-spacing: -.03em !important;
            overflow-wrap: anywhere !important;
        }
        .st-key-imt_hero [data-testid="stMarkdownContainer"] p {
            font-size: .72rem !important;
            line-height: 1.38 !important;
        }
        .st-key-imt_hero [data-testid="stHorizontalBlock"] [data-testid="column"] {
            min-width: 0 !important;
        }
        div[data-testid="stRadio"] [role="radiogroup"] {
            gap: .42rem !important;
            padding-bottom: .55rem !important;
            scroll-snap-type: x proximity;
        }
        div[data-testid="stRadio"] [role="radiogroup"] > label {
            min-height: 40px !important;
            padding: .52rem .72rem !important;
            font-size: .76rem !important;
            scroll-snap-align: start;
        }
        /* Keep the account card in its original left-side position. */
        [data-testid="stVerticalBlockBorderWrapper"] {
            max-width: 100% !important;
        }
        [data-testid="stHorizontalBlock"] {
            gap: .65rem !important;
        }
        .stButton button { width: 100% !important; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# Final mobile layout correction: widen the existing login location and remove dead space.
st.markdown(
    """
    <style>
    /* Give the page a deliberate desktop canvas while using the full phone width. */
    [data-testid="stMainBlockContainer"], .block-container {
        width: 100% !important;
        max-width: 1440px !important;
        box-sizing: border-box !important;
        padding-left: clamp(.8rem, 2.2vw, 2rem) !important;
        padding-right: clamp(.8rem, 2.2vw, 2rem) !important;
    }

    /* Login remains directly below scanner navigation, but is no longer a tiny column. */
    .st-key-imt_account_row { width: 100% !important; margin: .2rem 0 1.2rem !important; }
    .st-key-imt_account_row [data-testid="stHorizontalBlock"] {
        align-items: flex-start !important;
        gap: 1rem !important;
    }
    .st-key-imt_account_row [data-testid="column"]:first-child {
        flex: 0 0 min(460px, 48%) !important;
        width: min(460px, 48%) !important;
        min-width: 0 !important;
    }
    .st-key-imt_account_row [data-testid="column"]:last-child {
        flex: 1 1 auto !important;
        min-width: 0 !important;
    }
    .st-key-imt_account_card, .st-key-imt_account_card [data-testid="stVerticalBlockBorderWrapper"] {
        width: 100% !important;
        max-width: 100% !important;
        height: auto !important;
        min-height: 0 !important;
        box-sizing: border-box !important;
        align-self: flex-start !important;
        border-radius: 16px !important;
    }

    /* Navigation is one continuous swipeable rail, not clipped tabs. */
    div[data-testid="stRadio"] { width: 100% !important; max-width: 100% !important; overflow: hidden !important; }
    div[data-testid="stRadio"] [role="radiogroup"] {
        display: flex !important;
        flex-wrap: nowrap !important;
        justify-content: flex-start !important;
        width: 100% !important;
        max-width: 100% !important;
        overflow-x: auto !important;
        overflow-y: hidden !important;
        -webkit-overflow-scrolling: touch !important;
        overscroll-behavior-x: contain !important;
        scrollbar-width: thin !important;
        scrollbar-color: #07845f #e8eef2 !important;
        padding: .35rem .1rem .65rem !important;
        gap: .55rem !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label {
        flex: 0 0 auto !important;
        white-space: nowrap !important;
        min-height: 42px !important;
        padding: .58rem .9rem !important;
        border-radius: 11px !important;
    }

    /* Clear hierarchy and readable mobile text. */
    .stApp { background: #f4f7fb !important; }
    h1, h2, h3, h4 { color: #142238 !important; }
    [data-testid="stCaptionContainer"] p { font-size: .82rem !important; line-height: 1.45 !important; }
    div[data-baseweb="select"] > div, div[data-baseweb="input"] > div { min-height: 44px !important; }

    @media (max-width: 760px) {
        [data-testid="stMainBlockContainer"], .block-container {
            max-width: 100% !important;
            padding-left: .85rem !important;
            padding-right: .85rem !important;
            padding-top: .65rem !important;
        }
        .st-key-imt_account_row [data-testid="stHorizontalBlock"] {
            display: block !important;
            width: 100% !important;
        }
        .st-key-imt_account_row [data-testid="column"]:first-child {
            display: block !important;
            width: 100% !important;
            max-width: 100% !important;
            flex: 0 0 100% !important;
        }
        .st-key-imt_account_row [data-testid="column"]:last-child { display: none !important; }
        .st-key-imt_account_card { width: 100% !important; max-width: 100% !important; }
        .st-key-imt_hero { padding: .9rem !important; margin-bottom: 1rem !important; }
        .st-key-imt_hero [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; }
        .st-key-imt_hero [data-testid="stImage"] img {
            width: 88px !important; height: 88px !important; max-height: 88px !important;
        }
        .imt-main-title { font-size: clamp(1.18rem, 5vw, 1.55rem) !important; }
        .st-key-imt_hero [data-testid="stMarkdownContainer"] p { font-size: .82rem !important; }
        div[data-testid="stRadio"] [role="radiogroup"] > label { font-size: .82rem !important; }
        [data-testid="stHorizontalBlock"] { gap: .65rem !important; }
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
# Branded hero: native Streamlit image + text, inside a styled container.
with st.container(key="imt_hero"):
    hero_logo_col, hero_text_col = st.columns([0.25, 0.75], vertical_alignment="center")
    with hero_logo_col:
        st.image(LOGO_IMAGE, use_container_width=True)
    with hero_text_col:
        st.caption("MARKET INTELLIGENCE WORKSPACE")
        st.markdown('<h1 class="imt-main-title">Incredible Market Terminal</h1>', unsafe_allow_html=True)
        st.write(
            "A unified workspace for historical pattern research, daily market scans, "
            "F&O opportunities, swing setups, investment screening and financial headlines."
        )
        meta_col1, meta_col2, meta_col3 = st.columns(3)
        meta_col1.caption(f"● IST {now_ist.strftime('%d %b %Y • %H:%M:%S')}")
        meta_col2.caption("NSE market workspace")
        meta_col3.caption("6 integrated modules")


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
    format_func=lambda item: {
            "Historical Pattern Scanner": "◉\nHistorical Pattern",
            "Daily Live Scanner": "↗\nDaily Live Scanner",
            "Paid F&O Stocks & Index Scanner": "▱\nPaid F&O Stocks & Index",
            "Paid Swing Trading Scanner": "⇄\nPaid Swing Trading",
            "Paid Investment Scanner": "★\nInvestment Scanner",
            "Latest Financial News": "▤\nFinancial News",
    }.get(item, item),
)

# =========================================================
# COMPACT SUBSCRIBER ACCOUNT PANEL — LEFT ALIGNED
# =========================================================

with st.container(key="imt_account_row"):
    with st.container(border=True, key="imt_account_card"):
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
with st.container(key="imt_scanner_workspace"):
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
# ALWAYS-VISIBLE LATEST FINANCIAL NEWS STRIP
# =========================================================

def render_market_news_preview():
    st.markdown("### Latest Financial News")
    st.caption("Live headlines from public financial news feeds. Select a headline to read the full report.")
    refresh_col, status_col = st.columns([1, 4])
    with refresh_col:
        if st.button("↻ Refresh News", key="imt_news_refresh", type="secondary"):
            fetch_open_financial_news.clear()
    try:
        with st.spinner("Updating financial headlines..."):
            news_df = fetch_open_financial_news(tuple(DEFAULT_FNO_TICKERS[:8]))
    except Exception as news_error:
        st.info(f"Financial news is temporarily unavailable. Please refresh shortly.")
        return

    if news_df is None or news_df.empty:
        st.info("No current headlines were returned by the news feeds. Use Refresh News to try again.")
        return

    st.caption(f"Showing the {min(6, len(news_df))} latest available headlines · refreshed automatically every 5 minutes")
    items = news_df.head(6).to_dict("records")
    for row_start in range(0, len(items), 2):
        columns = st.columns(2, gap="medium")
        for column, item in zip(columns, items[row_start:row_start + 2]):
            with column:
                with st.container(border=True):
                    source = str(item.get("Source", "Financial News"))
                    published = str(item.get("Published", ""))
                    headline = str(item.get("Headline", "")).strip()
                    link = str(item.get("Link", "")).strip()
                    st.caption(f"{source}  ·  {published}" if published else source)
                    if headline and link.startswith(("https://", "http://")):
                        st.markdown(f"**[{headline}]({link})**")
                    elif headline:
                        st.markdown(f"**{headline}**")

if selected_module != "Latest Financial News":
    render_market_news_preview()

# =========================================================
# FOOTER
# =========================================================

st.divider()
st.caption("Data source: Yahoo Finance OHLC & open financial news RSS feeds (Moneycontrol, Business Standard, Mint).")
st.caption("Historical pattern similarity and automated news aggregation are for research only, not investment advice.")


# Final visual system: preserve the supplied green/white terminal reference.
st.markdown(
    """
    <style>
    :root {
      --imt-ink:#111d3a; --imt-muted:#596579; --imt-green:#07864f;
      --imt-green-dark:#006b40; --imt-border:#d9e0e8; --imt-bg:#f4f6fa;
    }
    .stApp { background:var(--imt-bg) !important; color:var(--imt-ink) !important; }
    [data-testid="stMainBlockContainer"] {
      max-width:1500px !important; padding-top:1.05rem !important;
      padding-left:1.15rem !important; padding-right:1.15rem !important;
      padding-bottom:2.5rem !important;
    }
    h1,h2,h3,h4,p,label,[data-testid="stMarkdownContainer"] { color:var(--imt-ink); }
    .st-key-imt_hero {
      background:linear-gradient(112deg,#fff 0%,#f5faff 57%,#eaf8f1 100%) !important;
      border:1px solid #dce5ee !important; border-left:4px solid #078b63 !important;
      border-radius:18px !important; box-shadow:0 8px 26px rgba(21,42,68,.07) !important;
      padding:1.1rem 1.35rem !important; margin:.1rem 0 1rem !important;
    }
    .st-key-imt_hero [data-testid="stImage"] img {
      width:112px !important; height:112px !important; max-width:100% !important;
      object-fit:contain !important; border-radius:16px !important;
    }
    .imt-main-title { color:#14213d !important; font-size:clamp(1.35rem,2.7vw,2.05rem) !important; font-weight:800 !important; }
    .st-key-imt_hero [data-testid="stMarkdownContainer"] p { color:#566276 !important; }

    /* Horizontal module tiles: a single row; swipe horizontally on phones. */
    div[data-testid="stRadio"] [role="radiogroup"] {
      display:flex !important; flex-wrap:nowrap !important; overflow-x:auto !important;
      overflow-y:hidden !important; gap:.65rem !important; padding:.35rem .1rem .8rem !important;
      scrollbar-width:thin; -webkit-overflow-scrolling:touch;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label {
      flex:0 0 148px !important; width:148px !important; min-width:148px !important;
      min-height:78px !important; box-sizing:border-box !important;
      display:flex !important; align-items:center !important; justify-content:center !important;
      text-align:center !important; white-space:normal !important; line-height:1.25 !important;
      padding:.75rem .6rem !important; border:1px solid #dce2e9 !important;
      border-radius:14px !important; background:#fff !important;
      box-shadow:0 3px 9px rgba(18,38,63,.07) !important; color:#17223c !important;
      font-size:.86rem !important; font-weight:750 !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label:has(input:checked) {
      background:linear-gradient(145deg,#079653,#006c43) !important;
      border-color:#07864f !important; color:#fff !important;
      box-shadow:0 6px 16px rgba(0,119,69,.2) !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] > label:has(input:checked) * { color:#fff !important; }
    div[data-testid="stRadio"] [role="radiogroup"] input { accent-color:#07864f !important; }

    /* Login stays below navigation, but now uses the full available width. */
    .st-key-imt_account_row { width:100% !important; }
    .st-key-imt_account_card {
      width:100% !important; max-width:none !important; box-sizing:border-box !important;
      background:linear-gradient(135deg,#fff,#fbfcff) !important;
      border:1px solid #dce2e9 !important; border-radius:16px !important;
      box-shadow:0 5px 16px rgba(20,40,70,.07) !important;
      padding:1rem 1.15rem !important;
    }
    .st-key-imt_account_card .imt-auth { width:100% !important; max-width:100% !important; }
    .st-key-imt_account_card [data-testid="stCustomComponentV1"],
    .st-key-imt_account_card iframe { width:100% !important; max-width:100% !important; }
    .st-key-imt_account_card .imt-auth h2 { color:#14213d !important; }
    .st-key-imt_account_card .imt-auth input { min-height:44px !important; border-radius:9px !important; }
    .st-key-imt_account_card .imt-auth button { min-height:42px !important; border-radius:9px !important; }

    /* The scanner module is presented as a clear, full-width workspace card. */
    .st-key-imt_scanner_workspace {
      background:#fff !important; border:1px solid #dce2e9 !important;
      border-radius:17px !important; padding:1.1rem 1.2rem !important;
      margin-top:1rem !important; box-shadow:0 5px 16px rgba(20,40,70,.055) !important;
    }
    .st-key-imt_scanner_workspace h3 { color:#14213d !important; font-weight:800 !important; }
    .st-key-imt_scanner_workspace [data-testid="stAlert"] {
      border-radius:11px !important; border:1px solid #dce7ef !important;
    }
    .st-key-imt_scanner_workspace div[data-baseweb="select"] > div,
    .st-key-imt_scanner_workspace div[data-baseweb="input"] > div {
      min-height:44px !important; border:1px solid #cfd7e1 !important;
      border-radius:9px !important; background:#fff !important;
    }
    .st-key-imt_scanner_workspace .stButton button[kind="primary"] {
      min-height:48px !important; background:linear-gradient(110deg,#078b55,#006c43) !important;
      border:1px solid #078b55 !important; border-radius:11px !important;
      color:#fff !important; font-weight:800 !important;
    }

    /* Financial news cards use the same visual language as the terminal. */
    [data-testid="stVerticalBlockBorderWrapper"] {
      border-color:#dce2e9 !important; border-radius:13px !important;
      background:#fff !important; box-shadow:0 3px 10px rgba(20,40,70,.045) !important;
    }
    .stButton button, .stDownloadButton button {
      border-radius:9px !important; font-weight:750 !important;
    }
    @media (max-width:760px) {
      [data-testid="stMainBlockContainer"] { padding-left:.72rem !important; padding-right:.72rem !important; }
      .st-key-imt_hero { padding:.8rem .75rem !important; border-radius:14px !important; }
      .st-key-imt_hero [data-testid="stHorizontalBlock"] { flex-wrap:nowrap !important; gap:.6rem !important; }
      .st-key-imt_hero [data-testid="column"]:first-child { flex:0 0 86px !important; min-width:86px !important; width:86px !important; }
      .st-key-imt_hero [data-testid="stImage"] img { width:80px !important; height:80px !important; }
      .imt-main-title { font-size:1.12rem !important; line-height:1.18 !important; }
      .st-key-imt_hero [data-testid="stMarkdownContainer"] p { font-size:.73rem !important; line-height:1.38 !important; }
      div[data-testid="stRadio"] [role="radiogroup"] > label { flex-basis:128px !important; width:128px !important; min-width:128px !important; min-height:76px !important; font-size:.79rem !important; }
      .st-key-imt_account_card { padding:.85rem !important; }
      .st-key-imt_scanner_workspace { padding:.85rem !important; }
      .st-key-imt_scanner_workspace [data-testid="stHorizontalBlock"] { flex-wrap:wrap !important; }
      .st-key-imt_scanner_workspace [data-testid="column"] { min-width:0 !important; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

