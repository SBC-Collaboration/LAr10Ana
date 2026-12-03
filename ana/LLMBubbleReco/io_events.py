"""Event I/O for raw runs (directory or .tar) via the repo's GetEvent, plus chamber masks.

Render I/O (Mitsuba renders, composites) lives in renders.py.
"""
import numpy as np
from skimage.draw import disk

from GetEvent import GetEvent, NEvent

NCAM = 3
IMSHAPE = (800, 1280)


def chamber_mask(cam, shape=IMSHAPE):
    """Bubble-region mask per camera. Copy of the regions written inline in
    ana/BubbleFinder.py FindBubbles (not importable from there)."""
    m = np.zeros(shape, bool)
    if cam == 1:
        yy, xx = disk((375, 595), 300, shape=shape)
        keep = 1.9 * xx - 1200 < yy
        m[yy[keep], xx[keep]] = True
    elif cam == 2:
        m[disk((420, 670), 300, shape=shape)] = True
    elif cam == 3:
        m[disk((440, 690), 300, shape=shape)] = True
    return m


def to_gray(a):
    a = np.asarray(a)
    return a.astype(np.float32) if a.ndim == 2 else a[..., :3].astype(np.float32).mean(axis=2)


def list_events(rundir):
    return range(NEvent(rundir))


def load_event_frames(rundir, ev):
    """{cam: float32 array (nframe, 800, 1280)} grayscale; cameras with no PNGs are omitted.

    Frames are read with GetEvent(rundir, ev, "cam") and indexed by the PNG number; a missing or
    wrong-shape frame inside the range is filled with NaN so frame indices stay aligned.
    """
    cams = GetEvent(rundir, ev, "cam", strictMode=False)["cam"]
    out = {}
    for c in range(1, NCAM + 1):
        ims = {int(k[5:]): v for k, v in cams.get(f"c{c}", {}).items() if k.startswith("frame")}
        if not ims:
            continue
        arr = np.full((max(ims) + 1,) + IMSHAPE, np.nan, np.float32)
        for k, im in ims.items():
            if im.shape[:2] == IMSHAPE:
                arr[k] = to_gray(im)
        out[c] = arr
    return out
