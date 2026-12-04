"""LLM-agent bubble identification + reconstruction on a raw SBC-25 run.

    python run_reco.py /exp/e961/data/SBC-25-unpacked/20260213_4 --events 0-4 \
        --center hough --downselect greedy [--train] [--model azure/claude-sonnet-5-5]
        [--billing api|subscription]

The run may be a directory or a .tar (images are read with GetEvent). Render runs made by
package_renders.py need --camera-model render (see README.md).

Per event: onset finder (onset.py) -> frames onset..onset+N. Per processed frame:
  1. patches  : LLM bounding boxes per camera                     (steps.find_patches)
  2. centers  : Hough on each box snippet, or LLM                  (--center hough|llm)
  3. matches  : all cross-camera combinations, 3D + reprojection   (skipped if >4 bubbles/cam)
  4. downselect: greedy (lowest rms first, default) and/or LLM     (--downselect)
LLM calls go to the LiteLLM proxy (--billing api, default) or, for Anthropic models only, through
the Claude Code CLI on the claude.ai subscription (--billing subscription; subscription_client.py).
Output: one .sbc row per (event, frame), padded fixed-size arrays (see SKILL.md), plus
<out>.calls.jsonl (every LLM call: tokens, cache hits, cost, raw response).
"""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from sbcbinaryformat import Writer

import io_events as io
import onset as O
import steps
import training as T
from camera_model import CameraModel
from llm_client import BudgetExceeded, LLMClient
from subscription_client import NotLoggedIn, SubscriptionClient, cli_model

NB, NM, NS = 16, 64, 4
CAMS = (1, 2, 3)
PATCH_STATUS = {"ok": 0, "bad_json": 2, "call_failed": 3}
LLM_STATUS = {"ok": 0, "no_candidates": 1, "bad_json": 2, "call_failed": 3, "ok_retry": 5,
              "disabled": -1, "skipped": -2}

COLUMNS = [  # name, dtype, size
    ("runid", "i4", [2]), ("ev", "i4", [1]), ("frame", "i4", [1]),
    ("onset_frame", "i4", [1]), ("onset_flag", "i4", [1]), ("cam_onset", "i4", [3]),
    ("center_method", "u1", [1]), ("trained", "u1", [1]),
    ("nbub", "i4", [3]), ("patch_status", "i4", [3]),
    ("bub_pos", "f", [3, NB, 2]), ("bub_bbox", "f", [3, NB, 4]), ("bub_radius", "f", [3, NB]),
    ("bub_overflow", "u1", [1]), ("skip_matching", "u1", [1]),
    ("nmatch", "i4", [1]), ("match_bub", "i4", [NM, 3]), ("match_pos", "f", [NM, 3, 2]),
    ("match_xyz", "f", [NM, 3]), ("match_reproj", "f", [NM, 3]), ("match_rms", "f", [NM]),
    ("greedy_n", "i4", [1]), ("greedy_idx", "i4", [NS]), ("greedy_xyz", "f", [NS, 3]),
    ("llm_n", "i4", [1]), ("llm_idx", "i4", [NS]), ("llm_xyz", "f", [NS, 3]), ("llm_status", "i4", [1]),
]


def parse_events(spec, all_events):
    if not spec:
        return all_events
    out = []
    for tok in spec.split(","):
        if "-" in tok:
            a, b = tok.split("-")
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(tok))
    return [e for e in out if e in set(all_events)]


def runid(run):
    """[YYYYMMDD, N] from a run name; [-1, -1] if it is not of that form."""
    try:
        d, n = run.split("_")
        return [int(d), int(n)]
    except ValueError:
        return [-1, -1]


def empty_row():
    row = {}
    for n, dt, sz in COLUMNS:
        fill = np.nan if dt == "f" else (-1 if dt == "i4" else 0)
        row[n] = np.full(sz, fill, dtype={"f": np.float32, "i4": np.int32, "u1": np.uint8}[dt])
    return row


def frame_diffs(frames, onset_res):
    """Unblurred, brightness-normalised signed diff to the median of the reference frames."""
    out = {}
    for c, F in frames.items():
        nref = onset_res.get("nref", {}).get(c, O.NREF)
        good = [k for k in range(min(nref, len(F))) if not np.isnan(F[k]).any()]
        Rraw = np.median(F[good], axis=0) if good else np.zeros(io.IMSHAPE, np.float32)
        mask = io.chamber_mask(c)
        out[c] = {}
        for k in onset_res["frames"]:
            if k >= len(F) or np.isnan(F[k]).any():
                continue
            g = F[k][mask]
            scale = np.median(Rraw[mask][g > 1] / g[g > 1]) if (g > 1).any() else 1.0
            out[c][k] = (F[k], F[k] * scale - Rraw)
    return out


class Reco:
    def __init__(self, a):
        self.a = a
        if a.billing == "subscription":
            self.client = SubscriptionClient(log_path=a.out + ".calls.jsonl", effort=a.effort)
        else:
            self.client = LLMClient(log_path=a.out + ".calls.jsonl", max_cost=a.max_cost, effort=a.effort)
        self.cam = CameraModel(a.camera_model)
        self.models = {s: getattr(a, f"model_{s}") or a.model for s in ("patches", "centers", "matching")}
        self.prefix = {s: (T.load_bundle(s) if a.train else []) for s in ("patches", "centers", "matching")}
        self.pool = ThreadPoolExecutor(a.workers)

    def camera_frame(self, ev, k, c, raw, diff):
        tag = f"ev{ev}|f{k}|c{c}"
        boxes, st = steps.find_patches(self.client, self.models["patches"], self.prefix["patches"],
                                       raw, diff, c, tag=tag + "|patch")
        code = PATCH_STATUS.get(st, 1)
        if self.a.center == "hough":
            hc = [steps.center_hough(diff, b, noise_thresh=self.a.hough_thresh) for b in boxes]
            cents = [(x, y) for x, y, _ in hc]
            radii = [r for _, _, r in hc]
        else:
            cents, _ = steps.centers_llm(self.client, self.models["centers"], self.prefix["centers"],
                                         raw, diff, boxes, c, tag=tag + "|center")
            radii = [np.nan] * len(boxes)
        return boxes, cents, radii, code

    def process_frame(self, run, ev, k, onset_res, diffs, cam_jobs):
        row = empty_row()
        row["runid"][:] = runid(run)
        row["ev"][0], row["frame"][0] = ev, k
        row["onset_frame"][0], row["onset_flag"][0] = onset_res["onset"], onset_res["flag"]
        row["cam_onset"][:] = [onset_res["cam_onsets"].get(c, -1) for c in CAMS]
        row["center_method"][0] = 0 if self.a.center == "hough" else 1
        row["trained"][0] = int(self.a.train)
        boxes, cents, raws, dfs = {}, {}, {}, {}
        for ci, c in enumerate(CAMS):
            if (c, k) not in cam_jobs:
                row["nbub"][ci] = 0
                continue
            b, ce, rad, code = cam_jobs[(c, k)].result()
            raws[c], dfs[c] = diffs[c][k]
            boxes[c], cents[c] = b, ce
            row["nbub"][ci] = len(b)
            row["patch_status"][ci] = code
            if len(b) > NB:
                row["bub_overflow"][0] = 1
            for i in range(min(len(b), NB)):
                row["bub_pos"][ci, i] = ce[i]
                row["bub_bbox"][ci, i] = b[i]
                row["bub_radius"][ci, i] = rad[i]
        row["llm_status"][0] = LLM_STATUS["disabled"] if self.a.downselect == "greedy" else LLM_STATUS["skipped"]
        if any(len(v) > steps.MAX_BUB_MATCH for v in boxes.values()):
            row["skip_matching"][0] = 1
            return row
        matches = steps.enumerate_matches(cents, self.cam)
        row["nmatch"][0] = len(matches)
        for j, m in enumerate(matches[:NM]):
            for ci, c in enumerate(CAMS):
                if c in m["bub"]:
                    row["match_bub"][j, ci] = m["bub"][c]
                    row["match_pos"][j, ci] = m["pos"][c]
                    row["match_reproj"][j, ci] = m["reproj"][c]
            row["match_xyz"][j] = m["xyz"]
            row["match_rms"][j] = m["rms"]
        if self.a.downselect in ("both", "greedy"):
            g = steps.downselect_greedy(matches)[:NS]
            row["greedy_n"][0] = len(g)
            row["greedy_idx"][:len(g)] = g
            for s, j in enumerate(g):
                row["greedy_xyz"][s] = matches[j]["xyz"]
        if self.a.downselect in ("both", "llm"):
            sel, st = steps.downselect_llm(self.client, self.models["matching"], self.prefix["matching"],
                                           cents, raws, dfs, boxes, matches,
                                           tag=f"ev{ev}|f{k}|match")
            sel = sel[:NS]
            row["llm_n"][0] = len(sel)
            row["llm_idx"][:len(sel)] = sel
            row["llm_status"][0] = LLM_STATUS.get(st, 4)  # 4 = some LLM matches dropped as invalid
            for s, j in enumerate(sel):
                row["llm_xyz"][s] = matches[j]["xyz"]
        return row

    def process_event(self, rundir, ev):
        run = os.path.splitext(os.path.basename(os.path.normpath(rundir)))[0]
        frames = io.load_event_frames(rundir, ev)
        if not frames:
            print(f"  ev {ev}: no camera images, skipped")
            return []
        onset_res = O.event_onset(frames, frames_after=self.a.frames_after)
        diffs = frame_diffs(frames, onset_res)
        del frames
        jobs = {}
        for c in diffs:
            for k, (raw, diff) in diffs[c].items():
                jobs[(c, k)] = self.pool.submit(self.camera_frame, ev, k, c, raw, diff)
        rows = []
        for k in onset_res["frames"]:
            rows.append(self.process_frame(run, ev, k, onset_res, diffs, jobs))
        return rows, onset_res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rundir")
    ap.add_argument("--events", default=None, help="e.g. 0,3,5-9 (default: all)")
    ap.add_argument("--out", default=None, help="output .sbc (default <outdir>/<run>_llmreco.sbc)")
    ap.add_argument("--outdir", default="/exp/e961/data/users/gputnam/llm_bubble_reco/output")
    ap.add_argument("--center", choices=["hough", "llm"], default="hough")
    ap.add_argument("--downselect", choices=["both", "greedy", "llm"], default="greedy")
    ap.add_argument("--train", action="store_true", help="prepend the cached few-shot training prefix")
    ap.add_argument("--model", default="azure/claude-sonnet-5-5")
    ap.add_argument("--model-patches", default=None)
    ap.add_argument("--model-centers", default=None)
    ap.add_argument("--model-matching", default=None)
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--frames-after", type=int, default=5)
    ap.add_argument("--hough-thresh", type=float, default=10.0, help="Hough noise threshold (ADU)")
    ap.add_argument("--camera-model", choices=["data", "render"], default="data")
    ap.add_argument("--billing", choices=["api", "subscription"], default="api",
                    help="api: LiteLLM proxy key ($, --max-cost applies); subscription: claude CLI "
                         "on the claude.ai login (Anthropic models only, usage limits instead of $)")
    ap.add_argument("--max-cost", type=float, default=20.0, help="$ cap (api billing only)")
    ap.add_argument("--workers", type=int, default=8)
    for name in ("NSIG", "ABS_THR", "AMIN", "NREF", "FALLBACK_FRAME", "COINC"):
        ap.add_argument(f"--onset-{name.lower().replace('_', '-')}", type=float, default=None)
    a = ap.parse_args()
    for name in ("NSIG", "ABS_THR", "AMIN", "NREF", "FALLBACK_FRAME", "COINC"):
        v = getattr(a, f"onset_{name.lower()}")
        if v is not None:
            setattr(O, name, type(getattr(O, name))(v))
    if a.billing == "subscription":
        for m in {a.model, a.model_patches, a.model_centers, a.model_matching} - {None}:
            cli_model(m)  # raises for non-Anthropic models
    run = os.path.splitext(os.path.basename(os.path.normpath(a.rundir)))[0]
    if a.out is None:
        os.makedirs(a.outdir, exist_ok=True)
        a.out = os.path.join(a.outdir, f"{run}_llmreco.sbc")
    for p in (a.out, a.out + ".calls.jsonl"):
        if os.path.exists(p):
            os.remove(p)  # Writer appends to an existing file
    evs = parse_events(a.events, io.list_events(a.rundir))
    try:
        r = Reco(a)
    except NotLoggedIn as e:
        print(f"{run}: {e}")
        return 1
    w = Writer(a.out, [c[0] for c in COLUMNS], [c[1] for c in COLUMNS], [c[2] for c in COLUMNS])
    print(f"{run}: {len(evs)} events -> {a.out}  (center={a.center}, downselect={a.downselect}, "
          f"train={a.train}, billing={a.billing}, models={r.models})")
    for ev in evs:
        t0 = time.time()
        try:
            res = r.process_event(a.rundir, ev)
        except BudgetExceeded as e:
            print(f"  stopping: {type(e).__name__}: {e}")
            break
        if not res:
            continue
        rows, o = res
        if rows:
            w.write({n: np.stack([row[n] for row in rows]) for n, _, _ in COLUMNS})
        nb = [rows[-1]["nbub"].tolist()] if rows else []
        print(f"  ev {ev}: onset {o['onset']} (flag {o['flag']}, cams {o['cam_onsets']}), "
              f"nbub(last frame) {nb}, {time.time() - t0:.0f}s, spent ${r.client.spent:.2f}", flush=True)
    del w
    if a.billing == "subscription":
        print(f"done; subscription billing (notional API-price estimate ${r.client.notional:.2f})")
    else:
        print(f"done; total LLM cost ${r.client.spent:.2f}")


if __name__ == "__main__":
    sys.exit(main())
