"""Circle-Hough bubble center on an image snippet.

Port of the circle Hough transform written inline in ana/BubbleFinder.py (FindBubbles), applied to
a single diff snippet instead of a full frame. Same pieces as FindBubbles, in order:
  - diff < noise_thresh zeroed; single pixels found with diplib.GetSinglePixels
  - connected regions (skimage label, connectivity 2; regionprops); the largest region sets
    the radius window round(major_axis/2) - 2 .. +3 (fallback 3..6)
  - accumulator = sum of np.roll(diff) over skimage circle_perimeter offsets, per radius
  - peak taken within 20 px of the largest region's centroid; significance =
    votes / (mean + 3 sigma of the accumulator) (>=1 passes FindBubbles' vote cut)
Differences: the snippet is zero-padded so np.roll does not wrap bubble pixels around (the peak is
restricted to the unpadded snippet), and single pixels are zeroed (FindBubbles subtracts the
binary single-pixel mask, i.e. lowers them by 1).
The radius window, accumulator and chamber mask are copies because FindBubbles does not expose
them; splitting them out of FindBubbles into helpers would let this module import them.
"""
import diplib as dip
import numpy as np
from skimage.draw import circle_perimeter, disk
from skimage.measure import label, regionprops


def hough_center(diff, noise_thresh=10.0, search_radius=20, require_vote_cut=True):
    """Return dict(x, y, r, significance, ok) in snippet pixel coordinates (x = column).

    diff: 2D array |frame - reference| (any float/int type).
    require_vote_cut: ok only if the peak passes BubbleFinder's mean+3sigma vote cut. Inside a
    small snippet that the bubble fills, the cut is much harder to pass than over a full frame,
    so the pipeline (run_reco.py) sets this False and keeps any non-zero peak.
    """
    d = np.abs(np.asarray(diff, dtype=np.float64)).copy()
    d[d < noise_thresh] = 0
    d[np.asarray(dip.GetSinglePixels(d > 0), bool)] = 0
    lab = label(d > 0, connectivity=2)
    props = regionprops(lab, intensity_image=d)
    out = dict(x=np.nan, y=np.nan, r=np.nan, significance=0.0, ok=False)
    if not props:
        return out
    largest = max(props, key=lambda p: p.area)

    min_est_rad = np.round(largest.axis_major_length / 2)
    if min_est_rad - 2 <= 3:
        min_rad, max_rad = 3, 6
    else:
        min_rad, max_rad = min_est_rad - 2, min_est_rad + 3
    rad_cands = np.arange(min_rad, max_rad, 1)

    pad = int(max_rad) + 2
    dp = np.pad(d, pad)
    shape = dp.shape
    accum = np.zeros(shape + (len(rad_cands),))
    for k, rad in enumerate(rad_cands):
        # same offset construction as BubbleFinder (circle centred at an arbitrary point)
        cy, cx = circle_perimeter(100, 100, int(rad))
        for dy, dx in zip(cy - 100, cx - 100):
            accum[:, :, k] += np.roll(dp, (dy, dx), (0, 1))

    vote_thresh = accum.mean() + 3 * accum.std()
    lcy, lcx = largest.centroid
    ry, rx = disk((lcy + pad, lcx + pad), search_radius, shape=shape)
    # the peak must also lie inside the snippet itself (not in the zero padding)
    inside = (ry >= pad) & (ry < shape[0] - pad) & (rx >= pad) & (rx < shape[1] - pad)
    ry, rx = ry[inside], rx[inside]
    reg = np.zeros_like(accum)
    reg[ry, rx] = accum[ry, rx]
    pcy, pcx, k = np.unravel_index(np.argmax(reg), reg.shape)
    votes = reg[pcy, pcx, k]
    out.update(x=float(pcx - pad), y=float(pcy - pad), r=float(rad_cands[k]),
               significance=float(votes / vote_thresh) if vote_thresh > 0 else 0.0,
               ok=bool(votes > 0 and (votes >= vote_thresh or not require_vote_cut)))
    return out
