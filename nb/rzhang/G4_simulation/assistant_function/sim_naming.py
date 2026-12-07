"""Shared naming for the gamma simulation analysis.

Used by Custom_Claude/SN_plot_both.py (writes the outputs) and
Backgrounds/Wrapup_analysis_claude_v1.py (reads them), so both build the same folder and file
names. Change a name here, never in only one of the two scripts.

    chunk_paths(...)  -> where SN_plot_both reads the part CSVs
    output_name(...)  -> the .pkl file name SN_plot_both writes and the Wrapup reads
    OUTPUT_DIR        -> the folder all .pkl outputs go to
"""
import os

GR = "/lzdata/runzezhang/result/GR_sims/"
OUTPUT_DIR = GR + "sim_outputs/"

# source -> (name used by the parallel runs, name used by the single runs and in output names)
_SOURCES = {
    "cs137": ("cs137", "Cs"),
    "co60": ("co60", "Co"),
}
_ALIASES = {"cs": "cs137", "cs137": "cs137", "co": "co60", "co60": "co60"}


def source_names(source):
    """("cs137", "Cs") for "Cs" or "cs137"; ("co60", "Co") for "Co" or "co60"."""
    key = _ALIASES.get(str(source).lower())
    if key is None:
        raise ValueError(f"unknown source '{source}'; known: Cs/cs137, Co/co60")
    return _SOURCES[key]


def temp_tag(temperature):
    """119.6 -> "119K", 116.7 -> "116K"."""
    return f"{int(temperature)}K"


def events_tag(n_events):
    """4999995 -> "5E6", 1e8 -> "1E8", 2.5e6 -> "2.5E6"."""
    mantissa, exponent = f"{float(n_events):.1e}".split("e")
    mantissa = mantissa.rstrip("0").rstrip(".")
    return f"{mantissa}E{int(exponent)}"


def _check(name, value, allowed):
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got '{value}'")


def chunk_paths(source, parallel, temperature, jar="new"):
    """Folders with the part CSVs and their file prefix: (base_path, doped_path, csv_prefix).

    parallel=True : run_gamma.sh runs, gamma/<cs137|co60>/run_<T>K_<nd|dp>/chunked_..._parallel_.../
                    (these runs only exist with the new jar)
    parallel=False: single runs, chunked_root_files_<Cs|Co>_5E6_ER[_new_jar]/ and
                    chunked_root_files_<Cs|Co>_1E8_shell[_new_jar]/ ; jar="new" adds _new_jar
    """
    _check("jar", jar, ("new", "old"))
    par_name, single_name = source_names(source)
    if parallel:
        if jar != "new":
            raise ValueError("parallel runs only exist with the new jar (jar='new')")
        run = GR + f"gamma/{par_name}/run_{temperature:g}K_"
        return (run + f"nd/chunked_root_files_{par_name}_parallel_ER/",
                run + f"dp/chunked_root_files_{par_name}_parallel_shell/",
                par_name)
    suffix = "_new_jar" if jar == "new" else ""
    return (GR + f"chunked_root_files_{single_name}_5E6_ER{suffix}/",
            GR + f"chunked_root_files_{single_name}_1E8_shell{suffix}/",
            single_name)


def output_name(source, volume, jar, cut, parallel, temperature, n_events, doped):
    """File name of a simulation output, e.g. "Cs_bulk_jarnew_cutnew_parallel_119K_5E6_nd.pkl".

    source      : Cs/cs137 or Co/co60 (written as Cs / Co)
    volume      : "" (written as "all"), "bulk", "dome", "bottom"
    jar         : "new" / "old"  which simulation files were read
    cut         : "new" / "old"  which region boundaries were applied
    parallel    : True / False   parallel (run_gamma.sh) or single run
    temperature : e.g. 119.6 -> "119K"
    n_events    : simulated events used for the normalisation, e.g. 5e6 -> "5E6"
    doped       : True -> "dp", False -> "nd"
    """
    _check("jar", jar, ("new", "old"))
    _check("cut", cut, ("new", "old"))
    _check("volume", volume, ("", "all", "bulk", "dome", "bottom"))
    single_name = source_names(source)[1]
    return "_".join([
        single_name,
        volume or "all",
        f"jar{jar}",
        f"cut{cut}",
        "parallel" if parallel else "single",
        temp_tag(temperature),
        events_tag(n_events),
        "dp" if doped else "nd",
    ]) + ".pkl"


def output_path(*args, **kwargs):
    """OUTPUT_DIR + output_name(...)."""
    return os.path.join(OUTPUT_DIR, output_name(*args, **kwargs))


if __name__ == "__main__":
    # quick self-check
    print(chunk_paths("Cs", True, 119.6))
    print(chunk_paths("Cs", False, 119.6, jar="new"))
    print(chunk_paths("Cs", False, 119.6, jar="old"))
    print(output_name("Cs", "bulk", "new", "new", True, 119.6, 4999995, False))
    print(output_name("cs137", "", "new", "old", True, 119.6, 1e8, True))
