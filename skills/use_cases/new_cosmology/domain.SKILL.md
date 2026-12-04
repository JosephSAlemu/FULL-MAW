---
name: use_cases/new_cosmology/domain
description: >
  Reproduce a HACC cosmological N-body result: run the existing HACC simulation, then
  analyze its halo output and produce a dark-matter density-slice image. Applies
  whenever the work involves HACC, GenericIO snapshots, FOF/SOD halo catalogs, or "The
  Last Journey" sample run.
---

# Cosmology (HACC) — Domain Skill

# Tools

**HACC** - a closed source binary. Do not recreate it using Python.

HACC is built with Openmpi4 C++ mpi bindings so load the following modules in this order:
`module load gcc/13.2.0`
`module load openmpi/4.1.6-gcc-13.2.0`

HACC is a command-line MPI program. It runs on the number of total specified ranks and compute nodes specified in the goal. The env file must be sourced before the executable in the same invocation — otherwise the run fails.

---

# HACC Inputs
**HACC File Paths**

exe=`/lcrc/project/PEDAL/HACC/HACC_go/improv.cpu/mpi/bin/hacc_tpm`
envfile=`/lcrc/project/PEDAL/HACC/HACC_go/env/bashrc.improv.cpu`
paramfile=`/home/jalemu/FULL-MAW/data/indat.params`
output=`/lcrc/project/PEDAL/HACC/SampleRun_go/params/output/__TYPE__/__STEP__/m000p`

**HACC Variables**
CHAINING_MESH_THREADS in indat.params. Use as many threads as provided in that input file for the simulation.

**HACC Path Explanations**

exe:  the path of the HACC executable


envfile: the file of environment variables that must be loaded before using HACC.


paramfile:  the file that is run with the HACC executable


output: is a path prefix for all output files; where all the ouput files are for HACC.

---

# HACC Outputs & Visualization Inputs
The output of HACC are the following:
- *Particle snapshot* (e.g. `output/full_snapshots/step_624/m000p.full.mpicosmo.624`):
  read the master file (not a per-rank shard), skip `#` comment lines, take columns
  `x, y, z, vx, vy, vz, phi`. Mass is not a column — compute it:
  `mp = Omega_m * rho_crit0 * (RL / NP)**3`, with `rho_crit0 = 2.77536627e11`
  (h^2 Msun/Mpc^3) and `NP` = particles per side
- *Halo catalog* (e.g. `analysis/haloproperties/step_624/m000p-624.haloproperties`):
  written by HACC's own halo finder — parse it, do not reimplement FOF/SOD. Read the
  tab-separated header for column order. **Most massive halo = row with the largest
  `sod_halo_mass` (M_200c), excluding rows where `sod_halo_count == -101`.** Use that
  halo's z-coordinate as the slice center.

---

# Visualization Outputs
The visualization outputs are the following files:
- `summary.txt` — human-readable summary (config values used, results)
- `dm_density_slice.png` — the final rendered image


---

## Common Pitfalls

| Pitfall | Solution |
|---|---|
| `pygio` import fails (`No module named 'pygio._version'`) | Expected — it is not built. Use `GenericIOPrint` instead; do not build or install pygio. |
| No "mass" column in the snapshot output | Mass is not stored per particle — compute `mp` from `Omega_m`, `rho_crit0`, `RL`, `NP`. |
| "Most massive halo" by `fof_halo_mass` picks the wrong halo | Use `sod_halo_mass` (M_200c), excluding rows where `sod_halo_count == -101`. |
| Job finishes but PNG/summary missing | The analysis step likely failed — check the job log rather than assuming the simulation failed. |
| Using leftover `output/`/`analysis/` data before the simulation ran | Don't — that is old data from a prior run. Write the analysis from the rules above, not from old output. |
|Reading a halo property fails with IndexError: only integers, slices (':'), ellipsis ('...'), numpy.newaxis ('None') and integer or boolean arrays are valid indices | A column name was used directly as an array index. Every column has to go through the name-to-index map built from the # header, including the radius: index with col["sod_halo_radius"], never with "sod_halo_radius" itself. Look up sod_halo_mass, sod_halo_count, sod_halo_radius and fof_halo_center_x/y/z the same way, and raise if a name is missing from the header rather than guessing its position. R_200c is in the column named sod_halo_radius — the catalog has no column called R_Delta or R_200c.|
| Tempted to re-run the whole job to fix an analysis bug | Don't re-run the simulation — its output already exists. Fix the analysis script and re-run only that step. |
| The reference PBS job file lists the executable, environment file, and parameter paths under a different user's project tree (e.g. a `jacoboh` path) than the sample-run tree actually being used (e.g. the `jalemu` tree). | Do not copy the paths out of the reference PBS file verbatim. Use the executable, environment file, and parameter file that live under the same sample-run and HACC build tree you are actually running from, so the binary and its build environment match the run. |
| The simulation errors or hangs when the build-environment file is not sourced in the same invocation as the executable, or when the parameter file is given as a relative path but the working directory is not the sample-run directory that contains it. | Launch the simulation with the environment file sourced immediately before the executable in one combined invocation, and set the working directory to the sample-run directory so the relative parameter path resolves. Run the simulation exactly once per run. |
| The catalog reader hangs or produces nothing when pointed at a per-rank catalog shard (files ending in `#0`, `#1`, ...) or when it is not run as its own standalone command-line step. | Point the reader at the single master halo-properties file for the target step (the name without any `#N` suffix); the per-rank shards are read automatically. Run the reader as its own command-line step ordered after the producer, not nested inside another process. |
|launching hacc.tpm without any flags|Launch hacc_tpm with the deck path followed by the same positional arguments and flags used on the hacc_tpm launch line in /lcrc/project/PEDAL/HACC/SampleRun_go/subme.pbs; read that file but do not submit or modify it. If only the deck path is given, HACC prints its usage message and exits with code 255, so treat usage text in the HACC log as a failure.|
---

## Guidelines (optional)

- HACC is an existing, closed-source private simulation — run it and read its results;
  never rebuild, regenerate, or reimplement its physics.
- HACC's simulation inputs are already fixed in its own config
files — do not invent or override them. When the analysis needs physical values (box
size `RL`, grid size `NG`, FOF linking length, SOD overdensity `Delta`, cosmology
parameters), read them from HACC's own config files, not from a paper (the sample run
is downscaled and may not match published values)
- The producer writes its results under a `hacc_run/` subfolder of the working directory, with full particle snapshots under `output/full_snapshots/step_<step>/` (one master file plus eight `#0`..`#7` per-rank shards) and the halo catalog under `analysis/haloproperties/step_<step>/` as `m000p-<step>.haloproperties` (master file) plus eight per-rank shards; SOD property bins appear under `analysis/sodpropertybins/step_<step>/`.
- HACC run directory (under the run's hacc_run folder): output/full_snapshots/step_<S>/m000p.full.mpicosmo.<S> holds the particle snapshot, and analysis/haloproperties/step_<S>/m000p-<S>.haloproperties holds the halo catalog. Both are GenericIO files with one small master file (about 3 KB) plus one shard per MPI rank, numbered #0 to #<ranks-1>, so a 64-rank run gives #0..#63. The folder also contains analysis/sodpropertybins/step_<S>/ (SOD radial profiles) and output/power_spectra/m000p.pk.<step> (power spectra, written at more steps than the snapshots, including the final step).
- hacc_run/output/full_snapshots/step_<S>/ — one GenericIO particle snapshot per configured snapshot step (in the sample run: 205, 310 and the final step 624). Each holds a master file plus one shard per MPI rank (64 for an 8x8 run). The final-step folder is normally the one used for the slice.