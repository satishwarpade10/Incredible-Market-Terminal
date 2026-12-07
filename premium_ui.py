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
    </style>''',unsafe_allow_html=True)


def _completed_close(data, ticker):
    """Read daily closes from one provider; never mix prices across providers."""
    if data is None or data.empty:
        return None
    try:
        close = data["Close"]
        if isinstance(close, pd.DataFrame):
            close = close[ticker] if ticker in close.columns else None
        if close is None or not isinstance(close, pd.Series):
            return None
        close = pd.to_numeric(close, errors="coerce").dropna().sort_index()
        close = close[~close.index.duplicated(keep="last")]
        close = close[close.map(lambda x: math.isfinite(x) and x > 0)]
        now = pd.Timestamp.now(tz="Asia/Kolkata")
        dates = [pd.Timestamp(d).tz_convert("Asia/Kolkata").date() if pd.Timestamp(d).tzinfo is not None else pd.Timestamp(d).date() for d in close.index]
        close = close[[d < now.date() or (d == now.date() and now.hour * 60 + now.minute >= 930) for d in dates]]
        if close.empty:
            return None
        stamp = pd.Timestamp(close.index[-1])
        if stamp.tzinfo is not None:
            stamp = stamp.tz_convert("Asia/Kolkata")
        price = float(close.iloc[-1])
        change = (price / float(close.iloc[-2]) - 1) * 100 if len(close) > 1 else None
        return price, change, stamp.strftime("%d %b %Y")
    except Exception:
        return None


@st.cache_data(ttl=300, max_entries=2, show_spinner=False)
def _closing_prices():
    import angel_data
    symbols = ["^NSEI", "^NSEBANK", "^CNXIT", "^CNXPHARMA"]
    result = {}
    for ticker in symbols:
        data = angel_data.fetch_ohlcv(ticker, "1d", "1mo")
        quote = _completed_close(data, ticker)
        if quote is not None:
            result[ticker] = quote
    return result

def render_index_cards():
    import live_feed
    symbols = {'^NSEI':'NIFTY 50','^NSEBANK':'NIFTY BANK','^CNXIT':'NIFTY IT','^CNXPHARMA':'NIFTY PHARMA'}
    st.markdown('### Market Overview')
    enabled = st.toggle('Live index updates', value=False, key='imt_index_live')
    if enabled and not st.session_state.get('imt_firebase_auth'):
        st.caption('Sign in to enable live index updates. Closing prices remain available.')
        enabled = False
    def body():
        closing = _closing_prices()
        market_open = live_feed.is_market_open()
        if enabled and market_open:
            try:
                live_feed.subscribe(symbols)
            except Exception:
                st.caption("Live feed temporarily unavailable. Showing available prices.")
        cards = []
        for ticker, name in symbols.items():
            try:
                q = (live_feed.get_quote(ticker) or {}) if enabled and market_open else {}
            except Exception:
                q = {}
            status = live_feed.index_quote_status(q)
            price, change, stamp = closing.get(ticker, (None, None, 'Data unavailable'))
            label = 'Last session close'
            if status == 'LIVE' and q.get('ltp') and q.get('ex_ts'):
                price = q['ltp']; prev = q.get('prev_close')
                change = (price/prev-1)*100 if prev else None
                stamp = pd.Timestamp(q['ex_ts'],unit='s',tz='UTC').tz_convert('Asia/Kolkata').strftime('%d %b %H:%M:%S IST')
                label = 'LIVE · exchange quote time'
            value = f'{price:,.2f}' if price is not None and math.isfinite(price) else '—'
            delta = f'{change:+.2f}%' if change is not None else 'Change unavailable'
            dark = st.session_state.get('imt_dark', True)
            color = ('#34d6a3' if dark else '#047857') if change is not None and change>=0 else ('#fb7185' if dark else '#b91c1c') if change is not None else 'inherit'
            cards.append(f'<div class="imt-index"><div class="imt-index-name">{name}</div><div class="imt-index-value">{value}</div><div style="color:{color}">{delta}</div><div class="imt-index-meta">{label} · {html.escape(stamp)}</div></div>')
        st.markdown('<div class="imt-indices">'+''.join(cards)+'</div>',unsafe_allow_html=True)
    st.fragment(run_every=1.0 if enabled else None)(body)()
