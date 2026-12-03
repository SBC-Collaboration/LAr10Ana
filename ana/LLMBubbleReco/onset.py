"""Bubble-onset frame finder.

Per camera (frames F_k, grayscale float):
  1. G_k = gaussian_blur(F_k, sigma=BLUR)
  2. reference R = per-pixel median of G_0..G_{NREF-1}; noise s = 1.4826*MAD over the same
     frames, floored at NOISE_FLOOR ADU (bubbles appear ~frames 30-40, trigger ~39-40, so
     the first NREF frames are bubble-free)
  3. brightness normalisation: G_k *= median(R/G_k) inside the chamber mask (cancels global
     LED / exposure drifts)
  4. D_k = |G_k - R| inside the mask; hot = (D_k > NSIG*s) & (D_k > ABS_THR); 3x3 binary
     opening (removes isolated pixels); A_k = area of the largest connected component.
     Reference pixels > BRIGHT ADU (LEDs, dilated BRIGHT_DIL px) and an EDGE_ERODE px band at the
     mask edge are excluded.
  5. camera onset = first k >= NREF with A_k >= AMIN, A_{k+1} >= GROW*A_k and A_{k+2} >= AMIN
     (the change must persist and typically grow for two more frames: rejects 1-frame flashes)
Event onset = earliest camera onset that is confirmed by another camera within +-COINC frames
(onset_flag 0). If no camera is confirmed, the earliest single-camera onset is used
(onset_flag 1). If no camera fires, FALLBACK_FRAME is used (onset_flag 2).
Early bubbles: if a camera fires at the first testable frame (k == NREF) the bubble was
probably already growing inside the reference window; that camera is redone with a
reference of the first NREF_EARLY frames, searching from k = NREF_EARLY, and the event gets
onset_flag 3 if its onset comes from such a camera (the diff images then also use the short
reference).
Frames processed: onset .. onset+frames_after, clipped to the last frame.
"""
import numpy as np
from scipy import ndimage as ndi

import io_events as io

BLUR = 1.5
NREF = 10
NREF_EARLY = 3        # reference length used when a camera fires at the first testable frame
NOISE_FLOOR = 2.0
NSIG = 4.0           # tuned vs BubbleFinder first-hit frame (20260213_4, 25 ev): median +1 frame
ABS_THR = 8.0
AMIN = 6
GROW = 0.8
COINC = 2
FALLBACK_FRAME = 34
BRIGHT = 200.0        # reference pixels above this (LEDs, glints), dilated by BRIGHT_DIL, are ignored
BRIGHT_DIL = 4
EDGE_ERODE = 10       # px removed from the chamber-mask edge (static changes at the jar wall)


def reference(frames, nref=NREF):
    """(blurred reference, noise sigma) from the first nref (non-NaN) frames."""
    good = [k for k in range(min(nref, len(frames))) if not np.isnan(frames[k]).any()]
    if not good:
        good = [k for k in range(len(frames)) if not np.isnan(frames[k]).any()][:nref]
    G = np.stack([ndi.gaussian_filter(frames[k], BLUR) for k in good])
    R = np.median(G, axis=0)
    s = 1.4826 * np.median(np.abs(G - R), axis=0)
    return R, np.maximum(s, NOISE_FLOOR)


def normalised(frame, R, mask):
    G = ndi.gaussian_filter(frame, BLUR)
    g = G[mask]
    ok = g > 1
    scale = np.median(R[mask][ok] / g[ok]) if ok.any() else 1.0
    return G * scale


def onset_mask(cam, R):
    """Chamber mask, eroded by EDGE_ERODE px, minus dilated saturated reference pixels (LEDs).
    A static change at the mask edge fired camera 3 of 20260427_0 ev 0 ~10 frames early."""
    m = ndi.binary_erosion(io.chamber_mask(cam, R.shape), iterations=EDGE_ERODE)
    bright = ndi.binary_dilation(R > BRIGHT, iterations=BRIGHT_DIL)
    return m & ~bright


def area_curve(frames, cam, R=None, s=None):
    if R is None:
        R, s = reference(frames)
    mask = onset_mask(cam, R)
    A = np.zeros(len(frames))
    st = np.ones((3, 3), bool)
    for k in range(len(frames)):
        if np.isnan(frames[k]).any():
            A[k] = np.nan
            continue
        D = np.abs(normalised(frames[k], R, mask) - R)
        hot = (D > NSIG * s) & (D > ABS_THR) & mask
        hot = ndi.binary_opening(hot, st)
        lab, n = ndi.label(hot, structure=st)
        A[k] = np.bincount(lab.ravel())[1:].max() if n else 0
    return A


def camera_onset(A, nref=NREF):
    for k in range(nref, len(A) - 2):
        a0, a1, a2 = A[k], A[k + 1], A[k + 2]
        if np.isnan(a0) or np.isnan(a1) or np.isnan(a2):
            continue
        if a0 >= AMIN and a1 >= GROW * a0 and a2 >= AMIN:
            return k
    return -1


def event_onset(frames_by_cam, frames_after=5):
    """Returns dict(onset, flag, cam_onsets, frames, areas, refs, nref)."""
    cam_on, areas, refs, nref, early = {}, {}, {}, {}, set()
    nframes = max(len(f) for f in frames_by_cam.values())
    for c, fr in frames_by_cam.items():
        R, s = reference(fr)
        A = area_curve(fr, c, R, s)
        k = camera_onset(A)
        nref[c] = NREF
        if k == NREF:
            R, s = reference(fr, NREF_EARLY)
            A = area_curve(fr, c, R, s)
            k = camera_onset(A, NREF_EARLY)
            nref[c] = NREF_EARLY
            early.add(c)
        refs[c], areas[c], cam_on[c] = (R, s), A, k
    fired = sorted((k, c) for c, k in cam_on.items() if k >= 0)
    onset, flag, src = None, 2, None
    for k, c in fired:
        if any(abs(k2 - k) <= COINC for k2, c2 in fired if c2 != c):
            onset, flag, src = k, 0, c
            break
    if onset is None and fired:
        (onset, src), flag = fired[0], 1
    if onset is None:
        onset = min(FALLBACK_FRAME, nframes - 1)
    elif src in early:
        flag = 3
    frames = list(range(onset, min(onset + frames_after, nframes - 1) + 1))
    return dict(onset=onset, flag=flag, cam_onsets=cam_on, frames=frames, areas=areas, refs=refs, nref=nref)
