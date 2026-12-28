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


INDEX_DISPLAY_NAMES = {
    "^NSEI": "NIFTY 50",
    "^NSEBANK": "NIFTY BANK",
    "^CNXIT": "NIFTY IT",
    "^CNXPHARMA": "NIFTY PHARMA",
    "^CNXFIN": "NIFTY FINANCIAL SERVICES",
    "^CNXFMCG": "NIFTY FMCG",
    "^CNXMIDCP": "NIFTY MIDCAP SELECT",
    "^CNXAUTO": "NIFTY AUTO",
    "^CNXMETAL": "NIFTY METAL",
}

def _symbol(v):
    s=str(v).strip()
    if not SYMBOL.fullmatch(s) or s.lower() in ('none','nan','unavailable'):return 'Unavailable'
    # Display labels only: feed symbols and scanner keys remain unchanged.
    return INDEX_DISPLAY_NAMES.get(s, s[:-3] if s.endswith('.NS') else s)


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
                    if r.get('ForwardHorizonStatus')=='Insufficient session time':obs='Review only · time window too short'
                    elif _number(r.get('WatchOnly'))==1:obs='Watching'
                    elif _number(r.get('AccelerationPriority')) in (2,3):obs='Momentum observed'
                out.append((rank,*values,obs))
    v=pd.DataFrame(out,columns=columns);v.attrs={};return v


def project_closed_cash_ranking(df, target, *, with_market_data=False):
    """Separate as-of cash research, never premium-confirmed or a live signal."""
    columns = list(PUBLIC_COLUMNS) if with_market_data else ['Rank', 'Stock']
    if df is None or df.empty or target is None:
        return pd.DataFrame(columns=columns)
    try:
        target = pd.Timestamp(target)
        if target.tzinfo is None or pd.Timestamp(df.attrs.get('imt_scheduler_boundary')) != target:
            return pd.DataFrame(columns=columns)
        stamp = target.tz_convert('Asia/Kolkata').strftime('%d-%b-%Y %H:%M IST')
    except (TypeError, ValueError, OverflowError):
        return pd.DataFrame(columns=columns)
    view = project_shortlist(df)
    view = view.loc[(view['Data status'] == 'Latest available') & (view['Candle end (IST)'] == stamp) &
                    view['Close (₹)'].notna() & (view['Stock'] != 'Unavailable')].drop_duplicates('Stock')
    if with_market_data:
        out = view.loc[:, list(PUBLIC_COLUMNS)].copy().reset_index(drop=True)
        out['Rank'] = range(1, len(out)+1)
        out['Observation'] = ''
        out.attrs = {}
        return out
    rows = []
    for _, row in view.iterrows():
        move = _number(row['Candle move (%)'])
        marker = '🟢 ' if move is not None and move > 0 else ('🔴 ' if move is not None and move < 0 else '')
        rows.append((len(rows)+1, marker+row['Stock']))
    return pd.DataFrame(rows, columns=columns)



def project_premium_stock_cards(ranked, cash, target):
    """Keep the premium rank fixed; show only same-boundary underlying market fields.

    Older cached cash results may lack CandleOpen; never infer the move, substitute
    a premium move, or remove a confirmed ranked stock because a display field is missing.
    """
    if ranked is None or ranked.empty:
        return pd.DataFrame(columns=PUBLIC_COLUMNS)
    stamp = 'Unavailable'
    verified = {}
    try:
        target = pd.Timestamp(target)
        if target.tzinfo is not None and not pd.isna(target):
            stamp = target.tz_convert('Asia/Kolkata').strftime('%d-%b-%Y %H:%M IST')
            if (cash is not None and not cash.empty and
                    pd.Timestamp(cash.attrs.get('imt_scheduler_boundary')) == target and
                    {'Symbol', 'Close', 'Session'} <= set(cash.columns)):
                day = str(target.tz_convert('Asia/Kolkata').date())
                exact = cash.loc[cash['Session'].astype(str).eq(day)]
                for _, r in exact.iterrows():
                    sym = _symbol(r['Symbol'])
                    if sym == 'Unavailable' or sym in verified:
                        verified[sym] = None
                    else:
                        verified[sym] = r
    except (TypeError, ValueError, OverflowError):
        verified = {}
    out = []
    for _, rankrow in ranked.iterrows():
        rank, sym = _number(rankrow.get('Rank')), _symbol(rankrow.get('Stock'))
        if rank is None or rank < 1 or not rank.is_integer() or sym == 'Unavailable':
            continue
        r = verified.get(sym)
        cl = _number(r.get('Close')) if r is not None else None
        op = _number(r.get('CandleOpen')) if r is not None else None
        cl = cl if cl is not None and cl > 0 else None
        pts = cl-op if cl is not None and op is not None and op > 0 else None
        pct = pts/op*100 if pts is not None else None
        out.append((int(rank), sym, cl, pct, pts, stamp if cl is not None else 'Unavailable',
                    'Latest available' if cl is not None else 'Unavailable', ''))
    return pd.DataFrame(out, columns=PUBLIC_COLUMNS)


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

# Option observations are projected independently from the underlying shortlist.
# Never expose research score, private rules, raw OI/volume, depth or order instructions.
OPTION_COLUMNS=("Rank","Stock","Observed direction","Stage","Contract","Expiry","Strike (₹)",
                "Last premium (₹)","Midpoint change (%)","Observed at (IST)","Confirmed at (IST)",
                "Quote time (IST)","Elapsed (sec)","Review at (IST)")
_OPTION_REVIEW={
    "Cash Milestone reached":"Cash milestone review",
    "Cash Momentum weakened":"Cash momentum weakened",
    "Cash Momentum stalled":"Cash momentum stalled",
    "Cash Liquidity weakened":"Cash liquidity weakened",
    "Cash Data interrupted":"Data interrupted",
    "Cash Window ended":"Window ended",
    "30-minute window ended":"Window ended",
    "Cash observation ended":"Cash observation ended",
    "Option liquidity review":"Option liquidity weakened",
    "Option quote interrupted":"Data interrupted",
    "Premium weakening review":"Premium weakening",
    "Data interrupted":"Data interrupted",
}


def project_option_windows(option_rows,cash_rows,tickers,now):
    """Only verified actual option observations; no entry/target, scores or private criteria.

    Match the exact cash observation (symbol and detection time); no ranking an
    old contract against a new cash move. Fresh rankings are observation
    heuristics, not predicted returns. Ended rows are short-lived review notices.
    """
    from datetime import datetime, date, time
    from zoneinfo import ZoneInfo
    tz=ZoneInfo("Asia/Kolkata")
    try: today=datetime.fromtimestamp(now,tz).date()
    except (ValueError,TypeError,OverflowError,OSError):return pd.DataFrame(columns=OPTION_COLUMNS)
    allowed=set(tickers)
    def stamp(v):
        try:
            if not isinstance(v,str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d",v):return None
            return datetime.combine(today,time.fromisoformat(v),tz).timestamp()
        except (TypeError,ValueError,OverflowError):return None
    def elapsed(t):
        return now-t if t is not None else float("inf")
    cash={(r.get("Ticker"),r.get("Observed at")):r for r in cash_rows if r.get("Ticker") in allowed}
    items=[]
    seen=set()
    for r in option_rows:
        ticker=r.get("Stock")
        name=_symbol(ticker)
        contract=r.get("Contract")
        if ticker not in allowed or name=="Unavailable" or not isinstance(contract,str) or not re.fullmatch(r"[A-Z0-9&_.-]{4,80}(?:CE|PE)",contract) or not contract.startswith(name):continue
        direction="Rising" if contract.endswith("CE") else "Falling"
        detected=stamp(r.get("Cash detected (IST)")); confirmed=stamp(r.get("Confirmed (IST)"))
        key=(ticker,detected)
        if key in seen or detected is None or confirmed is None or not detected<=confirmed<=now or confirmed-detected>=300:continue
        age=elapsed(detected)
        strike=_number(r.get("Strike"))
        try: expiry=date.fromisoformat(str(r.get("Expiry")))
        except (ValueError,TypeError):continue
        if not strike or strike<=0 or expiry<=today:continue
        c=cash.get((ticker,r.get("Cash detected (IST)")))
        ended=r.get("Ended") is True
        review=None
        if ended:
            review=stamp(r.get("Alert at (IST)"))
            stage=_OPTION_REVIEW.get(r.get("Status"))
            if not stage or review is None or not confirmed<=review<=now or elapsed(review)>300:continue
            # Ended reviews never advertise stale option prices as executable.
            premium=change=None; quote_label=None; score=0
            age=min(1800,max(0,review-detected))
        else:
            if c is None or c.get("Direction")!=direction or c.get("Stage") not in ("Fresh","Tracking","20-minute review"):continue
            if r.get("Status") not in ("Premium confirmed (research)","Tracking premium","20-minute review"):continue
            if not 0<=age<1800 or not 0<=elapsed(stamp(c.get("Last trade")))<=15:continue
            qt=stamp(r.get("Quote time (IST)"));tr=stamp(r.get("Option trade time (IST)"))
            premium=_number(r.get("Last premium"));change=_number(r.get("Midpoint vs confirmation (%)"))
            bid=_number(r.get("Last bid"));ask=_number(r.get("Last ask"))
            if not 0<=elapsed(qt)<=15 or not 0<=elapsed(tr)<=15 or tr>qt:continue
            if not premium or premium<=0 or change is None or not bid or not ask or not 0<bid<=ask:continue
            if (ask-bid)/((ask+bid)/2)*100>3.0:continue
            stage="20-minute review" if age>=1200 or c.get("Stage")=="20-minute review" else ("Fresh" if c.get("Stage")=="Fresh" and age<300 else "Tracking")
            if stage=="20-minute review":review=detected+1200
            quote_label=r.get("Quote time (IST)")
            # Compare priority only on the same fixed observation; the option
            # premium confirmation score is weighted, not a win probability.
            base=_number(c.get("Shadow context score"))
            if base is None:base=_number(c.get("Score"))
            opt=_number(r.get("Research score"))
            if base is None or opt is None:continue
            score=base+2*opt
        seen.add(key)
        items.append((stage,score,age,name,(None,name,direction,stage,contract,str(expiry),strike,
            premium,change,r.get("Cash detected (IST)"),r.get("Confirmed (IST)"),quote_label,
            int(age),datetime.fromtimestamp(review,tz).strftime("%H:%M:%S") if review is not None else None)))
    order={"Fresh":0,"Tracking":1,"20-minute review":2}
    items.sort(key=lambda x:(order.get(x[0],3),-x[1] if x[0]=="Fresh" else 0,x[2],x[3]))
    result=[];rank=0
    for stage,_,_,_,row in items:
        if stage=="Fresh":rank+=1;row=(rank,*row[1:])
        result.append(row)
    return pd.DataFrame(result,columns=OPTION_COLUMNS)


def option_cards_html(view,*,dark=False):
    """Mobile-first option observation cards; completed reviews omit old prices."""
    bg='#152d32' if dark else '#ffffff'; ink='#e9f7f4' if dark else '#16323b'
    muted='#a8c4c3' if dark else '#57717a'; border='#34575b' if dark else '#dce8e8'
    up='#73e6b1' if dark else '#087e51'; down='#ff9d9d' if dark else '#b52c38'
    esc=lambda x:html.escape(str(x),quote=True)
    css=f'''<style>.imt-option-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:10px;margin-bottom:12px}}
.imt-option-card{{padding:12px 15px;background:{bg};border:1px solid {border};border-radius:12px;color:{ink};min-width:0}}
.imt-option-line{{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap}}
.imt-option-name{{font-size:1.02rem;font-weight:750;overflow-wrap:anywhere}}
.imt-option-sub{{font-size:.76rem;color:{muted};line-height:1.5;overflow-wrap:anywhere}}
.imt-option-value{{font-size:1.23rem;font-weight:740;font-variant-numeric:tabular-nums}}
.imt-option-footer{{border-top:1px solid {border};margin-top:8px;padding-top:7px}}
@media(max-width:520px){{.imt-option-grid{{grid-template-columns:1fr}}}}</style>'''
    cards=[]
    for _,r in view.iterrows():
        rank=_number(r.get("Rank"));name=(f"#{int(rank)} · " if rank else "")+str(r["Stock"])
        direction=r["Observed direction"];color=up if direction=="Rising" else down
        stage=r["Stage"];premium=_number(r.get("Last premium (₹)"));delta=_number(r.get("Midpoint change (%)"))
        values=""
        if premium is not None and delta is not None:
            delta_color=up if delta>0 else down if delta<0 else muted
            values=f'<div class="imt-option-line" style="margin:8px 0"><div><div class="imt-option-sub">Last traded premium</div><div class="imt-option-value">₹{premium:,.2f}</div></div><div><div class="imt-option-sub">Midpoint since confirmation</div><div class="imt-option-value" style="color:{delta_color}">{delta:+.2f}%</div></div></div>'
        age=int(r["Elapsed (sec)"]);review=r.get("Review at (IST)")
        footer=(f"Review {esc(review)} IST" if isinstance(review,str) else f"Elapsed {age//60}m {age%60:02d}s")
        if isinstance(r.get("Quote time (IST)"),str):footer+=f' · Quote {esc(r["Quote time (IST)"])} IST'
        cards.append(f'<article class="imt-option-card"><div class="imt-option-line"><span class="imt-option-name">{esc(name)}</span><strong style="color:{color}">{esc(direction)} · {esc(stage)}</strong></div><div class="imt-option-sub">{esc(r["Contract"])} · Expiry {esc(r["Expiry"])}</div>{values}<div class="imt-option-sub">Observed {esc(r["Observed at (IST)"])} · Confirmed {esc(r["Confirmed at (IST)"])} IST</div><div class="imt-option-sub imt-option-footer">{footer}</div></article>')
    return css+'<div class="imt-option-grid">'+''.join(cards)+'</div>'


MARKET_RANK_COLUMNS=("Rank","Stock","Close (₹)","Candle move (%)","Candle move (pts)","Candle end (IST)","Data status")
def project_market_ranking(frame,*,boundary,latest=True):
    """Descriptive rank of ALL available securities by absolute completed-candle move.
    Do not use model-selected rows, strategy scores, or mix candle timestamps.
    """
    try:
        b=pd.Timestamp(boundary)
        if b.tzinfo is None:raise ValueError("naive boundary")
        expected=b.tz_convert("Asia/Kolkata").strftime("%d-%b-%Y %H:%M IST")
    except (ValueError,TypeError,OverflowError,AttributeError):
        return pd.DataFrame(columns=MARKET_RANK_COLUMNS)
    rows=[];seen=set()
    if frame is not None:
        for _,r in frame.iterrows():
            sym=_symbol(r.get("Symbol"))
            if sym=="Unavailable" or sym in seen or r.get("Data status")!="Latest completed candle" or _time(r.get("Candle end (IST)"))!=expected:continue
            op=_number(r.get("Open"));cl=_number(r.get("Close"))
            if not op or not cl or op<=0 or cl<=0:continue
            pct=(cl/op-1)*100
            if not math.isfinite(pct):continue
            seen.add(sym)
            rows.append((sym,cl,pct,cl-op,expected,"Latest available" if latest else "Delayed / older data"))
    rows.sort(key=lambda r:(-abs(r[2]),r[0]))
    return pd.DataFrame([(n,*r[:2],round(r[2],4),round(r[3],2),*r[4:]) for n,r in enumerate(rows,1)],columns=MARKET_RANK_COLUMNS)
