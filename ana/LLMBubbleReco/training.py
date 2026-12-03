"""Ground truth from the Mitsuba renders, train/test split, and synthetic multi-bubble events.

    python training.py --build      # writes truth/render_truth.json, render_camera.json,
                                    # truth/composites.json, and the few-shot bundles

Truth per (position, view):
  * prediction p from a DLT camera fitted to the renders (iterated: brightest blob ->
    RANSAC DLT -> blob nearest prediction -> Hough centers -> refit)
  * box   : bounding box of |diff| > BOX_THR components within 25 px of p (clipped to
            a 40 px radius, padded by BOX_PAD)
  * center: hough.hough_center on the box snippet (as requested: Hough = truth center)
  * visible: max smoothed |diff| >= VIS_THR and Hough succeeded
"""
import argparse
import json
import os

import numpy as np
from scipy import ndimage as ndi

import renders
from camera_model import RENDER_CAMERA_JSON, dlt_fit, project_P
from hough import hough_center

HERE = os.path.dirname(os.path.abspath(__file__))
TRUTH_DIR = os.path.join(HERE, "truth")
BOX_THR = 6.0
BOX_PAD = 6
VIS_THR = 15.0        # smoothed |diff| peak for a 'visible' bubble
INVIS_THR = 8.0       # below this (or no box) the view counts as bubble-free
HOUGH_THR = 6.0       # renders are denoised: lower noise threshold than data (10)
N_TRAIN = 24
SPLIT_SEED = 20261202
MIN_SEP = 30.0        # px, min separation of composited bubbles in every view


def _smoothed(pos, cam):
    return ndi.gaussian_filter(np.abs(renders.render_signed_diff(pos, cam)), 1.5)


def _nearest_peak(ds, p, rad):
    yy, xx = np.ogrid[:ds.shape[0], :ds.shape[1]]
    m = (xx - p[0]) ** 2 + (yy - p[1]) ** 2 < rad ** 2
    dm = np.where(m, ds, 0)
    y, x = np.unravel_index(np.argmax(dm), ds.shape)
    return np.array([x, y], float), float(dm.max())


def truth_box(diff_abs, p, near=25, clip=40, thr=BOX_THR, pad=BOX_PAD):
    m = diff_abs > thr
    lab, n = ndi.label(m, structure=np.ones((3, 3)))
    if n == 0:
        return None
    yy, xx = np.nonzero(lab)
    ll = lab[yy, xx]
    dist = np.hypot(xx - p[0], yy - p[1])
    keep_labels = np.unique(ll[dist < near])
    if keep_labels.size == 0:
        return None
    sel = np.isin(ll, keep_labels) & (dist < clip)
    x0, x1, y0, y1 = xx[sel].min(), xx[sel].max(), yy[sel].min(), yy[sel].max()
    H, W = diff_abs.shape
    return [int(max(0, x0 - pad)), int(max(0, y0 - pad)), int(min(W - 1, x1 + pad)), int(min(H - 1, y1 + pad))]


def fit_render_camera(positions, D):
    X = np.array(positions)
    rng = np.random.default_rng(0)
    Ps = {}
    for c in (1, 2, 3):
        u = np.array([np.unravel_index(np.argmax(d), d.shape)[::-1] for d in D[c]], float)
        best = None
        for _ in range(3000):
            s = rng.choice(len(X), 8, replace=False)
            inl = np.linalg.norm(project_P(dlt_fit(X[s], u[s]), X) - u, axis=1) < 4
            if best is None or inl.sum() > best.sum():
                best = inl
        P = dlt_fit(X[best], u[best])
        for _ in range(4):
            pr = project_P(P, X)
            res = [_nearest_peak(D[c][i], pr[i], 15) for i in range(len(X))]
            uu = np.array([r[0] for r in res])
            good = np.array([r[1] for r in res]) > 4
            r = np.linalg.norm(pr - uu, axis=1)
            P = dlt_fit(X[good & (r < 8)], uu[good & (r < 8)])
        Ps[c] = P
    return Ps


def build_truth():
    positions = renders.render_positions()
    D = {c: [_smoothed(p, c) for p in positions] for c in (1, 2, 3)}
    Ps = fit_render_camera(positions, D)
    X = np.array(positions)
    entries = []
    for it in range(2):
        entries = []
        for i, pos in enumerate(positions):
            e = {"pos": list(pos), "views": {}}
            for c in (1, 2, 3):
                p = project_P(Ps[c], X[i:i + 1])[0]
                dabs = np.abs(renders.render_signed_diff(pos, c))
                box = truth_box(D[c][i], p)
                v = {"visible": False, "box": box, "center": None, "radius": None, "pred": p.tolist(),
                     "amp": 0.0}
                if box is not None:
                    x0, y0, x1, y1 = box
                    h = hough_center(dabs[y0:y1 + 1, x0:x1 + 1], noise_thresh=HOUGH_THR)
                    amp = float(D[c][i][y0:y1 + 1, x0:x1 + 1].max())
                    v["amp"] = amp
                    if h["ok"] and amp >= VIS_THR:
                        v.update(visible=True, center=[h["x"] + x0, h["y"] + y0], radius=h["r"],
                                 amp=amp, significance=h["significance"])
                e["views"][str(c)] = v
            entries.append(e)
        # refit the render camera on Hough centers (robust: drop >3x median residual)
        stats = {}
        for c in (1, 2, 3):
            idx = [i for i, e in enumerate(entries) if e["views"][str(c)]["visible"]]
            if it == 0:  # include faint-but-found centres in the camera fit
                idx = [i for i, e in enumerate(entries) if e["views"][str(c)]["center"] is not None]
            u = np.array([entries[i]["views"][str(c)]["center"] for i in idx])
            P = dlt_fit(X[idx], u)
            r = np.linalg.norm(project_P(P, X[idx]) - u, axis=1)
            ok = r < max(3 * np.median(r), 4)
            P = dlt_fit(X[idx][ok], u[ok])
            r = np.linalg.norm(project_P(P, X[idx]) - u, axis=1)
            Ps[c] = P
            stats[c] = dict(n=len(idx), n_fit=int(ok.sum()), median_px=float(np.median(r)),
                            p90_px=float(np.percentile(r, 90)))
    rng = np.random.default_rng(SPLIT_SEED)
    perm = rng.permutation(len(positions))
    train = set(perm[:N_TRAIN].tolist())
    for i, e in enumerate(entries):
        e["split"] = "train" if i in train else "test"
        e["id"] = i
    os.makedirs(TRUTH_DIR, exist_ok=True)
    with open(os.path.join(TRUTH_DIR, "render_truth.json"), "w") as f:
        json.dump(entries, f, indent=1)
    with open(RENDER_CAMERA_JSON, "w") as f:
        json.dump({"unit": "cm", "P": {str(c): Ps[c].tolist() for c in Ps}, "fit_stats": stats,
                   "note": "DLT fitted to Hough centers of the Mitsuba renders (training.py)"}, f, indent=1)
    print("render camera fit:", json.dumps(stats, indent=1))
    nvis = {c: sum(e["views"][str(c)]["visible"] for e in entries) for c in (1, 2, 3)}
    print("visible per view:", nvis, "of", len(entries))
    return entries


def load_truth():
    with open(os.path.join(TRUTH_DIR, "render_truth.json")) as f:
        return json.load(f)


def make_composites(entries, split, n_events, seed, kmin=2, kmax=4, all_visible=True):
    """Synthetic multi-bubble events from renders in `split`, >= MIN_SEP px apart per view."""
    pool = [e for e in entries if e["split"] == split and
            (not all_visible or all(e["views"][str(c)]["visible"] for c in (1, 2, 3)))]
    rng = np.random.default_rng(seed)
    events = []
    tries = 0
    while len(events) < n_events and tries < 100000:
        tries += 1
        k = int(rng.integers(kmin, kmax + 1))
        pick = [pool[i] for i in rng.choice(len(pool), k, replace=False)]
        ok = True
        for c in (1, 2, 3):
            cs = [np.array(e["views"][str(c)]["center"]) for e in pick]
            for a in range(k):
                for b in range(a + 1, k):
                    if np.linalg.norm(cs[a] - cs[b]) < MIN_SEP:
                        ok = False
        if ok:
            events.append({"ids": [e["id"] for e in pick]})
    return events




# ------------------------------------------------------------------ agent inputs from renders
def entry_by_id(entries):
    return {e["id"]: e for e in entries}


def render_inputs(entries_sel, cam):
    """(raw, diff) for a composite of the given entries (empty list -> background only)."""
    raw, bg = renders.composite([tuple(e["pos"]) for e in entries_sel], cam)
    return raw, raw - bg


def visible(e, cam):
    return e["views"][str(cam)]["visible"]


def invisible(e, cam):
    v = e["views"][str(cam)]
    return v["box"] is None or v["amp"] < INVIS_THR


def _pick(rng, seq, n):
    seq = list(seq)
    return [seq[i] for i in rng.choice(len(seq), min(n, len(seq)), replace=False)]


def make_patch_cases(entries, split, n_single, n_multi, n_empty, seed):
    """List of dict(ids, cam, truth_boxes, truth_centers)."""
    rng = np.random.default_rng(seed)
    E = [e for e in entries if e["split"] == split]
    singles = [(e, c) for e in E for c in (1, 2, 3) if visible(e, c)]
    empties = [(e, c) for e in E for c in (1, 2, 3) if invisible(e, c)]
    cases = []
    for e, c in _pick(rng, singles, n_single):
        v = e["views"][str(c)]
        cases.append(dict(ids=[e["id"]], cam=c, truth_boxes=[v["box"]], truth_centers=[v["center"]]))
    for e, c in _pick(rng, empties, n_empty):
        cases.append(dict(ids=[e["id"]], cam=c, truth_boxes=[], truth_centers=[]))
    comps = make_composites(entries, split, n_multi, seed + 1, kmin=2, kmax=3)
    byid = entry_by_id(entries)
    for k, ev in enumerate(comps):
        c = int(rng.integers(1, 4))
        vs = [byid[i]["views"][str(c)] for i in ev["ids"]]
        cases.append(dict(ids=ev["ids"], cam=c, truth_boxes=[v["box"] for v in vs],
                          truth_centers=[v["center"] for v in vs]))
    return cases


def make_center_cases(entries, split, n, seed):
    rng = np.random.default_rng(seed)
    E = [(e, c) for e in entries if e["split"] == split for c in (1, 2, 3) if visible(e, c)]
    return [dict(ids=[e["id"]], cam=c, box=e["views"][str(c)]["box"], truth=e["views"][str(c)]["center"])
            for e, c in _pick(rng, E, n)]


def make_match_cases(entries, split, n, seed, kmin=2, kmax=4):
    """Composite events; truth = list of matches, each {cam: bubble index} (index = order in ids)."""
    out = []
    byid = entry_by_id(entries)
    for ev in make_composites(entries, split, n, seed, kmin=kmin, kmax=kmax):
        es = [byid[i] for i in ev["ids"]]
        # shuffle bubble order independently per camera so that index i != same bubble
        rng = np.random.default_rng(seed + sum(ev["ids"]))
        order = {c: rng.permutation(len(es)).tolist() for c in (1, 2, 3)}
        centers = {c: [es[j]["views"][str(c)]["center"] for j in order[c]] for c in (1, 2, 3)}
        boxes = {c: [es[j]["views"][str(c)]["box"] for j in order[c]] for c in (1, 2, 3)}
        truth = [{c: order[c].index(j) for c in (1, 2, 3)} for j in range(len(es))]
        out.append(dict(ids=ev["ids"], centers=centers, boxes=boxes, truth=truth))
    return out


# --------------------------------------------------------------------------- few-shot bundles
BUNDLE_DIR = os.path.join(TRUTH_DIR, "fewshot")


def _save_bundle(name, system, turns):
    """turns: list of {"role", "content": [parts]} with image parts holding png bytes."""
    d = os.path.join(BUNDLE_DIR, name)
    os.makedirs(d, exist_ok=True)
    spec, k = [], 0
    for t in turns:
        parts = []
        for p in t["content"]:
            if p["type"] == "image":
                fn = f"img{k:03d}.png"
                with open(os.path.join(d, fn), "wb") as f:
                    f.write(p["png"])
                parts.append({"type": "image", "file": fn})
                k += 1
            else:
                parts.append(p)
        spec.append({"role": t["role"], "content": parts})
    from llm_client import prefix_hash
    with open(os.path.join(d, "bundle.json"), "w") as f:
        json.dump({"turns": spec, "prefix_hash": prefix_hash(system, turns)}, f, indent=1)


def load_bundle(name):
    """Few-shot prefix turns, loaded byte-for-byte from disk (identical every call)."""
    d = os.path.join(BUNDLE_DIR, name)
    with open(os.path.join(d, "bundle.json")) as f:
        spec = json.load(f)
    turns = []
    for t in spec["turns"]:
        parts = []
        for p in t["content"]:
            if p["type"] == "image":
                with open(os.path.join(d, p["file"]), "rb") as f:
                    parts.append({"type": "image", "png": f.read()})
            else:
                parts.append(p)
        turns.append({"role": t["role"], "content": parts})
    return turns


def _r1(v):
    return [round(float(x), 1) for x in v]


def build_bundles(entries):
    import prompts as pr
    byid = entry_by_id(entries)
    # -- patches: 3 singles, 1 empty, a 2- and a 3-bubble composite
    cases = make_patch_cases(entries, "train", 3, 2, 1, seed=11)
    turns = []
    for i, cs in enumerate(cases):
        raw, diff = render_inputs([byid[j] for j in cs["ids"]], cs["cam"])
        png = pr.render_view(raw, diff, cs["cam"], title=f"Camera {cs['cam']}")
        q = pr.patch_query(png, cs["cam"])
        turns.append({"role": "user", "content": [pr.example_header(i, len(cases))] + q})
        turns.append(pr.answer_turn({"bubbles": [{"box": b} for b in cs["truth_boxes"]]}))
    _save_bundle("patches", pr.PATCH_SYSTEM, turns)
    # -- centers: 4 calls x 2 snippets
    cc = make_center_cases(entries, "train", 8, seed=12)
    turns = []
    for i in range(4):
        snips, ans = [], []
        for k, cs in enumerate(cc[2 * i:2 * i + 2]):
            raw, diff = render_inputs([byid[cs["ids"][0]]], cs["cam"])
            png, _ = pr.render_snippet(raw, diff, cs["box"], label=f"S{k}")
            snips.append((f"S{k}", png))
            ans.append({"id": f"S{k}", "x": round(cs["truth"][0], 1), "y": round(cs["truth"][1], 1)})
        turns.append({"role": "user", "content": [pr.example_header(i, 4)] + pr.center_query(snips)})
        turns.append(pr.answer_turn({"centers": ans}))
    _save_bundle("centers", pr.CENTER_SYSTEM, turns)
    # -- matching: composites with 2, 3, 4 bubbles
    turns = []
    mcs = []
    for k in (2, 3, 4):
        mcs += make_match_cases(entries, "train", 1, seed=100 + k, kmin=k, kmax=k)
    for i, cs in enumerate(mcs):
        q = match_inputs(cs, byid)
        turns.append({"role": "user", "content": [pr.example_header(i, len(mcs))] + q})
        ans = [[f"C{c}-B{m[c]}" for c in (1, 2, 3)] for m in cs["truth"]]
        turns.append(pr.answer_turn({"matches": ans}))
    _save_bundle("matching", pr.MATCH_SYSTEM, turns)


def match_inputs(cs, byid):
    """Agent query parts for a composite matching case (same rendering as steps.downselect_llm)."""
    import prompts as pr
    es = [byid[i] for i in cs["ids"]]
    views, cent, snips = {}, {}, []
    for c in (1, 2, 3):
        raw, diff = render_inputs(es, c)
        mk = [(f"C{c}-B{i}", *xy) for i, xy in enumerate(cs["centers"][c])]
        views[c] = pr.render_view(raw, diff, c, markers=mk, title=f"Camera {c}")
        for i, xy in enumerate(cs["centers"][c]):
            cent[f"C{c}-B{i}"] = tuple(xy)
            png, _ = pr.render_snippet(raw, diff, cs["boxes"][c][i], label=f"C{c}-B{i}", target=200)
            snips.append((f"C{c}-B{i}", png))
    return pr.match_query(views, cent, snips, len(cs["ids"]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true", help="build truth + render camera + bundles")
    ap.add_argument("--bundles", action="store_true", help="rebuild only the few-shot bundles")
    a = ap.parse_args()
    if a.build:
        build_bundles(build_truth())
    elif a.bundles:
        build_bundles(load_truth())
