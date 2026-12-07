"""Compare two simulation outputs in sim_outputs/ (written by Custom_Claude/SN_plot_both.py), using
the same quantities Wrapup_analysis_claude_v1.calculate_rejection_by_row_v2 takes from them.

The left axis of gamma_rejection_plot_PSN_v3/v4 is
    Rejection Rate KeV = Clean Rate [mHz] / (Rate_factor * total primary energy [keV])
so for the same experimental data the two plots differ by the ratio of
    Rate_factor * total primary energy        (pure pkl: [0] * [6][0])
The right axis is set from the ratio KeV / Xenon Abs, which uses
    Rate_factor_doped * total Xe counts       (doped pkl: [0] * [2][0])

Set the two configurations A and B below (same fields as a sim_matrix row in the Wrapup).
Usage (on the Linux machine):  python compare_sim_pkl.py [volume]    (volume default "bulk")
"""
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim_naming

volume = sys.argv[1] if len(sys.argv) > 1 else "bulk"
CONFIGS = {
    "A: old jar, single": dict(source="Cs", jar="old", cut="old", parallel=False, temperature=119.6,
                               N_nd=5e6, N_dp=1e8),
    "B: new jar, parallel": dict(source="Cs", jar="new", cut="new", parallel=True, temperature=119.6,
                                 N_nd=5e6, N_dp=1e8),
}
FILES = {}
for label, c in CONFIGS.items():
    FILES[label] = {
        kind: sim_naming.output_path(c["source"], volume, c["jar"], c["cut"], c["parallel"],
                                     c["temperature"], n, doped)
        for kind, doped, n in (("pure", False, c["N_nd"]), ("doped", True, c["N_dp"]))
    }

res = {}
for label, f in FILES.items():
    print(f"\n=== {label}")
    r = {}
    with open(f["pure"], "rb") as fh:
        p = pickle.load(fh)
    edges = p[1][0][1]
    r["Rate_factor"] = p[0]
    r["all counts"] = p[2][0]
    r["primary counts"] = p[5][0]
    r["primary energy [keV]"] = p[6][0]
    r["PK denominator [mHz*keV]"] = p[0] * p[6][0]          # Rate_factor * total primary energy
    r["first-bin entries (all)"] = p[1][0][0][0]             # entries with ER_near < 1 keV
    print(f"  pure : {f['pure']}")
    print(f"         energy bins {len(edges) - 1}, {edges[0]:g} to {edges[-1]:g} keV, width {edges[1] - edges[0]:g} keV")
    try:
        with open(f["doped"], "rb") as fh:
            d = pickle.load(fh)
        r["doped Rate_factor"] = d[0]
        r["Xe counts"] = d[2][0]
        r["PX denominator [mHz]"] = d[0] * d[2][0]           # Rate_factor_doped * Xe counts
        print(f"  doped: {f['doped']}")
    except FileNotFoundError:
        print(f"  doped: NOT FOUND {f['doped']}")
    for k, v in r.items():
        print(f"  {k:28s} {v:.6g}")
    res[label] = r

a, b = list(res)
print(f"\nratio {b} / {a}  (rejection scales with the INVERSE of the denominators)")
for k in res[a]:
    if k in res[b] and res[a][k]:
        print(f"  {k:28s} {res[b][k] / res[a][k]:.4g}")
if "PK denominator [mHz*keV]" in res[a]:
    x = res[a]["PK denominator [mHz*keV]"] / res[b]["PK denominator [mHz*keV]"]
    print(f"\nexpected left-axis change (same experiment, same rate_factor): x{x:.3g}")
