"""The four pipeline steps: patches, centers, match enumeration, downselection."""
import itertools

import numpy as np

import prompts as pr
from llm_client import max_images, n_images
from hough import hough_center

MAX_BUB_MATCH = 4      # events with more bubbles than this on any camera skip matching
MIN_BOX = 24


# ------------------------------------------------------------------------ geometry utils
def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def clean_boxes(raw_boxes, shape=(800, 1280), min_size=MIN_BOX, merge_iou=0.5):
    """Validate/clip/pad agent boxes and merge duplicates. Returns (boxes, n_dropped)."""
    H, W = shape
    out, dropped = [], 0
    for b in raw_boxes or []:
        try:
            x0, y0, x1, y1 = [float(v) for v in b]
        except (TypeError, ValueError):
            dropped += 1
            continue
        if not np.all(np.isfinite([x0, y0, x1, y1])):
            dropped += 1
            continue
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if x1 < 0 or y1 < 0 or x0 >= W or y0 >= H:
            dropped += 1
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hw, hh = max((x1 - x0) / 2, min_size / 2), max((y1 - y0) / 2, min_size / 2)
        out.append([max(0, cx - hw), max(0, cy - hh), min(W - 1, cx + hw), min(H - 1, cy + hh)])
    merged = []
    for b in out:
        for m in merged:
            if iou(b, m) > merge_iou:
                m[:] = [min(b[0], m[0]), min(b[1], m[1]), max(b[2], m[2]), max(b[3], m[3])]
                break
        else:
            merged.append(list(b))
    return merged, dropped


# ------------------------------------------------------------------------------ step 1
def find_patches(client, model, prefix, raw, diff, cam, tag=None):
    """LLM bounding boxes for one camera image. Returns (boxes, status)."""
    png = pr.render_view(raw, diff, cam, title=f"Camera {cam}")
    r = client.call(model, pr.PATCH_SYSTEM, prefix, pr.patch_query(png, cam), tag=tag)
    if not r["ok"]:
        return [], "call_failed"
    js = r["json"]
    if not isinstance(js, dict) or not isinstance(js.get("bubbles"), list):
        return [], "bad_json"
    raw_boxes = [b.get("box") if isinstance(b, dict) else b for b in js["bubbles"]]
    boxes, dropped = clean_boxes(raw_boxes)
    return boxes, "ok" if not dropped else f"ok_dropped{dropped}"


# ------------------------------------------------------------------------------ step 2
def center_hough(diff, box, noise_thresh=10.0, require_vote_cut=False):
    X0, Y0, X1, Y1 = pr.snippet_box(box)
    h = hough_center(np.abs(diff[Y0:Y1, X0:X1]), noise_thresh=noise_thresh, require_vote_cut=require_vote_cut)
    if not h["ok"]:
        return np.nan, np.nan, np.nan
    return h["x"] + X0, h["y"] + Y0, h["r"]


def centers_llm(client, model, prefix, raw, diff, boxes, cam, tag=None):
    """One call for all snippets of a camera image. Returns list of (x, y) (NaN on failure)."""
    if not boxes:
        return [], "ok"
    snips, wins = [], []
    for i, b in enumerate(boxes):
        png, win = pr.render_snippet(raw, diff, b, label=f"S{i}")
        snips.append((f"S{i}", png))
        wins.append(win)
    r = client.call(model, pr.CENTER_SYSTEM, prefix, pr.center_query(snips), tag=tag)
    out = [(np.nan, np.nan)] * len(boxes)
    if not r["ok"]:
        return out, "call_failed"
    js = r["json"]
    if not isinstance(js, dict) or not isinstance(js.get("centers"), list):
        return out, "bad_json"
    for c in js["centers"]:
        try:
            i = int(str(c["id"]).lstrip("Ss"))
            x, y = float(c["x"]), float(c["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= i < len(boxes):
            X0, Y0, X1, Y1 = wins[i]
            # a centre outside its snippet is rejected
            if X0 - 2 <= x <= X1 + 2 and Y0 - 2 <= y <= Y1 + 2:
                out[i] = (x, y)
    return out, "ok"


# ------------------------------------------------------------------------------ step 3
def enumerate_matches(centers, cam_model):
    """centers: {cam: [(x, y), ...]} (NaN centres are ignored).

    Every combination with one bubble per participating camera; cameras with no (valid)
    bubbles are excluded; needs >= 2 participating cameras. Returns list of dicts sorted by
    rms reprojection error: bub {cam: idx}, pos {cam: (x, y)}, xyz, reproj {cam: px}, rms.
    """
    valid = {c: [i for i, p in enumerate(v) if np.all(np.isfinite(p))] for c, v in centers.items()}
    cams = sorted(c for c, v in valid.items() if v)
    if len(cams) < 2:
        return []
    out = []
    for combo in itertools.product(*[valid[c] for c in cams]):
        px = {c: tuple(centers[c][i]) for c, i in zip(cams, combo)}
        X, err = cam_model.reproj_errors(px)
        e = np.array(list(err.values()), float)
        out.append(dict(bub=dict(zip(cams, combo)), pos=px, xyz=X, reproj=err,
                        rms=float(np.sqrt(np.mean(e ** 2))) if np.all(np.isfinite(e)) else np.inf))
    out.sort(key=lambda m: m["rms"])
    return out


# ------------------------------------------------------------------------------ step 4
def downselect_greedy(matches):
    """Indices into `matches` (sorted by rms): lowest rms first, no bubble reused."""
    used, sel = set(), []
    for k, m in enumerate(matches):
        if not np.isfinite(m["rms"]):
            continue
        keys = {(c, i) for c, i in m["bub"].items()}
        if keys & used:
            continue
        sel.append(k)
        used |= keys
    return sel


def label(cam, i):
    return f"C{cam}-B{i}"


def _valid_cams(centers):
    valid = {c: [i for i, p in enumerate(v) if np.all(np.isfinite(p))] for c, v in centers.items()}
    return valid, sorted(c for c, v in valid.items() if v)


def validate_llm_matches(js, centers, matches):
    """Map the agent's JSON {"matches": [[labels]]} to indices into `matches`.

    A match must hold exactly one existing bubble from every participating camera, no
    bubble may be reused, and at most min(#bubbles over participating cameras) matches are
    kept. Returns (indices, n_invalid).
    """
    valid, cams = _valid_cams(centers)
    maxmatch = min(len(valid[c]) for c in cams)
    lookup = {frozenset(m["bub"].items()): k for k, m in enumerate(matches)}
    sel, used, problems = [], set(), 0
    for mm in js["matches"]:
        if len(sel) >= maxmatch:
            problems += 1
            break
        bub = {}
        ok = isinstance(mm, (list, tuple))
        for labl in (mm if ok else []):
            try:
                c, i = str(labl).upper().replace("C", "").split("-B")
                c, i = int(c), int(i)
            except ValueError:
                ok = False
                break
            if c not in cams or i not in valid[c] or c in bub or (c, i) in used:
                ok = False
                break
            bub[c] = i
        key = frozenset(bub.items())
        if not ok or len(bub) != len(cams) or key not in lookup:
            problems += 1
            continue
        sel.append(lookup[key])
        used |= set(bub.items())
    return sel, problems


def downselect_llm(client, model, prefix, centers, raw, diff, boxes, matches, tag=None):
    """LLM picks matches. centers/raw/diff/boxes are {cam: ...}; matches from enumerate_matches.

    Returns (indices into matches, status): status ok, ok_retry (valid JSON only on the one
    retry), bad_json, call_failed, no_candidates, or dropped<N> (N invalid matches removed by
    validate_llm_matches).
    """
    valid, cams = _valid_cams(centers)
    if len(cams) < 2 or not matches:
        return [], "no_candidates"
    maxmatch = min(len(valid[c]) for c in cams)
    vpng, cent, snips = {}, {}, []
    for c in cams:
        mk = [(label(c, i), *centers[c][i]) for i in valid[c]]
        vpng[c] = pr.render_view(raw[c], diff[c], c, markers=mk, title=f"Camera {c}")
        for i in valid[c]:
            cent[label(c, i)] = centers[c][i]
            png, _ = pr.render_snippet(raw[c], diff[c], boxes[c][i], label=label(c, i), target=200)
            snips.append((label(c, i), png))
    query = pr.match_query(vpng, cent, snips, maxmatch)
    lim = max_images(model)
    if lim is not None and n_images(prefix) + sum(p["type"] == "image" for p in query) > lim:
        query = pr.match_query(vpng, cent, snips, maxmatch, merge_snippets=True)
    status = "ok"
    for attempt in range(2):
        r = client.call(model, pr.MATCH_SYSTEM, prefix, query, tag=tag)
        if not r["ok"]:
            return [], "call_failed"
        js = r["json"]
        if isinstance(js, dict) and isinstance(js.get("matches"), list):
            if attempt:
                status = "ok_retry"
            break
        status = "bad_json"
    else:
        return [], status
    sel, problems = validate_llm_matches(js, centers, matches)
    if problems:
        status = f"dropped{problems}"
    return sel, status
