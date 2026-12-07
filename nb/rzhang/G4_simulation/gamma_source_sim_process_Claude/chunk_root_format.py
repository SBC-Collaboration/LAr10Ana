import uproot
import pandas as pd
import numpy as np
import os, time, glob, re

# Parallel runs: every parallel Geant4 file restarts its event numbers at 0, so the files are read one
# after another and each continues the numbering of the previous one, as one long Geant4 run would:
#     Event_local = event number inside its own parallel file (0 entries forward-filled)
#     Run         = index of the parallel file (1, 2, ...)
#     Event       = Event_local + (last Event_local of all previous files + 1)

# cp /lzdata/runzezhang/Geant4Simulaions/g411_TN/TN_source_AmLi_LZ.mac /lzdata/runzezhang/result/TN_sims_D/chunked_root_files_pn_1E7_outside_lead_gamma/
# change the mac name and chunk folder to save the macro configuration
class ReadRoot:
    def __init__(self, doped = False, source ="Cs", parallel_pattern=None, temperature=119.6):
        # parallel_pattern: glob of the parallel files inside base_path, e.g. "dmx_Cs_1e7_*.root".
        # None keeps the old behaviour: one file, self.filepath.
        self.base_path = "/lzdata/runzezhang/result/GR_sims/"
        if parallel_pattern is not None:
            # parallel files and their chunked folder live in the run folder: run_119.6K_nd (non-doped) or run_119.6K_dp (doped)
            self.base_path = f"/lzdata/runzezhang/result/GR_sims/gamma/{source}/run_{temperature}K_{'dp' if doped else 'nd'}/"
        self.plot_path = f'/lzdata/runzezhang/result/GR_sims/plot/'

        # self.base_path = "/lzdata/runzezhang/result/TN_box/"
        # self.plot_path = '/lzdata/runzezhang/result/TN_box/plot/'

        # self.false_1 = "AmLi_1E7_false1.csv"
        # self.false_2 = "AmLi_1E7_false2.csv"
        # self.signal = "AmLi_1E7_sig.csv"
        # self.false_1_mid = "AmLi_1E7_false1_mid.csv"
        # self.false_2_mid = "AmLi_1E7_false2_mid.csv"
        # self.signal_mid = "AmLi_1E7_sig_mid.csv"
        #
        # self.false_1_path = self.base_path + self.false_1
        # self.false_2_path = self.base_path + self.false_2
        # self.false_1_path_mid = self.base_path + self.false_1_mid
        # self.false_2_path_mid = self.base_path + self.false_2_mid
        # self.signal_path_mid = self.base_path + self.signal_mid
        # self.signal_path = self.base_path + self.signal
        self.doped = doped
        self.source = source
        self.filepath = self.base_path + f"dmx_{self.source}_5E6_ER.root"
        # self.filepath = self.base_path + f"dmx_gray_{self.source}_1e7.root"
        # self.filepath = self.base_path + "dmx_AmLi.root" # test
        self.parallel = parallel_pattern is not None
        if self.parallel:
            # sort dmx_2 before dmx_10
            natural_key = lambda p: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", os.path.basename(p))]
            self.filepaths = sorted(glob.glob(self.base_path + parallel_pattern), key=natural_key)
            if not self.filepaths:
                raise FileNotFoundError(f"no files match {self.base_path + parallel_pattern}")
        else:
            self.filepaths = [self.filepath]
        print("input files:", self.filepaths)
        self.tree_name = "tree"  # Assuming your TTree is named "tree"

        # Define the columns you want to read and write
        self.selected_columns = ["Event", "name", "Parent ID", "Track ID", "Step ID", "X/mm",'Y/mm', 'Z/mm', "PreKinetic/MeV",
                                 "PostKinetic/MeV",
                                 "Recoiled/MeV", "Volume", "Process", "Pre_Target", "X_post/mm","Y_post/mm","Z_post/mm"]
        self.selected_columns_doped = ["Event", "name", "Parent ID", "Track ID", "Step ID", "X/mm",'Y/mm', 'Z/mm', "PreKinetic/MeV",
                                 "PostKinetic/MeV",
                                 "Recoiled/MeV", "Volume", "Process", "Pre_Target", "X_post/mm","Y_post/mm","Z_post/mm"]
        if doped:
            self.selected_columns = self.selected_columns_doped

    def chunk_and_write_root(self, start_chunk_cum = 0,nums_chunk_per_file=10, output_dir=None):
        # nums_chunk_per_file is per input file: 8 parallel files with nums_chunk_per_file=10 give 80 chunk files,
        # numbered dmx_{source}_1.root ... dmx_{source}_80.root
        if output_dir is None:
            if self.parallel:
                # new folders, so the old chunks of the single-file runs are not overwritten
                if self.doped:
                    output_dir = os.path.join(self.base_path, f"chunked_root_files_{self.source}_parallel_shell")
                else:
                    output_dir = os.path.join(self.base_path, f"chunked_root_files_{self.source}_parallel_ER")
            elif self.doped:
                output_dir = os.path.join(self.base_path, f"chunked_root_files_{self.source}_1E8_shell")
            else:
                output_dir = os.path.join(self.base_path, f"chunked_root_files_{self.source}_5E6_ER")
        os.makedirs(output_dir, exist_ok=True)

        chunk_num = start_chunk_cum
        event_start = 0.0  # first global event number of the next file
        events_per_file = []
        for run, filepath in enumerate(self.filepaths, start=1):
            chunk_num, last_local, n_entries = self.chunk_one_file(filepath, run, chunk_num, nums_chunk_per_file,
                                                                  output_dir, event_start)
            # events are numbered 0..N-1 in each file, so the file simulated last_local + 1 events
            # (a few too few if the very last events of the file left no entries in the tree)
            events_per_file.append({"Run": run, "File": os.path.basename(filepath),
                                    "First event": event_start, "Last event": event_start + last_local,
                                    "Events": last_local + 1, "Events with entries": n_entries,
                                    "Last chunk": chunk_num})
            event_start += last_local + 1

        if self.parallel:
            # total simulated events for the normalisation in SN_plot_both.py
            summary_path = os.path.join(output_dir, f"{self.source}_events_per_file.csv")
            pd.DataFrame(events_per_file).to_csv(summary_path, index=False)
            print("events per file written to", summary_path,
                  "total events", sum(r["Events"] for r in events_per_file))
        print(f"\nFinished chunking into {chunk_num - start_chunk_cum} files (last chunk number {chunk_num}) in {output_dir}.")

    def chunk_one_file(self, filepath, run, chunk_num, nums_chunk_per_file, output_dir, event_start=0.0):
        # event_start: global number of event 0 of this file (0 for the first file)
        print(f"\nrun {run}: {filepath}")
        with uproot.open(filepath) as file:

            tree = file[self.tree_name]
            print("columns", tree.keys())
            total_entries = int(tree.num_entries)
            print(f"Total entries in original file: {total_entries}")

            # Calculate entries per chunk (rounded up, so the file gives nums_chunk_per_file chunks, not nums_chunk_per_file + 1)
            entries_per_chunk = int(np.ceil(total_entries / nums_chunk_per_file))
            # Ensure all entries are covered, handle remainder
            entry_steps = [entries_per_chunk] * (nums_chunk_per_file - 1)
            entry_steps.append(total_entries - sum(entry_steps))

            print(f"Splitting into {nums_chunk_per_file} chunks.")
            print(f"Entries per chunk (approx): {entries_per_chunk}")

            # Get the schema (data types) of the selected columns for writing
            # You need to open the tree to get the types. We can get it from a small head.
            # Convert to dictionary format as required by uproot.recreate
            branch_types = {col: tree[col].interpretation.numpy_dtype for col in self.selected_columns}

            start_entry = 0
            carry = 0.0      # last event number of the previous step; the 0 rows at the very start are event 0
            leftover = None  # rows of an event that continues in the next step
            n_events = 0
            # Iterate through the ROOT file in chunks
            for arrays in tree.iterate(expressions=self.selected_columns, library="pd", entry_start=0,
                                       entry_stop=total_entries, step_size=entries_per_chunk):
                arrays = arrays.reset_index(drop=True)
                arrays['name'] = arrays['name'].astype(str)
                arrays['Volume'] = arrays['Volume'].astype(str)
                arrays['Process'] = arrays['Process'].astype(str)
                start_entry += len(arrays)
                is_last_step = start_entry >= total_entries

                # renumber: a 0 takes the previous event number (same rule as reidx_event in readroot)
                raw = arrays["Event"].astype(np.float64)
                local = raw.where(raw != 0).ffill().fillna(carry)
                if not local.is_monotonic_increasing or local.iloc[0] < carry:
                    raise ValueError(f"{filepath}: event numbers go backwards after filling the 0 entries; "
                                     "a merged multi-threaded file with interleaved events cannot be renumbered")
                carry = float(local.iloc[-1])
                arrays["Event_local"] = local
                arrays["Run"] = np.int32(run)
                # continue the numbering of the previous files (event_start = 0 for the first / single file)
                arrays["Event"] = event_start + local

                # keep whole events in one chunk: the last event of this step may continue in the next one
                if leftover is not None:
                    arrays = pd.concat([leftover, arrays], ignore_index=True)
                    leftover = None
                if not is_last_step:
                    open_event = arrays["Event"] == arrays["Event"].iloc[-1]
                    leftover = arrays[open_event].reset_index(drop=True)
                    arrays = arrays[~open_event]
                    if arrays.empty:
                        continue  # the whole step was one event; it goes into the next chunk

                chunk_num += 1
                n_events += arrays["Event"].nunique()
                output_filename = os.path.join(output_dir, f"dmx_{self.source}_{chunk_num}.root")

                print(f"Processing chunk {chunk_num} (run {run}, {len(arrays)} rows, {arrays['Event'].nunique()} events)")

                # Convert the pandas DataFrame to a dictionary of NumPy arrays
                # This is the format uproot.recreate expects for TTree branches
                data_to_write = {col: arrays[col].values for col in self.selected_columns + ["Event_local", "Run"]}
                data_to_write["Event"] = arrays["Event"].to_numpy(dtype=np.float64)

                try:
                    with uproot.recreate(output_filename, compression=uproot.LZ4(level=4)) as output_file:
                        output_file[self.tree_name] = data_to_write
                    print(f"Successfully wrote {len(arrays)} entries to {output_filename}")
                except Exception as e:
                    print(f"Error writing chunk {chunk_num} to {output_filename}: {e}")

                time.sleep(1)

        print(f"run {run}: events {event_start:.0f} to {event_start + carry:.0f}, {n_events} with entries")
        return chunk_num, carry, n_events


# Example usage:
if __name__ == "__main__":
    # reader = ReadRoot(doped=False, source= "Cs")
    # reader = ReadRoot(doped=True, source="Cs")
    # reader.chunk_and_write_root(start_chunk_cum=0,nums_chunk_per_file=20)

    # parallel files: 8 files x 10 chunks per file -> dmx_Cs_1.root ... dmx_Cs_80.root
    reader = ReadRoot(doped=True, source="co60", parallel_pattern="gamma_p*.root")
    reader.chunk_and_write_root(start_chunk_cum=0, nums_chunk_per_file=5)

    reader = ReadRoot(doped=False, source="co60", parallel_pattern="gamma_p*.root")
    reader.chunk_and_write_root(start_chunk_cum=0, nums_chunk_per_file=5)