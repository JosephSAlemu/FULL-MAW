---
name: use_cases/new_cosmology/domain
description: >
  Reproduce a HACC cosmological N-body result — HACC, GenericIO snapshots, FOF/SOD
  halo catalogs, "The Last Journey" sample run. How many ranks the simulation uses
  comes from the goal; how many threads each rank uses comes from the input deck.
  The workflow has 3 main stages:
  HACC simulation -- evolve the particles, write snapshots and in-situ halo catalogs
  Halo analysis -- read the in-situ catalog, pick the most massive valid SOD halo
  Visualization -- render the projected dark matter surface density around that halo
---

# Cosmology (HACC) — Domain Skill

# Tools

**HACC** - a closed source binary that evolves the particles. Do not recreate it in
Python, and do not reimplement any part of its physics.

HACC is built with OpenMPI 4 C++ MPI bindings, so load the following modules in this
order:
`module load gcc/13.2.0`
`module load openmpi/4.1.6-gcc-13.2.0`

HACC is a command-line MPI program. It runs on the number of ranks given in the goal,
with the threads per rank given in the input deck. The env file must be sourced before
the executable in the same invocation — otherwise the run fails.

---

# HACC Inputs

**HACC File Paths**

exe=`/lcrc/project/PEDAL/HACC/HACC_go/improv.cpu/mpi/bin/hacc_tpm`
envfile=`/lcrc/project/PEDAL/HACC/HACC_go/env/bashrc.improv.cpu`
paramfile=`/home/jalemu/FULL-MAW/data/indat.params`
output=`/lcrc/project/PEDAL/HACC/SampleRun_go/params/output/__TYPE__/__STEP__/m000p`
gioprint=`/lcrc/project/PEDAL/HACC/HACC_go/improv.cpu/mpi/bin/GenericIOPrint`

**HACC Path Explanations**

exe: the path of the HACC executable

envfile: the file of environment variables that must be loaded before using HACC

paramfile: the file that is run with the HACC executable. Never modify it

output: a path prefix for all output files; where all the output files are for HACC

gioprint: prints a GenericIO file as text, reading across all of a file's shards for
you. Both the halo catalog and the particle snapshot are read through it. The catalog
holds one row per halo and is cheap either way; the snapshot holds NP^3 rows, and how
those rows are consumed is what decides the workflow's wall time

**HACC Variables**

`CHAINING_MESH_THREADS` in the input deck sets the threads each rank runs on. The
simulation needs both its ranks and its threads to run properly: give every rank
exactly this many OpenMP threads, so `OMP_NUM_THREADS` equals `CHAINING_MESH_THREADS`.
The rank count comes from the goal, not from the deck.

`FULL_ALIVE_DUMP` lists the steps at which particle snapshots are written. The final
listed step is redshift 0 and is the one all downstream work uses.

Every other physical value the analysis needs — box size `RL`, grid size `NG`,
particles per side `NP`, the cosmology parameters, the FOF linking length and the SOD
overdensity — is read from HACC's own config files. The sample run is downscaled, so
values from a paper may not match it.

---

# HACC Outputs & Analysis Inputs

HACC writes, per snapshot step:

- *Particle snapshot* (`output/full_snapshots/step_<S>/m000p.full.mpicosmo.<S>`) —
  particle positions, velocities, gravitational potentials and IDs, distributed
  across the ranks. Read the master file, not a per-rank shard; the number of shards
  is not necessarily the rank count. All particles share one mass, which is **not**
  stored in the snapshot: derive it from `Omega_m`, `RL` and `NP` in the deck, as
  `mp = Omega_m * rho_crit0 * (RL / NP)**3` with `rho_crit0 = 2.77536627e11`
  (h^2 Msun/Mpc^3).
  The snapshot holds NP^3 particles, a count that grows with the cube of NP while
  the step count does not. It is read as text, and text is quick enough as long as
  the rows never become Python objects: stream `gioprint`'s output straight into a
  C-backed reader, take only the columns and the rows the slab needs, and let
  `numpy` do the arithmetic. The pitfalls table gives the reader and the slab cut.
- *Halo catalog* (`analysis/haloproperties/step_<S>/m000p-<S>.haloproperties`) —
  the in-situ CosmoTools halo catalog. Particles are linked into FOF halos using the
  linking length in the CosmoTools config, each FOF halo is centered on its
  minimum-potential particle, and SOD spheres are grown around those centers until
  the enclosed mean density reaches the configured multiple of the critical density.
  Parse this catalog; never reimplement the halo finder.
- *SOD property bins* (`analysis/sodpropertybins/step_<S>/`) and *power spectra*
  (`output/power_spectra/`) are also written. Neither is needed for this workflow.

---

# Analysis Output & Visualization Input

The most massive **valid** SOD halo at the final snapshot step: entries flagged
invalid are excluded, and "most massive" is by SOD mass, not FOF mass. Reported for
that halo:

- its position
- `M_Delta` — the SOD mass
- `R_Delta` — the SOD radius

The halo's z-coordinate sets the center of the visualization slab, and is not known
until this stage finishes.

---

# Visualization Output

- `dm_density_slice.png` — the projected dark matter density field, and the final
  output of the workflow. Particles within a slab of the thickness the goal gives,
  centered on the most massive halo's z-coordinate and periodic in z, are projected
  into the xy-plane over the **full box**. The value rendered is the **surface
  density — mass per unit area**, in h^-1 Msun / (Mpc/h)^2, drawn on a logarithmic
  intensity scale with the most massive halo's location marked.

  **Dark panel, light frame.** The image area is dark — a colormap running from
  black at the low end up through to bright at the high end, so voids read black
  and the filaments and halos glow against them. Everything outside the axes stays
  on matplotlib's default light background with dark text: title, axis labels, tick
  labels and colorbar label. Do not darken the whole figure. Empty cells belong to
  the dark panel, not the light frame, so give the colormap an explicit "bad" colour
  at its low end; masked cells left transparent punch the frame's white through the
  image wherever the slab is empty, which at roughly one particle per cell is most
  of it.

  **Grid resolution is derived from the run, never fixed.** Use a square grid of
  `sqrt(N / n)` cells per side, where `N` is the number of particles actually
  selected into the slab and `n` is the target mean particles per cell. Use `n = 1`
  for the most detail the particles can support. This makes the grid follow the
  simulation: a bigger or better-resolved run gets a finer image on its own, and no
  resolution has to be written into this file or into the goal. Raising the cell
  count past this point adds empty cells, not detail — the image is limited by the
  particles in the slab, not by the grid.

  Because the rendered quantity is mass per unit *area*, images from runs of
  different sizes stay directly comparable even though their grids differ. Reporting
  mass per cell instead would make every value depend on the grid.
- `summary.txt` — human-readable summary: the config values used and the halo
  reported by the analysis stage.

---

## Common Pitfalls

| Pitfall | Solution |
|---|---|
| Running the simulation with one thread per rank | The deck's `CHAINING_MESH_THREADS` is the thread count, and every rank gets that many. The run still completes at one thread, so nothing flags this on its own. |
| `--bind-to core` with a `PE=` smaller than cores-per-node divided by ranks-per-node | OpenMPI walks the node's cores in order, so the ranks pack onto the first `PE x ranks` of them and leave the rest of the node idle — on a multi-socket node that means whole sockets, and their memory bandwidth, go unused. Size `PE` as cores-per-node over ranks-per-node, and read `--report-bindings` back to confirm the ranks are spread across the node's sockets rather than filling the first. `OMP_NUM_THREADS` still comes from `CHAINING_MESH_THREADS`; it does not have to fill the core block. |
| `pygio` import fails (`No module named 'pygio._version'`) | Expected — it is not built. Use `GenericIOPrint` instead; do not build or install pygio. |
| No "mass" column in the snapshot | Mass is not stored per particle — derive it from `Omega_m`, `RL` and `NP`. |
| "Most massive halo" by FOF mass picks the wrong halo, or the whole catalog is held to find it | Select by SOD mass, excluding entries flagged invalid (`sod_halo_count == -101`). Only one row survives this stage, so scan the catalog once holding the running best and the counters; building a list of every row and then an array of every row keeps two full copies of a table that is immediately discarded. |
| A column name used directly as an array index (`IndexError: only integers, slices ... are valid indices`) | Every column goes through the name-to-index map built from the `#` header — `sod_halo_mass`, `sod_halo_count`, `sod_halo_radius` and the center coordinates alike. Raise if a name is missing rather than guessing its position. R_Delta is the column named `sod_halo_radius`; there is no column called `R_Delta` or `R_200c`. |
| Assuming the number of snapshot subfiles equals the number of ranks | It does not have to — count the `#`-suffixed files on disk rather than reusing the rank count. Pointing `gioprint` at the master file reads every shard for you, which is right for the halo catalog but is a single serial process on the snapshot; see the row below. |
| Converting the whole snapshot between formats to keep three columns | The snapshot is already compact binary. The text path expands every particle and every field — velocities, potential, IDs — into formatted decimal, then parses all of it back into arrays, in order to keep x, y and z from a few percent of the rows. Almost all of that work is thrown away, and it is where the stage's wall time goes: the dump is CPU-bound formatting, so its `user` time tracks wall time while `sys` stays near zero, and parsing the rows back costs orders of magnitude less. Tuning the reader tunes the wrong thing. `gioprint` has no column selection — its usage is `[--no-rank-info|--no-data|--show-map] <mpiioName>` — so the dump cannot be made narrower, and this waste is irreducible for as long as the snapshot goes through text at all. Eliminating it means reading GenericIO into arrays directly, selecting only the fields needed; absent a reader that can, minimise what the conversion costs: never stage the dump to a file and read it back, take only x, y and z out of each row, cut the slab as each block arrives, and keep every downstream intermediate binary. The snapshot is also stored as one `#`-suffixed shard per writing rank, so the dump can at least be split across them and run concurrently rather than as one serial pass — provided the rows summed across shards are required to total `NP**3`, and a shard that will not open on its own falls back to the master file. |
| Carrying every field through the pipeline, or holding all `NP**3` rows before cutting the slab | The image needs x, y and z and nothing else — no velocities, no potential, no IDs — and after the slab cut it needs only x and y. Resolve those three positions from the `#` header, pass just them to the reader as `usecols`, and discard each block down to the survivors as it arrives: take `d = z - z_c`, wrap it with `d -= RL * numpy.round(d / RL)` for periodicity, keep the rows where `abs(d)` is within half the slab thickness, and concatenate only those. Peak memory then follows the slab rather than the particle count, and nothing is ever materialised that is about to be thrown away. Read in fixed blocks from the dump's standard output rather than staging a text file and reading it back — `subprocess.Popen(..., stdout=subprocess.PIPE)` into `numpy.loadtxt(f, comments="#", usecols=..., dtype="float32", max_rows=N)`, or `pandas.read_csv(..., sep=r"\s+", comment="#", header=None, usecols=..., chunksize=N)` — so nothing lands on disk and printing overlaps parsing. Afterwards `wait()` on the process and raise on a non-zero return code: a reader handed a broken pipe returns a short table and no error. `numpy.loadtxt` has had a C reader for many releases and is no slower than pandas' C parser, so advice to avoid it is stale; with pandas, `sep=r"\s+"` is special-cased onto the C tokenizer while any other regex separator drops to the Python engine. Hand coordinates to the next stage as `.npy`, not as text. |
| Pointing the catalog reader at a per-rank shard (`#0`, `#1`, ...) | Use the single master halo-properties file for the step. |
| Starting the slice extraction before the halo's z-coordinate is known | The slab center comes from the analysis stage. Within a stage, parallelize freely — reading snapshot subfiles, for instance — but not across this dependency. |
| Using leftover `output/` or `analysis/` data from a previous run | That is not this run's result. Work only from the output this run produced. |
| The env file is not sourced in the same invocation as the executable, or the parameter file is given as a relative path from the wrong directory | Source the env file immediately before the executable in one combined invocation, and run from the directory the relative parameter path resolves against. Run the simulation exactly once per run. |
| The image or summary is missing after a run that reported success | The analysis or rendering stage failed after the simulation succeeded — read its log rather than assuming the simulation failed. |
| Re-running the simulation to fix an analysis or rendering bug, or clearing `output/` and `analysis/` at the start of every run | The simulation's output already exists; fix and re-run only the stage that failed. A workflow that deletes the producer's output as a precondition can never do that, so every downstream bug costs another full simulation. Clear only when the producer is going to run, decided from the final-step snapshot and halo catalog: absent, empty or older than the deck is leftover from another configuration and gets cleared; newer than the deck is this configuration's own result and gets reused, with the simulation skipped. |
| The run's last words are that the image is missing | That is the symptom, not the fault, and whoever reads it next re-runs the whole workflow, simulation included. Raise on the first failing stage by name with its stderr tail, and make that the terminal message; the missing-deliverable check belongs before it, never after. |
| Launching `hacc_tpm` with the deck path and nothing else | Launch it with the deck path followed by the same positional arguments and flags used on the `hacc_tpm` launch line in `/lcrc/project/PEDAL/HACC/SampleRun_go/subme.pbs`; read that file, but do not submit or modify it. Given only the deck path, HACC prints its usage message and exits, so treat usage text in the HACC log as a failure. |
| Inferring which stage was slow from the size and number of output files | HACC measures itself: `hacc.log` carries `max / avg / min` across ranks for every timer at every step, and closes with a cumulative total that is easy to mistake for one more step. Sum the per-step `step` values, excluding that last line, for the simulation's own wall time, and compare it against the whole workflow's before attributing cost to anything. |

---

## Guidelines

- HACC is an existing, closed-source simulation — run it and read its results. Never
  rebuild, regenerate or reimplement its physics.
- The input deck is user-controlled and must be used exactly as given. Do not modify
  it; if a changed configuration is ever needed, write a separate copy.
- Physical values belong to HACC's config files, not to a paper or to this skill.
- The halo catalog HACC writes in-situ is the authority on what the halos are. Never
  hand-roll FOF or SOD halo finding.
- The final snapshot step — the last one listed in `FULL_ALIVE_DUMP`, at redshift 0 —
  is the one all downstream work uses.
- The density slice is the deliverable. A run that reports halo numbers but produces
  no image is incomplete.
