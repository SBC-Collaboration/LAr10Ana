"""Follow the gamma phot+compt rows in LAr_phys through every stage of the pipeline,
to find the stage where rows get lost or duplicated:

    raw Geant4 file(s)  ->  chunk ROOT files (chunk_root_format.py)
                        ->  part CSVs (readroot_list_gamma.py, *_info_scube_all_part{i}.csv)

Usage (on the Linux machine):
    python trace_pipeline_counts.py RAW_GLOB CHUNK_DIR SOURCE_TAG CHUNK_PREFIX
e.g. parallel run
    python trace_pipeline_counts.py \
        "/lzdata/runzezhang/result/GR_sims/gamma/cs137/run_119.6K_nd/gamma_p*.root" \
        /lzdata/runzezhang/result/GR_sims/gamma/cs137/run_119.6K_nd/chunked_root_files_cs137_parallel_ER/ \
        cs137 cs137
e.g. manual run
    python trace_pipeline_counts.py \
        /lzdata/runzezhang/result/GR_sims/dmx_Cs_5E6_ER.root \
        /lzdata/runzezhang/result/GR_sims/chunked_root_files_Cs_5E6_ER_new_jar/ \
        Cs Cs
SOURCE_TAG is the prefix of the chunk files (dmx_<SOURCE_TAG>_<i>.root);
CHUNK_PREFIX is the prefix of the part CSVs (<CHUNK_PREFIX>_gamma_1E6_info_scube_all_part<i>.csv).
"""
import glob
import os
import re
import sys

import numpy as np
import pandas as pd
import uproot

COLS = ["name", "Volume", "Process"]


def lar_inter(names, vols, procs):
    return (names == "gamma") & (vols == "LAr_phys") & np.isin(procs, ["phot", "compt"])


def count_root(path):
    n_rows = n_sel = 0
    for a in uproot.open(path)["tree"].iterate(COLS, library="np", step_size="200 MB"):
        n_rows += len(a["name"])
        n_sel += int(lar_inter(a["name"].astype(str), a["Volume"].astype(str), a["Process"].astype(str)).sum())
    return n_rows, n_sel


def num(p):
    return int(re.findall(r"(\d+)\D*$", os.path.basename(p))[0])


def main(raw_glob, chunk_dir, source_tag, part_prefix):
    raw = sorted(glob.glob(raw_glob)) or [raw_glob]
    r_rows = r_sel = 0
    for f in raw:
        a, b = count_root(f)
        r_rows += a; r_sel += b
    print(f"1. RAW      {len(raw):3d} file(s)  rows {r_rows:>10d}  LAr phot+compt {r_sel:>8d}")

    chunks = sorted(glob.glob(os.path.join(chunk_dir, f"dmx_{source_tag}_*.root")), key=num)
    c_rows = c_sel = 0
    per_chunk = {}
    for f in chunks:
        a, b = count_root(f)
        c_rows += a; c_sel += b; per_chunk[num(f)] = b
    print(f"2. CHUNKS   {len(chunks):3d} file(s)  rows {c_rows:>10d}  LAr phot+compt {c_sel:>8d}"
          f"   (numbers {min(per_chunk) if per_chunk else '-'}..{max(per_chunk) if per_chunk else '-'})")

    parts = sorted(glob.glob(os.path.join(chunk_dir, f"{part_prefix}_gamma_1E6_info_scube_all_part*.csv")), key=num)
    p_sel = 0
    per_part = {}
    for f in parts:
        d = pd.read_csv(f, usecols=["name", "Volume", "Process"])
        n = int(lar_inter(d["name"].astype(str).values, d["Volume"].astype(str).values,
                          d["Process"].astype(str).values).sum())
        p_sel += n; per_part[num(f)] = n
    print(f"3. PARTS    {len(parts):3d} file(s)                    LAr phot+compt {p_sel:>8d}"
          f"   (numbers {min(per_part) if per_part else '-'}..{max(per_part) if per_part else '-'})")

    print("\nper chunk -> part (LAr phot+compt rows); only mismatches are listed:")
    bad = 0
    for k in sorted(set(per_chunk) | set(per_part)):
        c, p = per_chunk.get(k), per_part.get(k)
        if c != p:
            bad += 1
            print(f"  #{k:3d}  chunk {c!s:>8}  part {p!s:>8}")
    if not bad:
        print("  none")
    print(f"\nlost RAW->CHUNKS: {r_sel - c_sel}   CHUNKS->PARTS: {c_sel - p_sel}")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
