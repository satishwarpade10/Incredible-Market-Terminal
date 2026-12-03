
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
    "<title>Incredible Learning Academy | Learn, Practice, Grow</title>",
    html,
    count=1,
    flags=re.I | re.S
)

if 'property="og:title"' not in html:
    metadata = """
    <meta property="og:type" content="website">
    <meta property="og:title" content="Incredible Learning Academy">
    <meta property="og:description" content="Online courses in competitive exams, management, computer skills, technical education and skill development.">
    <meta property="og:url" content="https://www.incredmt.com/">
    <meta name="description" content="Incredible Learning Academy - Online learning in competitive exams, management, technology and skill development.">
    """
    html = html.replace("</head>", metadata + "\n</head>", 1)

p.write_text(html)
print("Incredible Learning Academy branding applied.")

PY

exec streamlit run app.py --server.address 0.0.0.0 --server.port "$PORT"
