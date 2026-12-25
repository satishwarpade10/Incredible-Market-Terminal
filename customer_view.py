"""Strict customer display allowlist. Internal scan rows stay on server.
Only observed market values reach cards, table, and CSV; never engine criteria.
"""
from __future__ import annotations
import html
import math
import re
import pandas as pd

PUBLIC_COLUMNS = ('Rank', 'Stock', 'Close (₹)', 'Candle move (%)', 'Candle move (pts)', 'Candle end (IST)', 'Data status', 'Observation')
MOVE = re.compile(r'^([+-]?\d+(?:\.\d+)?)\s*\(([+-]?\d+(?:\.\d+)?)%\)$')
SYMBOL = re.compile(r'^[A-Za-z0-9^][A-Za-z0-9.^& _-]{0,79}$')


def _number(v):
    try:
        x=float(v)
        return x if math.isfinite(x) else None
    except (TypeError,ValueError):return None


def _symbol(v):
    s=str(v).strip()
    if not SYMBOL.fullmatch(s) or s.lower() in ('none','nan','unavailable'):return 'Unavailable'
    return s[:-3] if s.endswith('.NS') else s


def _time(v):
    # Accept only the existing verified IST candle metadata, not arbitrary model text.
    try:
        dt=pd.to_datetime(v,format='%d-%b-%Y %H:%M IST',errors='raise')
        if pd.isna(dt):return 'Unavailable'
        return dt.strftime('%d-%b-%Y %H:%M IST')
    except (TypeError,ValueError,OverflowError):return 'Unavailable'


def _status(v):
    if str(v) in ('LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)','Latest completed candle'):return 'Latest available'
    if str(v) in ('DELAYED/STALE','Older candle (stale)'):return 'Delayed / older data'
    return 'Unavailable'


def project_shortlist(df,*,snapshot=False):
    """Preserve rank order, exclude all ranking/strategy, internal metadata and trade plans.
    Index snapshot price describes the daily close; selected candle move/time may differ.
    """
    price_label='Daily close (₹)' if snapshot else 'Close (₹)'
    columns=('Stock',price_label,'Candle move (%)','Candle move (pts)','Candle end (IST)','Data status') if snapshot else PUBLIC_COLUMNS
    out=[]
    if df is not None:
        for rank,(_,r) in enumerate(df.iterrows(),1):
            status=_status(r.get('MarketDataStatus'))
            stamp=_time(r.get('SignalCandleTimeIST'))
            if stamp=='Unavailable':status='Unavailable'
            p=_number(r.get('Close'))
            p=p if p is not None and p>0 else None
            match=MOVE.fullmatch(str(r.get('PreviousCandleMove','')).strip())
            points,pct=(_number(match[1]),_number(match[2])) if match and status!='Unavailable' else (None,None)
            price_stamp=r.get('DailyDataAsOfIST' if snapshot else 'DataAsOfIST','')
            if '(forming)' in str(price_stamp).lower() or (status=='Unavailable' and not snapshot):p=None
            values=(_symbol(r.get('Index Name',r.get('Ticker'))),p,pct,points,stamp,status)
            if snapshot:
                out.append(values)
            else:
                # Neutral result state only; never disclose the condition, score or trade direction.
                obs=''
                if status=='Latest available':
                    if _number(r.get('WatchOnly'))==1:obs='Watching'
                    elif _number(r.get('AccelerationPriority')) in (2,3):obs='Momentum observed'
                out.append((rank,*values,obs))
    v=pd.DataFrame(out,columns=columns);v.attrs={};return v


def project_objective(df):
    """User-selected market data, no strategy-supplied symbols or criteria."""
    out=[]
    if df is not None:
        for _,r in df.iterrows():
            status=_status(r.get('Data status'));stamp=_time(r.get('Candle end (IST)'))
            if stamp=='Unavailable':status='Unavailable'
            p=_number(r.get('Close'));p=p if p is not None and p>0 and status!='Unavailable' else None
            ch=_number(r.get('Change (%)')) if status!='Unavailable' else None
            out.append((_symbol(r.get('Symbol')),p,ch,stamp,status))
    return pd.DataFrame(out,columns=['Stock','Close (₹)','Close change (%)','Candle end (IST)','Data status'])


def project_historical(df):
    """Historical categorical observation without proprietary tiers, setup names or features."""
    out=[]
    if df is not None:
        for _,r in df.iterrows():
            c=str(r.get('Classification'));c=c if c in ('Pattern detected','No detected pattern','Data unavailable') else 'Data unavailable'
            close=_number(r.get('Historical close'))
            close=close if close is not None and close>0 and c!='Data unavailable' else None
            try:
                stamp=pd.Timestamp(r.get('Candle end (IST)'))
                stamp=stamp.tz_convert('Asia/Kolkata').strftime('%d-%b-%Y %H:%M IST') if stamp.tzinfo is not None else 'Unavailable'
            except (ValueError,TypeError,AttributeError):stamp='Unavailable'
            out.append((_symbol(r.get('Symbol')),close,stamp,c))
    return pd.DataFrame(out,columns=['Stock','Historical close (₹)','Candle end (IST)','Observation'])


def cards_html(view,*,dark=False):
    """Responsive, accessible cards. DOM contains only projected market fields."""
    bg='#152d32' if dark else '#ffffff'; ink='#e9f7f4' if dark else '#16323b'
    muted='#a8c4c3' if dark else '#57717a'; border='#34575b' if dark else '#dce8e8'
    up='#73e6b1' if dark else '#087e51'; down='#ff9d9d' if dark else '#b52c38'
    css=f'''<style>.imt-customer-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:12px;margin:0 0 12px}}
.imt-customer-stock{{background:{bg};border:1px solid {border};border-radius:14px;padding:14px 16px;color:{ink};min-width:0}}
.imt-customer-head{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}}
.imt-customer-symbol{{font-size:1rem;font-weight:750;overflow-wrap:anywhere;line-height:1.3}}
.imt-customer-status{{font-size:.72rem;color:{muted};white-space:normal}}
.imt-customer-value{{font-size:1.22rem;font-weight:740;letter-spacing:-.02em;font-variant-numeric:tabular-nums}}
.imt-customer-label{{font-size:.72rem;color:{muted};line-height:1.25}}
.imt-customer-values{{display:flex;justify-content:space-between;align-items:flex-end;gap:10px;margin:12px 0 7px;flex-wrap:wrap}}
.imt-customer-move{{font-size:1rem;font-weight:700;font-variant-numeric:tabular-nums}}
.imt-customer-time{{font-size:.72rem;color:{muted};border-top:1px solid {border};padding-top:8px;overflow-wrap:anywhere}}
@media(max-width:520px){{.imt-customer-grid{{grid-template-columns:1fr;gap:9px}}.imt-customer-stock{{padding:11px 13px}}}}</style>'''
    cards=[]; esc=lambda t:html.escape(str(t),quote=True)
    for _,r in view.iterrows():
        name=_symbol(r.get('Stock'));rank=_number(r.get('Rank'))
        rank_text=f'#{int(rank)} · ' if rank is not None and rank>=1 and rank.is_integer() else ''
        obs=str(r.get('Observation',''))
        obs_text=f' · {obs}' if obs in ('Watching','Momentum observed') else ''
        price_key='Daily close (₹)' if 'Daily close (₹)' in view else 'Close (₹)'
        p=_number(r.get(price_key));price=f'₹{p:,.2f}' if p is not None else '—'
        change_key='Candle move (%)' if 'Candle move (%)' in view else 'Close change (%)'
        pct=_number(r.get(change_key));points=_number(r.get('Candle move (pts)'))
        color=up if pct is not None and pct>0 else down if pct is not None and pct<0 else muted
        delta=(f'{"▲" if pct>0 else "▼" if pct<0 else ""} {pct:+.2f}%' if pct is not None else '—')
        point_text=f' · {points:+.2f} pts' if points is not None else ''
        status=str(r.get('Data status','Unavailable'))
        if status not in ('Latest available','Delayed / older data','Unavailable'):status='Unavailable'
        price_label='Daily close' if price_key.startswith('Daily') else 'Candle close'
        change_label='Candle move' if change_key.startswith('Candle') else 'Close change'
        stamp=_time(r.get('Candle end (IST)'))
        cards.append(f'<article class="imt-customer-stock"><div class="imt-customer-head"><span class="imt-customer-symbol">{esc(rank_text+name)}</span><span class="imt-customer-status">{esc(status+obs_text)}</span></div><div class="imt-customer-values"><div><div class="imt-customer-label">{price_label}</div><div class="imt-customer-value">{esc(price)}</div></div><div><div class="imt-customer-label">{change_label}</div><div class="imt-customer-move" style="color:{color}">{esc(delta)}</div><div class="imt-customer-label">{esc(point_text.lstrip(" ·"))}</div></div></div><div class="imt-customer-time">Candle: {esc(stamp)}</div></article>')
    return css+'<div class="imt-customer-grid">'+''.join(cards)+'</div>'

WINDOW_STAGES=("Fresh","Tracking","20-minute review","Momentum weakened","Liquidity weakened","Data interrupted","Window ended","Milestone reached","Momentum stalled")
WINDOW_COLUMNS=("Rank","Stock","Observed direction","Stage","Observed at (IST)","Age (sec)",
                "Reference cash (₹)","Last cash (₹)","Cash move (%)","Last trade (IST)","Alert at (IST)")

def project_momentum_windows(rows):
    """Never send model score, trigger, spread, research outcomes or private reasons."""
    result=[]
    rank=0
    def clock(v):
        x=str(v)
        return x if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d",x) else "Unavailable"
    for r in rows:
        sym=_symbol(r.get("Ticker"))
        stage=str(r.get("Stage"))
        direction=str(r.get("Direction"))
        if sym=="Unavailable" or stage not in WINDOW_STAGES or direction not in ("Rising","Falling"):continue
        age=_number(r.get("Age (sec)"))
        if age is None or not 0<=age<=1800:continue
        ref=_number(r.get("Reference cash (₹)")); last=_number(r.get("Last cash (₹)"))
        start=clock(r.get("Observed at")); stamp=clock(r.get("Last trade"))
        if not ref or ref<=0 or not last or last<=0 or start=="Unavailable" or stamp=="Unavailable":continue
        if stage=="Fresh":
            rank+=1
            ordinal=rank
        else:ordinal=None
        # recompute actual signed market change instead of trusting a model field
        result.append((ordinal,sym,direction,stage,start,int(age),ref,last,round((last/ref-1)*100,3),stamp,clock(r.get("Alert at"))))
    return pd.DataFrame(result,columns=WINDOW_COLUMNS)

def momentum_cards_html(view,*,dark=False):
    bg='#152d32' if dark else '#ffffff'; ink='#e9f7f4' if dark else '#16323b'
    muted='#a8c4c3' if dark else '#57717a'; border='#34575b' if dark else '#dce8e8'
    up='#73e6b1' if dark else '#087e51'; down='#ff9d9d' if dark else '#b52c38'
    esc=lambda x:html.escape(str(x),quote=True)
    css=f'''<style>.imt-window-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,255px),1fr));gap:10px;margin-bottom:12px}}
.imt-window-card{{padding:12px 15px;background:{bg};border:1px solid {border};border-radius:12px;color:{ink};min-width:0}}
.imt-window-row{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}}
.imt-window-name{{font-size:1.02rem;font-weight:750;overflow-wrap:anywhere}}
.imt-window-detail{{font-size:.75rem;color:{muted};line-height:1.5}}
.imt-window-value{{font-size:1.24rem;font-weight:740;font-variant-numeric:tabular-nums}}
.imt-window-divider{{border-top:1px solid {border};margin-top:8px;padding-top:7px}}
@media(max-width:520px){{.imt-window-grid{{grid-template-columns:1fr}}}}</style>'''
    cards=[]
    for _,r in view.iterrows():
        ref=float(r["Reference cash (₹)"]);last=float(r["Last cash (₹)"]);change=float(r["Cash move (%)"])
        rank=_number(r.get("Rank"));name=(f"#{int(rank)} · " if rank else "")+str(r["Stock"])
        age=int(r["Age (sec)"]);stage=r["Stage"];direction=r["Observed direction"]
        color=up if change>0 else down if change<0 else muted
        label="Last known cash" if stage in WINDOW_STAGES[3:] else "Latest cash"
        headline=f"{direction} · {stage}"
        cards.append(f'<article class="imt-window-card"><div class="imt-window-row"><span class="imt-window-name">{esc(name)}</span><span class="imt-window-detail">{esc(headline)}</span></div><div class="imt-window-row" style="margin:8px 0"><div><div class="imt-window-detail">{label}</div><div class="imt-window-value">₹{last:,.2f}</div></div><div><div class="imt-window-detail">Since observation</div><div class="imt-window-value" style="color:{color}">{change:+.2f}%</div></div></div><div class="imt-window-detail">Reference ₹{ref:,.2f} · {esc(r["Observed at (IST)"])} IST</div><div class="imt-window-detail imt-window-divider">Elapsed {age//60}m {age%60:02d}s · Last trade {esc(r["Last trade (IST)"])} IST</div></article>')
    return css+'<div class="imt-window-grid">'+''.join(cards)+'</div>'
