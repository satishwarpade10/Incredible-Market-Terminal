#!/bin/bash
set -e

python - <<'PY'
from pathlib import Path
import json
import re
import shutil
import streamlit

TITLE = "IncredMT | Intelligence Meets Trading"
DESC = "NSE F&amp;O scanners, historical chart patterns, swing trading opportunities and market intelligence in one workspace."

p = Path(streamlit.__file__).parent / "static" / "index.html"
html = p.read_text(encoding="utf-8")

SCHEMA = json.dumps([
    {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "IncredMT",
        "alternateName": ["Incredible Market Terminal", "Incred MT"],
        "url": "https://www.incredmt.com/",
    },
    {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "IncredMT",
        "url": "https://www.incredmt.com/",
        "logo": "https://www.incredmt.com/app/static/favicon.png",
    },
])

html = re.sub(
    r"<title>.*?</title>",
    f"<title>{TITLE}</title>",
    html,
    count=1,
    flags=re.I | re.S
)

if 'property="og:title"' not in html:
    metadata = f"""
    <meta name="google-site-verification" content="cDzjAsAH8jxQkvWu6s0IzoDGX6NAv6eHB6ghjmqJORA" />
    <meta name="description" content="{DESC}">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="IncredMT">
    <meta property="og:title" content="{TITLE}">
    <meta property="og:description" content="{DESC}">
    <meta property="og:url" content="https://www.incredmt.com/">
    <meta property="og:image" content="https://www.incredmt.com/app/static/share-image.jpg">
    <meta property="og:image:type" content="image/jpeg">
    <meta property="og:image:width" content="1200">
    <meta property="og:image:height" content="630">
    <meta property="og:image:alt" content="IncredMT - Intelligence Meets Trading">
    <link rel="icon" type="image/png" sizes="512x512" href="https://www.incredmt.com/app/static/favicon.png">
    <link rel="apple-touch-icon" href="https://www.incredmt.com/app/static/favicon.png">
    <script type="application/ld+json">{SCHEMA}</script>
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{TITLE}">
    <meta name="twitter:description" content="{DESC}">
    <meta name="twitter:image" content="https://www.incredmt.com/app/static/share-image.jpg">
    """
    html = html.replace("</head>", metadata + "\n</head>", 1)

p.write_text(html, encoding="utf-8")

# Replace Streamlit's default favicon with your own
mine = Path("favicon.png")
if mine.is_file():
    shutil.copyfile(mine, p.parent / "favicon.png")

print("IncredMT branding applied.")

PY

mkdir -p static
cp -f share-image.jpg static/share-image.jpg
cp -f favicon.png static/favicon.png

exec python -u scanner_worker.py app.py --server.address 0.0.0.0 --server.port "$PORT" --server.enableStaticServing true --server.fileWatcherType none --server.runOnSave false --client.toolbarMode minimal --theme.base light
