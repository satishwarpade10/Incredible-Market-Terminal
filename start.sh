
#!/bin/bash
set -e

python - <<'PY'
from pathlib import Path
import re
import streamlit

p = Path(streamlit.__file__).parent / "static" / "index.html"
html = p.read_text()

html = re.sub(
    r"<title>.*?</title>",
    "<title>Incredible Market Terminal | NSE Market Intelligence</title>",
    html,
    count=1,
    flags=re.I | re.S
)

if 'property="og:title"' not in html:
    metadata = """
    <meta property="og:type" content="website">
    <meta property="og:title" content="Incredible Market Terminal">
    <meta property="og:description" content="NSE F&O scanners, historical chart patterns, swing trading opportunities and financial market intelligence.">
    <meta property="og:url" content="https://www.incredmt.com/">
    <meta name="description" content="Incredible Market Terminal - Your unified stock market intelligence workspace.">
    """
    html = html.replace("</head>", metadata + "\n</head>", 1)

p.write_text(html)
print("Incredible Market Terminal branding applied.")

PY

exec streamlit run app.py --server.address 0.0.0.0 --server.port "$PORT"
