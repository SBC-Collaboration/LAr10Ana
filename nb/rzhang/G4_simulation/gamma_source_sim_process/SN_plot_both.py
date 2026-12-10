import pandas as pd
import matplotlib.pyplot as plt
import csv
import numpy as np
import os
import sys
import pickle
from matplotlib.patches import Rectangle, Circle

# shared folder / file naming (also used by Backgrounds/Wrapup_analysis_claude_v1.py)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assistant_function"))
import sim_naming


class SN():
    # Bulk volume boundaries [mm] in G4 coordinates, used by region_cut() and draw_bulk_box()
    #   bulk_r : radius of the bulk cylinder
    #   bulk_z : (bottom, top) of the bulk; the dome is above the top, the bottom region below
    REGIONS = {
        "new": {"bulk_r": 110.0, "bulk_z": (405.9, 566.42)},   # CAD jars, 2026-11 update
        "old": {"bulk_r": 110.0, "bulk_z": (422.0, 592.0)},     # 170 mm bulk starting at z = 422
    }

    def __init__(self, doped=False, source="Cs", volume="", parallel=True, jar="new", cut="new",
                 temperature=119.6, num_chunks=120):
        # doped       : False = normal analysis, True = Xe-doped analysis
        # source      : "Cs"/"cs137" or "Co"/"co60"
        # volume      : "" (all LAr), "bulk", "dome" or "bottom"; boundaries in region_cut()
        # parallel    : True = parallel runs (run_gamma.sh), False = single runs
        # jar         : which simulation files are read: "new" (_new_jar folders for single runs)
        #               or "old"; parallel runs exist only with "new"
        # cut         : which region boundaries are applied: "new" or "old" (independent of jar,
        #               e.g. jar="new", cut="old" to check the old cut on the new geometry)
        # temperature : 119.6 by default; change to 116.7 by hand for the 116.7 K runs
        # num_chunks  : parts 1..num_chunks are tried; missing parts are skipped
        # The number of simulated events and the source rates are set in read_files().
        # Folders and output file names come from assistant_function/sim_naming.py.
        # v2: change back to 2 backgrounds but with finer definitions
        # v4 kill duplicated NRERs
        self.doped = doped
        self.source = source
        self.volume = volume
        self.parallel = parallel
        self.jar = jar
        self.cut = cut
        self.temperature = temperature

        # part CSV folders and file prefix (<info_prefix>_gamma_1E6_info_..._part<i>.csv)
        self.base_path, self.doped_path, self.info_prefix = sim_naming.chunk_paths(
            source, parallel, temperature, jar)
        self.base_path2 = self.base_path
        if self.doped:
            self.base_path = self.doped_path
        self.out_tag = ""  # extra tag added to plot and txt file names ("" = none)
        print(f"reading {self.base_path} (prefix {self.info_prefix}); "
              f"volume cut '{volume or 'all LAr'}' with {self.cut}-geometry boundaries")

        self.plot_path = '/lzdata/runzezhang/result/GR_sims/plot/'
        self.false_1 = "PN_false1.csv"
        self.false_2 = "PN_false2.csv"
        self.signal = "PN_sig.csv"
        self.name1 = "Correlated ER Background"
        self.name2 = "Hard Scatter Background"
        self.name = "Backgrounds"
        self.plot_name = self.name+"PN_1E6_wt_gamma_outside.pdf"
        self.gamma_bkg_path = self.plot_path+f"{self.source}_gamma position_distribution.pdf"
        self.pho_threshold = 100

        cols = ["Event","name", "R/mm", "Z/mm", "Volume", "Process", "ER_near/eV", "Multiplicity"]

        self.df_primary_list = []
        self.df_all_list = []
        self.df_phot_list = []



        #982 statics false 1
        loaded = 0
        for i in range(1, num_chunks + 1):
        # for i in range(1, 26):
        # for i in range(26, 54):
            try:
        # for i in range(1, 11):
                self.main_body(i)
                loaded += 1
            except FileNotFoundError as e:
                # missing part: skip it
                print(f"part {i} not found, skipped")
                continue
            except Exception as e:
                print(f"part {i} failed:", e)
                continue
        # self.main_body(1)
        print(f"{loaded} parts loaded (tried 1..{num_chunks})")
        if loaded == 0:
            raise RuntimeError(f"no parts loaded from {self.base_path} (prefix {self.info_prefix}); "
                               "see the messages above")

        self.combine_df()
        self.data_analysis()


    def main_body(self,i):
        print(i)
        self.false_1 = f"{self.source}PN_1E7_false1_part{i}.csv"
        self.false_2 = f"{self.source}_1E7_false2_part{i}.csv"
        self.false_3 = f"{self.source}_1E7_false3_part{i}.csv"
        self.false_gamma_1 = f"{self.source}_gamma_1E7_false1_part{i}.csv"
        self.signal = f"{self.source}_1E7_sig_part{i}.csv"

        # self.info_primary_path = self.base_path + f"{self.source}_gamma_1E6_info_primary_scube_part{i}.csv"
        # self.info_all_path = self.base_path + f"{self.source}_gamma_1E6_info_scube_all_part{i}.csv"
        # self.info_phot_path = self.doped_path + f"{self.source}_gamma_1E6_info_scube_phot_part{i}.csv"


        self.info_primary_path = self.base_path + f"{self.info_prefix}_gamma_1E6_info_primary_scube_part{i}.csv"
        self.info_all_path = self.base_path + f"{self.info_prefix}_gamma_1E6_info_scube_all_part{i}.csv"
        self.info_phot_path = self.doped_path + f"{self.info_prefix}_gamma_1E6_info_scube_phot_part{i}.csv"



        self.false_1_path = self.base_path + self.false_1
        self.false_2_path = self.base_path + self.false_2
        self.false_3_path = self.base_path + self.false_3
        self.false_gamma_1_path = self.base_path2 + self.false_gamma_1
        self.signal_path = self.base_path + self.signal

        self.ini_path = self.base_path+ f"{self.source}_1E7_ini_part{i}.csv"
        self.ar_ke_path = self.base_path + f"{self.source}_1E7_ke_part{i}.csv"
        self.ar_ke_alter_path = self.base_path + f"{self.source}_1E7_ke_part{i}.csv"


        self.read_files()


        # self.read_files_s_to_N1()

# main funtion we use
    def read_files(self):
        self.original_Activity = 5 # original activity in the paper
        self.Activity = 5  # source practical activity in mivro curie for 50 bubbles/hour


        if self.source in ("Cs", "cs137"):
            self.gamma_rate = 2.44e6
        elif self.source in ("Co", "co60"):
            self.gamma_rate = 2.0 * 7.31e4  # /s
        elif self.source =="Ba":
            self.gamma_rate = 2.58*1.67e4 # /s
        elif self.source == "Th":
            self.gamma_rate = 1.75 * 1.74e5  # /s
        elif self.source=="Hot_Cs":
            self.gamma_rate = 1.8e7  # /s $ hot
        else:
            raise ValueError(f"no gamma rate defined for source '{self.source}'")

        # number of simulated Geant4 events of the dataset being read (set by hand):
        # G4_events_gamma: normal (non-doped) analysis, write_sims_results
        #   parallel cs137 run (run_gamma.sh): 4999995, see "processed N / N" in run_info.txt
        #   single 5E6 runs: 5E6
        # self.G4_events_gamma = 4999995
        self.G4_events_gamma = 5E6
        # G4_phot_gamma: doped / photo-absorption analysis, write_doped_sims_results(_v2)
        self.G4_phot_gamma = 1E8
        self.ambient_bubble = 5 # /h
        if not self.doped:
            # read both files first, so a part is never half-added
            temp_df_primary = pd.read_csv(self.info_primary_path)
            temp_df_all = pd.read_csv(self.info_all_path)
            self.df_primary_list.append(temp_df_primary)
            self.df_all_list.append(temp_df_all)
        else:
            temp_df_phot = pd.read_csv(self.info_phot_path)
            # print("phot temp", temp_df_phot)
            self.df_phot_list.append(temp_df_phot)

    def combine_df(self):
        # concatenate all parts, then apply the geometry (volume) cut once; every analysis
        # function after this works on the cut data
        if not self.doped:
            self.merged_df_primary = self.apply_region_cut(
                pd.concat(self.df_primary_list, ignore_index=True), "primary")
            self.merged_df_all = self.apply_region_cut(
                pd.concat(self.df_all_list, ignore_index=True), "all")
        else:
            # self.merged_df_phot = self.df_phot_list[0]  # usually photo_list only has 1 chunked file
            self.merged_df_phot = self.apply_region_cut(
                pd.concat(self.df_phot_list, ignore_index=True), "phot")

    def apply_region_cut(self, df, name):
        cut = df[self.region_cut(df)].reset_index(drop=True)
        print(f"{name} rows: {len(df)} read, {len(cut)} after the '{self.volume or 'all LAr'}' cut")
        return cut

    def data_analysis(self):
        if not self.doped:
            print("NORMAL analysis")
            #position distributions histogram, dependisng on step number
            # self.read_positions()
            # self.read_positions_2d_hist()
            # self.read_positions_zslice()
            #mulitipliciy distribtuion depending on events
            # self.read_multiplicity()
            # self.read_Ar_multiplicity()
            # ER distribution per row
            # self.read_ER_Ar_CF()
            # self.read_ER_Ar_CF_per_deposit_rate()
            # self.read_ER_Ar_CF_per_deposit_rate_cumulative()
            # self.read_ER_CF_per_deposit_rate_cumulative()
            # self.read_ER_Ar_CF_1d_sum()
            # self.read_ER_Ar_CF_2d_sum()
            # self.read_ER_Ar_CF_1d_sum_rate()
            # self.read_ER_Ar_CF_1d_sum_rate_cummulative()
            # self.read_ER_Ar_CF_1d_sum_counts()

            # self.read_emit_spectrum()
            # self.gamma_rejection_rate_per_keV_vs_Setiz()
            # self.gamma_rejection_rate_vs_Setiz()


            # self.find_boundary(plot=True)
            # self.find_boundary()
            # self.write_sims_results()
            self.write_sims_results(plot=True)
            # self.write_sims_results_thesis()


        else:
            print("doping analysis")
            #doped analyasis

            # self.read_ER_Ar_doped()
            # self.write_doped_sims_results()

            self.write_doped_sims_results_v2(self.merged_df_phot, bin_start_mev=0, bin_end_mev=0.4, bin_width_mev=0.0005, plot=True)
            # where the gammas are absorbed by xenon (positions in the LAr):
            # self.find_boundary_xenon()
            # self.find_boundary_xenon(k_shell_only=True)

            # photo process analysis
            # self.read_ER_Ar_pho_per_deposit_rate()
    def read_emit_spectrum(self):
        df_init_emit = self.merged_df_primary[(self.merged_df_primary["Volume"] == 'calibration_Be_phys') & (
                    self.merged_df_primary["name"] == 'gamma') & (self.merged_df_primary["Step ID"] == 1)]
        fig, ax = plt.subplots()
        hist_counts, hist_edges, _ = ax.hist(df_init_emit["PreKinetic/MeV"] * 1000, bins=600, range=(0, 600))
        for i in range(len(hist_counts)):
            if hist_counts[i] != 0:
                print(hist_counts[i], "counts", hist_edges[i], "keV")
        ax.set_xlabel("Gamma Energy/keV")
        ax.set_ylabel("Counts")
        ax.set_yscale("log")
        plt.savefig(self.plot_path + f"{self.source}_init_spectrum{self.out_tag}.pdf")

    def read_positions(self):
        max_multi_num = self.merged_df["Multiplicity"].max()
        print(max_multi_num)
        self.mutiplicity_list =[]
        for i in range(1,max_multi_num+1,1):
            temp_df = self.merged_df[self.merged_df["Multiplicity"]==i][["R/mm","Z/mm"]]
            temp_list = temp_df.to_numpy()
            self.mutiplicity_list.append(temp_list)

        # self.cmap =  plt.cm.plasma
        fig, ax = plt.subplots()

        sc=ax.scatter(self.merged_df["R/mm"],self.merged_df["Z/mm"],
        c=self.merged_df["Multiplicity"],   # color comes from data
        cmap="plasma",
        s=5,
        alpha=0.7)

        ax.plot([189.95,189.95, 0.8485], [0,663.22, 714.03], color="red")
        ax.plot([114.98,114.98, 0.75575], [0,587.01, 617.78], color="blue")
        ax.plot([99.01,99.01, 4.34], [0,366.49, 399.82], color="red")
        self.draw_bulk_box(ax, x_axis="r", edgecolor="green")

        ax.set_xlabel("R [mm]")
        ax.set_ylabel("Z [mm]")
        cbar = plt.colorbar(sc, ax=ax)
        cbar.set_label("Scatter Order")
        plt.savefig(self.plot_path+f"Co_1E5_position{self.out_tag}.pdf")

    def read_positions_zslice(self):
        z_slice = self.merged_df[(self.merged_df["Z/mm"]>=450)&(self.merged_df["Z/mm"]<=550)]

        fig, ax = plt.subplots()
        # self.cmap =  plt.cm.plasma
        sc = ax.hist2d(z_slice["X/mm"], z_slice["Y/mm"], bins=50,
                       cmap="plasma", norm="log", alpha=0.7)
        self.draw_bulk_box(ax, x_axis="xy")
        ax.set_aspect("equal")

        ax.set_xlabel("X [mm]")
        ax.set_ylabel("Y [mm]")

        cbar = plt.colorbar(sc[3], ax=ax)
        cbar.set_label("Counts(log)")
        plt.savefig(self.plot_path + f"Co_1E5_zslice_position_density{self.out_tag}.pdf")

    def read_positions_2d_hist(self):
        max_multi_num = self.merged_df["Multiplicity"].max()
        print(max_multi_num)
        self.mutiplicity_list =[]
        for i in range(1,max_multi_num+1,1):
            temp_df = self.merged_df[self.merged_df["Multiplicity"]==i][["R/mm","Z/mm"]]
            temp_list = temp_df.to_numpy()
            self.mutiplicity_list.append(temp_list)

        # self.cmap =  plt.cm.plasma
        fig, ax = plt.subplots()

        sc=ax.hist2d(self.merged_df["R/mm"],self.merged_df["Z/mm"],bins=50,
        cmap="plasma",norm="log",alpha=0.7)

        ax.plot([189.95,189.95, 0.8485], [0,663.22, 714.03], color="red")
        ax.plot([114.98,114.98, 0.75575], [0,587.01, 617.78], color="blue")
        ax.plot([99.01,99.01, 4.34], [0,366.49, 399.82], color="red")
        self.draw_bulk_box(ax, x_axis="r", edgecolor="green")

        ax.set_xlabel("R [mm]")
        ax.set_ylabel("Z [mm]")
        ax.set_xlim(0,200)
        ax.set_ylim(-100,800)
        cbar = plt.colorbar(sc[3], ax=ax)
        cbar.set_label("Counts(log)")
        plt.savefig(self.plot_path+f"Co_1E5_position_density{self.out_tag}.pdf")


    def read_multiplicity(self):
        multiplicity= self.merged_df.groupby("Event")["Multiplicity"].max()
        max_m = self.merged_df["Multiplicity"].max()
        print(max_m)
        bins = np.arange(1, max_m + 2)
        fig,ax = plt.subplots()
        ax.hist(multiplicity, bins= bins, align="left", rwidth=0.9, density=True)

        ax.set_xlabel("Multiplicity")
        ax.set_ylabel("Probability")
        plt.savefig(self.plot_path+f"Co_1E7_multi{self.out_tag}.pdf")
    def read_ER_Ar_doped(self):
        # per energy deposition
        # the sum is per event

        ER_Ar = self.merged_df[self.merged_df["Volume"] == "LAr_phys"]["PreKinetic/MeV"] * 1000
        # the first peak
        print(self.merged_df[(self.merged_df["Volume"] == "LAr_phys")&(self.merged_df["PreKinetic/MeV"].between(0.0025,0.0040))])
        fig, ax = plt.subplots(1, 3, figsize=(14, 4))
        # ax[0].hist(ER_Ar, bins=60,range= (0,600),align="left")
        array = ax[0].hist(ER_Ar, bins=1400, range=(0, 700), align="left")
        print("counts", array[0][:20])
        print("bins", array[1][:20])
        # bins=12000, range=(0, 1200))
        ax[0].set_xlabel("photo absorption of Ar [keV] ")
        ax[0].set_ylabel("Counts")
        ax[0].set_yscale("log")
        # ax[0].set_title("Co source - 1332 keV gamma")
        ax[0].set_title(f"{self.source} source")


        plt.savefig(self.plot_path + f"{self.source}_1E6_ar_photo{self.out_tag}.pdf")

    def read_Ar_multiplicity(self):
        multiplicity = self.merged_df[self.merged_df["Volume"]=="LAr_phys"].groupby("Event")["Multiplicity"].max()
        max_m = self.merged_df["Multiplicity"].max()
        print(max_m)
        bins = np.arange(1, max_m + 2)
        fig, ax = plt.subplots()
        ax.hist(multiplicity, bins=bins, align="left", rwidth=0.9, density=True)

        ax.set_xlabel("Argon Multiplicity")
        ax.set_ylabel("Probability")
        plt.savefig(self.plot_path + f"Co_1E7_argon_multi{self.out_tag}.pdf")
    def read_ER_Ar_CF(self):
        # per energy deposition
        # the sum is per event
        ER_Ar = self.merged_df[self.merged_df["Volume"]=="LAr_phys"]["ER_near/eV"]/1000
        ER_CF4 = self.merged_df[self.merged_df["Volume"] == "hydraulic_fluid_phys"]["ER_near/eV"] / 1000
        ER_sum = self.merged_df.groupby("Event")["ER_near/eV"].sum()/1000

        ER_huge = self.merged_df.groupby("Event")["ER_near/eV"].sum()
        events_keep = ER_huge[ER_huge>9e5].index
        filtered_df = self.merged_df[self.merged_df["Event"].isin(events_keep)]

        print(filtered_df.head(20))

        fig, ax = plt.subplots(1,3, figsize=(14, 4))
        ax[0].hist(ER_Ar, bins=40,align="left")
        ax[0].set_xlabel("ER/keV per scattering LAr")
        ax[0].set_ylabel("Counts")

        ax[1].hist(ER_CF4, bins=40,align="left")
        ax[1].set_xlabel("ER/keV per scattering CF4")
        ax[1].set_ylabel("Counts")

        ax[2].hist(ER_sum, bins=40, align="left")
        ax[2].set_xlabel("ER/keV per event")
        ax[2].set_ylabel("Counts")

        plt.savefig(self.plot_path + f"Co_1E5_ER_all{self.out_tag}.pdf")
    def read_ER_Ar_pho_per_deposit_rate(self):
        # per energy deposition and total
        # MHz
        print("photo ",self.merged_phot_df.head(10))
        Rate_factor = self.gamma_rate * 1000 / (self.G4_events_gamma)
        ER_Ar = self.merged_phot_df[self.merged_phot_df["Volume"] == "LAr_phys"]["ER_near/eV"] / 1000


        hist_array = [None] * 3

        hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 10))


        fig, ax = plt.subplots(1, 3, figsize=(16, 4))
        ax[0].bar(hist_array[0][1][:-1], Rate_factor * hist_array[0][0], width=np.diff(hist_array[0][1]),
                  align="edge",
                  edgecolor="black")
        bin0_len = int(hist_array[0][1][1] - hist_array[0][1][0])
        ax[0].set_xlabel("ER/keV per deposition in LAr")
        ax[0].set_ylabel(" Rate mHz/(bin[" + str(bin0_len) + " keV])")
        # ax[0].ticklabel_format(axis="y",style="sci", scilimits=(0, 0) )
        ax[0].set_yscale("log")
        ax[0].minorticks_on()
        # ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        plt.savefig(self.plot_path + f"{self.source}_5E6_ER_perdepostion_photo{self.out_tag}.pdf")

    def read_ER_Ar_CF_per_deposit_rate(self):
        # per energy deposition and total
        # MHz
        Rate_factor = self.gamma_rate * 1000 / (self.G4_events_gamma)
        # ER_Ar = self.merge_df_primary[self.merged_df_primary["Volume"]=="LAr_phys"]["ER_near/eV"]/1000
        ER_Ar = self.merged_df_phot[self.merged_df_phot["Volume"] == "LAr_phys"]["PreKinetic/MeV"] * 1000
        ER_Ar_photo_total = \
            self.merged_df_all[
                (self.merged_df_all["Volume"] == "LAr_phys") & (self.merged_df_all["Process"] == "phot")][
                "ER_near/eV"] / 1000
        low_photo = self.merged_df_all[
                (self.merged_df_all["Volume"] == "LAr_phys") & (self.merged_df_all["Process"] == "phot")
                &(self.merged_df_all[
                "ER_near/eV"]<4000)]
        print("low photo list", low_photo)
        ER_sum = \
            self.merged_df_all[
                (self.merged_df_all["Volume"] == "LAr_phys") ][
                "ER_near/eV"] / 1000

        # ER_sum = \
        #     self.merged_df_all[
        #         (self.merged_df_all["Volume"] == "LAr_phys") ][
        #         "ER_near/eV"] / 1000



        # estimate gamma rejction level
        print(len(ER_sum), len(self.merged_df_all["ER_near/eV"]))
        hist_array = [None] * 3

        hist_array[0] = np.histogram(ER_Ar, bins=300, range=(-1, 1200))
        hist_array[1] = np.histogram(ER_Ar_photo_total, bins=300, range=(-1, 1200))
        hist_array[2] = np.histogram(ER_sum, bins=300, range=(-1, 1200))

        fig, ax = plt.subplots(1, 3, figsize=(16, 4))
        # ax[0].bar(hist_array[0][1][:-1], Rate_factor * hist_array[0][0], width=np.diff(hist_array[0][1]),
        #           align="edge",
        #           edgecolor="black")
        histarray0_1d = np.insert(hist_array[0][0], 0, 0)

        ax[0].plot(hist_array[0][1], Rate_factor * histarray0_1d)
        bin0_len = int(hist_array[0][1][1] - hist_array[0][1][0])
        ax[0].set_xlabel("ER/keV per photo in LAr")
        ax[0].set_ylabel(" Rate mHz/(bin[" + str(bin0_len) + " keV])")
        # ax[0].ticklabel_format(axis="y",style="sci", scilimits=(0, 0) )
        ax[0].set_yscale("log")
        ax[0].minorticks_on()
        # ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        # ax[1].bar(hist_array[1][1][:-1], Rate_factor * hist_array[1][0], width=np.diff(hist_array[1][1]),
        #           align="edge",
        #           edgecolor="black")
        histarray1_1d = np.insert(hist_array[1][0], 0, 0)
        ax[1].plot(hist_array[1][1], Rate_factor * histarray1_1d)
        ax[1].set_xlabel("ER/keV per photo in LAr")
        bin1_len = int(hist_array[1][1][1] - hist_array[1][1][0])
        ax[1].set_ylabel("Rate mHz/([" + str(bin1_len) + " keV])")
        ax[1].set_yscale("log")
        # ax[1].ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
        # ax[1].grid(True)
        ax[1].minorticks_on()
        # ax[1].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[1].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        # ax[2].bar(hist_array[2][1][:-1], Rate_factor * hist_array[2][0], width=np.diff(hist_array[2][1]),
        #           align="edge",
        #           edgecolor="black")
        histarray2_1d = np.insert(hist_array[2][0], 0, 0)
        ax[2].plot(hist_array[2][1], Rate_factor *histarray2_1d)
        ax[2].set_xlabel("ER/keV per deposition ")
        bin2_len = int(hist_array[2][1][1] - hist_array[2][1][0])
        ax[2].set_ylabel("Rate mHz/([" + str(bin2_len) + " keV])")
        # ax[2].ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
        ax[2].set_yscale("log")
        # ax[2].grid(True)
        ax[2].minorticks_on()
        # ax[2].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[2].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        plt.savefig(self.plot_path + f"{self.source}_5E6_all_photo{self.out_tag}.pdf")


    def read_ER_Ar_CF_per_deposit_rate_cumulative(self):
        # rate factor in mHz


        Rate_factor = self.gamma_rate*1000 / (self.G4_events_gamma)
        ER_Ar = self.merged_df[self.merged_df["Volume"] == "LAr_phys"]["ER_near/eV"] / 1000
        ER_CF4 = self.merged_df[self.merged_df["Volume"] == "hydraulic_fluid_phys"]["ER_near/eV"] / 1000
        ER_CF4 = ER_Ar # just plot the argon
        ER_sum = self.merged_df["ER_near/eV"] / 1000
        print('max(ER_Ar)', max(ER_Ar))
        print('max(ER_CF4)', max(ER_CF4))

        hist_array = [None] * 3

        hist_array[0] = np.histogram(ER_Ar, bins=100,range=(0, 1200))
        hist_array[1] = np.histogram(ER_CF4, bins=100,range=(0, 1200))
        hist_array[2] = np.histogram(ER_sum, bins=100,range=(0, 1200))
        cumulative_threshold_array = [None]*3

        cumulative_threshold_array[0] = np.array([sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])
        cumulative_threshold_array[1] = np.array([sum(hist_array[1][0][i:]) for i in range(len(hist_array[1][0]))])
        cumulative_threshold_array[2] = np.array([sum(hist_array[2][0][i:]) for i in range(len(hist_array[2][0]))])
        # find first 2 bins and rate for argon
        print("argon bin", hist_array[0][1][:4])
        print("argon rate", Rate_factor * cumulative_threshold_array[0][:3])
        # find if compton edge exist in LAr cumulative spectrum
        print("argon maximum energy", max(hist_array[0][1][:-1]))
        for j in range(len(cumulative_threshold_array[0])):
            if hist_array[0][1][j]>500:
                print("500 keV edge Ar",cumulative_threshold_array[0][j])
                break
        #CF4
        for j in range(len(cumulative_threshold_array[1])):
            if hist_array[1][1][j]>500:
                print("500 keV edge CF4",cumulative_threshold_array[1][j])
                break
        fig, ax = plt.subplots(1, 3, figsize=(16, 4))
        ax[0].bar(hist_array[0][1][:-1], Rate_factor * cumulative_threshold_array[0], width=np.diff(hist_array[0][1]),
                  align="edge",
                  edgecolor="black")
        bin0_len = int(hist_array[0][1][1] - hist_array[0][1][0])
        ax[0].set_xlabel("ER/keV threshold per deposition in LAr")
        ax[0].set_ylabel("ER Rate mHz")
        # ax[0].ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
        ax[0].set_yscale("log")
        ax[0].minorticks_on()
        # ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[1].bar(hist_array[1][1][:-1], Rate_factor * cumulative_threshold_array[1], width=np.diff(hist_array[1][1]),
                  align="edge",
                  edgecolor="black")
        ax[1].set_xlabel("ER/keV threshold per deposition in CF4")
        bin1_len = int(hist_array[1][1][1] - hist_array[1][1][0])
        ax[1].set_ylabel("Rate mHz")
        # ax[1].ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
        # ax[1].grid(True)
        ax[1].set_yscale("log")
        ax[1].minorticks_on()
        # ax[1].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[1].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[2].bar(hist_array[2][1][:-1], Rate_factor * cumulative_threshold_array[2], width=np.diff(hist_array[2][1]),
                  align="edge",
                  edgecolor="black")
        ax[2].set_xlabel("ER/keV threshold per deposition ")
        bin2_len = int(hist_array[2][1][1] - hist_array[2][1][0])
        ax[2].set_ylabel("Rate mHz")
        # ax[2].ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
        ax[2].set_yscale("log")
        # ax[2].grid(True)
        ax[2].minorticks_on()
        # ax[2].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[2].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        plt.savefig(self.plot_path + f"{self.source}_1E7_ER_perdepostion_cumulative{self.out_tag}.pdf")

    def gamma_rejection_rate_vs_Setiz(self):
        # rate factor in mHz
        expfile_name = "60Co-12_15-16_exposures"
        exp_file_list = ["60Co-12_15-16_exposures_zoom"]

        bkgfile_name = "Background-11_26-30_exposures"
        Rate_factor = self.gamma_rate * 1000 / (self.G4_events_gamma)
        ER_Ar = self.merged_df[self.merged_df["Volume"] == "LAr_phys"]["ER_near/eV"] / 1000  # in keV

        for expfile_name in exp_file_list:
            hist_array = [None]
            hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))

            # get probablity per scattering and the statistics
            cumulative_threshold_per_scatter_array = [None]

            cumulative_threshold_per_scatter_array[0] = np.array(
                [sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])

            # histogram per scattering per keV
            cumulative_threshold_array = [None]
            energy_deposit_list = [hist_array[0][0][i] * hist_array[0][1][i] for i in range(len(hist_array[0][0]))]
            cumulative_threshold_array[0] = np.array(
                [sum(energy_deposit_list[i:]) for i in range(len(energy_deposit_list))])

            source_exposure_df = self.read_exposure(expfile_name + ".txt")
            # print(source_exposure_df.loc[:, 0])
            print("txt read source", source_exposure_df)
            background_exposure_df = self.read_exposure(bkgfile_name + ".txt")
            print("txt read bkg", background_exposure_df)
            Seitz_pressure_list = np.arange(2.25, 6.5, 0.25)
            print(Seitz_pressure_list)
            Setiz = [np.float64(1.3445287166423177), np.float64(1.4677096307281403), np.float64(1.6077252261931916),
                     np.float64(1.7676644948295235), np.float64(1.9513368144218666), np.float64(2.163478457894038),
                     np.float64(2.41003021032974), np.float64(2.698514892785409), np.float64(3.038557782566206),
                     np.float64(3.44261366411884), np.float64(3.9269986461894346), np.float64(4.513378617028501),
                     np.float64(5.230956628311766), np.float64(6.119753114689943), np.float64(7.235636873731044),
                     np.float64(8.658238672578), np.float64(10.503756197125261)]  # in keV
            source_pressure_list = source_exposure_df.loc[:, 0].to_list()
            print(source_pressure_list)
            bkg_pressure_list = background_exposure_df.loc[:, 0].to_list()
            print(bkg_pressure_list)
            exp_life_time = source_exposure_df.loc[:, 1].to_list()

            background_time = background_exposure_df.loc[:, 1].to_list()

            exp_life_time_sig = source_exposure_df.loc[:, 2].to_list()

            background_time_sig = background_exposure_df.loc[:, 2].to_list()
            bkg_pressure_recon_list = []
            exp_rate_list = []  # in mHz
            background_rate_list = []
            clean_rate_list = []
            exp_sigma_list = []
            background_sigma_list = []
            clean_sigma_list = []
            updated_Setiz_list = []

            for i in range(len(source_pressure_list)):
                src_pressure = source_pressure_list[i]
                source_bkg_pressure_match = True
                try:
                    pressure_index = bkg_pressure_list.index(src_pressure)
                    pressure_index_seitz = int(np.where(Seitz_pressure_list == src_pressure)[0])
                    # pressure_index_seitz = Seitz_pressure_list.index(src_pressure)
                    print(src_pressure, pressure_index)
                    source_bkg_pressure_match = True
                except:
                    print("source pressure is not found in background ", src_pressure)
                    source_bkg_pressure_match = False
                    # only get pressure entries that shows in both src and bkg
                if source_bkg_pressure_match:
                    updated_Setiz_list.append(Setiz[pressure_index_seitz])
                    exp_rate = 1000 / exp_life_time[i]
                    background_rate = 1000 / background_time[pressure_index]
                    clean_rate = exp_rate - background_rate
                    exp_sigma = exp_life_time_sig[i] * 1000 / (exp_life_time[i]) ** 2
                    back_sigma = background_time_sig[pressure_index] * 1000 / (background_time[pressure_index]) ** 2
                    clean_sigma = np.sqrt(exp_sigma ** 2 + back_sigma ** 2)
                    exp_rate_list.append(exp_rate)
                    bkg_pressure_recon_list.append(src_pressure)
                    background_rate_list.append(background_rate)
                    clean_rate_list.append(clean_rate)
                    exp_sigma_list.append(exp_sigma)
                    background_sigma_list.append(back_sigma)
                    clean_sigma_list.append(clean_sigma)

            print(exp_rate_list)

            rejection_PS_list = []
            rejection_PS_sigma_list = []

            rejection_PK_list = []
            rejection_PK_sigma_list = []

            # interpolation rate

            for j in range(len(updated_Setiz_list)):
                threshold = updated_Setiz_list[j]
                for i in range(len(hist_array[0][1])):
                    if threshold >= hist_array[0][1][i]:
                        # rejection per scattering, PS meaning perscattering
                        counts = cumulative_threshold_per_scatter_array[0][i] + (threshold - hist_array[0][1][i]) * (
                                cumulative_threshold_per_scatter_array[0][i + 1] -
                                cumulative_threshold_per_scatter_array[0][i]) / (
                                         hist_array[0][1][i + 1] - hist_array[0][1][i])
                        rate_PS = Rate_factor * (counts)

                        rate_PS_sigma = rate_PS / np.sqrt(counts)

                        rejection_PS = exp_rate_list[j] / rate_PS
                        rejection_PS_list.append(rejection_PS)
                        rejection_PS_sigma = np.sqrt(
                            (exp_sigma_list[i] / rate_PS) ** 2 + (exp_rate_list[i] * rate_PS_sigma / rate_PS ** 2) ** 2)
                        rejection_PS_sigma_list.append(rejection_PS_sigma)

                        # rejection per keV, PK meaning Per keV Per scattering
                        counts_times_keV = cumulative_threshold_array[0][i] + (threshold - hist_array[0][1][i]) * (
                                cumulative_threshold_array[0][i + 1] - cumulative_threshold_array[0][i]) / (
                                                   hist_array[0][1][i + 1] - hist_array[0][1][i])

                        rate_PK = Rate_factor * (counts_times_keV)
                        rate_PK_sigma = rate_PK / np.sqrt(counts)
                        rejection_PK = exp_rate_list[j] / rate_PK
                        rejection_PK_list.append(rejection_PK)
                        rejection_sigma = np.sqrt(
                            (exp_sigma_list[i] / rate_PK) ** 2 + (exp_rate_list[i] * rate_PK_sigma / rate_PK ** 2) ** 2)
                        rejection_PK_sigma_list.append(rejection_sigma)
                        break
            output_dict = {
                'Pressure [bara]': bkg_pressure_recon_list,
                'Updated Setiz [keV]': updated_Setiz_list,
                "Exp Rate [mHz]": exp_rate_list,
                "Bkg Rate [mHz]": background_rate_list,
                "Clean Rate [mHz]": clean_rate_list,
                "Exp Sigma [mHz]": exp_sigma_list,
                "Bkg Sigma [mHz]": background_sigma_list,
                "Clean Sigma [mHz]": clean_sigma_list,
                "Rejection Rate Scattering[mHz]": rejection_PS_list,
                "Rejection Sigma Scattering[mHz]": rejection_PS_sigma_list,
                "Rejection Rate KeV[mHz]": rejection_PK_list,
                "Rejection Sigma KeV[mHz]": rejection_PK_sigma_list}
            print(output_dict)
            df = pd.DataFrame(output_dict)


            save_path = os.path.join(self.plot_path, expfile_name + self.out_tag + "_output.txt")
            df.to_csv(save_path, index=False)
            print("save to path", save_path)

    def gamma_rejection_rate_per_keV_vs_Setiz(self):
        # rate factor in mHz

        expfile_name = "60Co-12_15-16_exposures"
        exp_file_list = ["60Co-12_15-16_exposures"]
        bkgfile_name = "Background-11_26-30_exposures"

        Rate_factor = self.gamma_rate * 1000 / (self.G4_events_gamma)
        ER_Ar = self.merged_df[self.merged_df["Volume"] == "LAr_phys"]["ER_near/eV"] / 1000  # in keV

        hist_array = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        hist_array[0] = np.histogram(ER_Ar, bins=12000, range=(0, 1200))
        # 12 keV -> 1 Setiz threshold there is no change for gamma rejection
        # we need 0.1 keV, and this gives us 4800 bins

        # transfer edge to mid point per bin

        # get probablity per scattering and the statistics
        cumulative_threshold_per_scatter_array = [None]

        cumulative_threshold_per_scatter_array[0] = np.array(
            [sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array = [None]
        energy_deposit_list = [hist_array[0][0][i] * hist_array[0][1][i] for i in range(len(hist_array[0][0]))]

        cumulative_threshold_array[0] = np.array(
            [sum(energy_deposit_list[i:]) for i in range(len(energy_deposit_list))])
        print("total count* energy Co", cumulative_threshold_per_scatter_array[0][0],cumulative_threshold_per_scatter_array[0][0]/cumulative_threshold_array[0][0])

        for expfile_name in exp_file_list:
            source_exposure_df = self.read_exposure(expfile_name + ".txt")
            # print(source_exposure_df.loc[:, 0])
            print("txt read source", source_exposure_df)
            background_exposure_df = self.read_exposure(bkgfile_name + ".txt")
            print("txt read bkg", background_exposure_df)
            Seitz_pressure_list = np.arange(2.25, 6.5, 0.25)
            print(Seitz_pressure_list)
            # keV
            Q_setiz = [1.3445287166423177, 1.4677096307281403, 1.6077252261931916, 1.7676644948295235,
                       1.9513368144218666, 2.163478457894038, 2.41003021032974, 2.698514892785409, 3.038557782566206,
                       3.44261366411884, 3.9269986461894346, 4.513378617028501, 5.230956628311766, 6.119753114689943,
                       7.235636873731044, 8.658238672578, 10.503756197125261]
            # keV
            E_ion = [0.6935170594033994, 0.7463906266235716, 0.8055756681017613, 0.8721142361762, 0.9472715210586028,
                     1.0325954589172766, 1.12999567281159, 1.2418491587814853, 1.371143722549567, 1.5216750993325374,
                     1.6983220883949837, 1.907436620175941, 2.1574068879170554, 2.459486450041476, 2.829041931492084,
                     3.2874775552634508, 3.865286624630827]
            # g / cc
            rho_l = [1.190713998903872, 1.190901456615719, 1.1910886308789765, 1.1912755227862943, 1.191462133423365,
                     1.1916484638689993, 1.1918345151951764, 1.192020288467111, 1.192205784743309, 1.1923910050756303,
                     1.1925759505093436, 1.1927606220831863, 1.1929450208294252, 1.1931291477739037, 1.1933130039361075,
                     1.193496590329213, 1.1936799079601481]
            # nm
            Rl = [5.609511255785613, 5.807717275806958, 6.020272497298806, 6.248793390358893, 6.495148643090569,
                  6.761510412830444, 7.050418580730343, 7.364861891716328, 7.70838179881121, 8.085206324999868,
                  8.500425035138141, 8.960220171784458, 9.472176544801727, 10.0457032178012, 10.69261696165673,
                  11.427965165560835, 12.271210788702833]

            compound_x = []
            for i in range(len(E_ion)):
                x = E_ion[i] / (rho_l[i] * Rl[i])
                compound_x.append(x)

            Setiz = [np.float64(1.3445287166423177), np.float64(1.4677096307281403), np.float64(1.6077252261931916),
                     np.float64(1.7676644948295235), np.float64(1.9513368144218666), np.float64(2.163478457894038),
                     np.float64(2.41003021032974), np.float64(2.698514892785409), np.float64(3.038557782566206),
                     np.float64(3.44261366411884), np.float64(3.9269986461894346), np.float64(4.513378617028501),
                     np.float64(5.230956628311766), np.float64(6.119753114689943), np.float64(7.235636873731044),
                     np.float64(8.658238672578), np.float64(10.503756197125261)]  # in keV
            source_pressure_list = source_exposure_df.loc[:, 0].to_list()
            print(source_pressure_list)
            bkg_pressure_list = background_exposure_df.loc[:, 0].to_list()
            print(bkg_pressure_list)
            exp_life_time = source_exposure_df.loc[:, 1].to_list()

            background_time = background_exposure_df.loc[:, 1].to_list()

            exp_life_time_sig = source_exposure_df.loc[:, 2].to_list()

            background_time_sig = background_exposure_df.loc[:, 2].to_list()
            bkg_pressure_recon_list = []
            exp_rate_list = []  # in mHz
            background_rate_list = []
            clean_rate_list = []
            exp_sigma_list = []
            background_sigma_list = []
            clean_sigma_list = []
            updated_Setiz_list = []
            updated_compoundx_list = []
            updated_Eion_list = []

            for i in range(len(source_pressure_list)):
                src_pressure = source_pressure_list[i]
                source_bkg_pressure_match = True
                try:
                    pressure_index = bkg_pressure_list.index(src_pressure)
                    pressure_index_seitz = int(np.where(Seitz_pressure_list == src_pressure)[0])
                    # pressure_index_seitz = Seitz_pressure_list.index(src_pressure)
                    print(src_pressure, pressure_index)
                    source_bkg_pressure_match = True
                except:
                    print("source pressure is not found in background ", src_pressure)
                    source_bkg_pressure_match = False
                    # only get pressure entries that shows in both src and bkg
                if source_bkg_pressure_match:
                    updated_Setiz_list.append(Setiz[pressure_index_seitz])
                    updated_compoundx_list.append(compound_x[pressure_index_seitz])
                    updated_Eion_list.append(E_ion[pressure_index_seitz])
                    exp_rate = 1000 / exp_life_time[i]
                    background_rate = 1000 / background_time[pressure_index]
                    clean_rate = exp_rate - background_rate
                    exp_sigma = exp_life_time_sig[i] * 1000 / (exp_life_time[i]) ** 2
                    back_sigma = background_time_sig[pressure_index] * 1000 / (background_time[pressure_index]) ** 2
                    clean_sigma = np.sqrt(exp_sigma ** 2 + back_sigma ** 2)
                    exp_rate_list.append(exp_rate)
                    bkg_pressure_recon_list.append(src_pressure)
                    background_rate_list.append(background_rate)
                    clean_rate_list.append(clean_rate)
                    exp_sigma_list.append(exp_sigma)
                    background_sigma_list.append(back_sigma)
                    clean_sigma_list.append(clean_sigma)

            print(exp_rate_list)

            rejection_PS_list = []
            rejection_PS_sigma_list = []

            rejection_PK_list = []
            rejection_PK_sigma_list = []

            # interpolation rate

            for j in range(len(updated_Setiz_list)):
                threshold = updated_Setiz_list[j]
                threshold_Eion = updated_Eion_list[j]
                for i in range(len(hist_array[0][1])):
                    if threshold >= hist_array[0][1][i]:
                        # rejection per scattering, PS meaning perscattering
                        counts = cumulative_threshold_per_scatter_array[0][i] + (threshold - hist_array[0][1][i]) * (
                                cumulative_threshold_per_scatter_array[0][i + 1] -
                                cumulative_threshold_per_scatter_array[0][i]) / (
                                         hist_array[0][1][i + 1] - hist_array[0][1][i])
                        rate_PS = Rate_factor * (counts)

                        rate_PS_sigma = rate_PS / np.sqrt(counts)

                        rejection_PS = clean_rate_list[j] / rate_PS
                        rejection_PS_list.append(rejection_PS)
                        rejection_PS_sigma = np.sqrt(
                            (clean_sigma_list[i] / rate_PS) ** 2 + (
                                        clean_rate_list[i] * rate_PS_sigma / rate_PS ** 2) ** 2)
                        rejection_PS_sigma_list.append(rejection_PS_sigma)
                    if threshold_Eion >= hist_array[0][1][i]:
                        # rejection per keV, PK meaning Per keV Per scattering

                        # counts_times_keV = cumulative_threshold_array[0][i] + (threshold_Eion - hist_array[0][1][i]) * (
                        #         cumulative_threshold_array[0][i + 1] - cumulative_threshold_array[0][i]) / (
                        #                            hist_array[0][1][i + 1] - hist_array[0][1][i]) # interpolation
                        counts_times_keV = cumulative_threshold_array[0][0]  # all energy
                        counts_Eion = cumulative_threshold_per_scatter_array[0][i] + (
                                    threshold_Eion - hist_array[0][1][i]) * (
                                              cumulative_threshold_per_scatter_array[0][i + 1] -
                                              cumulative_threshold_per_scatter_array[0][i]) / (
                                              hist_array[0][1][i + 1] - hist_array[0][1][i])

                        rate_PK = Rate_factor * (counts_times_keV)
                        rate_PK_sigma = rate_PK / np.sqrt(counts_Eion)
                        rejection_PK = clean_rate_list[j] / rate_PK
                        rejection_PK_list.append(rejection_PK)
                        rejection_sigma = np.sqrt(
                            (clean_sigma_list[i] / rate_PK) ** 2 + (
                                        clean_rate_list[i] * rate_PK_sigma / rate_PK ** 2) ** 2)
                        rejection_PK_sigma_list.append(rejection_sigma)
                        break
            output_dict = {
                'Pressure [bara]': bkg_pressure_recon_list,
                'Updated Setiz [keV]': updated_Setiz_list,
                'Eion_rl-1_rhol-1 [10GeVcm**2 g-1]': updated_compoundx_list,
                "Exp Rate [mHz]": exp_rate_list,
                "Bkg Rate [mHz]": background_rate_list,
                "Clean Rate [mHz]": clean_rate_list,
                "Exp Sigma [mHz]": exp_sigma_list,
                "Bkg Sigma [mHz]": background_sigma_list,
                "Clean Sigma [mHz]": clean_sigma_list,
                "Rejection Rate Scattering[]": rejection_PS_list,
                "Rejection Sigma Scattering[]": rejection_PS_sigma_list,
                "Rejection Rate KeV[/keV]": rejection_PK_list,
                "Rejection Sigma KeV[/keV]": rejection_PK_sigma_list}

            df = pd.DataFrame(output_dict)
            # print(df["Rejection Rate Scattering[mHz]"])
            # print(df["Rejection Rate KeV[mHz]"])
            print(df["Exp Rate [mHz]"])
            print(df["Bkg Rate [mHz]"])
            print(df["Clean Rate [mHz]"])
            save_path = os.path.join(self.plot_path, expfile_name + self.out_tag + "_output.txt")
            df.to_csv(save_path, index=False)
        # check the shape of two array
        fig, ax = plt.subplots(1, 2, figsize=(10, 4))
        ax[0].plot(hist_array[0][1][:-1], cumulative_threshold_per_scatter_array[0])
        ax[0].set_xlabel("thershold [keV]")
        ax[0].set_ylabel("Counts")
        ax[0].set_title("Cumulative counts vs threshold")
        ax[0].set_xlim(0, 5)
        ax[0].set_ylim(3e5, 3.5e5)
        # ax[0].set_yscale("log")

        ax[1].plot(hist_array[0][1][:-1], cumulative_threshold_array[0])
        ax[1].set_xlabel("thershold [keV]")
        ax[1].set_ylabel("Counts*energy [KeV]")
        ax[1].set_title("Cumulative counts*energy vs threshold")
        ax[1].set_xlim(0, 5)
        ax[1].set_ylim(3.1e7, 3.12e7)

        for k in range(20):
            print(cumulative_threshold_array[0][k] / cumulative_threshold_per_scatter_array[0][k])
            print(hist_array[0][1][k])
        # ax[1].set_yscale("log")
        print(hist_array[0][1][1] - hist_array[0][1][0], "keV width")
        plt.savefig(self.plot_path + f"Co_cumulative_counts_function{self.out_tag}.pdf")

    def region_cut(self, df):
        # Interaction point (X_post, Y_post, Z_post) in G4 coordinates [mm].
        # new geometry (CAD jars, 2026-11 update):
        #   dome   : z > 566.42
        #   bulk   : 396.42 < z <= 566.42 and r < 110
        #   bottom : z < 396.42
        # old geometry (previous boundaries, 170 mm bulk starting at z = 422):
        #   dome   : z >= 592
        #   bulk   : 422 <= z <= 592 and r <= 110
        #   bottom : z < 422
        x, y, z = df["X_post/mm"], df["Y_post/mm"], df["Z_post/mm"]
        r2 = x ** 2 + y ** 2
        if self.volume == "":
            return pd.Series(True, index=df.index)
        if self.cut not in self.REGIONS:
            raise ValueError(f"cut must be 'new' or 'old', got '{self.cut}'")
        r_max = self.REGIONS[self.cut]["bulk_r"]
        z_lo, z_hi = self.REGIONS[self.cut]["bulk_z"]
        if self.cut == "new":
            cuts = {"dome": z > z_hi,
                    "bulk": (z > z_lo) & (z <= z_hi) & (r2 < r_max ** 2),
                    "bottom": z < z_lo}
        else:  # old
            cuts = {"dome": z >= z_hi,
                    "bulk": (r2 <= r_max ** 2) & z.between(z_lo, z_hi),
                    "bottom": z < z_lo}
        if self.volume not in cuts:
            raise ValueError(f"volume must be '', 'bulk', 'dome' or 'bottom', got '{self.volume}'")
        return cuts[self.volume]

    def draw_bulk_box(self, ax, x_axis="r", **style):
        # Outline the bulk volume (same boundaries as region_cut) on a position plot.
        # x_axis = "r"  : R vs Z plot  -> rectangle 0..R_max, Z_low..Z_high
        #          "r2" : R^2 vs Z plot -> rectangle 0..R_max^2, Z_low..Z_high
        #          "xy" : X vs Y plot   -> circle of radius R_max around the axis
        r_max = self.REGIONS[self.cut]["bulk_r"]
        z_lo, z_hi = self.REGIONS[self.cut]["bulk_z"]
        kw = dict(fill=False, edgecolor="red", linewidth=1.5, linestyle="--",
                  label=f"bulk ({self.cut} cut)")
        kw.update(style)
        if x_axis == "xy":
            patch = Circle((0.0, 0.0), r_max, **kw)
        elif x_axis in ("r", "r2"):
            width = r_max ** 2 if x_axis == "r2" else r_max
            patch = Rectangle((0.0, z_lo), width, z_hi - z_lo, **kw)
        else:
            raise ValueError(f"x_axis must be 'r', 'r2' or 'xy', got '{x_axis}'")
        ax.add_patch(patch)
        return patch

    def save_output(self, output_list, doped):
        # Write a result .pkl to sim_naming.OUTPUT_DIR (read by Wrapup_analysis_claude_v1.py);
        # parallel runs also keep a copy in their chunk folder.
        # The name records source, volume, jar, cut, parallel/single, temperature and the number
        # of simulated events used for the normalisation (G4_phot_gamma for doped, else
        # G4_events_gamma), e.g. Cs_bulk_jarnew_cutnew_parallel_119K_5E6_nd.pkl
        n_events = self.G4_phot_gamma if doped else self.G4_events_gamma
        name = sim_naming.output_name(self.source, self.volume, self.jar, self.cut, self.parallel,
                                      self.temperature, n_events, doped)
        folders = [sim_naming.OUTPUT_DIR]
        if self.parallel:
            folders.append(self.doped_path if doped else self.base_path2)
        for folder in folders:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, name), "wb") as f:
                pickle.dump(output_list, f)
            print("saved", os.path.join(folder, name))

    def print_event_numbers(self, df, name):
        # total simulated events (used in Rate_factor) and the event numbers seen in the parts
        # print(f"[{name}] total G4 events for normalisation: {self.G4_events_gamma:.6g}")
        if "Event" in df.columns and len(df) > 0:
            print(f"[{name}] rows {len(df)}, events with entries {df['Event'].nunique()}, max Event {df['Event'].max():.10g}")
        if "Run" in df.columns and "Event_local" in df.columns:
            # parallel runs: Event is a global id, the max per file is in Event_local
            print(f"[{name}] max Event_local per run:", df.groupby("Run")["Event_local"].max().to_dict())

    def write_sims_results_thesis(self, plot=True):
        self.print_event_numbers(self.merged_df_primary, "write_sims_results_thesis primary")
        # rate factor in mHz

        Rate_factor = self.gamma_rate * 1000 / (self.G4_events_gamma)
        ER_Ar_primary = self.merged_df_primary[self.merged_df_primary["Volume"] == "LAr_phys"][
                            "ER_near/eV"] / 1000  # in keV

        hist_array_primary = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        # hist_array_primary[0] = np.histogram(ER_Ar_primary, bins=12000, range=(0, 1200))
        hist_array_primary[0] = np.histogram(ER_Ar_primary, bins=1000, range=(0, 1000))
        # 12 keV -> 1 Setiz threshold there is no change for gamma rejection
        # we need 0.1 keV, and this gives us 4800 bins

        # transfer edge to mid point per bin

        # get probablity per scattering and the statistics
        cumulative_threshold_per_scatter_array_primary = [None]

        cumulative_threshold_per_scatter_array_primary[0] = np.array(
            [sum(hist_array_primary[0][0][i:]) for i in range(len(hist_array_primary[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array_primary = [None]
        energy_deposit_list_primary = [hist_array_primary[0][0][i] * hist_array_primary[0][1][i] for i in
                                       range(len(hist_array_primary[0][0]))]

        cumulative_threshold_array_primary[0] = np.array(
            [sum(energy_deposit_list_primary[i:]) for i in range(len(energy_deposit_list_primary))])
        print("total count* energy Co", cumulative_threshold_per_scatter_array_primary[0][0],
              cumulative_threshold_per_scatter_array_primary[0][0] / cumulative_threshold_array_primary[0][0])

        ER_Ar_all = self.merged_df_all[self.merged_df_all["Volume"] == "LAr_phys"][
                        "ER_near/eV"] / 1000  # in keV

        hist_array_all = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        # hist_array_all[0] = np.histogram(ER_Ar_all, bins=12000, range=(0, 1200))
        hist_array_all[0] = np.histogram(ER_Ar_all, bins=1000, range=(0, 1000))
        # 12 keV -> 1 Setiz threshold there is no change for gamma rejection
        # we need 0.1 keV, and this gives us 4800 bins

        # transfer edge to mid point per bin

        # get probablity per scattering and the statistics
        cumulative_threshold_per_scatter_array_all = [None]

        cumulative_threshold_per_scatter_array_all[0] = np.array(
            [sum(hist_array_all[0][0][i:]) for i in range(len(hist_array_all[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array_all = [None]
        energy_deposit_list_all = [hist_array_all[0][0][i] * hist_array_all[0][1][i] for i in
                                   range(len(hist_array_all[0][0]))]

        cumulative_threshold_array_all[0] = np.array(
            [sum(energy_deposit_list_all[i:]) for i in range(len(energy_deposit_list_all))])
        print("total count* energy Co", cumulative_threshold_per_scatter_array_all[0][0],
              cumulative_threshold_per_scatter_array_all[0][0] / cumulative_threshold_array_all[0][0])

        output_list = [Rate_factor, hist_array_all, cumulative_threshold_per_scatter_array_all[0],
                       cumulative_threshold_array_all[0],
                       hist_array_primary, cumulative_threshold_per_scatter_array_primary[0],
                       cumulative_threshold_array_primary[0]]

        print("all vs primary counts", cumulative_threshold_per_scatter_array_all[0][0],
              cumulative_threshold_per_scatter_array_primary[0][0])

        energy_deposit_list_primary_rate = [Rate_factor*i for i in energy_deposit_list_primary]
        energy_deposit_list_all_rate = [Rate_factor * i for i in energy_deposit_list_all]
        # plot the graph
        if plot:
            fig, ax = plt.subplots(2, 4, figsize=(25, 10))
            print("counts pdf", hist_array_primary[0][0][:10])
            ax[0, 0].plot(hist_array_primary[0][1][:-1], Rate_factor*hist_array_primary[0][0])
            ax[0, 0].set_xlabel("Energy [keV]")
            ax[0, 0].set_ylabel("Rate per bin [mHz/keV]")
            ax[0, 0].set_xlim(0, 1000)
            ax[0, 0].set_title("PDF Per Interaction Primary")
            ax[0, 0].set_yscale("log")

            ax[0, 1].plot(hist_array_primary[0][1][:-1], Rate_factor*cumulative_threshold_per_scatter_array_primary[0])
            ax[0, 1].set_xlabel("Energy [keV]")
            ax[0, 1].set_ylabel("Rate [mHz]")
            ax[0, 1].set_xlim(0, 1000)
            ax[0, 1].set_title("CDF Per Interaction Primary")
            ax[0, 1].set_yscale("log")


            ax[0, 2].plot(hist_array_primary[0][1][:-1], energy_deposit_list_primary_rate)
            ax[0, 2].set_xlabel("Energy [keV]")
            ax[0, 2].set_ylabel("Energy deposit per bin [keV/keV]")
            ax[0, 2].set_xlim(0, 1000)
            ax[0, 2].set_title("PDF Per Energy Deposit Primary")
            ax[0, 2].set_yscale("log")

            ax[0, 3].plot(hist_array_primary[0][1][:-1], Rate_factor*cumulative_threshold_array_primary[0])
            ax[0, 3].set_xlabel("Energy [keV]")
            ax[0, 3].set_ylabel("Energy Deposit [keV]")
            ax[0, 3].set_xlim(0, 1000)
            ax[0, 3].set_title("CDF Per Energy Deposit Primary")
            ax[0, 3].set_yscale("log")

            ax[1, 0].plot(hist_array_all[0][1][:-1], Rate_factor*hist_array_all[0][0])
            ax[1, 0].set_xlabel("Energy [keV]")
            ax[1, 0].set_ylabel("Rate per bin [mHz/keV]")
            ax[1, 0].set_xlim(0, 1000)
            ax[1, 0].set_title("PDF Per Interaction All")
            ax[1, 0].set_yscale("log")

            ax[1, 1].plot(hist_array_all[0][1][:-1], Rate_factor*cumulative_threshold_per_scatter_array_all[0])
            ax[1, 1].set_xlabel("Energy [keV]")
            ax[1, 1].set_ylabel("Rate [mHz]")
            ax[1, 1].set_xlim(0, 1000)
            ax[1, 1].set_title("CDF Per Interaction All")
            ax[1, 1].set_yscale("log")

            ax[1, 2].plot(hist_array_all[0][1][:-1], energy_deposit_list_all_rate)
            ax[1, 2].set_xlabel("Energy [keV]")
            ax[1, 2].set_ylabel("Energy deposit per bin [keV/keV]")
            ax[1, 2].set_xlim(0, 1000)
            ax[1, 2].set_title("PDF Per Energy Deposit All")
            ax[1, 2].set_yscale("log")

            ax[1, 3].plot(hist_array_all[0][1][:-1], Rate_factor*cumulative_threshold_array_all[0])
            ax[1, 3].set_xlabel("Energy [keV]")
            ax[1, 3].set_ylabel("Cumulative Energy Deposit [keV]")
            ax[1, 3].set_title("Energy Deposit [keV]")
            ax[1, 3].set_xlim(0, 1000)
            ax[1, 3].set_yscale("log")

            plt.savefig(self.plot_path + f"{self.source}{self.volume}_output_spectrum_thesis{self.out_tag}.pdf")

    def find_boundary(self,plot=False):
        volume_condition_primary_origin = (self.merged_df_primary["X_post/mm"] ** 2 + self.merged_df_primary[
            "Y_post/mm"] ** 2 <= 1**2)&(self.merged_df_primary["Volume"] == "LAr_phys")
        volume_condition_primary_vedge = ((self.merged_df_primary["X_post/mm"] ** 2 + self.merged_df_primary[
            "Y_post/mm"]**2).between(114**2,115**2))&(self.merged_df_primary["Volume"] == "LAr_phys")

        volume_condition_primary_hedge = ((self.merged_df_primary["Z_post/mm"].between(200, 300))) &((self.merged_df_primary["Y_post/mm"].between(-2, 2)))& (self.merged_df_primary["Volume"] == "LAr_phys")
        volume_condition_primary_vedge2 = ((self.merged_df_primary["X_post/mm"] ** 2 + self.merged_df_primary[
            "Y_post/mm"] ** 2).between(104 ** 2, 104.8 ** 2)) & (self.merged_df_primary["Volume"] == "LAr_phys")

        volume_condition_primary_bright = ((self.merged_df_primary["Z_post/mm"].between(613.61, 617.91))) &(self.merged_df_primary["Y_post/mm"]**2+self.merged_df_primary["X_post/mm"]**2<=1.32e2)& (self.merged_df_primary["Volume"] == "LAr_phys")


        df_primary_origin= self.merged_df_primary[volume_condition_primary_origin]
        df_primary_vedge = self.merged_df_primary[volume_condition_primary_vedge]
        df_primary_hedge = self.merged_df_primary[volume_condition_primary_hedge]
        df_primary_vedge2 = self.merged_df_primary[volume_condition_primary_vedge2]
        volume_condition_primary_bright = self.merged_df_primary[volume_condition_primary_bright]

        print('df_primary_origin','z bound', df_primary_origin["Z_post/mm"].max(), df_primary_origin["Z_post/mm"].min())
        print('df_primary_vedge', 'z bound', df_primary_vedge["Z_post/mm"].max(), df_primary_vedge["Z_post/mm"].min())
        print('df_primary_hedge', 'x bound', df_primary_hedge["X_post/mm"].abs().max(), df_primary_hedge["X_post/mm"].abs().min())
        print('df_primary_vedge2', 'z bound', df_primary_vedge2["Z_post/mm"].max(), df_primary_vedge2["Z_post/mm"].min())


        # print('df primary bright events',volume_condition_primary_bright["Event"].tolist(),"\n",volume_condition_primary_bright.head(10))
        if plot==True:
            from matplotlib.ticker import FuncFormatter
            from matplotlib.colors import LogNorm

            df_filtered = self.merged_df_primary[(
                self.merged_df_primary["Volume"] == "LAr_phys")&(
                self.merged_df_primary["ER_near/eV"] > 0 )
                ]

            x = df_filtered["X_post/mm"].values
            y = df_filtered["Y_post/mm"].values
            z = df_filtered["Z_post/mm"].values

            r = np.sqrt(x ** 2 + y ** 2)
            r_sq = r ** 2

            # Define bins
            num_bins = 100

            # Create figure with 2 subplots
            fig, axes = plt.subplots(1, 2, figsize=(12, 12))

            # -------------------------------------------------------------
            # Plot 1: Standard 2D Histogram (R vs Z)
            # -------------------------------------------------------------
            counts1, r_edges, z_edges, im1 = axes[0].hist2d(
                r, z, bins=num_bins, cmap="viridis", norm=LogNorm()
            )
            axes[0].set_title("Standard Density Histogram ($R$ vs $Z$)")
            axes[0].set_xlabel("$R$ [mm]")
            axes[0].set_ylabel("$Z$ [mm]")
            axes[0].set_xlim(0, 116)
            axes[0].set_ylim(200, 700)
            self.draw_bulk_box(axes[0], x_axis="r")
            axes[0].legend(loc="upper right")
            fig.colorbar(im1, ax=axes[0], label="Probability Density")



            # -------------------------------------------------------------
            # Plot 2: Equal-Volume Bins ($R^2$ scale on X-axis with $R^2$ label format)
            # -------------------------------------------------------------
            counts2, r2_edges, z_edges2, im2 = axes[1].hist2d(
                r_sq, z, bins=num_bins, cmap="viridis", norm=LogNorm()
            )
            axes[1].set_title("Equal-Volume Density Histogram ($R^2$ vs $Z$)")
            axes[1].set_xlabel("$R^2$ [$mm^2$]")
            axes[1].set_xlim(0, 116**2)
            # axes[1].set_ylim(200, 620)
            axes[1].set_ylim(370,700)
            axes[1].set_ylabel("$Z$ [mm]")

            # Format X-axis tick labels to display as base^2 (e.g. 10^2, 20^2) instead of flat numbers
            def square_formatter(val, pos):
                if val < 0:
                    return "0"
                base = np.sqrt(val)
                # Format cleanly if base is an integer or pretty number
                if base.is_integer():
                    return f"${int(base)}^2$"
                return f"${base:.1f}^2$"

            # # find the first columns number
            # first_r_column_density = counts2[0, :]  # Density values for all Z bins at R bin 0
            #
            # # 613.61mm to 617.79  r 0 to 1.15**2
            #
            # # 4. Iterate over Z bins from HIGH Z to LOW Z
            # # z_edges has length (num_z_bins + 1), so bin i spans z_edges[i] to z_edges[i+1]
            # num_z_bins = len(z_edges2) - 1
            #
            # # Loop backwards through Z bins (high to low)
            # for z_idx in range(num_z_bins - 1, -1, -1):
            #     z_high = z_edges2[z_idx + 1]
            #     z_low = z_edges2[z_idx]
            #     density_val = first_r_column_density[z_idx]
            #
            #     print(f"{z_high:12.4f} | {z_low:12.4f} | {density_val:15.6e}")
            # print("r2 edgees",r2_edges[:3])


            axes[1].xaxis.set_major_formatter(FuncFormatter(square_formatter))
            self.draw_bulk_box(axes[1], x_axis="r2")
            axes[1].legend(loc="upper right")

            fig.colorbar(im2, ax=axes[1], label="Probability Density")

            plt.tight_layout()
            # plt.show()
            plt.savefig(self.plot_path+f"boundary_finder{self.out_tag}.pdf")

    def find_boundary_xenon(self, k_shell_only=False, num_bins=30, plot=True):
        # Doped version of find_boundary: where in the LAr the gammas are absorbed by xenon.
        # Uses self.merged_df_phot (doped part CSVs, already cut in combine_df) and selects
        # photoelectric absorptions on Xe (Pre_Target == 1); k_shell_only=True keeps the
        # Xe K-shell ones only (Shell_ID == 0).
        # Statistics are low (~1000 entries), so fewer bins are used and empty bins are left
        # blank (cmin=1) instead of being coloured as zero.
        from matplotlib.ticker import FuncFormatter

        df = self.merged_df_phot
        xe = df[(df["Volume"] == "LAr_phys") & (df["name"] == "gamma")
                & (df["Process"] == "phot") & (df["Pre_Target"] == 1.0)]
        if k_shell_only:
            xe = xe[xe["Shell_ID"] == 0]
        label = "Xe K-shell photoabsorption" if k_shell_only else "Xe photoabsorption"

        x = xe["X_post/mm"].to_numpy()
        y = xe["Y_post/mm"].to_numpy()
        z = xe["Z_post/mm"].to_numpy()
        r = np.sqrt(x ** 2 + y ** 2)
        print(f"{label}: {len(xe)} entries")
        if len(xe) == 0:
            print("no xenon photoabsorption entries, nothing to plot")
            return xe
        print(f"{label}: R {r.min():.2f} to {r.max():.2f} mm, Z {z.min():.2f} to {z.max():.2f} mm")

        if plot:
            fig, axes = plt.subplots(1, 2, figsize=(12, 12))

            # Plot 1: R vs Z
            _, _, _, im1 = axes[0].hist2d(r, z, bins=num_bins, range=[[0, 116], [200, 700]],
                                          cmap="viridis", cmin=1)
            axes[0].set_title(f"{label} ($R$ vs $Z$)")
            axes[0].set_xlabel("$R$ [mm]")
            axes[0].set_ylabel("$Z$ [mm]")
            axes[0].set_xlim(0, 116)
            axes[0].set_ylim(200, 700)
            self.draw_bulk_box(axes[0], x_axis="r")
            axes[0].legend(loc="upper right")
            fig.colorbar(im1, ax=axes[0], label="Counts per bin")

            # Plot 2: equal-volume bins (R^2 vs Z)
            _, _, _, im2 = axes[1].hist2d(r ** 2, z, bins=num_bins, range=[[0, 116 ** 2], [200, 700]],
                                          cmap="viridis", cmin=1)
            axes[1].set_title(f"{label}, equal-volume bins ($R^2$ vs $Z$)")
            axes[1].set_xlabel("$R^2$ [$mm^2$]")
            axes[1].set_ylabel("$Z$ [mm]")
            axes[1].set_xlim(0, 116 ** 2)
            axes[1].set_ylim(200, 700)

            def square_formatter(val, pos):
                if val < 0:
                    return "0"
                base = np.sqrt(val)
                if base.is_integer():
                    return f"${int(base)}^2$"
                return f"${base:.1f}^2$"

            axes[1].xaxis.set_major_formatter(FuncFormatter(square_formatter))
            self.draw_bulk_box(axes[1], x_axis="r2")
            axes[1].legend(loc="upper right")
            fig.colorbar(im2, ax=axes[1], label="Counts per bin")

            plt.tight_layout()
            plt.show()
            tag = "_K" if k_shell_only else ""
            # plt.savefig(self.plot_path + f"boundary_finder_xenon{tag}{self.out_tag}.pdf")
        return xe



    def write_sims_results(self, plot= False):
        self.print_event_numbers(self.merged_df_primary, "write_sims_results primary")
        self.print_event_numbers(self.merged_df_all, "write_sims_results all")


        # the volume cut is already applied in combine_df; here only the LAr rows are kept
        lar_primary = self.merged_df_primary[self.merged_df_primary["Volume"] == "LAr_phys"]
        lar_all = self.merged_df_all[self.merged_df_all["Volume"] == "LAr_phys"]
        if lar_primary.empty:
            raise ValueError(f"no primary LAr interactions left after the '{self.volume}' cut")

        # rate factor in mHz

        Rate_factor = self.gamma_rate * 1000 / (self.G4_events_gamma)


        ER_Ar_primary = lar_primary["ER_near/eV"] / 1000  # in keV
        # auto choose the range
        max_gamma_int = int(round(ER_Ar_primary.max())) + 100
        print(self.volume,self.source,'len', len(ER_Ar_primary),max_gamma_int)
        print(self.volume, self.source, "bounds", 'max_x', lar_primary["X_post/mm"].max(),
              'max_y', lar_primary["Y_post/mm"].max(), 'max_z', lar_primary["Z_post/mm"].max(),
              "min_z", lar_primary["Z_post/mm"].min())

        hist_array_primary = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        # hist_array_primary[0] = np.histogram(ER_Ar_primary, bins=12000, range=(0, 1200))
        hist_array_primary[0] = np.histogram(ER_Ar_primary, bins=max_gamma_int, range=(0, max_gamma_int))
        # 12 keV -> 1 Setiz threshold there is no change for gamma rejection
        # we need 0.1 keV, and this gives us 4800 bins

        # transfer edge to mid point per bin

        # get probablity per scattering and the statistics
        cumulative_threshold_per_scatter_array_primary = [None]

        cumulative_threshold_per_scatter_array_primary[0] = np.array(
            [sum(hist_array_primary[0][0][i:]) for i in range(len(hist_array_primary[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array_primary = [None]
        energy_deposit_list_primary = [hist_array_primary[0][0][i] * hist_array_primary[0][1][i] for i in
                                       range(len(hist_array_primary[0][0]))]

        cumulative_threshold_array_primary[0] = np.array(
            [sum(energy_deposit_list_primary[i:]) for i in range(len(energy_deposit_list_primary))])
        print("total count* energy Co", cumulative_threshold_per_scatter_array_primary[0][0],
              cumulative_threshold_per_scatter_array_primary[0][0] / cumulative_threshold_array_primary[0][0])

        ER_Ar_all = lar_all["ER_near/eV"] / 1000  # in keV

        hist_array_all = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        # hist_array_all[0] = np.histogram(ER_Ar_all, bins=12000, range=(0, 1200))
        hist_array_all[0] = np.histogram(ER_Ar_all, bins=max_gamma_int, range=(0, max_gamma_int))
        # 12 keV -> 1 Setiz threshold there is no change for gamma rejection
        # we need 0.1 keV, and this gives us 4800 bins

        # transfer edge to mid point per bin

        # get probablity per scattering and the statistics
        cumulative_threshold_per_scatter_array_all = [None]

        cumulative_threshold_per_scatter_array_all[0] = np.array(
            [sum(hist_array_all[0][0][i:]) for i in range(len(hist_array_all[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array_all = [None]
        energy_deposit_list_all = [hist_array_all[0][0][i] * hist_array_all[0][1][i] for i in
                                   range(len(hist_array_all[0][0]))]

        cumulative_threshold_array_all[0] = np.array(
            [sum(energy_deposit_list_all[i:]) for i in range(len(energy_deposit_list_all))])
        print("total count* energy Co", cumulative_threshold_per_scatter_array_all[0][0],
              cumulative_threshold_per_scatter_array_all[0][0] / cumulative_threshold_array_all[0][0])

        output_list = [Rate_factor, hist_array_all, cumulative_threshold_per_scatter_array_all[0],
                       cumulative_threshold_array_all[0],
                       hist_array_primary, cumulative_threshold_per_scatter_array_primary[0],
                       cumulative_threshold_array_primary[0]]

        print("all vs primary counts", cumulative_threshold_per_scatter_array_all[0][0],cumulative_threshold_per_scatter_array_primary[0][0])
        # output form, rate facotr to mHz, enenrgy edges, counts above the bin edge, counts* counts above the bin edge
        self.save_output(output_list, doped=False)

        # plot the graph
        if plot:
            fig, ax = plt.subplots(2, 4, figsize=(25, 10))
            print("counts pdf", hist_array_primary[0][0][:10])
            ax[0, 0].plot(hist_array_primary[0][1][:-1], hist_array_primary[0][0])
            ax[0, 0].set_xlabel("Energy [keV]")
            ax[0, 0].set_ylabel("Counts")
            ax[0, 0].set_xlim(0, max_gamma_int)
            ax[0, 0].set_title("PDF Per Interaction Primary")
            ax[0, 0].set_yscale("log")

            ax[0, 1].plot(hist_array_primary[0][1][:-1], cumulative_threshold_per_scatter_array_primary[0])
            ax[0, 1].set_xlabel("Energy [keV]")
            ax[0, 1].set_ylabel("Cumulative Counts")
            ax[0, 1].set_xlim(0, max_gamma_int)
            ax[0, 1].set_title("CDF Per Interaction Primary")
            ax[0, 1].set_yscale("log")

            ax[0, 2].plot(hist_array_primary[0][1][:-1], energy_deposit_list_primary)
            ax[0, 2].set_xlabel("Energy [keV]")
            ax[0, 2].set_ylabel("Energy deposit per bin [keV]")
            ax[0, 2].set_xlim(0, max_gamma_int)
            ax[0, 2].set_title("PDF Per Energy Deposit Primary")
            ax[0, 2].set_yscale("log")

            ax[0, 3].plot(hist_array_primary[0][1][:-1], cumulative_threshold_array_primary[0])
            ax[0, 3].set_xlabel("Energy [keV]")
            ax[0, 3].set_ylabel("Cumulative Energy Deposit [keV]")
            ax[0, 3].set_xlim(0, max_gamma_int)
            ax[0, 3].set_title("CDF Per Energy Deposit Primary")
            ax[0, 3].set_yscale("log")

            ax[1, 0].plot(hist_array_all[0][1][:-1], hist_array_all[0][0])
            ax[1, 0].set_xlabel("Energy [keV]")
            ax[1, 0].set_ylabel("Counts")
            ax[1, 0].set_xlim(0, max_gamma_int)
            ax[1, 0].set_title("PDF Per Interaction All")
            ax[1, 0].set_yscale("log")

            ax[1, 1].plot(hist_array_all[0][1][:-1], cumulative_threshold_per_scatter_array_all[0])
            ax[1, 1].set_xlabel("Energy [keV]")
            ax[1, 1].set_ylabel("Cumulative Counts")
            ax[1, 1].set_xlim(0, max_gamma_int)
            ax[1, 1].set_title("CDF Per Interaction All")
            ax[1, 1].set_yscale("log")

            ax[1, 2].plot(hist_array_all[0][1][:-1], energy_deposit_list_all)
            ax[1, 2].set_xlabel("Energy [keV]")
            ax[1, 2].set_ylabel("Energy deposit per bin [keV]")
            ax[1, 2].set_xlim(0, max_gamma_int)
            ax[1, 2].set_title("PDF Per Energy Deposit All")
            ax[1, 2].set_yscale("log")

            ax[1, 3].plot(hist_array_all[0][1][:-1], cumulative_threshold_array_all[0])
            ax[1, 3].set_xlabel("Energy [keV]")
            ax[1, 3].set_ylabel("Cumulative Energy Deposit [keV]")
            ax[1, 3].set_title("CDF Per Energy Deposit All")
            ax[1, 3].set_xlim(0, max_gamma_int)
            ax[1, 3].set_yscale("log")
            plt.show()
            # plt.savefig(self.plot_path + f"{self.source}{self.volume}_output_spectrum{self.out_tag}.pdf")

    def write_doped_sims_results(self):
        self.print_event_numbers(self.merged_df_phot, "write_doped_sims_results phot")
        # rate factor in mHz (doped / photo-absorption runs are normalised by G4_phot_gamma)

        Rate_factor = self.gamma_rate * 1000 / (self.G4_phot_gamma)
        ER_Ar = self.merged_df_phot[self.merged_df_phot["Volume"] == "LAr_phys"]["PreKinetic/MeV"] * 1000  # in keV

        hist_array = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        hist_array[0] = np.histogram(ER_Ar, bins=12000, range=(0, 1200))
        # 12 keV -> 1 Setiz threshold there is no change for gamma rejection
        # we need 0.1 keV, and this gives us 4800 bins

        # transfer edge to mid point per bin

        # get probablity per scattering and the statistics
        cumulative_threshold_per_scatter_array = [None]

        cumulative_threshold_per_scatter_array[0] = np.array(
            [sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array = [None]
        energy_deposit_list = [hist_array[0][0][i] * hist_array[0][1][i] for i in range(len(hist_array[0][0]))]

        cumulative_threshold_array[0] = np.array(
            [sum(energy_deposit_list[i:]) for i in range(len(energy_deposit_list))])
        print("total count* energy Co", cumulative_threshold_per_scatter_array[0][0],cumulative_threshold_per_scatter_array[0][0]/cumulative_threshold_array[0][0])

        output_list = [Rate_factor ,hist_array, cumulative_threshold_per_scatter_array[0], cumulative_threshold_array[0]]
        # output form, rate facotr to mHz, enenrgy edges, counts above the bin edge, counts* counts above the bin edge
        with open(f"/lzdata/runzezhang/result/GR_sims/Ba_doped_output{self.out_tag}.pkl", "wb") as f:
            pickle.dump(output_list, f)

    
    def write_doped_sims_results_v2(self, df, bin_start_mev=0.0, bin_end_mev=1.4, bin_width_mev=0.0001, plot= False):
        self.print_event_numbers(df, "write_doped_sims_results_v2")


        # the volume cut is already applied in combine_df
        # Filter out everything except gammas to ensure a clean starting dataset
        gamma_df = df[df["name"] == "gamma"].copy()
        # auto choose the range
        max_gamma = round(gamma_df["PreKinetic/MeV"].max(),1) +0.1
        bin_end_mev = max_gamma
        #max_kinetic MeV+ 0.1 MeV as maximum range


        # Define common bin configurations in MeV, then convert the final array to keV
        bins_mev = np.arange(bin_start_mev, bin_end_mev + bin_width_mev, bin_width_mev)
        bins_kev = bins_mev * 1000.0
        bin_width_kev = bin_width_mev * 1000.0


        # ------------------------------------------------------------------
        # 1. COMPTON PROCESSING
        # ------------------------------------------------------------------
        compt_df = gamma_df[gamma_df["Process"] == "compt"].copy()

        # Calculate energy deposited by Compton scatter (convert MeV -> keV)
        compt_df["Energy_Deposited/keV"] = (compt_df["PreKinetic/MeV"] - compt_df["PostKinetic/MeV"]) * 1000.0

        # Randomly sample based on the calculated Xenon probability column
        random_rolls = np.random.default_rng(12345).random(len(compt_df))
        xe_compt_df = compt_df[random_rolls < compt_df["Target_PXe"]]

        # Create the Compton histogram using keV bins
        compt_counts, _ = np.histogram(xe_compt_df["Energy_Deposited/keV"], bins=bins_kev)

        # Keep the K-shell share of the Xe Compton scatters: 2 of the 54 Xe electrons are K-shell
        compt_counts_scaled = compt_counts *2/ 54.0

        # ------------------------------------------------------------------
        # 2. PHOTOELECTRIC PROCESSING
        # ------------------------------------------------------------------
        # Isolate Xenon interactions (Pre_Target == 1.0) and restrict to K-shell (Shell_ID == 0)
        phot_df = gamma_df[gamma_df["Process"] == "phot"].copy()
        xe_k_phot_df = phot_df[(phot_df["Pre_Target"] == 1.0) & (phot_df["Shell_ID"] == 0)].copy()

        # Calculate energy deposited (convert MeV -> keV)
        xe_k_phot_df["Energy_Deposited/keV"] = (xe_k_phot_df["PreKinetic/MeV"] - xe_k_phot_df[
            "PostKinetic/MeV"]) * 1000.0

        # Create the Photoelectric histogram using keV bins
        phot_counts, _ = np.histogram(xe_k_phot_df["Energy_Deposited/keV"], bins=bins_kev)

        # ------------------------------------------------------------------
        # 3. COMBINE AND PLOT TOTAL SPECTRUM (LINE PLOT IN keV)
        # ------------------------------------------------------------------
        total_counts = compt_counts_scaled + phot_counts
        bin_centers_kev = (bins_kev[:-1] + bins_kev[1:]) / 2.0
        if plot:
            plt.figure(figsize=(8, 6))

            # Clean standard line plots mapping straight to the bin center coordinates
            plt.plot(bin_centers_kev, total_counts, label='Total (Compt K + Phot K)', color='r', lw=2.5)
            plt.plot(bin_centers_kev, compt_counts_scaled, label='Compton (Xe K Shell Scaled)', color='blue',  lw=1.5)
            plt.plot(bin_centers_kev, phot_counts, label='Photoelectric (Xe K-Shell)', color='orange',  lw=1.5)

            plt.title("Gamma Deposited Energy Spectrum in Xenon")
            plt.xlabel("Energy Deposited (keV)")
            plt.ylabel(f"Counts / {bin_width_kev:.1f} keV Bin")
            plt.legend()
            # plt.grid(True, alpha=0.3)
            # plt.yscale('log', nonpositive='clip')  # Toggle off if you prefer a linear scale layout
            plt.savefig(self.plot_path +f"{self.source}{self.volume}_doped_energy_dep{self.out_tag}.pdf")
            print('bin_width_kev', bin_width_kev)

        # ------------------------------------------------------------------
        # 4. PLOT BINDING ENERGY (ALL XENON PHOTOELECTRIC SHELLS IN keV)
        # ------------------------------------------------------------------
        all_xe_phot = phot_df[phot_df["Pre_Target"] == 1.0].copy()

        # Convert Binding Energy to keV
        print("minimum binding" , min(all_xe_phot["Binding_Energy/MeV"]) )

        all_xe_phot["Binding_Energy/keV"] = all_xe_phot["Binding_Energy/MeV"] * 1000.0
        valid_be_df = all_xe_phot[all_xe_phot["Binding_Energy/keV"] > 0]
        if plot:
            plt.figure(figsize=(8, 5))
            # 0.1 keV bins up to 45 keV
            be_bins_kev = np.arange(0.0, 45.0, 0.1)

            total_xe_compton_counts = len(xe_compt_df)
            electron_per_shell = [2 / 54, 8 / 54, 18 / 54, 18 / 54, 8 / 54]
            compton_per_shell = [total_xe_compton_counts *i for i in electron_per_shell]
            print('compton_per_shell', compton_per_shell)

            # Nominal Xenon binding energy center points in keV
            xe_shell_energies_kev = [34.56, 5.10, 1.00, 0.12, 0.01]

            # Plot the Compton distributions as matching height spikes/bars
            # We use a small width matching the bin size to blend seamlessly into the histogram layout
            plt.bar(xe_shell_energies_kev, compton_per_shell, width=0.1, color='orange',
                    edgecolor='darkorange', alpha=0.9, label='Compton (Xe All Shells)')
            
            plt.hist(valid_be_df["Binding_Energy/keV"], bins=be_bins_kev, color='green', alpha=0.7,
                      label='Photoelectric (Xe All Shells)')
            plt.title("Reconstructed Photoelectric Binding Energy Spectrum (Xenon All Shells)")
            plt.xlabel("Binding Energy (keV)")
            plt.ylabel("Counts / 0.1 keV Bin")
            # plt.grid(True, alpha=0.3)

            # Reference guide line for the physical Xenon K-edge peak position
            # plt.axvline(x=34.56, color='r', linestyle=':', alpha=0.7, label='Expected Xe K-edge (~34.56 keV)')
            plt.legend()
            plt.yscale("log")
            plt.savefig(self.plot_path+f"{self.source}{self.volume}_binding_energy_xe{self.out_tag}.pdf")
            print("BInding energy unique",valid_be_df["Binding_Energy/keV"].unique() )


        # spectrum for xenon absorption only need total counts
        # the sepctrum is energy deposition spectrum but only valuable variable is the total counts or the 1st bin number
        # of the cumulative scatter
        hist_array = [None]
        # hist_array[0] = np.histogram(ER_Ar, bins=100, range=(0, 1200))
        hist_array[0] = (total_counts, bins_kev)

        cumulative_threshold_per_scatter_array = [None]

        cumulative_threshold_per_scatter_array[0] = np.array(
            [sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])

        # histogram per scattering per keV
        cumulative_threshold_array = [None]
        energy_deposit_list = [hist_array[0][0][i] * hist_array[0][1][i] for i in range(len(hist_array[0][0]))]

        cumulative_threshold_array[0] = np.array(
            [sum(energy_deposit_list[i:]) for i in range(len(energy_deposit_list))])
        print("total count* energy", cumulative_threshold_per_scatter_array[0][0],
              cumulative_threshold_per_scatter_array[0][0] / cumulative_threshold_array[0][0])
        # doped / photo-absorption runs are normalised by G4_phot_gamma (set in read_files)
        Rate_factor = self.gamma_rate * 1000 / (self.G4_phot_gamma)
        output_list = [Rate_factor, hist_array, cumulative_threshold_per_scatter_array[0],
                       cumulative_threshold_array[0]]
        # output form, rate facotr to mHz, enenrgy edges, counts above the bin edge, counts* counts above the bin edge
        self.save_output(output_list, doped=True)

        return total_counts, bins_kev
    
    def read_ER_CF_per_deposit_rate_cumulative(self):
        # rate factor in mHz
        Rate_factor = self.gamma_rate*1000 / (self.G4_events_gamma)
        ER_Ar = self.merged_df[self.merged_df["Volume"] == "LAr_phys"]["ER_near/eV"] / 1000
        ER_CF4 = self.merged_df[self.merged_df["Volume"] == "hydraulic_fluid_phys"]["ER_near/eV"] / 1000
        ER_sum = self.merged_df["ER_near/eV"] / 1000

        hist_array = [None]

        hist_array[0] = np.histogram(ER_CF4, bins=100,range=(0, 660))



        cumulative_threshold_array = [None]

        cumulative_threshold_array[0] = np.array([sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])
        # find if compton edge exist in CF4 cumulative spectrum
        for j in range(len(cumulative_threshold_array[0])):
            if hist_array[0][1][j] > 500:
                print("500 keV edge", cumulative_threshold_array[0][j])
                break

        # find what bin first reach 150mHz
        for i in range(len(cumulative_threshold_array[0])):
            if cumulative_threshold_array[0][i]*Rate_factor<=200:
                print(cumulative_threshold_array[0][i],i,"is the threshold")
                break
        fig, ax = plt.subplots(1, 1, figsize=(5, 4))
        ax.bar(hist_array[0][1][i-2:-1], Rate_factor * cumulative_threshold_array[0][i-2:], width=np.diff(hist_array[0][1][i-2:]),
                  align="edge",
                  edgecolor="black")
        bin0_len = int(hist_array[0][1][1] - hist_array[0][1][0])
        ax.set_xlabel("ER/keV threshold per deposition in CF4")
        ax.set_ylabel(" Rate mHz")
        ax.set_yscale("log")
        # ax.ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
        ax.minorticks_on()
        # ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)


        plt.savefig(self.plot_path + f"Co_1E5_CF4_ER_perdepostion_cumulative_coldrate{self.out_tag}.pdf")
    def read_ER_Ar_CF_1d_sum_rate(self):
        # calcualte sum of ER classified in Ar and CF4 per event
        # and sum rate is over both volume in Ar and CF4

        Rate_factor = self.gamma_rate / (3600*self.G4_events_gamma) # /h per geant run file
        ER_Ar_sum = self.merged_df[self.merged_df["Volume"]=="LAr_phys"].groupby("Event")["ER_near/eV"].sum()/1000
        ER_CF4_sum = self.merged_df[self.merged_df["Volume"]=="hydraulic_fluid_phys"].groupby("Event")["ER_near/eV"].sum()/1000

        ER_sum = self.merged_df.groupby("Event")["ER_near/eV"].sum() / 1000

        hist_array = [None] * 3

        hist_array[0] = np.histogram(ER_Ar_sum, bins=50)
        hist_array[1] = np.histogram(ER_CF4_sum, bins=50)
        hist_array[2] = np.histogram(ER_sum, bins=50)


        fig, ax = plt.subplots(1,3, figsize=(14, 4))
        ax[0].plot(hist_array[0][1][:-1], Rate_factor*hist_array[0][0])
        bin0_len = int(hist_array[0][1][1]-hist_array[0][1][0])
        ax[0].set_xlabel("ER/keV per event in LAr")
        ax[0].set_ylabel("Rate/(h*"+str(bin0_len)+" keV)")
        ax[0].minorticks_on()
        ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[1].plot(hist_array[1][1][:-1], Rate_factor*hist_array[1][0])
        ax[1].set_xlabel("ER/keV per event in CF4")
        bin1_len = int(hist_array[1][1][1] - hist_array[1][1][0])
        ax[1].set_ylabel("Rate/(h*"+str(bin1_len)+" keV)")
        ax[1].grid(True)
        ax[1].minorticks_on()
        ax[1].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        ax[1].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[2].plot(hist_array[2][1][:-1], Rate_factor*hist_array[2][0])
        ax[2].set_xlabel("ER/keV per event ")
        bin2_len = int(hist_array[2][1][1] - hist_array[2][1][0])
        ax[2].set_ylabel("Rate/(h*"+str(bin2_len)+" keV)")
        ax[2].grid(True)
        ax[2].minorticks_on()
        ax[2].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        ax[2].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)




        plt.savefig(self.plot_path + f"Co_1E5_ER_coldrate{self.out_tag}.pdf")
    def read_ER_Ar_CF_1d_sum_counts(self):
        # calcualte sum counts of ER classified in Ar and CF4 per event
        # and sum rate is over both volume in Ar and CF4

        Rate_factor = self.gamma_rate / (3600*self.G4_events_gamma) # /h per geant run file
        ER_Ar_sum = self.merged_df[self.merged_df["Volume"]=="LAr_phys"].groupby("Event")["ER_near/eV"].sum()/1000
        ER_CF4_sum = self.merged_df[self.merged_df["Volume"]=="hydraulic_fluid_phys"].groupby("Event")["ER_near/eV"].sum()/1000

        ER_sum = self.merged_df.groupby("Event")["ER_near/eV"].sum() / 1000

        hist_array = [None] * 3




        fig, ax = plt.subplots(1,3, figsize=(14, 4))
        ax[0].hist(ER_Ar_sum, bins=50, range=(0,1400))
        bin_len = 1400/50
        ax[0].set_xlabel("ER/keV per event in LAr")
        ax[0].set_ylabel("Rate/(h*"+str(bin_len)+" keV)")
        ax[0].minorticks_on()
        # ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[1].hist(ER_CF4_sum, bins=50, range=(0,1400))
        ax[1].set_xlabel("ER/keV per event in CF4")

        ax[1].set_ylabel("Rate/(h*"+str(bin_len)+" keV)")
        # ax[1].grid(True)
        ax[1].minorticks_on()
        # ax[1].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[1].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[2].hist(ER_sum, bins=50, range=(0,1400))
        ax[2].set_xlabel("ER/keV per event ")
        ax[2].set_ylabel("Rate/(h*"+str(bin_len)+" keV)")
        # ax[2].grid(True)
        ax[2].minorticks_on()
        # ax[2].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        # ax[2].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)




        plt.savefig(self.plot_path + f"Co_1E5_ER_counts{self.out_tag}.pdf")

    def read_ER_Ar_CF_1d_sum_rate_cummulative(self):
        # calcualte sum of ER classified in Ar and CF4 per event
        # cumulative, event rate above NR threshold
        Rate_factor = self.gamma_rate / (3600*self.G4_events_gamma) # /h per geant run file
        ER_Ar_sum = self.merged_df[self.merged_df["Volume"]=="LAr_phys"].groupby("Event")["ER_near/eV"].sum()/1000
        ER_CF4_sum = self.merged_df[self.merged_df["Volume"]=="hydraulic_fluid_phys"].groupby("Event")["ER_near/eV"].sum()/1000

        ER_sum = self.merged_df.groupby("Event")["ER_near/eV"].sum() / 1000

        hist_array = [None] * 3

        hist_array[0] = np.histogram(ER_Ar_sum, bins=50)
        hist_array[1] = np.histogram(ER_CF4_sum, bins=50)
        hist_array[2] = np.histogram(ER_sum, bins=50)

        cumulative_threshold_array = [None]*3

        cumulative_threshold_array[0] = np.array([sum(hist_array[0][0][i:]) for i in range(len(hist_array[0][0]))])
        cumulative_threshold_array[1] = np.array([sum(hist_array[1][0][i:]) for i in range(len(hist_array[1][0]))])
        cumulative_threshold_array[2] = np.array([sum(hist_array[2][0][i:]) for i in range(len(hist_array[2][0]))])




        fig, ax = plt.subplots(1,3, figsize=(14, 4))
        ax[0].plot(hist_array[0][1][:-1], Rate_factor*cumulative_threshold_array[0])
        bin0_len = int(hist_array[0][1][1]-hist_array[0][1][0])
        ax[0].set_xlabel("ER/keV threshold in LAr")
        ax[0].set_ylabel("Rate/(h)")
        ax[0].minorticks_on()
        ax[0].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        ax[0].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[1].plot(hist_array[1][1][:-1], Rate_factor*cumulative_threshold_array[1])
        ax[1].set_xlabel("ER/keV threshold in CF4")
        bin1_len = int(hist_array[1][1][1] - hist_array[1][1][0])
        ax[1].set_ylabel("Rate/(h)")
        ax[1].grid(True)
        ax[1].minorticks_on()
        ax[1].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        ax[1].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)

        ax[2].plot(hist_array[2][1][:-1], Rate_factor*cumulative_threshold_array[2])
        ax[2].set_xlabel("ER/keV threshold ")
        bin2_len = int(hist_array[2][1][1] - hist_array[2][1][0])
        ax[2].set_ylabel("Rate/(h)")
        ax[2].grid(True)
        ax[2].minorticks_on()
        ax[2].grid(which="major", linestyle="-", linewidth=0.8, alpha=0.7)
        ax[2].grid(which="minor", linestyle=":", linewidth=0.5, alpha=0.4)




        plt.savefig(self.plot_path + f"Co_1E5_ER_coldrate_cumulative{self.out_tag}.pdf")

    def read_ER_Ar_CF_2d_sum(self):
        # calcualte sum of ER classified in Ar and CF4 per event
        # 2d histogram


        ER_Ar_sum = self.merged_df[self.merged_df["Volume"]=="LAr_phys"].groupby("Event")["ER_near/eV"].sum()/1000
        ER_CF4_sum = self.merged_df[self.merged_df["Volume"]=="hydraulic_fluid_phys"].groupby("Event")["ER_near/eV"].sum()/1000

        evt = pd.concat([ER_Ar_sum, ER_CF4_sum], axis=1)
        evt.columns = ["ER_Ar_keV", "ER_CF4_keV"]  # <-- you create these names
        evt = evt.fillna(0)

        fig, ax = plt.subplots()
        print("max x and y", max(evt["ER_Ar_keV"]),max(evt["ER_CF4_keV"]))
        sc = ax.hist2d(evt["ER_Ar_keV"], evt["ER_CF4_keV"], bins=50,
                       cmap="plasma", norm="log", alpha=0.7)

        ax.set_xlabel("ER_Ar/keV")
        ax.set_ylabel("ER_CF4/keV")
        # ax.set_xlim(0, 200)
        # ax.set_ylim(-100, 800)
        cbar = plt.colorbar(sc[3], ax=ax)
        cbar.set_label("Counts(log)")
        plt.savefig(self.plot_path + f"Co_1E5_ER_density{self.out_tag}.pdf")




    def read_original_spectrum(self):
        list1, list2, list3 = [], [], []
        b_older = 0
        with open("./AmLiNO3_simulated_prob_MeV_raw.txt") as f:
            for line in f:
                a, b = line.split()
                list1.append(float(a))
                list2.append(float(b))
                b_older=b
                list3.append(float(b))

        return(list2, list1)
    def read_exposure(self,filename):
        # Define your path (we'll use a relative path)
        file_path = os.path.join('..', 'exp_exposure', filename)

        # Read the file
        # sep='\s+' handles any number of spaces or tabs as delimiters
        df = pd.read_csv(file_path, sep='\s+', skiprows=1, header=None)

        return df



class test_csv():
    def __init__(self):
        list1 = [1,3,4.5,6.7,8.9]
        with open("/data/runzezhang/test.csv", 'w', newline='') as myfile:
            wr = csv.writer(myfile)
            wr.writerow(list1)
        with open("/data/runzezhang/test.csv", 'r') as file:
            reader = csv.reader(file)
            # Read the first row (assuming single row for simplicity)
            number_list = next(reader)
            # Convert the strings to floats
            number_list = [float(value) for value in number_list]

        print(number_list)


if __name__=="__main__":
    # sn = SN(doped=True, source="Cs", volume="bulk")
    # sn = SN(doped=True, source="Cs", volume="dome")
    # sn = SN(doped=False, source="Cs", volume="bulk")
    # sn = SN(doped=False, source="Cs", volume="dome")
    # sn = SN(doped=True, source="Cs", volume="")
    # defaults: parallel=True, jar="new", cut="new", temperature=119.6
    # (folders from sim_naming.chunk_paths; numbers of simulated events set by hand in read_files)
    # sn = SN(doped=True, source="Cs", volume="bulk")                                   # parallel, doped
    # sn = SN(doped=False, source="Cs", volume="bulk", parallel=False)                  # single run, new jar
    # sn = SN(doped=False, source="Cs", volume="bulk", parallel=False, jar="old", cut="old")  # single, old jar
    # sn = SN(doped=False, source="Cs", volume="bulk", jar="new", cut="new")            # check: old cut on new jar
    # sn = SN(doped=True, source="Cs", volume="bulk", jar="new", cut="new")

    sn = SN(doped=False, source="Co", volume="bulk", jar="new", cut="new")  # check: old cut on new jar
    sn = SN(doped=True, source="Co", volume="bulk", jar="new", cut="new")
    #
    # sn = SN(doped=True, source="Co", volume="bulk")
    # sn = SN(doped=True, source="Co", volume="dome")
    # sn = SN(doped=False, source="Co", volume="bulk")
    # sn = SN(doped=False, source="Co", volume="dome")
    #
    # sn = SN(doped=True, source="Ba", volume="bulk")
    # sn = SN(doped=True, source="Ba", volume="dome")
    # sn = SN(doped=False, source="Ba", volume="bulk")
    # sn = SN(doped=False, source="Ba", volume="dome")
    #
    # sn = SN(doped=True, source="Th", volume="bulk")
    # sn = SN(doped=True, source="Th", volume="dome")
    # sn = SN(doped=False, source="Th", volume="bulk")
    # sn = SN(doped=False, source="Th", volume="dome")
    #
    # sn = SN(doped=True, source="Hot_Cs", volume="bulk")
    # sn = SN(doped=True, source="Hot_Cs", volume="dome")
    # sn = SN(doped=False, source="Hot_Cs", volume="bulk")
    # sn = SN(doped=False, source="Hot_Cs", volume="dome")

    # test = test_csv()