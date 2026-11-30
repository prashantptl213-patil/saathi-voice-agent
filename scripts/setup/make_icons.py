"""Generate every PWA / Android icon from one design.

    python scripts/setup/make_icons.py                       # built-in Saathi logo (also writes frontend/icons/logo.svg)
    python scripts/setup/make_icons.py --source my-logo.png  # your own square PNG (>= 512 px), transparent background ok

Outputs to static/icons/:
    icon-{48,72,96,128,192,256,384,512}.png   "any" purpose: rounded square
    maskable-512.png, maskable-192.png        full-bleed background, logo inside the 80 % safe zone
    monochrome-512.png                        white silhouette on transparent (Android themed icons)
    apple-touch-icon.png (180), favicon-32.png
Needs Pillow (pip install pillow). PNGs are palette-quantized + optimized to stay small.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "frontend" / "icons"

BG = (15, 118, 110)        # teal tile (--accent, "Calm" theme)
ACCENT = (248, 247, 244)   # alabaster bubble (--bg)
INK = (15, 118, 110)       # sound bars, same teal
SIZES = [48, 72, 96, 128, 192, 256, 384, 512]

# Geometry on a 512 x 512 grid (shared by the SVG and the Pillow drawing).
BUBBLE = (104, 124, 408, 348)      # speech bubble box
BUBBLE_R = 76
TAIL = [(150, 330), (138, 410), (230, 344)]
BARS = [(170, 34), (213, 62), (256, 88), (299, 62), (342, 34)]  # (x centre, half height) around y=236
BAR_W, BAR_Y = 26, 236


def svg() -> str:
    bars = "".join(
        f'<rect x="{x - BAR_W / 2:g}" y="{BAR_Y - h}" width="{BAR_W}" height="{2 * h}" rx="{BAR_W / 2:g}"/>'
        for x, h in BARS)
    x0, y0, x1, y1 = BUBBLE
    tail = " ".join(f"{x},{y}" for x, y in TAIL)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-label="Saathi">
  <!-- Saathi logo: a speech bubble holding a sound wave. To change it, run scripts/setup/make_icons.py (see its source option). -->
  <rect width="512" height="512" rx="112" fill="rgb{BG}"/>
  <g fill="rgb{ACCENT}">
    <rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="{BUBBLE_R}"/>
    <polygon points="{tail}"/>
  </g>
  <g fill="rgb{INK}">{bars}</g>
</svg>
"""


def glyph(size: int, color=ACCENT, ink=INK, cut_bars=False) -> Image.Image:
    """The bubble + bars on a transparent square, drawn 4x and downsampled (anti-aliasing)."""
    s = 4
    im = Image.new("RGBA", (512 * s, 512 * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = BUBBLE
    d.rounded_rectangle((x0 * s, y0 * s, x1 * s, y1 * s), radius=BUBBLE_R * s, fill=color)
    d.polygon([(x * s, y * s) for x, y in TAIL], fill=color)
    for x, h in BARS:
        box = ((x - BAR_W / 2) * s, (BAR_Y - h) * s, (x + BAR_W / 2) * s, (BAR_Y + h) * s)
        d.rounded_rectangle(box, radius=BAR_W / 2 * s, fill=(0, 0, 0, 0) if cut_bars else ink)
    return im.resize((size, size), Image.LANCZOS)


def from_source(src: Path, size: int) -> Image.Image:
    im = Image.open(src).convert("RGBA")
    side = max(im.size)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return sq.resize((size, size), Image.LANCZOS)


def compose(size: int, logo, *, rounded: bool, scale: float) -> Image.Image:
    """Background (rounded or full-bleed) + logo scaled to `scale` of the canvas, centred."""
    s = 4
    big = Image.new("RGBA", (size * s, size * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    if rounded:
        d.rounded_rectangle((0, 0, size * s - 1, size * s - 1), radius=int(size * s * 112 / 512), fill=BG)
    else:
        d.rectangle((0, 0, size * s, size * s), fill=BG)
    inner = int(size * s * scale)
    lg = logo(inner)
    big.alpha_composite(lg, ((size * s - inner) // 2, (size * s - inner) // 2))
    return big.resize((size, size), Image.LANCZOS)


def save(im: Image.Image, name: str) -> int:
    path = OUT / name
    q = im.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    q.save(path, optimize=True)
    return path.stat().st_size


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, help="square PNG to use instead of the built-in logo")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    if args.source:
        def logo(px):
            return from_source(args.source, px)
        # a custom logo usually already has its own background: use it edge to edge
        any_scale, mask_scale = 1.0, 0.8
    else:
        (OUT / "logo.svg").write_text(svg(), encoding="utf-8")
        logo = glyph
        any_scale, mask_scale = 1.0, 0.72   # maskable: keep the bubble inside the 80 % safe circle

    total = 0
    for px in SIZES:
        total += save(compose(px, logo, rounded=True, scale=any_scale), f"icon-{px}.png")
    for px in (192, 512):
        total += save(compose(px, logo, rounded=False, scale=mask_scale), f"maskable-{px}.png")
    total += save(compose(180, logo, rounded=False, scale=0.8), "apple-touch-icon.png")
    total += save(compose(32, logo, rounded=True, scale=any_scale), "favicon-32.png")

    # monochrome: white silhouette, bars cut out (Android 13 themed icons tint it)
    if args.source:
        src = from_source(args.source, 512)
        alpha = src.getchannel("A")
        mono = Image.new("RGBA", (512, 512), (255, 255, 255, 0))
        mono.putalpha(alpha)
    else:
        mono = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        g = glyph(int(512 * 0.72), color=(255, 255, 255, 255), cut_bars=True)
        mono.alpha_composite(g, ((512 - g.width) // 2, (512 - g.height) // 2))
    total += save(mono, "monochrome-512.png")
    print(f"wrote {len(list(OUT.glob('*.png')))} PNGs to {OUT.relative_to(ROOT)} ({total / 1024:.0f} KB total)")


if __name__ == "__main__":
    main()
