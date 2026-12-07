"""Compare gamma interactions in the LAr: old geometry vs new geometry.

Reads the part CSVs that readroot_list_gamma.py / readroot_list_Cs_gamma.py wrote into
the chunk folders (<prefix>_gamma_1E6_info_scube_all_part<i>.csv), the same files
SN_plot_both.py reads. Those CSVs hold every gamma step that ended in a photoelectric
("phot") or Compton ("compt") interaction, so this script counts gammas that INTERACT
in LAr_phys. Gammas that cross the LAr without interacting are not in the CSVs.

Per dataset, per million simulated events:
  LAr interactions (rows)            = SN_plot_both "all" count
  primary LAr interactions (rows)    = SN_plot_both "primary" count
  gamma tracks interacting in LAr    each track once, at its first LAr interaction
  primary gammas interacting in LAr  (Parent ID 0), split by their energy at the
     - unscattered                   first LAr interaction: still the source energy
                                     (no interaction anywhere before), or
     - scattered before              lower (Compton-scattered on the way in)
  events with a LAr interaction
plus NEW/OLD ratios with statistical errors, and a plot of the energy at the first
LAr interaction of the primary gammas.

volume = ""     : all of LAr_phys
volume = "bulk" : interaction point R <= 110 mm and 422 <= Z <= 592 mm (as SN_plot_both)
volume = "dome" : interaction point Z >= 592 mm
"""
import os
import re

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

GR = "/lzdata/runzezhang/result/GR_sims/"

# label: (chunk folder, part CSV prefix, number of chunks to try, simulated events or run_info.txt path)
DATASETS = {
    "OLD": (GR + "chunked_root_files_Cs_5E6_ER/", "Cs", 100, 5e6),
    "NEW": (GR + "gamma/cs137/run_119.6K_nd/chunked_root_files_cs137_parallel_ER/", "cs137", 100,
            GR + "gamma/cs137/run_119.6K_nd/run_info.txt"),
}
COLS = ["Event", "name", "Parent ID", "Track ID", "Step ID", "PreKinetic/MeV",
        "Volume", "Process", "X_post/mm", "Y_post/mm", "Z_post/mm"]


class GammaLArCompare:
    def __init__(self, datasets=DATASETS, volume="", tol_kev=1.0, plot=True,
                 plot_path=GR + "plot/"):
        self.volume = volume
        self.tol_kev = tol_kev
        self.plot_path = plot_path
        self.results, self.first_primary, self.n_events, self.e0 = {}, {}, {}, {}
        for label, (path, prefix, n_chunks, events) in datasets.items():
            df = self.read_parts(label, path, prefix, n_chunks)
            self.n_events[label] = self.event_count(label, events)
            self.results[label] = self.summarise(label, df)
        self.print_table()
        if plot:
            self.plot_first_energy()

    # ------------------------------------------------------------------ reading
    def read_parts(self, label, path, prefix, n_chunks):
        parts, loaded = [], 0
        for i in range(1, n_chunks + 1):
            f = path + f"{prefix}_gamma_1E6_info_scube_all_part{i}.csv"
            try:
                d = pd.read_csv(f, usecols=lambda c: c in COLS)
            except FileNotFoundError:
                continue  # missing part: skip it (as SN_plot_both)
            d["part"] = i  # old parts number events per chunk, so keep events apart by part
            parts.append(d)
            loaded += 1
        if not parts:
            raise FileNotFoundError(f"{label}: no part CSVs found in {path} with prefix {prefix}")
        df = pd.concat(parts, ignore_index=True)
        print(f"{label}: {loaded} parts loaded from {path}, {len(df)} rows")
        df["name"] = df["name"].astype(str)
        df["Volume"] = df["Volume"].astype(str)
        df["Process"] = df["Process"].astype(str)
        return df

    def event_count(self, label, events):
        if isinstance(events, str):  # run_info.txt from run_gamma.sh
            m = re.findall(r"processed (\d+) / (\d+)", open(events).read())
            if not m:
                raise ValueError(f"{label}: no 'processed N / N' line in {events}")
            n = float(m[-1][0])
        else:
            n = float(events)
        print(f"{label}: {n:.7g} simulated events")
        return n

    # ------------------------------------------------------------------ selection
    def volume_cut(self, df):
        if self.volume == "bulk":
            return ((df["X_post/mm"] ** 2 + df["Y_post/mm"] ** 2 <= 12100)
                    & df["Z_post/mm"].between(422, 422 + 170))
        if self.volume == "dome":
            return df["Z_post/mm"] >= 422 + 170
        return pd.Series(True, index=df.index)

    def summarise(self, label, df):
        inter = df[(df["name"] == "gamma") & df["Process"].isin(["phot", "compt"])
                   & (df["Volume"] == "LAr_phys")]
        inter = inter[self.volume_cut(inter)]
        prim = inter[inter["Parent ID"] == 0]

        # source energy: highest primary energy seen (unscattered primaries carry it)
        e0 = float(df.loc[df["Parent ID"] == 0, "PreKinetic/MeV"].max())
        self.e0[label] = e0

        keys = ["part", "Event", "Track ID"]
        first = inter.sort_values("Step ID").drop_duplicates(keys, keep="first")
        first_prim = first[first["Parent ID"] == 0]
        unscat = first_prim["PreKinetic/MeV"] >= e0 - self.tol_kev / 1000.0
        self.first_primary[label] = first_prim["PreKinetic/MeV"].to_numpy() * 1000.0  # keV

        print(f"{label}: source energy {e0 * 1000:.1f} keV")
        return {
            "LAr interactions (rows)": len(inter),
            "primary LAr interactions (rows)": len(prim),
            "gamma tracks interacting in LAr": len(first),
            "primary gammas interacting in LAr": len(first_prim),
            "  unscattered (E = source energy)": int(unscat.sum()),
            "  scattered before": int((~unscat).sum()),
            "events with a LAr interaction": int(inter[["part", "Event"]].drop_duplicates().shape[0]),
        }

    # ------------------------------------------------------------------ output
    def print_table(self):
        labels = list(self.results)
        ref = labels[0]
        cut = self.volume or "all LAr"
        print(f"\nvolume: {cut}   (rates per 1M simulated events; ratios relative to {ref})")
        head = f"{'':36s}" + "".join(f"{l + ' count':>14s}{'per 1M':>10s}" for l in labels)
        head += "".join(f"{l + '/' + ref:>18s}" for l in labels[1:])
        print(head)
        for k in self.results[ref]:
            line = f"{k:36s}"
            for l in labels:
                c = self.results[l][k]
                line += f"{c:>14d}{c / self.n_events[l] * 1e6:>10.1f}"
            c0 = self.results[ref][k]
            for l in labels[1:]:
                c = self.results[l][k]
                if c and c0:
                    r = (c / self.n_events[l]) / (c0 / self.n_events[ref])
                    line += f"{r:>10.3f} +- {r * np.sqrt(1 / c + 1 / c0):.3f}"
                else:
                    line += f"{'-':>18s}"
            print(line)

    def plot_first_energy(self):
        emax = max(self.e0.values()) * 1000 + 20
        bins = np.arange(0, emax + 2, 2)  # 2 keV bins
        fig, ax = plt.subplots(figsize=(8, 5))
        for label, e in self.first_primary.items():
            w = np.full(len(e), 1e6 / self.n_events[label])
            ax.hist(e, bins=bins, weights=w, histtype="step", lw=1.5,
                    label=f"{label} ({len(e)} primaries)")
        ax.set_xlabel("Primary gamma energy at first LAr interaction [keV]")
        ax.set_ylabel("Counts per 1M simulated events / 2 keV")
        ax.set_yscale("log")
        ax.set_title(f"Cs-137 primaries interacting in LAr ({self.volume or 'all LAr'})")
        ax.legend()
        fig.tight_layout()
        out = self.plot_path + f"gamma_first_LAr_old_vs_new_{self.volume or 'all'}.pdf"
        os.makedirs(self.plot_path, exist_ok=True)
        fig.savefig(out)
        print("plot saved to", out)
        plt.show()


if __name__ == "__main__":
    GammaLArCompare(volume="")
    # GammaLArCompare(volume="bulk")
