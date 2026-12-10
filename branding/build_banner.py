#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "resvg-py>=0.2"]
# ///
"""Build the DataTalks.Club YouTube channel banner.

    uv run branding/build_banner.py            # writes branding/out/

The banner is the DataTalks.Club website's event art (the og:image cards drawn
by ``content/social_images`` in DataTalksClub/website) laid out for YouTube's
channel banner: cream ground, a lavender blob, a round ink-ringed disc with a
hard offset shadow carrying the official DTC mark, pills with an ink outline
and hard shadow, Quicksand Bold in ink, and an indigo accent line.  Colours are
the light ``--art-*`` tokens of the site's design system; the font and the mark
are the files the site's renderer bundles, and the SVG is rasterized with
resvg, the same renderer.

YouTube shows one 2560 x 1440 upload differently per device, so everything
that must be read sits in the centre "safe area" (1546 x 423 px at this size,
i.e. YouTube's 1235 x 338 at the 2048 x 1152 minimum):

    TV        the whole 2560 x 1440 image
    desktop   a 2560 x 423 strip, centred (narrower windows crop its sides)
    tablet    1855 x 423, centred
    phone     1546 x 423, centred  == the safe area

Outputs (``branding/out/``, gitignored):
    youtube-banner.svg            the editable vector source, as rendered
    youtube-banner-2560x1440.png  the file to upload
    preview-*.png                 the crop each device shows
    preview-safe-area.png         the upload with the crop boxes drawn on it
"""

from __future__ import annotations

import argparse
import hashlib
import io
import re
from html import escape
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONT = HERE / "fonts" / "Quicksand-Bold.ttf"
MARK = HERE / "assets" / "favicon_main.svg"

W, H = 2560, 1440
SAFE_W, SAFE_H = 1546, 423
SAFE_X, SAFE_Y = (W - SAFE_W) // 2, (H - SAFE_H) // 2  # 507, 508
#: The centred crop each surface shows, as (x, y, w, h).
CROPS = {
    "tv": (0, 0, W, H),
    "desktop": (0, SAFE_Y, W, SAFE_H),
    "tablet": ((W - 1855) // 2, SAFE_Y, 1855, SAFE_H),
    "phone": (SAFE_X, SAFE_Y, SAFE_W, SAFE_H),
}

# Design-system tokens (light theme), core/static/core/css/design-system.css.
INK = "#1e2136"
CREAM = "#fdfaf3"  # --art-webinar-ground
LAVENDER = "#dfe2f7"  # --art-webinar-shape
BUBBLE = "#b9bff0"  # --art-webinar-pill
INDIGO = "#5a62c4"  # --art-webinar-accent
GOLD_SOFT = "#f3e3b5"  # --art-podcast-shape
GOLD = "#e2c67a"  # --art-podcast-pill
GREEN = "#2b7a35"  # --art-workshop-pill
WHITE = "#ffffff"

# Wording: stable, no dates, nothing that goes stale.
HEADLINE = ("The place to talk", "about data")
ACCENT_LINE = "datatalks.club"
#: (text, fill, text colour) -- the site's event kinds, in their own pill colours.
PILLS = (("Courses", GREEN, WHITE), ("Events", BUBBLE, INK), ("Podcast", GOLD, INK))
#: Topic pills in the TV-only area above and below the strip: (text, fill, ink, x, y).
TOPICS = (
    ("Data Engineering", WHITE, INK, 1100, 250),
    ("Machine Learning", BUBBLE, INK, 1640, 330),
    ("MLOps", GOLD, INK, 1330, 380),
    ("AI Engineering", WHITE, INK, 1190, 1050),
    ("LLMs", GREEN, WHITE, 1010, 1150),
    ("AI Agents", BUBBLE, INK, 1480, 1160),
)
PILL_TRACKING = 0.06  # em, as .event-art-pill

# Safe-area layout.
DISC_D, DISC_BORDER, DISC_SHADOW = 310, 8, 14
DISC_X, DISC_Y = SAFE_X + 70, SAFE_Y + (SAFE_H - DISC_D) // 2 - 6
COL_X = SAFE_X + 540
PILL_FONT, PILL_H, PILL_PAD, PILL_GAP, PILL_SHADOW, PILL_STROKE = 36, 72, 34, 26, 8, 5
PILL_Y = SAFE_Y + 26
HEAD_FONT, HEAD_LEADING = 112, 112
HEAD_Y = PILL_Y + PILL_H + 22 + 86  # first baseline
ACCENT_FONT = 44
ACCENT_Y = SAFE_Y + SAFE_H - 30  # baseline


def text_width(text: str, size: int, tracking: float = 0.0) -> float:
    font = ImageFont.truetype(str(FONT), size=size)
    return font.getlength(text) + tracking * size * len(text)


def pill(text: str, fill: str, ink: str, x: float, y: float, *, font: int = PILL_FONT,
         h: int = PILL_H, pad: int = PILL_PAD, shadow: int = PILL_SHADOW,
         stroke: float = PILL_STROKE) -> tuple[str, float]:
    """An event-art pill at (x, y); returns its SVG and its width."""

    label = text.upper()
    tracking = PILL_TRACKING * font
    w = round(text_width(label, font, PILL_TRACKING) - tracking + 2 * pad)
    r = h / 2
    baseline = y + h / 2 + font * 0.35
    svg = (
        f'<rect x="{x + shadow}" y="{y + shadow}" width="{w}" height="{h}" rx="{r}" fill="{INK}"/>'
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" '
        f'stroke="{INK}" stroke-width="{stroke}"/>'
        f'<text x="{x + pad}" y="{baseline:.1f}" font-size="{font}" '
        f'letter-spacing="{tracking:.2f}" fill="{ink}">{escape(label)}</text>'
    )
    return svg, w


def mark_svg(x: float, y: float, size: float) -> str:
    """The official DTC mark, inlined as a nested <svg> (ids prefixed)."""

    text = MARK.read_text(encoding="utf-8")
    text = text.replace("cls-", "m-cls-").replace('id="', 'id="m-').replace("url(#", "url(#m-")
    head, _, rest = text.partition(">")
    view_box = re.search(r'viewBox="([^"]+)"', head).group(1)
    body = rest.rsplit("</svg>", 1)[0]
    vb_w, vb_h = (float(v) for v in view_box.split()[2:])
    w = size * vb_w / vb_h
    return f'<svg x="{x - w / 2:.1f}" y="{y - size / 2:.1f}" width="{w:.1f}" height="{size}" viewBox="{view_box}">{body}</svg>'


def build_svg() -> str:
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Quicksand" font-weight="700">',
        "<title>DataTalks.Club — The place to talk about data</title>",
        f'<rect id="ground" width="{W}" height="{H}" fill="{CREAM}"/>',
        # The event art's blob (its 46/54/50/50 squircle), scaled up and bleeding off the left.
        f'<path id="blob" fill="{LAVENDER}" d="M -330 700 C -330 330 -40 60 360 60 '
        f"C 740 60 990 340 990 720 C 990 1100 720 1380 340 1380 C -40 1380 -330 1080 -330 700 Z\"/>",
        f'<circle id="blob-gold" cx="2450" cy="1290" r="520" fill="{GOLD_SOFT}"/>',
        f'<circle id="dot-bubble" cx="2330" cy="170" r="86" fill="{LAVENDER}"/>',
    ]

    parts.append('<g id="tv-topics">')
    for text, fill, ink, x, y in TOPICS:
        svg, _ = pill(text, fill, ink, x, y, font=30, h=62, pad=30, shadow=7, stroke=4.5)
        parts.append(svg)
    parts.append("</g>")

    # The ringed disc with the mark: the event art's portrait with no photo.
    cx, cy, r = DISC_X + DISC_D / 2, DISC_Y + DISC_D / 2, DISC_D / 2
    parts += [
        '<g id="mark-disc">',
        f'<circle cx="{cx + DISC_SHADOW}" cy="{cy + DISC_SHADOW}" r="{r}" fill="{INK}"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{INK}"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{r - DISC_BORDER}" fill="{WHITE}"/>',
        mark_svg(cx + 2, cy + 4, DISC_D * 0.64),
        "</g>",
    ]

    parts.append('<g id="safe-area-copy">')
    x = COL_X
    for text, fill, ink in PILLS:
        svg, w = pill(text, fill, ink, x, PILL_Y)
        parts.append(svg)
        x += w + PILL_GAP
    lines = "".join(
        f'<tspan x="{COL_X}" y="{HEAD_Y + i * HEAD_LEADING}">{escape(line)}</tspan>'
        for i, line in enumerate(HEADLINE)
    )
    parts.append(f'<text font-size="{HEAD_FONT}" letter-spacing="-1.5" fill="{INK}">{lines}</text>')
    parts.append(
        f'<text x="{COL_X}" y="{ACCENT_Y}" font-size="{ACCENT_FONT}" fill="{INDIGO}">'
        f"{escape(ACCENT_LINE)}</text>"
    )
    parts.append("</g></svg>")
    return "\n".join(parts)


def check_safe_area() -> None:
    """Everything that must be read stays inside the phone crop, with a margin."""

    margin = 30
    right = SAFE_X + SAFE_W - margin
    x = COL_X
    for text, *_ in PILLS:
        tracking = PILL_TRACKING * PILL_FONT
        x += round(text_width(text.upper(), PILL_FONT, PILL_TRACKING) - tracking + 2 * PILL_PAD)
        x += PILL_GAP
    widths = {
        "pills": x - PILL_GAP + PILL_SHADOW,
        "headline": COL_X + max(text_width(line, HEAD_FONT) for line in HEADLINE),
        "accent": COL_X + text_width(ACCENT_LINE, ACCENT_FONT),
    }
    for name, edge in widths.items():
        if edge > right:
            raise SystemExit(f"{name} ends at x={edge:.0f}, past the safe area's {right}")
    if DISC_X < SAFE_X + margin or DISC_Y < SAFE_Y + margin - 20:
        raise SystemExit("the mark disc leaves the safe area")
    if PILL_Y < SAFE_Y + 20 or ACCENT_Y + 12 > SAFE_Y + SAFE_H - 16:
        raise SystemExit("the copy leaves the safe area vertically")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=HERE / "out")
    args = parser.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)

    check_safe_area()
    svg = build_svg()
    (out / "youtube-banner.svg").write_text(svg, encoding="utf-8")
    png = bytes(
        resvg_py.svg_to_bytes(svg_string=svg, font_files=[str(FONT)], skip_system_fonts=True)
    )
    # Flatten to opaque RGB (no alpha, no metadata) and save losslessly.
    banner = Image.open(io.BytesIO(png)).convert("RGB")
    assert banner.size == (W, H), banner.size
    target = out / f"youtube-banner-{W}x{H}.png"
    banner.save(target, format="PNG", optimize=True)

    for name, (x, y, w, h) in CROPS.items():
        banner.crop((x, y, x + w, y + h)).save(out / f"preview-{name}.png")
    guide = banner.copy()
    draw = ImageDraw.Draw(guide)
    for (x, y, w, h), colour in zip(
        (CROPS["desktop"], CROPS["tablet"], CROPS["phone"]), ("#d1242f", "#bf8700", "#1a7f37"),
        strict=True,
    ):
        draw.rectangle((x, y, x + w - 1, y + h - 1), outline=colour, width=6)
    guide.save(out / "preview-safe-area.png")

    size = target.stat().st_size
    if size > 6 * 1024 * 1024:
        raise SystemExit(f"{target.name} is {size} bytes; YouTube's limit is 6 MiB")
    print(f"{target}  {W}x{H}  {size} bytes  sha256 {hashlib.sha256(target.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
