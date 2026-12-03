"""Package Mitsuba renders into a data-like SBC-25 run directory for run_reco.py, and score the output.

    python package_renders.py [--nevents 10] [--seed 1] [--kmin 1] [--kmax 3] [--split test]
        [--nframes 50] [--onset 30] [--onset-jitter 0] [--noise 0] [--outdir DIR] [--name RUN]
    python run_reco.py DIR/RUN --camera-model render
    python package_renders.py --score RUN_llmreco.sbc --run DIR/RUN

Events are synthetic composites from training.make_composites (renders of the chosen split, all
three views visible, bubbles >= MIN_SEP px apart in every view). Each event directory holds
cam{c}-img{kk}.png (8-bit grayscale, 1280x800, like data): frames before the onset are the empty
scene, frames from the onset on are the composite (static bubbles). cam{c}-info.csv files with
the data header are written so GetEvent treats the cameras as present. <run>/truth.json holds
per event the render ids, positions (render units, cm), onset frame, and per-view truth centres.
The default run name 00000000_<seed> parses as a runid.
"""
import argparse
import io
import json
import os

import numpy as np
from PIL import Image
from sbcbinaryformat import Streamer

import renders
import training as T

CAMS = (1, 2, 3)
OUTDIR = "/exp/e961/data/users/gputnam/llm_bubble_reco/render_runs"
INFO_HEADER = ",timestamp,pts,timediff,skipped,pixdiff\n"


def png_bytes(img):
    buf = io.BytesIO()
    Image.fromarray(np.clip(np.rint(img), 0, 255).astype(np.uint8), "L").save(buf, format="PNG")
    return buf.getvalue()


def write_info(path, nframes, t0=0.0, dt_us=9997):
    with open(path, "w") as f:
        f.write(INFO_HEADER)
        for k in range(nframes):
            f.write(f"{k},{t0 + k * dt_us * 1e-6:.9f},{k * dt_us},{dt_us},0,{int(k > 0)}\n")


def package(a):
    entries = T.load_truth()
    byid = T.entry_by_id(entries)
    events = T.make_composites(entries, a.split, a.nevents, a.seed, kmin=a.kmin, kmax=a.kmax)
    if len(events) < a.nevents:
        print(f"warning: only {len(events)} composites found")
    rundir = os.path.join(a.outdir, a.name or f"00000000_{a.seed}")
    os.makedirs(rundir, exist_ok=True)
    rng = np.random.default_rng(a.seed)
    truth = {"split": a.split, "seed": a.seed, "nframes": a.nframes, "noise": a.noise,
             "unit": "cm", "camera_model": "render", "events": []}
    for ev, comp in enumerate(events):
        es = [byid[i] for i in comp["ids"]]
        onset = a.onset + (int(rng.integers(-a.onset_jitter, a.onset_jitter + 1)) if a.onset_jitter else 0)
        evdir = os.path.join(rundir, str(ev))
        os.makedirs(evdir, exist_ok=True)
        for c in CAMS:
            img, bg = renders.composite([tuple(e["pos"]) for e in es], c)
            static = None if a.noise > 0 else (png_bytes(bg), png_bytes(img))  # encode once
            for k in range(a.nframes):
                if static:
                    data = static[k >= onset]
                else:
                    data = png_bytes((img if k >= onset else bg) + rng.normal(0, a.noise, img.shape))
                with open(os.path.join(evdir, f"cam{c}-img{k:02d}.png"), "wb") as f:
                    f.write(data)
            write_info(os.path.join(evdir, f"cam{c}-info.csv"), a.nframes)
        truth["events"].append(dict(ev=ev, ids=comp["ids"], onset=onset, nbub=len(es),
                                    pos=[e["pos"] for e in es],
                                    centers={c: [e["views"][str(c)]["center"] for e in es] for c in CAMS}))
        print(f"  ev {ev}: {len(es)} bubbles, onset {onset}")
    with open(os.path.join(rundir, "truth.json"), "w") as f:
        json.dump(truth, f, indent=1)
    print(f"wrote {len(events)} events -> {rundir}")


def _nearest(truth_pos, xyz):
    """Per truth position, distance to the nearest reconstructed point (NaN if none)."""
    xyz = xyz[np.all(np.isfinite(xyz), axis=1)]
    if not len(xyz):
        return np.full(len(truth_pos), np.nan)
    return np.linalg.norm(truth_pos[:, None, :] - xyz[None], axis=2).min(axis=1)


def score(a):
    with open(os.path.join(a.run, "truth.json")) as f:
        truth = {e["ev"]: e for e in json.load(f)["events"]}
    d = Streamer(a.score).to_dict()
    sels = [s for s in ("greedy", "llm") if np.any(d[f"{s}_n"] >= 0)]
    print(f"{'ev':>3} {'frame':>5} {'onset(true)':>11} {'nbub c1/c2/c3 (true)':>21} "
          + " ".join(f"{s + ' n / max dist [cm]':>24}" for s in sels))
    tot = {s: [] for s in sels}
    nbub_ok = n = 0
    for ev in sorted(set(d["ev"].tolist())):
        if ev not in truth:
            continue
        rows = np.flatnonzero(d["ev"] == ev)
        i = rows[np.argmax(d["frame"][rows])]  # last processed frame
        t = truth[ev]
        tp = np.asarray(t["pos"], float)
        nb = d["nbub"][i].tolist()
        n += 1
        nbub_ok += all(x == t["nbub"] for x in nb)
        line = f"{ev:>3} {d['frame'][i]:>5} {d['onset_frame'][i]:>5} ({t['onset']:>2})  " \
               f"{'/'.join(map(str, nb)):>14} ({t['nbub']})"
        for s in sels:
            ns = int(d[f"{s}_n"][i])
            dist = _nearest(tp, d[f"{s}_xyz"][i][:max(ns, 0)])
            tot[s].append(dist)
            line += f" {ns:>14} / {np.nanmax(dist) if np.isfinite(dist).any() else np.nan:>6.2f}"
        print(line)
    print(f"\n{n} events: nbub == truth on all cameras in {nbub_ok}/{n}")
    for s in sels:
        dist = np.concatenate(tot[s]) if tot[s] else np.array([])
        found = np.isfinite(dist) & (dist < a.tol)
        print(f"{s}: {found.sum()}/{len(dist)} truth bubbles reconstructed within {a.tol} cm; "
              f"median distance {np.nanmedian(dist) if np.isfinite(dist).any() else np.nan:.2f} cm")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nevents", type=int, default=10)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--kmin", type=int, default=1, help="min bubbles per event")
    ap.add_argument("--kmax", type=int, default=3, help="max bubbles per event")
    ap.add_argument("--split", choices=["test", "train"], default="test",
                    help="render split (train positions are the few-shot examples)")
    ap.add_argument("--nframes", type=int, default=50, help="frames per camera (<=100, GetEvent naming)")
    ap.add_argument("--onset", type=int, default=30, help="first frame with the bubbles")
    ap.add_argument("--onset-jitter", type=int, default=0, help="onset drawn uniformly in onset +- jitter")
    ap.add_argument("--noise", type=float, default=0.0, help="Gaussian pixel noise sigma (ADU)")
    ap.add_argument("--outdir", default=OUTDIR)
    ap.add_argument("--name", default=None, help="run name (default 00000000_<seed>)")
    ap.add_argument("--score", default=None, metavar="RECO.sbc", help="score run_reco.py output instead")
    ap.add_argument("--run", default=None, help="packaged run directory (with --score)")
    ap.add_argument("--tol", type=float, default=1.0, help="match tolerance for --score (cm)")
    a = ap.parse_args()
    if a.score:
        if not a.run:
            ap.error("--score needs --run")
        score(a)
    else:
        if not 0 < a.nframes <= 100 or not 10 < a.onset < a.nframes:
            ap.error("need 0 < nframes <= 100 and 10 < onset < nframes")
        package(a)


if __name__ == "__main__":
    main()
