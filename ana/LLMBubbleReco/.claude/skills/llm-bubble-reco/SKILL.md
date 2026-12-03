---
name: llm-bubble-reco
description: Run LLM-agent bubble identification and 3D reconstruction on an SBC-25 (LAr10) raw run (SBC-25-unpacked directory or .tar) - bounding-box patches, bubble centres (LLM or Hough), cross-camera match enumeration with reprojection error, and greedy / LLM match downselection, written to a .sbc file; also packaging Mitsuba renders into data-like runs (package_renders.py) and scoring against truth, the few-shot "training" mode with cached prompt prefix, and the per-model benchmark on rendered images.
---

# LLM bubble reconstruction (ana/LLMBubbleReco)

Code: `/exp/e961/app/users/gputnam/LAr10Ana/ana/LLMBubbleReco/` (overview: `README.md` there). Always start with
```bash
cd /exp/e961/app/users/gputnam/LAr10Ana && source setup.sh && cd ana/LLMBubbleReco
```
LLM calls go through the FNAL LiteLLM proxy (`https://litellm.fnal.gov`, key in
`~/.config/litellm-key`, same as the `claude-api` shell function) by raw HTTP (`llm_client.py`);
the CVMFS env has no `anthropic`/`openai` package and must not be modified.
Alternatively `--billing subscription` (Anthropic models only) runs every agent call through the
Claude Code CLI (`claude -p`) on the user's claude.ai login (`subscription_client.py`): no proxy $, it
counts against the subscription usage limits instead.

## Run on data

Images are read with the repo's `GetEvent.GetEvent(rundir, ev, "cam")` (`io_events.load_event_frames`),
so `<RUN>` may be a run directory or a `.tar`.
```bash
python run_reco.py /exp/e961/data/SBC-25-unpacked/<RUN> \
    [--events 0,3,5-9]            # default: all events
    [--center hough|llm]          # step 2: Hough on the snippet (default) or the LLM
    [--downselect greedy|llm|both]# step 4 algorithm(s) (default greedy; both = stored separately)
    [--train]                     # prepend the cached few-shot training prefix to every agent
    [--model azure/claude-sonnet-5-5] [--model-patches M] [--model-centers M] [--model-matching M]
    [--billing api|subscription]  # api = LiteLLM proxy key (default); subscription = claude CLI (Claude only)
    [--effort medium] [--frames-after 5] [--max-cost 20 (api only)] [--workers 8]
    [--out FILE.sbc | --outdir DIR]   # default /exp/e961/data/users/gputnam/llm_bubble_reco/output/<RUN>_llmreco.sbc
```
Calls/event: 18 patch (+ up to 18 centre with `--center llm`, + 6 match with `--downselect llm|both`).
API cost: ~$0.2/event with Sonnet 5.5 and all three agents; patches only (defaults) ~$0.08.
Every call is logged in `<out>.calls.jsonl` (tokens, cache hits, cost, raw text).
Inspect a frame: `python plot_event.py OUT.sbc RUNDIR EV [--frame K] [--save x.png]`.

## Run on renders (end-to-end test with truth)
```bash
python package_renders.py --nevents 10 --seed 1 [--kmin 1 --kmax 3] [--split test] [--nframes 50]
    [--onset 30] [--onset-jitter 0] [--noise 0] [--outdir DIR] [--name RUN]
python run_reco.py DIR/00000000_1 --camera-model render [--frames-after 2]
python package_renders.py --score OUT.sbc --run DIR/00000000_1 [--tol 1.0]
```
Default DIR `/exp/e961/data/users/gputnam/llm_bubble_reco/render_runs`. Events = `training.make_composites`
(test split by default, all views visible, >=30 px apart); frames < onset = empty scene, >= onset = static
composite; 8-bit gray `cam{c}-img{kk:02d}.png` + `cam{c}-info.csv`; `truth.json` (ids, positions in cm,
onset, per-view centres). `--camera-model render` is required (renders have their own DLT matrices; xyz in cm).
`--score` prints per event the last processed frame's onset, nbub per camera vs truth and the greedy/LLM
nearest-truth distance. First test (2026-12-03, Sonnet 5.5, 4 events, $0.22): onset 30 flag 0 everywhere,
7/7 bubbles within 1 cm (median 0.1 cm); extra boxes on render reflections (nbub > truth on 3/4 events)
are rejected by greedy matching.

### Steps
1. **Onset + frames** (`onset.py`), per camera: blur σ=1.5; reference = per-pixel median of
   frames 0-9, noise = 1.4826·MAD (floor 2 ADU); brightness-normalise each frame to the
   reference inside the chamber mask; hot = |G−R| > 4σ and > 8 ADU, 3×3 opening; A_k = largest
   connected area. Camera onset = first k≥10 with A_k ≥ 6, A_{k+1} ≥ 0.8·A_k, A_{k+2} ≥ 6.
   Event onset = earliest camera onset confirmed by another camera within ±2 frames (flag 0),
   else earliest single camera (flag 1), else frame 34 (flag 2). A camera firing at the first
   testable frame (k=10: bubble already growing inside the reference window) is redone with a
   3-frame reference; an onset from such a camera gets flag 3. Frames onset..onset+5 are
   processed. Thresholds overridable: `--onset-nsig --onset-abs-thr --onset-amin --onset-nref
   --onset-fallback-frame --onset-coinc` (e.g. `--onset-coinc 99` = earliest camera onset).
   Onset mask = chamber mask eroded 10 px, minus dilated reference pixels > 200 ADU (LEDs).
2. **Patches** (LLM): per camera-frame, the agent sees DIFF (|frame − reference|, sqrt stretch)
   and RAW panels of the chamber crop with full-image pixel axes; returns bounding boxes.
   Boxes are clipped, padded to ≥24 px, merged at IoU>0.5.
3. **Centres**: `hough` = port of the BubbleFinder circle Hough on the box snippet (`hough.py`);
   `llm` = agent reads zoomed snippets (5 px grid) and returns centres (full-image px).
4. **Matching**: if any camera has >4 bubbles the frame is marked `skip_matching` and stops.
   Cameras with 0 bubbles are excluded (needs ≥2). All combinations with one bubble per
   participating camera are triangulated with `Reconstruction3D.triangulate_multi_cam_LS`
   (mm) and reprojected with `getProjMat`; sorted by RMS reprojection error.
5. **Downselection**: greedy = lowest RMS first, no bubble reused, until none left. LLM =
   agent sees full views with labelled centres + snippets and picks ≤ min(n_bub) matches;
   validated (labels exist, one bubble per camera, no reuse, count cap), one retry on bad JSON.

### Output .sbc — one row per (event, frame); pad = NaN (float) / −1 (int)
| column | shape | meaning |
|---|---|---|
| runid, ev, frame | 2,1,1 | |
| onset_frame, onset_flag, cam_onset | 1,1,3 | onset (flag 0/1/2/3 above); per-camera onset (−1 none) |
| center_method, trained | 1,1 | 0 hough / 1 llm; training prefix used |
| nbub, patch_status | 3,3 | bubbles per camera; 0 ok, 1 some boxes invalid, 2 bad JSON, 3 call failed, −1 no images |
| bub_pos, bub_bbox, bub_radius | 3×16×2, 3×16×4, 3×16 | pixel centre, box [x0,y0,x1,y1], Hough radius |
| bub_overflow, skip_matching | 1,1 | >16 boxes on a camera; >4 bubbles on a camera |
| nmatch | 1 | number of enumerated matches (≤64 stored) |
| match_bub | 64×3 | bubble index per camera (−1 = camera excluded) |
| match_pos, match_xyz, match_reproj, match_rms | 64×3×2, 64×3, 64×3, 64 | px per camera, 3D mm, per-camera reprojection px, RMS (ascending) |
| greedy_n, greedy_idx, greedy_xyz | 1, 4, 4×3 | greedy selection (indices into the match arrays) |
| llm_n, llm_idx, llm_xyz, llm_status | 1, 4, 4×3, 1 | LLM selection; status 0 ok, 1 no candidates, 2 bad JSON, 3 call failed, 4 some matches invalid (dropped), 5 ok after one bad-JSON retry, −1 disabled, −2 not run (skip) |

Read with `from sbcbinaryformat import Streamer; d = Streamer(path).to_dict()`.

## Training (few-shot) and prompt caching
`--train` prepends, per agent, a fixed few-shot block of worked examples with correct answers
built from the Mitsuba renders in `/exp/e961/data/users/gputnam/renders`:
- `python training.py --build` → `truth/render_truth.json` (per position×view: box, Hough
  centre, visibility, train/test split seeded 24/113), `render_camera.json` (DLT matrices fitted
  to the renders; the data calibration does not apply to them), `truth/fewshot/<step>/`
  (bundle.json + PNG bytes). `--bundles` rebuilds only the few-shot bundles.
- Bundles are loaded byte-for-byte, so the prefix is identical on every call. Claude: explicit
  `cache_control` on the system prompt and the last training turn (5-min TTL, refreshed by each
  call; `LLMClient(cache_ttl="1h")` for sparse use). GPT (Azure): automatic prefix caching +
  `prompt_cache_key`. Local vLLM/Ollama: no client-controllable caching (see results).
- Patches: 6 examples (3 single, 1 empty, 2/3-bubble composites); centres: 4 turns × 2 snippets;
  matching: 3 composite events (2, 3, 4 bubbles).
- Subscription billing: the CLI ignores assistant turns given as input, so the prefix is sent once
  as a "primer" session (one user message: examples each followed by `Correct answer: <json>`, then
  "reply OK"); every query forks it (`--resume <id> --fork-session --no-session-persistence`).
  Claude Code caches the primer (1-h TTL): 84-87% of input tokens cached for patches/centres, 43% for
  matching (large per-query images). Primer ids: `~/.cache/llm_bubble_reco/claude_sessions/primers.json`
  (keyed by model, effort, prefix hash; recreated automatically if the session is gone). The prompt
  wording therefore differs slightly from the API path (examples flattened into one message).

## Benchmark
```bash
python benchmark.py --step all [--models m1,m2] [--train both|on|off] [--n N] [--max-cost 150]
python plot_benchmark.py        # CSVs + plots only, no API calls
```
Raw: `/exp/e961/data/users/gputnam/llm_bubble_reco/benchmark/raw/*.jsonl`, `calls.jsonl`
(resumable). Tables: `results_{patches,centers,matching}.csv`, `cost_cache.csv`. Plots:
`ana/LLMBubbleReco/plots/bench_*.{pdf,png}`.

## Results so far
See `/exp/e961/data/users/gputnam/llm_bubble_reco/RESULTS.md`. In brief: best patch agents Haiku 5.5 /
Opus 5.5 / GPT-6.1-sol (≥0.9 recall on renders); LLM centres are 4–7 px from Hough (use `--center
hough`); greedy reprojection matching is perfect on renders, LLM matching only good for GPT-6.1-sol
trained (0.8 exact). Other tools: `compare_recon.py` (vs reco.sbc), `test_steps.py` (no-API checks),
`tune_onset.py`.

## Gotchas
- Reasoning models need a large output budget (default `max_tokens` 16000): at 4000, Opus 5 /
  GPT-5.4 / qwen3.6 returned empty answers.
- `--effort` only reaches Claude (`output_config.effort`) and Azure GPT (`reasoning_effort`); gemma/qwen
  get no effort or thinking control (enable_thinking is ignored by the proxy). qwen3.6's thinking is set
  server-side: on 2026-12-02 it thought through the server's 8192-token output cap (80% empty answers,
  finish reason still `stop`); on 2026-12-03 it no longer thought at all.
- `--billing subscription`: each call is a `claude -p` subprocess run with `--tools ""`,
  `--strict-mcp-config --mcp-config '{"mcpServers": {}}'` and `--disable-slash-commands`. Without the
  MCP isolation the claude.ai connectors (Slack, Drive, ...) put ~65k tokens of tool definitions in
  every call. API-key env vars and the parent session's CLAUDE_CODE_* vars are stripped so the CLI uses
  the OAuth login. `notional_cost` in the call log is the CLI's own estimate (it does not know the
  newest model ids' prices), not a bill. Hitting the usage limit stops the run like `--max-cost`.
- Azure GPT: max 50 images/request; `downselect_llm` then merges each camera's snippets into one image.
- GPT prompt caching is provider-side best effort (GPT-6.1-sol: 0% in the benchmark, 82% later).
- Local vLLM models (gemma4, qwen3.6) can be extremely slow when the shared server is busy (minutes
  per call); use `benchmark.py --limit N --workers 2`.
- Cameras can first see a bubble up to ~15 frames apart (20260427_0 ev 0, 4; BubbleFinder
  agrees), so the onset..onset+5 window often has bubbles in only 1-2 cameras; such frames have
  no matches. Tune with `--onset-coinc` / `--frames-after`.
- 20260427_0: camera 1 has no PNGs from event 5 on; event 16 has no images at all (skipped).
- Renders: RGB, denoised, a different camera geometry from data (fitted DLT residual ~3 px
  median; best similarity transform into `getProjMat` leaves ~22 px). Bubbles render as small
  rings, often with offset reflections; ~1/3 of position×views are too faint (`visible=False`).
- Hough "truth" centres are occasionally off the visible ring (truth noise of a few px).
- `hough_center(require_vote_cut=True)` reproduces BubbleFinder's mean+3σ vote cut, which a
  snippet filled by the bubble often fails; the pipeline uses `require_vote_cut=False`.
- Frames are loaded with GetEvent (serial, RGB→gray): ~4-5 s/event vs ~1 s for the former threaded reader;
  output identical (checked on 20260213_4 / 20260427_0). GetEvent parses the frame number from
  `fname[8:10]`, so PNGs must be named `camC-imgKK.png` (<=100 frames; package_renders.py does this).
- `hough.py` and `io_events.chamber_mask` are copies of code inline in `ana/BubbleFinder.py` FindBubbles
  (not importable); `ana/` modules are not to be edited from here.
- Render helpers live in `renders.py` (`io_events.py` is data-only).
- `sbcbinaryformat.Writer` appends to an existing file: `run_reco.py` deletes the output first.
- Haiku 4.5 / Sonnet 4.6 minimum cacheable prefix (4096 / 1024 tokens) exceeds the bare system
  prompts, so untrained calls never cache on them (trained prefixes do).
