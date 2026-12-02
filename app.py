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
    render_paid_fno_and_index_tab,
    render_paid_swing_trading_tab,
    render_paid_investment_tab,
)

# =========================================================
# APP CONFIGURATION & PRO TERMINAL STYLING
# =========================================================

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
        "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