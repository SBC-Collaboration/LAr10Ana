# Ryan's Personal Analysis Code

This file describes Ryan Zhang's personal analysis code for LAr10Ana.

All personal code is in:

```
<basepath>/nb/rzhang/
```

## Directory layout

```
nb/rzhang/
├── G4_simulation/      # Geant4 simulation analysis
├── PT_t0_finding/      # Pressure transducer t0 finding
├── Seitz/
└── custom_packages/
```

### `G4_simulation/` — Geant4 simulation analysis

Analysis code for the Geant4 simulations, including:

- **Thermal neutron spectrum**
- **NR calibration with thermal neutrons**
- **Gamma rejection analysis**

### `PT_t0_finding/` — t0 finding

Code for finding the event t0, including the piezo waveform slope fitting
notebooks, the automated t0 finding scripts and the expansion checks.

### Other folders

- `Seitz/`
- `custom_packages/`

## More documentation

Each subdirectory will get its own README with more detail.
