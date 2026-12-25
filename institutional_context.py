"""Observable cash-market context, not institution identity or option execution.

No network requests. All returns are from aligned completed sampled minutes.
Book imbalance describes visible displayed quantity only, not executed order flow.
All weights are experimental; the alternative ranking remains shadow-only.
"""
from dataclasses import dataclass
from math import isfinite, ceil
from statistics import median
from collections import defaultdict


def positive(x):
    try:
        if isinstance(x, bool): return None
        v = float(x)
        return v if isfinite(v) and v > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


@dataclass(frozen=True)
class Book:
    spread: float
    imbalance: float | None = None
    bid: float | None = None
    ask: float | None = None
    bid_qty: float | None = None
    ask_qty: float | None = None


def parse_book(message, divisor=100.0):
    """Use documented raw flags (1 buy, 0 sell), not SDK array labels.

    Some SDK versions have reported reversed array labels. Legacy no-flag
    packets may supply spread only, never depth evidence. Invalid flags,
    duplicate levels or crossed/locked books cannot attest to liquidity.
    """
    try:
        groups = [message.get("best_5_buy_data") or [], message.get("best_5_sell_data") or []]
        if not all(isinstance(g, (list, tuple)) and 1 <= len(g) <= 5 for g in groups): return None
        entries = [(i, e) for i, g in enumerate(groups) for e in g]
        if not all(isinstance(e, dict) for _, e in entries): return None
        legacy = all("flag" not in e for _, e in entries)
        sides = [[], []]
        for i, e in entries:
            flag = e.get("flag")
            if not legacy and (isinstance(flag, bool) or flag not in (0, 1)): return None
            price = positive(e.get("price"))
            if price is None:
                # Exchange may pad unused levels with zero; ignore only truly empty level.
                if e.get("price") == 0 and e.get("quantity") == 0: continue
                return None
            qty = positive(e.get("quantity"))
            if not legacy and qty is None: return None
            sides[i if legacy else 1-int(flag)].append((price/divisor, qty))
        if not all(1 <= len(s) <= 5 and len({p for p, _ in s}) == len(s) for s in sides): return None
        bids = sorted(sides[0], reverse=True)
        asks = sorted(sides[1])
        b, a = bids[0][0], asks[0][0]
        if not 0 < b < a: return None
        spread = (a-b)/((a+b)/2)*100
        imb = None
        if not legacy and min(len(bids), len(asks)) >= 3:
            # Equal depth on each side; compare nearest three levels, no size claim.
            bq = sum(q for _, q in bids[:3]); aq = sum(q for _, q in asks[:3])
            imb = (bq-aq)/(bq+aq) if isfinite(bq+aq) else None
        return Book(spread, imb, b, a, None if legacy else bids[0][1], None if legacy else asks[0][1])
    except (TypeError, ValueError, AttributeError, IndexError, OverflowError, ZeroDivisionError):
        return None


def sustained_depth(samples, now):
    """At least 3 distinct actual trade timestamps spanning 5s in latest 20s."""
    fresh = {}
    for ts, value in samples:
        if 0 <= now-ts <= 20:
            fresh[ts] = value
    if len(fresh) < 3: return None, len(fresh)
    times = sorted(fresh)
    if times[-1]-times[0] < 5 or now-times[-1] > 15: return None, len(times)
    values = [fresh[t] for t in times]
    if any(v is None or not isfinite(v) or abs(v)>1 for v in values): return None, len(times)
    mid = median(values)
    if abs(mid) < .10 or sum(v*mid > 0 for v in values) < ceil(len(values)*2/3):
        return None, len(times)
    return mid, len(times)


def aligned_return(state, boundary, session_open, now):
    """5-minute trailing return, shortened only for first four opening minutes."""
    if state.last_ts is None or not 0 <= now-state.last_ts <= 15 or state.last_ts < boundary: return None
    begin = max(session_open, boundary-300)
    expected = list(range(begin, boundary, 60))
    if not expected: return None
    bars = [b for b in state.bars if begin <= b.start < boundary]
    if [b.start for b in bars] != expected: return None
    if not all(b.covered and b.n >= 3 and b.vol > 0 and b.last >= b.start+45 for b in bars): return None
    if not positive(bars[0].o) or not positive(bars[-1].c): return None
    return (bars[-1].c/bars[0].o-1)*100


class PeerContext:
    """Relative percentage-point move against available same-slot F&O peers."""
    def __init__(self, allowed, sectors, returns):
        self.returns = {t:v for t,v in returns.items() if t in allowed and isfinite(v)}
        self.allowed = set(allowed)
        self.sectors = sectors
        self.groups = defaultdict(list)
        self.group_total = defaultdict(int)
        for t in allowed:
            if (g := sectors.get(t)):
                self.group_total[g] += 1
                if t in self.returns: self.groups[g].append((t, self.returns[t]))

    def relative(self, ticker):
        own = self.returns.get(ticker)
        peers = [v for t,v in self.returns.items() if t != ticker]
        g = self.sectors.get(ticker)
        sector = [v for t,v in self.groups.get(g, []) if t != ticker]
        market_min = max(15, ceil(max(0,len(self.allowed)-1)*.25))
        sector_min = max(3, ceil(max(0,self.group_total[g]-1)*.5))
        return {
            "market_pp": own-median(peers) if own is not None and len(peers)>=market_min else None,
            "sector_pp": own-median(sector) if own is not None and len(sector)>=sector_min else None,
            "market_peers": len(peers), "sector_peers": len(sector),
        }


def context_adjustment(side, context):
    # Bounded symmetric research weights, no missing-data bonus.
    clip = lambda x, lim: max(-lim, min(lim, x))
    out = 0.0
    for k, limit in (("market_pp", 3), ("sector_pp", 3)):
        v = context.get(k)
        if v is not None: out += clip(side*v*8, limit)
    depth = context.get("depth")
    if depth is not None: out += clip(side*depth*4, 2)
    return round(out, 4)
