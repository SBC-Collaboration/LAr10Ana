"""Count gamma interactions straight from the raw Geant4 ROOT files, skipping the
chunk -> CSV -> SN pipeline, so a parallel run and a single run can be compared.

Counts gamma rows with Process phot/compt in LAr_phys (the same rows SN_plot_both
counts), with and without the "bulk" cut, plus the number of events with such rows.

Usage (on the Linux machine):
    python compare_raw_counts.py RUN_DIR_OR_GLOB [RUN_DIR_OR_GLOB ...]
e.g.
    python compare_raw_counts.py \
        "/lzdata/runzezhang/result/GR_sims/gamma/cs137/run_119.6K_nd/gamma_p*.root" \
        /lzdata/runzezhang/result/GR_sims/dmx_Cs_5E6_ER_new_jar.root
"""
import glob
import sys

import numpy as np
import uproot

COLS = ["Event", "name", "Volume", "Process", "Parent ID", "X_post/mm", "Y_post/mm", "Z_post/mm"]


def count_file(path):
    tot = dict(rows=0, inter=0, inter_primary=0, inter_bulk=0, events=0, max_event=-1)
    events = set()
    for a in uproot.open(path)["tree"].iterate(COLS, library="np", step_size="200 MB"):
        name = a["name"].astype(str)
        vol = a["Volume"].astype(str)
        proc = a["Process"].astype(str)
        sel = (name == "gamma") & (vol == "LAr_phys") & np.isin(proc, ["phot", "compt"])
        r2 = a["X_post/mm"] ** 2 + a["Y_post/mm"] ** 2
        bulk = sel & (r2 <= 12100) & (a["Z_post/mm"] >= 422) & (a["Z_post/mm"] <= 592)
        tot["rows"] += len(name)
        tot["inter"] += int(sel.sum())
        tot["inter_primary"] += int((sel & (a["Parent ID"] == 0)).sum())
        tot["inter_bulk"] += int(bulk.sum())
        events.update(np.unique(a["Event"][sel]).tolist())
        tot["max_event"] = max(tot["max_event"], float(a["Event"].max()))
    tot["events"] = len(events)  # per file; event ids restart in every parallel file
    return tot


def main(args):
    for arg in args:
        files = sorted(glob.glob(arg)) or [arg]
        print(f"\n== {arg}  ({len(files)} file(s))")
        grand = dict(rows=0, inter=0, inter_primary=0, inter_bulk=0, events=0)
        for f in files:
            t = count_file(f)
            for k in grand:
                grand[k] += t[k]
            print(f"  {f.split('/')[-1]:30s} rows {t['rows']:>10d}  LAr phot+compt {t['inter']:>8d}"
                  f"  primary {t['inter_primary']:>8d}  bulk {t['inter_bulk']:>8d}"
                  f"  events {t['events']:>7d}  max Event {t['max_event']:.0f}")
        print(f"  TOTAL rows {grand['rows']}  LAr phot+compt {grand['inter']}  primary {grand['inter_primary']}"
              f"  bulk {grand['inter_bulk']}  events {grand['events']}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["gamma_p*.root"])
