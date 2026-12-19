"""Fork: the "claude" look for the AI-control indicator.

Replaces upstream's blue edge, "AI" cursor glow and the large notice with:
a pulsing orange glow edge, a peach arrow with a white outline that sits on the
real cursor, an orange click ring, and a small "Claude stoppen" button at the
bottom centre of the primary work area. Control logic stays upstream's; this
module only draws, plus the stop-button hit test read by the mouse hook.

Select it with `[control] theme = "claude"` (fork default) or go back to the
upstream look with `theme = "upstream"`.
"""

import ctypes
import math
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from windows_mcp.desktop.overlay_bitmap import premultiplied_bgra

THEMES = ("claude", "upstream")
ORANGE = (217, 119, 87)  # Claude orange, as in the Chrome extension.
GLOW = 34  # Edge glow width in px, as in the original desktop-automation overlay.
CURSOR_SIZE = 48  # Window size of the painted arrow.
CURSOR_TIP = (14, 12)  # Arrow tip inside that window; placed on the real cursor.
BUTTON_SIZE = (200, 52)
BUTTON_MARGIN = 18  # Gap above the taskbar.
DEFAULT_STOP_LABEL = "Claude stoppen"
_PULSE_SPEED = 2.4  # rad/s: a slow ~2.6 s pulse.

# Screen rectangle (left, top, right, bottom) of the visible stop button, or None.
# Written by the indicator thread, read by the mouse hook; a tuple swap is atomic.
_stop_rect: tuple[int, int, int, int] | None = None


def set_stop_rect(rect: tuple[int, int, int, int] | None) -> None:
    global _stop_rect
    _stop_rect = rect


def hits_stop_button(point: tuple[int, int]) -> bool:
    rect = _stop_rect
    if rect is None:
        return False
    return rect[0] <= point[0] < rect[2] and rect[1] <= point[1] < rect[3]


def pulse_opacity(elapsed: float) -> int:
    """Start bright, then pulse between 85 and 255 like the original overlay."""
    return round(170 + 85 * math.cos(elapsed * _PULSE_SPEED))


def glow_alpha(depth: int) -> int:
    if depth >= GLOW:
        return 0
    return int(235 * (1 - depth / GLOW) ** 2.2)


def edge_bitmap(width: int, height: int, side: str, color: tuple[int, int, int]) -> bytes:
    """One edge strip; top/bottom strips carry the corners at one glow strength."""
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    extent = min(GLOW, height if side in ("top", "bottom") else width)
    corner = min(extent, width // 2)
    for depth in range(extent):
        alpha = glow_alpha(depth)
        if side in ("top", "bottom"):
            y = depth if side == "top" else height - 1 - depth
            draw.line((0, y, width - 1, y), fill=(*color, alpha))
            for side_depth in range(corner):
                corner_alpha = glow_alpha(min(depth, side_depth))
                draw.point((side_depth, y), fill=(*color, corner_alpha))
                draw.point((width - 1 - side_depth, y), fill=(*color, corner_alpha))
        elif side == "left":
            draw.line((depth, 0, depth, height - 1), fill=(*color, alpha))
        else:
            x = width - 1 - depth
            draw.line((x, 0, x, height - 1), fill=(*color, alpha))
    return premultiplied_bgra(image, 1.0)


def cursor_image() -> Image.Image:
    """Peach arrow, white outline, soft orange halo (supersampled)."""
    s = 4
    arrow = [(0, 0), (0, 21), (5, 16.5), (8.5, 24), (12, 22.5), (8.8, 15.2), (15, 15.2)]
    points = [((CURSOR_TIP[0] + x) * s, (CURSOR_TIP[1] + y) * s) for x, y in arrow]
    big = Image.new("RGBA", (CURSOR_SIZE * s, CURSOR_SIZE * s), (0, 0, 0, 0))
    mask = Image.new("L", big.size, 0)
    # Blur only the coverage, not the colour, or the halo turns grey.
    ImageDraw.Draw(mask).polygon(points, fill=200, outline=200, width=5 * s)
    halo = Image.new("RGBA", big.size, (236, 120, 72, 255))
    halo.putalpha(mask.filter(ImageFilter.GaussianBlur(5 * s)))
    big = Image.alpha_composite(big, halo)
    ImageDraw.Draw(big).polygon(
        points, fill=(244, 170, 140, 255), outline=(255, 255, 255, 255), width=int(1.8 * s)
    )
    return big.resize((CURSOR_SIZE, CURSOR_SIZE), Image.Resampling.LANCZOS)


def cursor_bitmap() -> bytes:
    return premultiplied_bgra(cursor_image(), 1.0)


def button_image(label: str = DEFAULT_STOP_LABEL) -> Image.Image:
    """Dark pill with an orange outline, a stop square and the label."""
    width, height = BUTTON_SIZE
    s = 3
    big = Image.new("RGBA", (width * s, height * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)
    draw.rounded_rectangle(
        (0, 0, width * s - 1, height * s - 1),
        radius=height * s // 2,
        fill=(38, 38, 36, 240),
        outline=(*ORANGE, 255),
        width=2 * s,
    )
    square, cx, cy = 12 * s, 30 * s, height * s // 2
    draw.rounded_rectangle(
        (cx - square // 2, cy - square // 2, cx + square // 2, cy + square // 2),
        radius=3 * s,
        fill=(*ORANGE, 255),
    )
    try:
        font = ImageFont.truetype("segoeuib.ttf", 17 * s)
    except OSError:
        font = ImageFont.load_default()
    draw.text((48 * s, cy), label, font=font, fill=(255, 255, 255, 255), anchor="lm")
    return big.resize((width, height), Image.Resampling.LANCZOS)


def button_bitmap(label: str = DEFAULT_STOP_LABEL) -> bytes:
    return premultiplied_bgra(button_image(label), 1.0)


def _primary_work_area() -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    if not ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):
        raise RuntimeError("cannot read the primary work area for the stop button")
    return rect.left, rect.top, rect.right, rect.bottom


def button_position(work_area: tuple[int, int, int, int] | None = None) -> tuple[int, int]:
    left, _top, right, bottom = work_area or _primary_work_area()
    width, height = BUTTON_SIZE
    return (left + right - width) // 2, bottom - height - BUTTON_MARGIN


def ripple_color() -> tuple[int, int, int]:
    return ORANGE
