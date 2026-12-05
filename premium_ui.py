"""Presentation-only helpers for Incredible Market Terminal."""
import html
import math
import pandas as pd
import streamlit as st


def apply_theme(dark=True):
    bg, panel, ink, muted, border = ('#080f1d','#111c2d','#e6edf7','#a6b5c9','#29384d') if dark else ('#f1f5f9','#ffffff','#14243a','#52647a','#dbe3ec')
    st.markdown(f'''<style>
    :root {{ --ink:{ink}; --muted:{muted}; --line:{border}; }}
    .stApp, [data-testid="stHeader"], [data-testid="stSidebar"] {{background:{bg};color:{ink};}}
    .stApp h1,.stApp h2,.stApp h3,.stApp h4,.stApp label,.tm-section {{color:{ink};}}
    .stApp [data-testid="stCaptionContainer"], .tm-subtle {{color:{muted};}}
    .block-container {{max-width:1500px;padding-top:2rem;}}
    .tm-hero {{padding:16px 20px;border-radius:14px;background:linear-gradient(110deg,#10233c,#0b4548);}}
    .tm-title {{font-size:clamp(22px,3vw,32px);}} .tm-logo img {{height:48px;}}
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
    @media(max-width:760px) {{.imt-indices {{grid-template-columns:repeat(2,minmax(0,1fr));}} .block-container {{padding-left:12px;padding-right:12px;}} .tm-brand > div:last-child {{flex-basis:100%;}} .tm-hero {{padding:14px;}}}}
    </style>''',unsafe_allow_html=True)


def render_index_cards():
    # Use the existing cloud feed, never fabricate prices or timestamps.
    try:
        import live_feed
    except ImportError:
        st.caption('Index overview unavailable: live feed module missing.')
        return
    symbols = {'^NSEI':'NIFTY 50','^NSEBANK':'NIFTY BANK','^CNXIT':'NIFTY IT','^CNXPHARMA':'NIFTY PHARMA'}
    # Opt-in avoids starting a public feed or adding subscriptions for every visitor.
    enabled = st.toggle('Live index overview', value=False, key='imt_index_live')
    if enabled:
        # Existing authenticated session only; scanner access checks remain unchanged.
        if not st.session_state.get('imt_firebase_auth'):
            st.caption('Sign in to enable the index overview.')
            enabled = False
    def body():
        cards=[]
        if enabled:
            live_feed.subscribe(symbols)
        for ticker,name in symbols.items():
            q=live_feed.get_quote(ticker) if enabled else {}
            price=q.get('ltp'); prev=q.get('prev_close'); ts=q.get('ex_ts')
            status=live_feed._quote_status(q) if enabled and hasattr(live_feed,'_quote_status') else ('UNVERIFIED' if q else 'OFF')
            value=f'{price:,.2f}' if price and math.isfinite(price) else '—'
            change=(price/prev-1)*100 if price and prev else None
            delta=f'{change:+.2f}%' if change is not None else 'Change unavailable'
            color='#10b981' if change is not None and change>=0 else '#ef4444' if change is not None else 'inherit'
            stamp=pd.Timestamp(ts,unit='s',tz='UTC').tz_convert('Asia/Kolkata').strftime('%d %b %H:%M:%S IST') if ts else 'No exchange timestamp'
            cards.append(f'<div class="imt-index"><div class="imt-index-name">{name}</div><div class="imt-index-value">{value}</div><div style="color:{color}">{delta}</div><div class="imt-index-meta">{html.escape(status)} · {html.escape(stamp)}</div></div>')
        st.markdown('<div class="imt-indices">'+''.join(cards)+'</div>',unsafe_allow_html=True)
    st.fragment(run_every=1.0 if enabled else None)(body)()
