"""Presentation-only helpers for Incredible Market Terminal."""
import html
import math
import pandas as pd
import streamlit as st


def apply_theme(dark=True):
    bg, panel, ink, muted, border = ('#080f1d','#111c2d','#e6edf7','#a6b5c9','#29384d') if dark else ('#f1f5f9','#ffffff','#14243a','#52647a','#dbe3ec')
    st.markdown(f'''<style>
    :root {{ --ink:{ink}; --muted:{muted}; --line:{border}; --imt-rec-bg:{'#12382f' if dark else '#DDF7E9'}; --imt-rec-ink:{'#8ce9bd' if dark else '#075B3B'}; --imt-rec-hover:{'#194b3d' if dark else '#C7F0DA'}; }}
    .stApp, [data-testid="stHeader"], [data-testid="stSidebar"] {{background:{bg};color:{ink};}}
    .stApp h1,.stApp h2,.stApp h3,.stApp h4,.stApp label,.tm-section {{color:{ink};}}
    .stApp [data-testid="stCaptionContainer"], .tm-subtle {{color:{muted};}}
    .block-container, [data-testid="stMainBlockContainer"] {{max-width:1500px;padding-top:2.8rem !important;padding-bottom:3rem;}}
    [data-testid="stHeader"] {{height:2.6rem;min-height:2.6rem;}}
    #MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"] {{display:none !important;}}
    .tm-hero {{padding:16px 20px;border-radius:14px;background:linear-gradient(110deg,#10233c,#0b4548);}}
    .tm-title {{font-size:clamp(22px,3vw,32px);}} .tm-logo {{background:transparent;padding:0;border-radius:14px;overflow:hidden;line-height:0;border:1px solid #53657b;}} .tm-logo img {{display:block;height:82px;width:auto;max-width:100%;object-fit:contain;border-radius:0;}}
    .tm-meta {{margin-top:10px;}} .tm-sub {{font-size:13px;}}
    div[data-testid="stMetric"],div[data-testid="stVerticalBlockBorderWrapper"] {{background:{panel};border-color:{border};color:{ink};}}
    div[role="radiogroup"] {{flex-wrap:wrap;gap:6px;}}
    div[role="radiogroup"] label {{background:{panel};border:1px solid {border};border-radius:8px;}}
    div[role="radiogroup"] label:has(input:checked) {{border-color:#10b981;box-shadow:inset 0 -2px #10b981;}}
    .imt-indices {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0;}}
    .imt-index {{background:{panel};border:1px solid {border};border-radius:12px;padding:14px;min-width:0;}}
    .imt-index-name {{color:{muted};font-size:12px;font-weight:700;}}
    .imt-index-value {{color:{ink};font-size:clamp(17px,2vw,25px);font-weight:750;margin:5px 0;}}
    .imt-index-meta {{color:{muted};font-size:11px;overflow-wrap:anywhere;}}
    [data-testid="stMetricValue"], [data-testid="stMetricValue"] * {{color:{ink} !important;opacity:1 !important;}}
    [data-testid="stMetricLabel"] *, [data-testid="stMarkdownContainer"] h5, [data-testid="stMarkdownContainer"] h6 {{color:{ink} !important;}}
    [data-testid="stCaptionContainer"] *, .tm-subtle {{color:{muted} !important;opacity:1 !important;}}
    [data-baseweb="input"], [data-baseweb="base-input"], [data-baseweb="select"] > div, [data-baseweb="textarea"] {{background:{panel} !important;color:{ink} !important;border-color:{border} !important;}}
    [data-baseweb="input"] input, [data-baseweb="textarea"] textarea, [data-baseweb="select"] span {{color:{ink} !important;}}
    [data-baseweb="input"] input::placeholder {{color:{muted} !important;}}
    [data-testid="stCode"] pre {{background:{panel} !important;color:{ink} !important;}}
    [data-testid="stCode"] code {{color:{ink} !important;}}
    [data-testid="stExpander"] details {{border-color:{border} !important;}}
    @media(max-width:760px) {{.imt-indices {{grid-template-columns:repeat(2,minmax(0,1fr));}} .block-container, [data-testid="stMainBlockContainer"] {{padding-left:12px;padding-right:12px;padding-top:2.4rem !important;}} .tm-brand > div:last-child {{flex-basis:100%;}} .tm-hero {{padding:14px;}} .tm-logo img {{height:64px;}}}}
    .stApp [data-testid="stMarkdownContainer"] a {{color:{'#83b8ff' if dark else '#1756a9'} !important;text-decoration:underline;}}
    .stApp [data-testid="stMarkdownContainer"] p, .stApp [data-testid="stWidgetLabel"] p {{color:{ink};}}
    .stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stCaptionContainer"] p {{color:{muted} !important;}}
    .stApp [data-baseweb="select"] div, .stApp [data-baseweb="input"] div, .stApp [data-baseweb="input"] input, .stApp [data-testid="stNumberInput"] button {{background:{panel} !important;color:{ink} !important;}}
    [data-baseweb="popover"] [role="listbox"], [data-baseweb="popover"] [role="option"] {{background:{panel};color:{ink};}}
    [data-baseweb="popover"] [role="option"]:hover {{background:{border};}}
    .stApp [data-testid="stBaseButton-secondary"], .stApp [data-testid="stBaseButton-secondary"] p {{background:{panel};color:{ink} !important;border-color:{border};}}
    .stApp button:disabled {{opacity:.65;}}
    /* Scope green action styling to scanner buttons only. */
    .stApp :is(.st-key-daily_manual_after_hours, .st-key-btn_paid_fno_scan, .st-key-btn_paid_swing_scan, .st-key-btn_paid_inv_scan) button {{background:#047857 !important;color:#ffffff !important;border:1px solid #047857 !important;}}
    .stApp :is(.st-key-daily_manual_after_hours, .st-key-btn_paid_fno_scan, .st-key-btn_paid_swing_scan, .st-key-btn_paid_inv_scan) button * {{color:#ffffff !important;}}
    .stApp :is(.st-key-daily_manual_after_hours, .st-key-btn_paid_fno_scan, .st-key-btn_paid_swing_scan, .st-key-btn_paid_inv_scan) button:hover:not(:disabled), .stApp :is(.st-key-daily_manual_after_hours, .st-key-btn_paid_fno_scan, .st-key-btn_paid_swing_scan, .st-key-btn_paid_inv_scan) button:active:not(:disabled) {{background:#065f46 !important;border-color:#065f46 !important;}}
    .stApp :is(.st-key-daily_manual_after_hours, .st-key-btn_paid_fno_scan, .st-key-btn_paid_swing_scan, .st-key-btn_paid_inv_scan) button:focus-visible {{outline:2px solid #10b981 !important;outline-offset:3px;}}

    .stApp [data-testid="stExpander"] summary {{background:{panel};color:{ink};}}
    .stApp [data-testid="stAlert"] [data-baseweb="notification"] {{background:{panel} !important;color:{ink} !important;border:1px solid {border};}}
    .stApp [data-testid="stAlert"] p {{color:{ink} !important;}}
    .stApp [data-testid="stAlert"] [data-baseweb="notification"]:has([data-testid="stAlertContentInfo"]) {{background:{'#142b48' if dark else '#eaf2ff'} !important;}}
    .stApp [data-testid="stAlert"] [data-baseweb="notification"]:has([data-testid="stAlertContentSuccess"]) {{background:{'#12382f' if dark else '#e8f8ef'} !important;}}
    .stApp .imt-banner-info {{background:{'#142b48' if dark else '#eef6ff'};color:{ink};border-color:{border};}}
    .stApp .imt-banner-ok {{background:{'#12382f' if dark else '#effaf1'};color:{'#8ce9bd' if dark else '#0f7a35'};border-color:{border};}}
    .stApp [data-testid="stMarkdownContainer"] hr {{border-color:{border} !important;}}
    .stApp [data-testid="stMarkdownContainer"] code {{background:{panel};color:{ink};}}
    .stApp [data-testid="stDataFrame"] {{border:1px solid {border};border-radius:8px;}}

    .stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stCaptionContainer"] * {{color:{muted} !important;opacity:1 !important;}}
    .stApp [data-testid="stAlert"] {{color:{ink} !important;}}
    .stApp [data-testid="stAlert"] > div, .stApp [data-testid="stAlert"] [data-baseweb="notification"] {{background:{panel} !important;color:{ink} !important;}}
    .stApp [data-testid="stAlert"] [data-testid="stAlertContentSuccess"], .stApp [data-testid="stAlert"] > div:has([data-testid="stAlertContentSuccess"]) {{background:{'#12382f' if dark else '#e8f8ef'} !important;color:{'#a7f3d0' if dark else '#065f46'} !important;}}
    .stApp [data-testid="stAlert"] [data-testid="stAlertContentInfo"], .stApp [data-testid="stAlert"] > div:has([data-testid="stAlertContentInfo"]) {{background:{'#142b48' if dark else '#eaf2ff'} !important;color:{'#bfdbfe' if dark else '#1e40af'} !important;}}
    .stApp [data-testid="stAlert"] [data-testid="stAlertContentWarning"], .stApp [data-testid="stAlert"] > div:has([data-testid="stAlertContentWarning"]) {{background:{'#422f16' if dark else '#fff4d6'} !important;color:{'#fde68a' if dark else '#854d0e'} !important;}}
    .stApp [data-testid="stAlert"] [data-testid="stAlertContentError"], .stApp [data-testid="stAlert"] > div:has([data-testid="stAlertContentError"]) {{background:{'#49232c' if dark else '#fff0f0'} !important;color:{'#fecdd3' if dark else '#991b1b'} !important;}}
    .stApp [data-testid="stAlert"] p, .stApp [data-testid="stAlert"] span, .stApp [data-testid="stAlert"] strong {{color:inherit !important;}}
    .stApp [data-testid="stAlert"] [data-testid="stMarkdownContainer"] {{color:inherit !important;}}
    .stApp div.st-key-imt_recommendation_panel [data-testid="stExpander"] summary, .stApp div.st-key-imt_recommendation_panel [data-testid="stExpander"] summary * {{color:var(--imt-rec-ink) !important;}}
    .stApp [data-testid="stMetricDelta"] {{background:transparent !important;color:{ink} !important;}}
    .stApp [data-testid="stMetricDelta"] * {{color:inherit !important;}}
    .stApp [data-testid="stMetricDelta"]:has(svg[data-testid="stMetricDeltaIcon-Up"]) {{color:{'#34d6a3' if dark else '#047857'} !important;}}
    .stApp [data-testid="stMetricDelta"]:has(svg[data-testid="stMetricDeltaIcon-Down"]) {{color:{'#fb7185' if dark else '#b91c1c'} !important;}}
    .stApp [data-baseweb="select"] > div, .stApp [data-baseweb="select"] > div *, .stApp [data-baseweb="input"] input, .stApp [data-baseweb="base-input"] input {{background:{panel} !important;color:{ink} !important;}}
    .stApp [data-testid="stWidgetLabel"] p {{color:{ink} !important;}}
    .stApp [data-testid="stMarkdownContainer"] a, .stApp [data-testid="stMarkdownContainer"] a:visited {{color:{'#93c5fd' if dark else '#174ea6'} !important;}}
    /* Keep foreground and background paired, including native BaseWeb alerts. */
    .stApp [data-testid="stAlert"], .stApp [data-testid="stAlert"] > div, .stApp [data-testid="stAlert"] [data-baseweb="notification"], .stApp [data-testid="stAlert"] [role="alert"] {{background:{panel} !important;color:{ink} !important;}}
    .stApp [data-testid="stAlert"] div, .stApp [data-testid="stAlert"] p, .stApp [data-testid="stAlert"] span, .stApp [data-testid="stAlert"] strong {{color:{ink} !important;}}
    .stApp [data-testid="stAlert"] [data-testid^="stAlertContent"] {{background:{panel} !important;color:{ink} !important;}}
    .stApp [data-testid="stAlert"] [data-testid^="stAlertContent"] * {{color:{ink} !important;}}
    .stApp [data-testid="stAlert"] > div:has([data-testid="stAlertContentSuccess"]), .stApp [data-testid="stAlert"] [data-testid="stAlertContentSuccess"] {{background:{'#12382f' if dark else '#e8f8ef'} !important;}}
    .stApp [data-testid="stAlert"] > div:has([data-testid="stAlertContentInfo"]), .stApp [data-testid="stAlert"] [data-testid="stAlertContentInfo"] {{background:{'#142b48' if dark else '#eaf2ff'} !important;}}
    .stApp [data-testid="stMetricDelta"], .stApp [data-testid="stMetricDelta"] div, .stApp [data-testid="stMetricDelta"] span {{background:{panel} !important;color:{ink} !important;}}
    .stApp [data-testid="stMetricDelta"]:has(svg[data-testid="stMetricDeltaIcon-Up"]) * {{color:{'#34d6a3' if dark else '#047857'} !important;}}
    .stApp [data-testid="stMetricDelta"]:has(svg[data-testid="stMetricDeltaIcon-Down"]) * {{color:{'#fb7185' if dark else '#b91c1c'} !important;}}
    .stApp div.st-key-imt_recommendation_panel [data-testid="stExpander"] details > summary {{background:var(--imt-rec-bg) !important;color:var(--imt-rec-ink) !important;}}
    .stApp div.st-key-imt_recommendation_panel [data-testid="stExpander"] details > summary * {{color:var(--imt-rec-ink) !important;}}
    @media (pointer:coarse), (hover:none) {{
      .stApp .block-container {{padding-left:clamp(12px,2vw,24px);padding-right:clamp(12px,2vw,24px);}}
      .stApp .imt-indices {{grid-template-columns:repeat(2,minmax(0,1fr));}}
      .stApp [data-testid="stRadio"] [role="radiogroup"] label {{min-height:44px;padding:4px 8px;}}
      .stApp [data-testid="stSelectbox"] [data-baseweb="select"] > div {{min-height:44px;}}
      .stApp [data-testid="stHorizontalBlock"] {{flex-wrap:wrap;}}
      .stApp [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{flex:1 1 220px !important;min-width:0 !important;}}
      .stApp [data-testid="stDataFrame"] {{max-width:100%;}}
      .stApp .tm-brand {{flex-wrap:wrap;}}
      .stApp .tm-meta {{flex-wrap:wrap;}}

      .stApp [data-testid="stToggle"] label {{min-height:44px;align-items:center;touch-action:manipulation;}}
      .stApp [data-testid="stButton"] button {{min-height:44px;touch-action:manipulation;}}
      .stApp [data-testid="stHorizontalBlock"] > div {{min-width:0;}}
      .imt-index-value {{overflow-wrap:anywhere;}}
      .stApp [data-testid="stPlotlyChart"] {{max-width:100%;min-width:0;}}
    }}
    .stApp .imt-scan-metrics {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:4px 0 12px;}}
    .stApp .imt-scan-metrics > div {{background:{panel};border:1px solid {border};border-radius:12px;padding:12px;min-width:0;}}
    .stApp .imt-scan-metrics span {{display:block;color:{muted};font-size:13px;line-height:1.35;}}
    .stApp .imt-scan-metrics strong {{display:block;color:{ink};font-size:clamp(21px,3vw,30px);font-weight:700;line-height:1.3;font-variant-numeric:tabular-nums;}}
    .stApp :is(.st-key-imt_find_history,.st-key-news_refresh_btn) button {{background:#047857 !important;color:#fff !important;border:1px solid #047857 !important;}}
    .stApp :is(.st-key-imt_find_history,.st-key-news_refresh_btn) button * {{color:#fff !important;}}
    .stApp :is(.st-key-imt_find_history,.st-key-news_refresh_btn) button:hover:not(:disabled) {{background:#065f46 !important;}}
    .stApp :is(.st-key-imt_find_history,.st-key-news_refresh_btn) button:focus-visible {{outline:2px solid #10b981 !important;outline-offset:3px;}}
    @media(max-width:760px) {{
      .stApp .imt-scan-metrics {{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;}}
      .stApp .imt-scan-metrics > div {{padding:10px 12px;}}
      .stApp h3 {{font-size:1.35rem;line-height:1.3;}}
      .stApp h4 {{font-size:1.15rem;line-height:1.35;}}
      .stApp .imt-index {{padding:11px;}}
    }}
    </style>''',unsafe_allow_html=True)


# Market Overview is a four-index quote lookup, not an automatic stock scan.
# Use session dates rather than calendar midnight or a fixed rolling-period cache.
_INDEX_SYMBOLS = ("^NSEI", "^NSEBANK", "^CNXIT", "^CNXPHARMA")
_IST = "Asia/Kolkata"


def _close_record(close, target):
    """Return the newest valid completed daily close and its real session date."""
    if close is None or close.empty:
        return None
    close = pd.to_numeric(close, errors="coerce").dropna()
    idx = pd.DatetimeIndex(pd.to_datetime(close.index, errors="coerce"))
    # Yahoo daily date-only rows are exchange-local dates; Angel timestamps
    # are timezone-aware UTC. Normalize both to the actual IST session date.
    idx = idx.tz_localize(_IST) if idx.tz is None else idx.tz_convert(_IST)
    close.index = idx.normalize()
    close = close[~close.index.isna()]
    close = close[(close.index <= target.normalize()) & close.map(lambda x: math.isfinite(x) and x > 0)]
    close = close[~close.index.duplicated(keep="last")].sort_index()
    if close.empty:
        return None
    price = float(close.iloc[-1])
    prev = float(close.iloc[-2]) if len(close) > 1 else None
    return (price, (price / prev - 1) * 100 if prev else None, close.index[-1].date().isoformat())


def _overview_target(now):
    import scanner_engine
    return scanner_engine.expected_completed_end("1d", now)


@st.cache_resource(show_spinner=False)
def _overview_state():
    import threading
    return {"lock": threading.RLock(), "records": {}, "attempts": {}, "phase": None}


def _fetch_overview_closes(symbols, target):
    import logging
    import scanner_engine
    log = logging.getLogger("imt.overview")
    result = {}
    symbols = list(symbols)
    expected = target.date().isoformat()
    try:
        import angel_data
        if angel_data.is_enabled():
            frames = angel_data.fetch_many(symbols, "1d", "1mo")
            for ticker in symbols:
                frame = frames.get(ticker)
                if frame is None or frame.empty or "Close" not in frame:
                    continue
                record = _close_record(frame["Close"], target)
                if record:
                    result[ticker] = record
    except Exception as exc:
        log.warning("Overview Angel lookup: %s", type(exc).__name__)
    missing = [t for t in symbols if t not in result or result[t][2] != expected]
    if missing:
        try:
            import yfinance as yf
            with scanner_engine.YAHOO_LOCK:
                data = yf.download(missing, start=(target - pd.Timedelta(days=30)).date().isoformat(),
                                   end=(target + pd.Timedelta(days=1)).date().isoformat(),
                                   interval="1d", auto_adjust=False, progress=False,
                                   group_by="column", threads=min(4, len(missing)), timeout=10)
            for ticker in missing:
                try:
                    if isinstance(data.columns, pd.MultiIndex):
                        close = data["Close"][ticker]
                    elif len(missing) == 1:
                        close = data["Close"]
                    else:
                        continue
                    record = _close_record(close, target)
                    if record and (ticker not in result or record[2] >= result[ticker][2]):
                        result[ticker] = record
                except Exception as exc:
                    log.warning("Overview Yahoo %s: %s", ticker, type(exc).__name__)
        except Exception as exc:
            log.warning("Overview Yahoo download: %s", type(exc).__name__)
    log.info("Market overview target=%s dates=%s", expected,
             {t: result[t][2] if t in result else "missing" for t in symbols})
    return result


def _closing_prices(now=None):
    import time
    now = pd.Timestamp.now(tz=_IST) if now is None else pd.Timestamp(now)
    now = now.tz_localize(_IST) if now.tzinfo is None else now.tz_convert(_IST)
    target = _overview_target(now)
    expected = target.date().isoformat()
    # Refresh once again after the final closing-price publication window.
    phase = (expected, now >= target.normalize() + pd.Timedelta(hours=15, minutes=45))
    state = _overview_state()
    with state["lock"]:
        if state["phase"] != phase:
            state["phase"] = phase
            state["attempts"].clear()
        tick = time.monotonic()
        pending = [t for t in _INDEX_SYMBOLS if tick >= state["attempts"].get(t, 0)]
        if pending:
            fetched = _fetch_overview_closes(pending, target)
            for ticker in pending:
                record = fetched.get(ticker)
                previous = state["records"].get(ticker)
                # A provider outage must never overwrite a more recent close.
                if record and (previous is None or record[2] >= previous[2]):
                    state["records"][ticker] = record
                latest = state["records"].get(ticker)
                # Recheck missing/stale responses sooner; verified dates use the
                # original 15-minute refresh interval. Shared across all sessions.
                state["attempts"][ticker] = time.monotonic() + (900 if latest and latest[2] == expected else 120)
        return {t: r for t, r in state["records"].items() if r[2] <= expected}


def _live_index_change(price, quote_prev, closing_record, expected):
    """Live percentage change; never substitute an older daily close."""
    def positive(value):
        try:
            number = float(value)
            return number if math.isfinite(number) and number > 0 else None
        except (TypeError, ValueError, OverflowError):
            return None

    price = positive(price)
    prev = positive(quote_prev)
    if prev is None and closing_record and closing_record[2] == expected:
        prev = positive(closing_record[0])
    return (price / prev - 1) * 100 if price is not None and prev is not None else None


def render_index_cards():
    import live_feed
    symbols = {'^NSEI':'NIFTY 50','^NSEBANK':'NIFTY BANK','^CNXIT':'NIFTY IT','^CNXPHARMA':'NIFTY PHARMA'}
    st.markdown('### Market Overview')
    # Public Market Overview: no login or manual toggle required.
    def body():
        now = pd.Timestamp.now(tz=_IST)
        closing = _closing_prices(now)
        expected = _overview_target(now).date().isoformat()
        # At the closing boundary switch to verified daily prices, not the
        # last WebSocket tick (which may differ from the official close).
        market_open = (live_feed.is_market_open(now) and
                       now < now.normalize() + pd.Timedelta(hours=15, minutes=30))
        if market_open:
            try:
                live_feed.subscribe(symbols)
            except Exception:
                st.caption("Live feed temporarily unavailable. Showing available prices.")
        cards = []
        for ticker, name in symbols.items():
            try:
                q = (live_feed.get_quote(ticker) or {}) if market_open else {}
            except Exception:
                q = {}
            status = live_feed.index_quote_status(q)
            price, change, date_key = closing.get(ticker, (None, None, None))
            stamp = pd.Timestamp(date_key).strftime('%d %b %Y') if date_key else 'Data unavailable'
            if date_key == expected:
                label = 'Previous closing price' if market_open else 'Closing price'
            elif date_key:
                label = 'Earlier closing price · latest close pending'
            else:
                label = 'Closing price unavailable'
            if market_open and status == 'LIVE' and q.get('ltp') and q.get('ex_ts'):
                price = q['ltp']
                # If the live feed omits the reference close, use only the
                # verified previous completed session's cached daily close.
                change = _live_index_change(price, q.get('prev_close'),
                                            closing.get(ticker), expected)
                stamp = pd.Timestamp(q['ex_ts'],unit='s',tz='UTC').tz_convert('Asia/Kolkata').strftime('%d %b %H:%M:%S IST')
                label = 'LIVE · exchange quote time'
            value = f'{price:,.2f}' if price is not None and math.isfinite(price) else '—'
            delta = f'{change:+.2f}%' if change is not None else 'Change unavailable'
            dark = st.session_state.get('imt_dark', True)
            color = ('#34d6a3' if dark else '#047857') if change is not None and change>=0 else ('#fb7185' if dark else '#b91c1c') if change is not None else 'inherit'
            cards.append(f'<div class="imt-index"><div class="imt-index-name">{name}</div><div class="imt-index-value">{value}</div><div style="color:{color}">{delta}</div><div class="imt-index-meta">{label} · {html.escape(stamp)}</div></div>')
        st.markdown('<div class="imt-indices">'+''.join(cards)+'</div>',unsafe_allow_html=True)
    # Keep refreshing so market open/close transitions happen automatically.
    st.fragment(run_every=1.0)(body)()
