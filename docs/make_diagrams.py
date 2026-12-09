"""Generate the README diagrams in docs/images/ as SVG.

  python3 docs/make_diagrams.py

Plain SVG with a white background, so the images read the same in GitHub's light and dark themes.
Colors match the FieldScout logo and admin interface.
"""
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent / "images"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
INK, MUTED, LINE, SOFT, BG = "#1f2328", "#59636e", "#d1d9e0", "#f6f8fa", "#ffffff"
BLUE, BLUE_SOFT, BLUE_LINE = "#185fa5", "#e6f1fb", "#9cc3e8"
GOLD_SOFT, GOLD_LINE = "#fff6dd", "#f0cf7a"
GREY_SOFT = "#eef1f4"


def svg(width, height, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
            f'role="img" aria-label="{escape(title)}" font-family="{FONT}">\n<title>{escape(title)}</title>\n'
            f'<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{MUTED}"/></marker></defs>\n'
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="{BG}" stroke="{LINE}"/>\n'
            f'{body}</svg>\n')


def text(x, y, lines, size=13, color=MUTED, weight=400, anchor="start", lh=None):
    lh = lh or round(size * 1.4)
    spans = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else lh}">{escape(l)}</tspan>' for i, l in enumerate(lines))
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" text-anchor="{anchor}">{spans}</text>\n'


def box(x, y, w, h, title, lines, step=None, fill=BG, stroke=LINE, title_color=INK):
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>\n'
    tx = x + 16
    if step is not None:
        out += f'<circle cx="{x + 26}" cy="{y + 26}" r="12" fill="{BLUE}"/>'
        out += text(x + 26, y + 30.5, [str(step)], size=12, color="#fff", weight=700, anchor="middle")
        out += text(x + 46, y + 31, [title], size=14.5, color=title_color, weight=600)
    else:
        out += text(tx, y + 30, [title], size=14.5, color=title_color, weight=600)
    out += text(tx, y + 56, lines, size=13)
    return out


def arrow(x1, y1, x2, y2, label=None, lx=None, ly=None, dashed=False, anchor="middle", both=False):
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    start = ' marker-start="url(#arrow)"' if both else ""
    out = (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{MUTED}" stroke-width="1.6"{dash}{start} '
           f'marker-end="url(#arrow)"/>\n')
    if label:
        out += text(lx if lx is not None else (x1 + x2) / 2, ly if ly is not None else (y1 + y2) / 2 - 8,
                    label if isinstance(label, list) else [label], size=12, anchor=anchor)
    return out


def path(d, label=None, lx=0, ly=0, dashed=False, anchor="middle", both=False):
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    start = ' marker-start="url(#arrow)"' if both else ""
    out = f'<path d="{d}" fill="none" stroke="{MUTED}" stroke-width="1.6"{dash}{start} marker-end="url(#arrow)"/>\n'
    if label:
        out += text(lx, ly, label if isinstance(label, list) else [label], size=12, anchor=anchor)
    return out


def heading(x, y, title, sub=None):
    out = text(x, y, [title], size=17, color=INK, weight=650)
    if sub:
        out += text(x, y + 22, [sub], size=13)
    return out


# ------------------------------------------------------------------ 1. what happens on a click
def how_it_works():
    W, H = 1000, 440
    b = heading(36, 44, "Request flow", "A new answer takes about 10–30 seconds. A saved answer appears instantly.")
    y, w, h, gap = 96, 216, 132, 28
    xs = [36 + i * (w + gap) for i in range(4)]
    b += box(xs[0], y, w, h, "Help request", ["You click ? next to a field,", "such as Expiration on GitHub's", "new token page."], step=1)
    b += box(xs[1], y, w, h, "Field description", ["It sends the field's label, hint", "and section heading, but never", "what you typed."], step=2)
    b += box(xs[2], y, w, h, "Search", ["It searches that site's saved", "documentation for the sections", "that best match the field."], step=3)
    b += box(xs[3], y, w, h, "Answer generation", ["It writes a short answer from", "the matched sections only and", "lists the ones it used."], step=4,
             fill=BLUE_SOFT, stroke=BLUE_LINE)
    for i in range(3):
        b += arrow(xs[i] + w, y + h / 2, xs[i + 1] + 2, y + h / 2)
    # outcomes
    oy, oh = 300, 104
    b += box(xs[2], oy, w, oh, "No match", ["The popup says “Not", "documented” right away", "instead of guessing."], fill=GREY_SOFT)
    b += box(xs[3], oy, w, oh, "Popup", ["The popup shows a summary,", "the expected format, an", "example, and source links."], step=5,
             fill=GOLD_SOFT, stroke=GOLD_LINE)
    b += arrow(xs[2] + w / 2, y + h, xs[2] + w / 2, oy - 2, "no match", lx=xs[2] + w / 2 + 8, ly=y + h + 38, anchor="start")
    b += arrow(xs[3] + w / 2, y + h, xs[3] + w / 2, oy - 2)
    b += box(xs[0], oy, w * 2 + gap, oh, "Answer cache", ["Answers are kept, so the next person who asks", "about the same field gets one instantly, without", "calling Illinois Chat again."], fill=SOFT)
    return svg(W, H, b, "FieldScout request flow")


# ------------------------------------------------------------------ 2. how documentation is collected
def indexing():
    W, H = 1136, 380
    b = heading(36, 44, "Indexing", "An admin sets up each site once and refreshes it when the documentation changes.")
    y, w, h, gap = 96, 192, 150, 26
    xs = [36 + i * (w + gap) for i in range(5)]
    b += box(xs[0], y, w, h, "Site setup", ["The admin enters the site's", "address and the pages", "where its documentation", "starts."], step=1)
    b += box(xs[1], y, w, h, "Crawling", ["It follows links within", "the allowed pages, obeys", "robots.txt, and waits", "between requests."], step=2)
    b += box(xs[2], y, w, h, "Splitting", ["Each page is split at", "its headings, so answers", "can link to the exact", "section."], step=3)
    b += box(xs[3], y, w, h, "Indexing", ["Sections are indexed by", "keywords (BM25) and by", "meaning (MiniLM), so", "other wording still matches."], step=4)
    b += box(xs[4], y, w, h, "Storage", ["The index is stored in", "the database and shared", "by every user."], step=5,
             fill=BLUE_SOFT, stroke=BLUE_LINE)
    for i in range(4):
        b += arrow(xs[i] + w, y + h / 2, xs[i + 1] + 2, y + h / 2)
    # refresh loop
    ly = y + h + 52
    b += path(f"M{xs[4] + w / 2},{y + h} L{xs[4] + w / 2},{ly} L{xs[1] + w / 2},{ly} L{xs[1] + w / 2},{y + h + 3}", dashed=True)
    b += text((xs[1] + xs[4] + w) / 2, ly + 22, ["A refresh reads the documentation again and updates only the pages that changed."],
              size=13, anchor="middle")
    return svg(W, H, b, "FieldScout indexing")


# ------------------------------------------------------------------ 3. where it runs
def architecture():
    W, H = 1042, 590
    b = heading(36, 44, "Components")
    lx, lw = 36, 220          # left column: people
    cx, cw = 386, 250         # centre: server
    rx, rw = 766, 240         # right column: services the server uses
    top, low = 104, 300
    b += box(lx, top, lw, 110, "Chrome extension", ["Each user installs it to", "ask for help on a field."])
    b += box(lx, low, lw, 110, "Admin", ["Adds sites and starts", "refreshes from the browser."])
    b += box(cx, top, cw, low + 110 - top, "Vercel", ["Runs the FieldScout server,", "which answers help requests", "and serves the admin pages."],
             fill=BLUE_SOFT, stroke=BLUE_LINE)
    b += box(rx, top, rw, 110, "Illinois Chat", ["Writes each answer from the", "passages the server sends."], fill=GOLD_SOFT, stroke=GOLD_LINE)
    b += box(rx, low, rw, 110, "Supabase", ["Stores sites, documentation", "sections, saved answers, and", "refresh history."])
    b += box(cx, 456, cw, 110, "GitHub Actions", ["Runs crawls that take too", "long for Vercel, and keeps", "Supabase active."])
    ty, ly_ = top + 55, low + 55
    m1, m2 = (lx + lw + cx) / 2, (cx + cw + rx) / 2
    b += arrow(lx + lw + 2, ty, cx - 2, ty, "help request", lx=m1, ly=ty - 10, both=True)
    b += text(m1, ty + 22, ["answer"], size=12, anchor="middle")
    b += arrow(lx + lw + 2, ly_, cx - 2, ly_, "sites and jobs", lx=m1, ly=ly_ - 10, both=True)
    b += text(m1, ly_ + 22, ["admin pages"], size=12, anchor="middle")
    b += arrow(cx + cw + 2, ty, rx - 2, ty, "field and passages", lx=m2, ly=ty - 10, both=True)
    b += text(m2, ty + 22, ["answer"], size=12, anchor="middle")
    b += arrow(cx + cw + 2, ly_, rx - 2, ly_, "reads and writes", lx=m2, ly=ly_ - 10, both=True)
    b += arrow(cx + cw / 2, low + 110, cx + cw / 2, 454, "starts refresh jobs", lx=cx + cw / 2 + 10, ly=low + 140, anchor="start")
    b += path(f"M{cx + cw + 2},{511} L{rx + rw / 2},{511} L{rx + rw / 2},{low + 113}", "reads sites, writes results",
              lx=(cx + cw + rx + rw / 2) / 2, ly=501, both=True)
    return svg(W, H, b, "FieldScout components: Chrome extension, Vercel, Illinois Chat, Supabase and GitHub Actions")


# ------------------------------------------------------------------ 4. retrieval results chart
def retrieval_chart():
    # Mean reciprocal rank with page context (eval/results/REPORT.md). Single series, best method highlighted.
    data = [("Keywords + meaning (hybrid)", 0.754, True), ("Keywords only (BM25)", 0.754, False),
            ("Rank fusion (RRF)", 0.675, False), ("Meaning only (MiniLM)", 0.488, False)]
    W, H = 1000, 300
    b = heading(32, 44, "Retrieval quality by search method",
                "Mean reciprocal rank on 196 fields with documentation (1.0 = the right section is always first). The darker bar is the method FieldScout uses.")
    x0, x1, top, bh, step = 260, 900, 96, 22, 44
    scale = (x1 - x0) / 1.0
    for t in (0, 0.25, 0.5, 0.75, 1.0):
        gx = x0 + t * scale
        b += f'<line x1="{gx}" y1="{top - 10}" x2="{gx}" y2="{top + step * len(data) - 14}" stroke="{LINE}" stroke-width="1"/>\n'
        b += text(gx, top + step * len(data) + 4, [f"{t:.2f}"], size=12, anchor="middle")
    for i, (name, v, best) in enumerate(data):
        y = top + i * step
        w = v * scale
        color = BLUE if best else BLUE_LINE
        # bar anchored square at the baseline, 4px rounded at the data end
        b += (f'<path d="M{x0},{y} h{w - 4} a4,4 0 0 1 4,4 v{bh - 8} a4,4 0 0 1 -4,4 h{-(w - 4)} z" fill="{color}"/>\n')
        b += text(x0 - 14, y + 15.5, [name], size=13.5, color=INK, weight=600 if best else 400, anchor="end")
        b += text(x0 + w + 8, y + 15.5, [f"{v:.3f}"], size=13, color=INK, weight=600 if best else 400)
    return svg(W, H, b, "Mean reciprocal rank by search method: hybrid 0.754, BM25 0.754, RRF 0.675, MiniLM 0.488")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("how-it-works", how_it_works), ("indexing", indexing), ("architecture", architecture),
                     ("retrieval-results", retrieval_chart)):
        (OUT / f"{name}.svg").write_text(fn(), encoding="utf-8")
        print(f"docs/images/{name}.svg")
