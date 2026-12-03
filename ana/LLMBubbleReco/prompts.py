"""Prompt text, image rendering for the agents, and deterministic few-shot prefixes.

All images given to the agents carry axis labels in FULL-IMAGE pixel coordinates
(x = column, y = row, origin top-left), so every coordinate the agents return is in the
full 1280x800 camera frame.
"""
import io as _io
import json

import numpy as np
from scipy import ndimage as ndi
from PIL import Image, ImageDraw, ImageFont

import io_events as io

DIFF_FULL_SCALE = 30.0  # ADU of |frame - reference| mapped to white
DIFF_FLOOR = 2.0        # ADU subtracted before the stretch (suppresses noise speckle)
DIFF_BLUR = 0.8         # gaussian sigma applied to the signed diff for display
CROP_MARGIN = 20
_FONT = ImageFont.load_default()


def view_crop(cam):
    """(x0, y0, x1, y1) crop around the chamber region of camera `cam`."""
    m = io.chamber_mask(cam)
    ys, xs = np.nonzero(m)
    H, W = m.shape
    return (max(0, xs.min() - CROP_MARGIN), max(0, ys.min() - CROP_MARGIN),
            min(W, xs.max() + CROP_MARGIN + 1), min(H, ys.max() + CROP_MARGIN + 1))


def _u8_diff(d):
    """Display stretch of the diff: light blur, |.|, minus DIFF_FLOOR, sqrt, full scale -> white."""
    a = np.abs(ndi.gaussian_filter(np.asarray(d, np.float32), DIFF_BLUR)) - DIFF_FLOOR
    return (255.0 * np.sqrt(np.clip(a / (DIFF_FULL_SCALE - DIFF_FLOOR), 0, 1))).astype(np.uint8)


def _u8_raw(r):
    lo, hi = np.percentile(r, [1, 99.5])
    return np.clip((r - lo) * 255.0 / max(hi - lo, 1), 0, 255).astype(np.uint8)


def _png(img):
    buf = _io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def _panel(arr_u8, origin, scale, tick, title, label_every=None):
    """Grayscale panel with margins, grid and full-image coordinate labels -> RGB Image."""
    h, w = arr_u8.shape
    img = Image.fromarray(arr_u8).convert("RGB")
    if scale != 1:
        img = img.resize((w * scale, h * scale), Image.NEAREST)
    L, T = 44, 30
    can = Image.new("RGB", (img.width + L + 8, img.height + T + 8), (255, 255, 255))
    can.paste(img, (L, T))
    dr = ImageDraw.Draw(can)
    x0, y0 = origin
    label_every = label_every or 2 * tick
    first_x = int(np.ceil(x0 / tick) * tick)
    for X in range(first_x, x0 + w + 1, tick):
        px = L + (X - x0) * scale
        major = X % label_every == 0
        dr.line([(px, T), (px, T + img.height)], fill=(0, 160, 255) if major else (0, 90, 150), width=1)
        if major:
            dr.text((px - 10, T - 12), str(X), fill=(0, 0, 0), font=_FONT)
    first_y = int(np.ceil(y0 / tick) * tick)
    for Y in range(first_y, y0 + h + 1, tick):
        py = T + (Y - y0) * scale
        major = Y % label_every == 0
        dr.line([(L, py), (L + img.width, py)], fill=(0, 160, 255) if major else (0, 90, 150), width=1)
        if major:
            dr.text((2, py - 5), str(Y), fill=(0, 0, 0), font=_FONT)
    dr.text((L, 2), title, fill=(160, 0, 0), font=_FONT)
    return can, (L, T)


def _hstack(imgs, gap=12):
    W = sum(i.width for i in imgs) + gap * (len(imgs) - 1)
    H = max(i.height for i in imgs)
    can = Image.new("RGB", (W, H), (255, 255, 255))
    x = 0
    for i in imgs:
        can.paste(i, (x, 0))
        x += i.width + gap
    return can


def render_view(raw, diff, cam, markers=None, title=""):
    """Side-by-side DIFF | RAW of the chamber crop, grid every 50 px, labels every 100 px.

    markers: list of (label, x, y) drawn on both panels (full-image coordinates).
    """
    x0, y0, x1, y1 = view_crop(cam)
    panels = []
    for arr, name in ((_u8_diff(diff[y0:y1, x0:x1]), "DIFF sqrt|frame - reference|"),
                      (_u8_raw(raw[y0:y1, x0:x1]), "RAW frame")):
        p, (L, T) = _panel(arr, (x0, y0), 1, 50, f"{title} {name}".strip(), label_every=100)
        if markers:
            dr = ImageDraw.Draw(p)
            for lab, x, y in markers:
                px, py = L + x - x0, T + y - y0
                dr.ellipse([px - 9, py - 9, px + 9, py + 9], outline=(255, 40, 40), width=2)
                dr.text((px + 11, py - 14), lab, fill=(255, 220, 0), font=_FONT)
        panels.append(p)
    return _png(_hstack(panels))


def snippet_box(box, min_size=32):
    """Square-ish snippet window around a bounding box (full-image coords, inclusive)."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    half = max(min_size, x1 - x0 + 12, y1 - y0 + 12) / 2
    X0 = int(max(0, np.floor(cx - half)))
    Y0 = int(max(0, np.floor(cy - half)))
    X1 = int(min(io.IMSHAPE[1], np.ceil(cx + half)))
    Y1 = int(min(io.IMSHAPE[0], np.ceil(cy + half)))
    return X0, Y0, X1, Y1


def render_snippet(raw, diff, box, label="", target=320):
    """Upscaled DIFF | RAW snippet with pixel grid (5 px) and labels (10 px), full-image coords."""
    X0, Y0, X1, Y1 = snippet_box(box)
    scale = int(max(2, min(10, target // max(X1 - X0, Y1 - Y0, 1))))
    d = _u8_diff(diff[Y0:Y1, X0:X1])
    r = _u8_raw(raw[Y0:Y1, X0:X1]) if (Y1 > Y0 and X1 > X0) else d
    p1, _ = _panel(d, (X0, Y0), scale, 5, f"{label} DIFF".strip(), label_every=10)
    p2, _ = _panel(r, (X0, Y0), scale, 5, f"{label} RAW".strip(), label_every=10)
    return _png(_hstack([p1, p2])), (X0, Y0, X1, Y1)


# ---------------------------------------------------------------------------- prompt text
DETECTOR = (
    "You are analysing images from SBC-25, a liquid-argon bubble chamber imaged by three "
    "cameras (camera 1, 2, 3) looking down into the chamber from slightly different angles. "
    "A particle interaction nucleates a small vapour bubble that grows over successive frames. "
    "Bubbles are small (a few to ~30 pixels across) and faint in the raw frame, so each image "
    "shows two panels: the DIFF panel (absolute difference between this frame and a bubble-free "
    "reference frame; bright = changed) and the RAW panel (the frame itself). Static chamber "
    "features (LEDs, SiPM panels, screws, wires, the jar wall) cancel in the DIFF panel. A bubble "
    "appears in DIFF as a compact bright blob or ring, sometimes with a faint offset reflection; "
    "sensor noise appears as scattered single-pixel speckle. Axis labels give full-image pixel "
    "coordinates (x = column to the right, y = row downward, origin at top-left); grid lines "
    "are every 50 px (labels every 100 px) in full views and every 5 px (labels every 10 px) in "
    "zoomed snippets."
)

PATCH_SYSTEM = DETECTOR + (
    "\n\nTASK: find every bubble in the given camera image and return a tight bounding box for "
    "each one, in full-image pixel coordinates, including a margin of ~3 pixels. Box only real "
    "bubbles (compact changes in DIFF); do not box noise speckle, extended diffuse changes, or "
    "static features. If one bubble also produces a faint reflection, box only the primary "
    "bubble. Return an empty list if there are no bubbles.\n"
    'Respond with JSON only: {"bubbles": [{"box": [x0, y0, x1, y1]}, ...]}'
)

CENTER_SYSTEM = DETECTOR + (
    "\n\nTASK: you are given zoomed snippets, each containing one bubble. For each snippet "
    "estimate the pixel position of the bubble's centre (the centre of the bubble's circular "
    "outline / ring in the DIFF panel, which is where the bubble nucleated), in full-image pixel "
    "coordinates, to sub-pixel precision if you can. Use the axis labels of the snippet.\n"
    'Respond with JSON only: {"centers": [{"id": "<snippet id>", "x": <float>, "y": <float>}, ...]}'
)

MATCH_SYSTEM = DETECTOR + (
    "\n\nTASK: the same bubbles are seen by all three cameras at different pixel positions. "
    "You are given, for each camera, the full DIFF|RAW view with every detected bubble marked "
    "and labelled (C<camera>-B<index>), a list of the bubble centre coordinates, and zoomed "
    "snippets of each bubble. Decide which detections in different cameras are the same "
    "physical bubble. Use the spatial arrangement of the bubbles (relative positions, ordering, "
    "distances), their relative sizes and brightness, and their appearance. Rules: a match "
    "contains exactly one bubble from each camera shown; each bubble label "
    "may appear in at most one match; you may return at most the number of matches stated in "
    "the request (fewer if some detections have no counterpart). List the matches you are most "
    "confident in first.\n"
    'Respond with JSON only: {"matches": [["C1-B0", "C2-B1", "C3-B0"], ...]}'
)


def patch_query(png, cam):
    return [{"type": "image", "png": png},
            {"type": "text", "text": f"Camera {cam}. Find all bubbles and return their bounding boxes."}]


def center_query(snips):
    """snips: list of (id, png)."""
    parts = []
    for sid, png in snips:
        parts.append({"type": "text", "text": f"Snippet {sid}:"})
        parts.append({"type": "image", "png": png})
    parts.append({"type": "text", "text": "Return the bubble centre for each snippet."})
    return parts


def montage(pngs, gap=10):
    """Concatenate PNG images horizontally (wrapping every 4) into one PNG."""
    ims = [Image.open(_io.BytesIO(p)).convert("RGB") for p in pngs]
    rows = [_hstack(ims[i:i + 4], gap) for i in range(0, len(ims), 4)]
    W = max(r.width for r in rows)
    can = Image.new("RGB", (W, sum(r.height for r in rows) + gap * (len(rows) - 1)), (255, 255, 255))
    y = 0
    for r in rows:
        can.paste(r, (0, y))
        y += r.height + gap
    return _png(can)


def match_query(views, centers, snips, maxmatch, merge_snippets=False):
    """merge_snippets: one montage image per camera instead of one image per snippet (used when
    a provider's per-request image limit would be exceeded, e.g. Azure OpenAI: 50)."""
    if merge_snippets:
        bycam = {}
        for lab, png in snips:
            bycam.setdefault(lab.split("-")[0], []).append((lab, png))
        snips = [(f"for camera {c[1:]} (left to right: " + ", ".join(l for l, _ in v) + ")",
                  montage([p for _, p in v])) for c, v in bycam.items()]
    """views: {cam: png}; centers: {label: (x, y)}; snips: list of (label, png)."""
    parts = []
    for c in sorted(views):
        parts.append({"type": "text", "text": f"Camera {c} full view:"})
        parts.append({"type": "image", "png": views[c]})
    lines = [f"{lab}: x={x:.1f}, y={y:.1f}" for lab, (x, y) in centers.items()]
    parts.append({"type": "text", "text": "Bubble centres (full-image pixels):\n" + "\n".join(lines)})
    for lab, png in snips:
        parts.append({"type": "text", "text": f"Snippet{'s' if merge_snippets else ''} {lab}:"})
        parts.append({"type": "image", "png": png})
    parts.append({"type": "text", "text": f"Return at most {maxmatch} matches."})
    return parts


def answer_turn(obj):
    return {"role": "assistant", "content": [{"type": "text", "text": json.dumps(obj)}]}


def example_header(i, n):
    return {"type": "text", "text": f"[Worked example {i + 1} of {n}, with the correct answer]"}
