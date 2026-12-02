"""Build an offline, single-file demo using the current source modules."""
from pathlib import Path

root = Path(__file__).resolve().parent
html = (root / 'vizualizator.html').read_text(encoding='utf-8')
for name in ('live_engine.js', 'demo_data.js'):
    source = (root / name).read_text(encoding='utf-8').replace('</script', '<\\/script')
    html = html.replace(f'<script src="{name}"></script>', f'<script>\n{source}\n</script>')
output = root / 'role4_demo.html'
output.write_text(html, encoding='utf-8')
print(output)
