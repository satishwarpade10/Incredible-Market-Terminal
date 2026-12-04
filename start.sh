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
    "<title>Incredible Learning Academy | Learn. Practice. Grow.</title>",
    html,
    count=1,
    flags=re.I | re.S,
)
metadata = """
<meta name="description" content="Incredible Learning Academy offers courses, exam preparation, professional learning and skill development.">
<meta property="og:type" content="website">
<meta property="og:title" content="Incredible Learning Academy">
<meta property="og:description" content="Learn. Practice. Grow. Explore free and premium educational courses.">
"""
# Replace old Open Graph metadata if the Streamlit HTML was previously branded for IMT.
html = re.sub(r"\s*<meta[^>]+(?:og:title|og:description|name=\"description\")[^>]*>", "", html, flags=re.I)
html = html.replace("</head>", metadata + "\n</head>", 1)
p.write_text(html)
print("Incredible Learning Academy page metadata applied.")
PY

exec streamlit run app.py --server.address 0.0.0.0 --server.port "${PORT:-8501}"
