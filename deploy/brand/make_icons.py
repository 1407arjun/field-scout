"""Render the FieldScout logo (text field + magnifier) to SVG and PNG icons.

    .venv/bin/python deploy/brand/make_icons.py

Writes extension/icons/icon{16,32,48,128}.png, extension/icons/logo.svg and
backend/app/static/logo.svg + favicon.png. The 16 px icon uses a bolder variant (no cursor,
thicker strokes) so it stays legible in the toolbar.
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
BLUE, PALE, GOLD = "#185FA5", "#E6F1FB", "#FAC775"

# Geometry in a 128-unit box. "full" = 32 px and up; "bold" = 16 px.
VARIANTS = {
    "full": dict(field=(18, 40, 88, 70), field_r=7, field_w=7, cursor=((30, 48), (30, 62), 6),
                 lens=(80, 80, 22), lens_w=8, handle=((96, 96), (112, 112), 11)),
    "bold": dict(field=(12, 36, 90, 72), field_r=9, field_w=11, cursor=None,
                 lens=(82, 82, 22), lens_w=12, handle=((98, 98), (114, 114), 15)),
}


def svg(v: dict) -> str:
    x0, y0, x1, y1 = v["field"]
    cx, cy, r = v["lens"]
    (hx0, hy0), (hx1, hy1), hw = v["handle"]
    parts = [f'<rect width="128" height="128" rx="28" fill="{BLUE}"/>',
             f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="{v["field_r"]}" fill="none" '
             f'stroke="{PALE}" stroke-width="{v["field_w"]}"/>']
    if v["cursor"]:
        (a, b), (c, d), w = v["cursor"]
        parts.append(f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}" stroke="{PALE}" stroke-width="{w}" stroke-linecap="round"/>')
    parts += [f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{BLUE}" stroke="{GOLD}" stroke-width="{v["lens_w"]}"/>',
              f'<line x1="{hx0}" y1="{hy0}" x2="{hx1}" y2="{hy1}" stroke="{GOLD}" stroke-width="{hw}" stroke-linecap="round"/>']
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" role="img" aria-label="FieldScout">'
            "<title>FieldScout</title>" + "".join(parts) + "</svg>\n")


def png(v: dict, size: int, ss: int = 8) -> Image.Image:
    k = size * ss / 128
    S = lambda *n: [round(t * k) for t in n]
    im = Image.new("RGBA", (size * ss,) * 2, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(S(0, 0, 128, 128), radius=S(28)[0], fill=BLUE)

    def stroke_line(p0, p1, w, color):
        d.line(S(*p0, *p1), fill=color, width=S(w)[0])
        for x, y in (p0, p1):  # round caps
            d.ellipse(S(x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=color)

    x0, y0, x1, y1 = v["field"]
    h = v["field_w"] / 2  # SVG strokes are centered on the path; PIL draws inward from the box
    d.rounded_rectangle(S(x0 - h, y0 - h, x1 + h, y1 + h), radius=S(v["field_r"] + h)[0],
                        outline=PALE, width=S(v["field_w"])[0])
    if v["cursor"]:
        stroke_line(*v["cursor"][:2], v["cursor"][2], PALE)
    cx, cy, r = v["lens"]
    h = v["lens_w"] / 2
    d.ellipse(S(cx - r - h, cy - r - h, cx + r + h, cy + r + h), fill=BLUE, outline=GOLD, width=S(v["lens_w"])[0])
    stroke_line(*v["handle"][:2], v["handle"][2], GOLD)
    return im.resize((size, size), Image.LANCZOS)


def main():
    ext, static = ROOT / "extension" / "icons", ROOT / "backend" / "app" / "static"
    ext.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        png(VARIANTS["bold" if size <= 16 else "full"], size).save(ext / f"icon{size}.png", optimize=True)
    (ext / "logo.svg").write_text(svg(VARIANTS["full"]))
    (ext / "logo-small.svg").write_text(svg(VARIANTS["bold"]))
    (static / "logo.svg").write_text(svg(VARIANTS["full"]))
    png(VARIANTS["full"], 32).save(static / "favicon.png", optimize=True)
    # Preview sheet for eyeballing (not shipped).
    sheet = Image.new("RGBA", (128 + 48 + 32 + 16 + 5 * 16, 128), (255, 255, 255, 255))
    x = 16
    for size in (128, 48, 32, 16):
        sheet.alpha_composite(Image.open(ext / f"icon{size}.png"), (x, (128 - size) // 2))
        x += size + 16
    sheet.save(ROOT / "deploy" / "brand" / "preview.png")
    print("icons written to", ext)


if __name__ == "__main__":
    main()
