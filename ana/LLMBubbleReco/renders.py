"""Mitsuba render I/O: per-position single-bubble views, the empty scene, and composites."""
import os
import re

import numpy as np
from PIL import Image

from io_events import to_gray

RENDER_DIR = "/exp/e961/data/users/gputnam/renders"
_RENDER_RE = re.compile(r"bubble_X(-?\d+_\d+)_Y(-?\d+_\d+)_Z(-?\d+_\d+)_denoised_S(\d)\.png$")


def render_positions():
    """Sorted list of (X, Y, Z) [render units, cm] with all three views present."""
    views = {}
    for f in os.listdir(RENDER_DIR):
        m = _RENDER_RE.match(f)
        if m:
            key = tuple(float(s.replace("_", ".")) for s in m.groups()[:3])
            views.setdefault(key, set()).add(int(m.group(4)))
    return sorted(k for k, v in views.items() if v >= {1, 2, 3})


def _fmt(v):
    return f"{v:.2f}".replace(".", "_")


def render_path(pos, cam):
    x, y, z = pos
    return os.path.join(RENDER_DIR, f"bubble_X{_fmt(x)}_Y{_fmt(y)}_Z{_fmt(z)}_denoised_S{cam}.png")


_BG = {}


def render_background(cam):
    if cam not in _BG:
        _BG[cam] = to_gray(Image.open(os.path.join(RENDER_DIR, f"default_scene_denoised_S{cam}.png")))
    return _BG[cam]


def render_image(pos, cam):
    return to_gray(Image.open(render_path(pos, cam)))


def render_signed_diff(pos, cam):
    return render_image(pos, cam) - render_background(cam)


def composite(positions, cam):
    """Synthetic multi-bubble image: background + sum of each bubble's signed diff."""
    bg = render_background(cam)
    img = bg.copy()
    for p in positions:
        img += render_signed_diff(p, cam)
    return np.clip(img, 0, 255), bg
