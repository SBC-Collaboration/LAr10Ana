This analysis contains two sections:
    1. determination of bubble formation timestamp using Fast DAQ  connected pressure transducer (LAr10ana/ana/PressureT0.py)
    2. determination of event expansion status (expansion success or fail, expansion time) using SlowDAQ connected pressure transducer (LAr10ana/ana/SlowDAQTexpansion.py)
The finalized python scripts which should be applied on the Fermi Grid are both in LAr10ana/ana/. This folder, however, includes the notebook version in the developement and debug stages. 
Structure:
```
LAr10Ana/
├── ana/
│   ├── PressureT0.py            # grid version: bubble t0 from the FastDAQ pressure transducer
│   └── SlowDAQTexpansion.py     # grid version: expansion success / expansion time from SlowDAQ
└── nb/rzhang/PT_t0_finding/     # this folder
    ├── README_PT_t0_finding.md
    ├── Piezo-Waveform_slope_fitting-auto_graph.ipynb   # notebook version of PressureT0.py (with plots)
    ├── Expansion_check.ipynb                           # notebook version of SlowDAQTexpansion.py
    └── historical_scripts/
        ├── PT_T0_finding_auto_function_v1.py      # earlier function form of the t0 fit (single_run_v1, single_run_ev_v1)
        ├── PT_Tstart_finding_auto_function_.py    # earlier t_start finding (single_run_daq_v1)
        ├── PT_T0_finding_auto_functionpytest.py   # loop/test driver for the functions above
        ├── Expansion_autocheck.py                 # earlier expansion check (single_expansion_check_run)
        ├── Piezo-Waveforms.ipynb, Piezo-Waveform_slope_fitting*.ipynb,
        │   Piezo-Waveform_t_start.ipynb, slow_daq.ipynb, Expansion_check_function.ipynb
        │                                          # development notebooks for the fit and the SlowDAQ channels
        ├── t0_finding_loop.ipynb, t0_finding_loop_daq.ipynb, pressure_mask_loop.ipynb
        │                                          # loop over runs/events, save fit parameters to text/pickle files
        └── Fitting_analysis.ipynb, Fitting_analysis-daq.ipynb
                                                   # compare saved fit results with hand-scanned t0 lists
```
This readme document will describe usage of PressureT0.py, SlowDAQTexpansion.py and the this folder. 
PressureT0.py description: 
We use the pressure transducer that is connected to the FastDAQ so we can read fast signals. It tries to fit the pressure change trace (dP/dt) with a constant 0 + linear increase after t0. This is an phenomeno model by PICO.
    More detailed description (Claude generated but reviewed):
    Function: PressureT0Finding(ev), where ev is the event dictionary from GetEvent.
    1. Input trace: ev["acoustics"]["Waveforms"][0, 7, :], i.e. channel 7 of the acoustic (fast) digitizer, which carries the
       pressure transducer. ADC counts are converted with the factor -35/2**16. The code assumes 1 us sampling (1 MHz),
       so the time axis is sample_index / 1000 in ms.
    2. Downsampling: the trace is cut to a multiple of 50 samples and averaged in blocks of 50 (50 us bins, 20 kHz).
    3. Low-pass filter: FIR filter with 1000 taps, Hamming window, 10 Hz cutoff, applied forward-backward with filtfilt
       (zero phase shift).
    4. Pressure rate: dP/dt is the finite difference of the filtered trace, times 1e3 (per ms).
    5. Noise level: p_rate_range = max - min of dP/dt between 10 ms and 400 ms after the start of the trace.
    6. Fit window: it starts at 10 ms. The end is found by the first bin after 10 ms where dP/dt > 4 * p_rate_range
       (the large pressure rise from compression); the window ends 10 ms before that bin. If no such bin is found, the
       window runs to the end of the trace.
    7. dP/dt is low-pass filtered again with the same filter.
    8. Fit: scipy least_squares fits dP/dt with f(t) = 0 for t < t0 and f(t) = a * (t - t0) for t >= t0.
       Initial guess a = 8e-6, t0 = end of fit window - 100 ms. Bounds: a >= 0, t0 inside the fit window.
    9. Uncertainties: residual variance s^2 = sum(residual^2) / (n - 2); covariance = s^2 * (J^T J)^-1 from the fit
       Jacobian J; the 1-sigma errors are the square roots of its diagonal.
    Output (dict):
        t0_fitting  fitted t0 [ms], in the acoustic channel time scale
        a_fitting   fitted slope a
        t0_sigma    1-sigma uncertainty of t0 [ms]
        a_sigma     1-sigma uncertainty of a
        t0_chi_sq   residual variance s^2 (reduced chi-square with unit weights)
    If anything fails (missing data, fit error), the function returns all zeros.
    Running the file directly (python PressureT0.py) runs the fit on one test event and prints the result.
 
SlowDAQTexpansion.py description:
This transducer is connected to SlowDAQ. The main function is to determine if the expansion time (superheated state) is long enough > 1s. If so, we think the superheated state is stable enough for particle detection, otherwise the event should be dropped. 
    More detailed description (Claude generated but reviewed):
    Function: SlowDAQTexpansionFinding(ev), where ev is the event dictionary from GetEvent.
    SlowDAQ channels used: SERVO3321_OUT (servo valve output), PT2121 (pressure), time_ms; and event_info["pset_hi"]
    (the target pressure of the expansion).
    1. Compression time: t_compression is time_ms at the first sample where SERVO3321_OUT > 75. This marks the trigger
       and is used to synchronize channels: it matches 800 ms in the acoustic channel (with pre-trigger) and the 40th
       camera frame.
    2. The PT2121 trace is cut to end 10 samples before the compression sample.
    3. If the pressure at the end of that cut is below pset_hi + 0.05, the expansion reached the target pressure. The code
       then walks backward in time to the point where the pressure crosses pset_hi + 0.05, and linearly interpolates
       between the two samples around the crossing. That time is t_start_daq.
    4. If the pressure never got below pset_hi + 0.05, the expansion failed to reach the target: t_start_daq = t_compression.
    5. expansion_time = t_compression - t_start_daq. The event is marked expansion = True only if expansion_time >= 1000 ms;
       a short expansion and a failure to reach the target pressure both give expansion = False.
    Output (dict):
        expansion       True / False as above
        t_start_daq     start of the expansion in the SlowDAQ time scale [ms]
        t_compression   compression time in the SlowDAQ time scale [ms]
        expansion_time  t_compression - t_start_daq [ms]
    If anything fails, the function returns expansion = False and zeros.
    Expansion time vs. lifetime: the bubble usually forms ~100 ms before compression, so the superheated lifetime
    (expansion start to bubble formation) is lifetime = expansion_time - (800 - t0_fitting), with t0_fitting from
    PressureT0.py.

Current folder LAr10Ana\nb\rzhang\PT_t0_finding 
The two files Piezo-Waveform_slope_fitting-auto_graph and Expansion_check should be notebook version of final python version. However, they can be outdated from the python code. It is because bugs found after running on Fermi Grid can be fixed directly in the python version instead of notebook version. The folder historical scripts folder contains notebooks I ran in the past. 
