"""Self-contained browser report for projected image registration."""

from base64 import b64encode
from html import escape
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image


def preview(pixels, limit):
    lo, hi = np.percentile(pixels, [1, 99])
    image = Image.fromarray(np.uint8(np.clip((pixels - lo) * 255 / max(hi - lo, 1e-20), 0, 255)))
    image.thumbnail((limit, limit))
    stream = BytesIO()
    image.save(stream, "PNG")
    return "data:image/png;base64," + b64encode(stream.getvalue()).decode()


def layer(index, pixels, xy):
    h, w = pixels.shape
    transform = " ".join(map(str, np.asarray(xy).T.ravel()))
    return f"""<g id="tile{index}" transform="matrix({transform})">
    <image width="{w}" height="{h}" preserveAspectRatio="none" href="{preview(pixels, 512)}"/>
    <rect width="{w}" height="{h}" fill="none" stroke="#56ffcf" stroke-width="2"
     vector-effect="non-scaling-stroke"/></g>"""


def report(data, pixels, layers):
    h, w = pixels.shape
    entries = []
    boxes = []
    tips = []
    size = min(h, w) / 35
    for rank, r in enumerate(data["suggestions"], 1):
        x, y, side = r["x"], r["y"], r["side"]
        boxes.append(f"""<rect x="{x}" y="{y}" width="{side}" height="{side}" fill="none"
            stroke="#ffbd51" stroke-dasharray="6 3" stroke-width="2" vector-effect="non-scaling-stroke"/>
            <text x="{x + size / 4}" y="{y + size}" fill="#ffce70" stroke="#121c24"
            stroke-width="{size / 5}" paint-order="stroke" font-size="{size}">{rank}</text>""")
        tips.append(f"<label>#{rank} · ({x}, {y}) · {side} px square <b>{r['edge_strength']:.3g}</b></label>")
    suggestions = ""
    if tips:
        suggestions = f"""<label><input type="checkbox" checked
        onchange="document.getElementById('tips').style.display=this.checked?'':'none'">
        Suggested fields</label><small>Uncovered areas ranked by 75th percentile of edge strength.
        Top-left (x, y) in reference pixels.</small>{"".join(tips)}"""
    for i, row in enumerate(data["matches"]):
        name = escape(Path(row["source"]).name)
        reason = escape(row["reason"])
        score = f"{row['correlation']:.3f}" if "correlation" in row else "—"
        control = (
            f'<input type="checkbox" checked onchange="showTile({i},this.checked)">' if not reason else "× "
        )
        entries.append(f"<label>{control}{name}<b>{score}</b><small>{reason}</small></label>")
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>GloPTEM | Projection registration</title>
    <style>
    body{{background:#101920;color:#ebf5fa;font:15px system-ui;margin:3vw auto;width:94%;max-width:1300px}}
    main{{display:grid;grid-template-columns:2fr minmax(300px,1fr);gap:2em}}
    svg{{width:100%;max-height:80vh;background:#070f13}} input{{accent-color:#55e4b7}}
    label{{display:block;padding:8px 0;border-bottom:1px solid #33434c;overflow-wrap:anywhere}}
    small{{display:block;color:#ffc182}} b{{float:right;font-variant-numeric:tabular-nums}}
    header,p{{color:#79e4cc}} h1{{font-weight:500;margin:8px 0 22px}}
    @media(max-width:800px){{main{{display:block}}}}
    </style><header>GloPTEM / 2D PROJECTIONS</header><h1>{escape(data["title"])}</h1>
    <main><div><svg viewBox="0 0 {w} {h}">
    <image width="{w}" height="{h}" preserveAspectRatio="none" href="{preview(pixels, 1600)}"/>
    <g id="layers">{"".join(layers)}</g><g id="tips">{"".join(boxes)}</g></svg>
    <p>{escape(Path(data["parent"]).name)} · {w} × {h} reference pixels</p></div>
    <aside>Overlay opacity <input type="range" min="0" max="100" value="100"
    oninput="document.getElementById('layers').style.opacity=this.value/100">
    {suggestions}
    <p>{len(layers)} of {len(entries)} accepted <b>Correlation</b></p>{"".join(entries)}</aside></main>
    <script>function showTile(i,on){{document.getElementById('tile'+i).style.display=on?'':'none'}}
    </script>"""
