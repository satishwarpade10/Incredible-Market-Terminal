import contextlib
import io
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, time
from email.utils import parsedate_to_datetime
from typing import Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import requests
import streamlit as st
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)

DEFAULT_FNO_TICKERS: List[str] = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "SUNPHARMA.NS",
    "TITAN.NS", "ULTRACEMCO.NS", "BAJFINANCE.NS", "WIPRO.NS", "HCLTECH.NS",
    "ONGC.NS", "NTPC.NS", "POWERGRID.NS", "M&M.NS", "JSWSTEEL.NS",
    "TATASTEEL.NS", "ADANIENT.NS", "ADANIPORTS.NS", "COALINDIA.NS", "BPCL.NS",
    "GRASIM.NS", "TECHM.NS", "HINDALCO.NS", "CIPLA.NS", "DRREDDY.NS",
    "EICHERMOT.NS", "DIVISLAB.NS", "APOLLOHOSP.NS", "SBILIFE.NS", "HDFCLIFE.NS",
    "BAJAJFINSV.NS", "HEROMOTOCO.NS", "BRITANNIA.NS", "INDUSINDBK.NS", "LTM.NS",
    "ICICIPRULI.NS", "TRENT.NS", "BEL.NS", "HAL.NS", "IOC.NS",
    "GAIL.NS", "BANKBARODA.NS", "PNB.NS", "CANBK.NS", "FEDERALBNK.NS",
    "IDFCFIRSTB.NS", "AUBANK.NS", "CHOLAFIN.NS", "SHRIRAMFIN.NS", "MUTHOOTFIN.NS",
    "RECLTD.NS", "PFC.NS", "IRCTC.NS", "TVSMOTOR.NS", "ASHOKLEY.NS",
    "BOSCHLTD.NS", "MOTHERSON.NS", "BHARATFORG.NS", "BALKRISIND.NS", "MRF.NS",
    "ZOMATO.NS", "JIOFIN.NS", "DLF.NS", "GODREJPROP.NS", "OBEROIRLTY.NS",
    "PRESTIGE.NS", "PHNX.NS", "HAVELLS.NS", "VOLTAS.NS", "CROMPTON.NS",
    "POLYCAB.NS", "PIIND.NS", "UPL.NS", "SRF.NS", "ASTRAL.NS",
    "CUMMINSIND.NS", "SIEMENS.NS", "ABB.NS", "CGPOWER.NS", "BHEL.NS",
    "LUPIN.NS", "AUROPHARMA.NS", "BIOCON.NS", "TORNTPHARM.NS", "ALKEM.NS",
    "MAXHEALTH.NS", "FORTIS.NS", "SYNGENE.NS", "LAURUSLABS.NS", "GLENMARK.NS",
    "ABCAPITAL.NS", "MANAPPURAM.NS", "LTF.NS", "LICHSGFIN.NS", "BANDHANBNK.NS",
    "RBLBANK.NS", "CUB.NS", "INDUSTOWER.NS", "IDEA.NS", "TATACOMM.NS",
    "PERSISTENT.NS", "COFORGE.NS", "MPHASIS.NS", "KPITTECH.NS", "TATAELXSI.NS",
    "OFSS.NS", "INDIAMART.NS", "NAUKRI.NS", "NYKAA.NS", "POLICYBZR.NS",
    "PAYTM.NS", "DELHIVERY.NS", "IRFC.NS", "RVNL.NS", "MAZDOCK.NS",
    "COCHINSHIP.NS", "SOLARINDS.NS", "DEEPAKNTR.NS", "ATUL.NS", "AARTIIND.NS",
    "CHAMBLFERT.NS", "COROMANDEL.NS", "GNFC.NS", "IGL.NS", "MGL.NS",
    "PETRONET.NS", "HINDPETRO.NS", "NMDC.NS", "VEDL.NS", "NATIONALUM.NS",
    "SAIL.NS", "JINDALSTEL.NS", "APLAPOLLO.NS", "DALBHARAT.NS", "SHREECEM.NS",
    "RAMCOCEM.NS", "ACC.NS", "AMBUJACEM.NS", "JKCEMENT.NS", "DABUR.NS",
    "MARICO.NS", "GODREJCP.NS", "COLPAL.NS", "TATACONSUM.NS", "VBL.NS",
    "UNITDSPR.NS", "UBL.NS", "PAGEIND.NS", "MANYAVAR.NS", "ABFRL.NS",
    "JUBLFOOD.NS", "DEVYANI.NS", "WESTLIFE.NS", "DMART.NS", "CONCOR.NS",
    "INDIGO.NS", "DIXON.NS", "KAYNES.NS", "AMBER.NS",
]
DEFAULT_FNO_TICKERS = list(dict.fromkeys(DEFAULT_FNO_TICKERS))

TIMEFRAME_SPECS: List[Tuple[str, str, str]] = [
    ("1mo", "5y", "Run Monthly Scanner"),
    ("1w", "3y", "Run Weekly Scanner"),
    ("1d", "1y", "Run Day Scanner"),
    ("30m", "30d", "Run 30min Scanner"),
    ("5m", "5d", "Run 5min Scanner"),
]

SIGNAL_COLUMNS: List[str] = [
    "Ticker",
    "Timeframe",
    "Timestamp",
    "Pattern",
    "Close",
    "ConsolidationHigh",
    "ConsolidationLow",
    "ConsolRangePct",
    "StopLoss",
    "Target1R",
    "Target2R",
    "RiskPct",
    "StructPos",
    "Source",
]

OPEN_RSS_FEEDS: List[Tuple[str, str]] = [
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/marketreports.xml"),
    ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss"),
    ("Business Standard", "https://www.business-standard.com/rss/finance-103.rss"),
    ("Mint", "https://www.livemint.com/rss/markets"),
    ("Mint", "https://www.livemint.com/rss/companies"),
]


@dataclass
class ScannerConfig:
    tickers: List[str] = field(default_factory=lambda: list(DEFAULT_FNO_TICKERS))
    timeframe_periods: Dict[str, str] = field(
        default_factory=lambda: {
            "5m": "5d",
            "30m": "30d",
            "1d": "1y",
            "1w": "3y",
            "1mo": "5y",
        }
    )
    consol_lookback: int = 10
    bottom_lookback: int = 20
    max_consolidation_range_pct: float = 8.0
    batch_size: int = 40
    latest_only: bool = True
    recent_bars_fallback: int = 1
    include_intraday_fallback: bool = True


def _safe_concat(frames: Iterable[pd.DataFrame], columns: Optional[List[str]] = None) -> pd.DataFrame:
    valid = [f for f in frames if f is not None and not f.empty]
    if not valid:
        return pd.DataFrame(columns=columns or SIGNAL_COLUMNS)
    cleaned = [f.dropna(axis=1, how="all") for f in valid]
    cleaned = [f for f in cleaned if not f.empty]
    if not cleaned:
        return pd.DataFrame(columns=columns or SIGNAL_COLUMNS)
    out = pd.concat(cleaned, ignore_index=True)
    if columns:
        for col in columns:
            if col not in out.columns:
