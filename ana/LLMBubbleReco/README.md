# LLMBubbleReco — LLM-agent bubble reconstruction for SBC-25

LLM sub-agents find bubbles in the camera images of an SBC-25 event. Classical code turns them into
3D positions:

1. **onset**: finds the first frame with a bubble (`onset.py`, no LLM)
2. **patches**: the LLM draws bounding boxes per camera frame (`steps.find_patches`)
3. **centres**: circle Hough on each box (`hough.py`, a port of `ana/BubbleFinder.py`) or the LLM
4. **matching**: all cross-camera combinations are triangulated (`ana/Reconstruction3D.py`) and ranked by reprojection error
5. **downselection**: greedy (lowest RMS first) and/or an LLM pick

Events are read with the repo's `GetEvent` (`io_events.py`). Output is a `.sbc` file with one row per
(event, frame).

## Setup

```bash
cd /exp/e961/app/users/gputnam/LAr10Ana && source setup.sh && cd ana/LLMBubbleReco
```

`setup.sh` puts the repo root, which holds `GetEvent.py`, on `PYTHONPATH`. `camera_model.py` adds
`ana/` itself. LLM calls go to one of two places:
- `--billing api` (default): the FNAL LiteLLM proxy. The key is read from `~/.config/litellm-key`,
  and `--max-cost` caps the spend in $.
- `--billing subscription`: Anthropic models only, run through `claude -p` on your claude.ai login.
  This counts against the subscription usage limits instead of costing $. At startup the script
  checks `claude auth status`. If the CLI is not logged in to claude.ai, or a call fails mid-run
  with an authentication error, it runs `claude auth login --claudeai` in the terminal and then
  continues. Without a terminal (batch jobs) it stops cleanly, so log in first.

## 1. `run_reco.py` — reconstruct a run

```bash
python run_reco.py /exp/e961/data/SBC-25-unpacked/20260213_4 --events 0-4
```

| option | default | meaning |
|---|---|---|
| `rundir` | — | run directory or `.tar` (anything `GetEvent` reads) |
| `--events` | all | e.g. `0,3,5-9` |
| `--center hough\|llm` | `hough` | how bubble centres are found inside each box |
| `--downselect greedy\|llm\|both` | `greedy` | how matches are selected |
| `--train` | off | prepend the cached few-shot examples (`truth/fewshot/`) to every agent |
| `--model`, `--model-{patches,centers,matching}` | `azure/claude-sonnet-5-5` | LLM per agent |
| `--camera-model data\|render` | `data` | `render` for runs made by `package_renders.py` |
| `--frames-after` | 5 | frames processed: onset … onset+N |
| `--billing api\|subscription`, `--max-cost`, `--effort`, `--workers` | api, 20, medium, 8 | |
| `--out FILE.sbc` / `--outdir DIR` | `/exp/e961/data/users/gputnam/llm_bubble_reco/output/<run>_llmreco.sbc` | |
| `--onset-{nsig,abs-thr,amin,nref,fallback-frame,coinc}` | see `onset.py` | onset-finder overrides |

Cost is about $0.06 per event with the defaults on Sonnet 5.5 and `--frames-after 2`, or about $0.2 per
event with all three LLM agents. Every call is logged to `<out>.calls.jsonl`. The main output columns are:
`ev, frame, onset_frame, onset_flag, nbub[3], bub_pos[3,16,2], bub_bbox, nmatch, match_xyz[64,3]`
(mm for data, cm for renders), `match_rms`, `greedy_n/idx/xyz` and `llm_n/idx/xyz/status`. The skill
file has the full table. Read the output with
`from sbcbinaryformat import Streamer; d = Streamer(out).to_dict()`.

## 2. `package_renders.py` — renders → a data-like run, with truth

This script builds synthetic multi-bubble events from the Mitsuba renders
(`/exp/e961/data/users/gputnam/renders`) in the same on-disk format as `SBC-25-unpacked`. Each event
directory holds `cam{c}-img{kk:02d}.png` (8-bit grayscale, 1280×800) and `cam{c}-info.csv`. The
frames before the onset show the empty scene, and the frames from the onset on show the static
composite. Each run also gets a `truth.json` with the render ids, the positions (cm), the onset and
the per-view centres of every event.

```bash
python package_renders.py --nevents 10 --seed 1                 # -> .../render_runs/00000000_1
python run_reco.py /exp/e961/data/users/gputnam/llm_bubble_reco/render_runs/00000000_1 \
    --camera-model render --frames-after 2
python package_renders.py --score /exp/e961/data/users/gputnam/llm_bubble_reco/output/00000000_1_llmreco.sbc \
    --run /exp/e961/data/users/gputnam/llm_bubble_reco/render_runs/00000000_1
```

Packaging options:
- `--kmin/--kmax`: bubbles per event (default 1–3).
- `--split test|train`: `train` positions are the few-shot examples, so keep the default `test`.
- `--nframes` (default 50, at most 100), `--onset` (default 30) and `--onset-jitter`.
- `--noise σ`: Gaussian pixel noise in ADU.
- `--outdir`, `--name`.

`--score` prints, for each event's last processed frame: the found onset vs the truth, `nbub` per
camera vs the truth, and the greedy/LLM distance to the nearest truth bubble. It ends with a summary
(`--tol`, default 1 cm).

Example (4 events, seed 1, Sonnet 5.5, $0.22): the onset was 30 (flag 0) on every event, and all 7
bubbles were reconstructed within 1 cm (median 0.1 cm). On 3 of 4 events the patch agent added a box
on a render reflection, and greedy matching dropped it.

## 3. Claude Code skill `llm-bubble-reco`

`.claude/skills/llm-bubble-reco/SKILL.md` in this directory is a directory-scoped skill. Claude Code
picks it up when it is working in `ana/LLMBubbleReco`. Invoke it with `/llm-bubble-reco`, or just ask,
for example "run the LLM bubble reco on 20260213_4 events 0-4" or "package 10 render events and score
the reco". The skill holds the full details:
- the step definitions and onset algorithm
- the output column table
- the training (few-shot) and prompt-caching setup, including the subscription "primer" sessions
- the benchmark (`benchmark.py`, `plot_benchmark.py`)
- results so far and known gotchas

## Files

| file | role |
|---|---|
| `run_reco.py` | main pipeline (CLI) |
| `package_renders.py` | renders → data-like run + `truth.json`; `--score` |
| `io_events.py` | event frames via `GetEvent`, chamber masks |
| `renders.py` | render I/O and composites |
| `onset.py`, `steps.py`, `hough.py`, `camera_model.py` | onset finder, the four steps, Hough centre, triangulation (`Reconstruction3D`) |
| `prompts.py`, `llm_client.py`, `subscription_client.py` | agent prompts/images, LiteLLM client, claude-CLI client |
| `training.py`, `truth/`, `render_camera.json` | render truth, few-shot bundles, render DLT camera |
| `benchmark.py`, `plot_benchmark.py`, `export_examples.py`, `compare_recon.py`, `plot_event.py`, `test_steps.py`, `tune_onset.py` | benchmarking and diagnostics |
