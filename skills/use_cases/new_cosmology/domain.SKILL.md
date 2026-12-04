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
gio2cosmo=`/lcrc/project/PEDAL/HACC/HACC_go/improv.cpu/mpi/bin/GenericIO2Cosmo`

**HACC Path Explanations**

exe: the path of the HACC executable

envfile: the file of environment variables that must be loaded before using HACC

paramfile: the file that is run with the HACC executable. Never modify it

output: a path prefix for all output files; where all the output files are for HACC

gioprint: prints a GenericIO file as text. Use it for the halo catalog, which is
small. Printing the full particle snapshot this way costs more wall time than the
simulation itself

gio2cosmo: converts a GenericIO file to the flat binary Cosmo format, read in one
`numpy.fromfile`. Prefer it over text for the particle snapshot. Its usage is
`<mpiioName> <cosmoName> <rank0> <rank1> ...`: unlike `gioprint` it converts only
the shards named on the command line and does not read across all ranks for you.
Count the `#`-suffixed shard files beside the master snapshot and pass every index
from 0 to n-1. Derive the record layout from the output size divided by `NP**3`;
never assume a fixed field order or width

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
  The snapshot holds NP^3 particles, so how it is read decides the workflow's
  wall time: printing it as text and parsing that text costs more wall time than
  the simulation that produced it. Convert it to binary with `gio2cosmo` and read
  that with one `numpy.fromfile`, confirming the record layout from the file size
  rather than assuming one. Reserve the text path for the halo catalog.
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
| `--bind-to core` with a `PE=` smaller than cores-per-node divided by ranks-per-node | OpenMPI walks the node's cores in order, so the ranks pack onto the first `PE x ranks` of them — on a two-socket node that is socket 0 alone, leaving the other socket's cores and its memory bandwidth idle. It costs most in the threaded short-range kernel, which is where the run spends its time. Size `PE` as cores-per-node over ranks-per-node so the ranks span both sockets, pass `--report-bindings`, and read it back: every rank should show cores in the second bracket as well as the first. |
| `pygio` import fails (`No module named 'pygio._version'`) | Expected — it is not built. Use `GenericIOPrint` instead; do not build or install pygio. |
| No "mass" column in the snapshot | Mass is not stored per particle — derive it from `Omega_m`, `RL` and `NP`. |
| "Most massive halo" by FOF mass picks the wrong halo | Select by SOD mass, excluding entries flagged invalid (`sod_halo_count == -101`). |
| A column name used directly as an array index (`IndexError: only integers, slices ... are valid indices`) | Every column goes through the name-to-index map built from the `#` header — `sod_halo_mass`, `sod_halo_count`, `sod_halo_radius` and the center coordinates alike. Raise if a name is missing rather than guessing its position. R_Delta is the column named `sod_halo_radius`; there is no column called `R_Delta` or `R_200c`. |
| Assuming the number of snapshot subfiles equals the number of ranks | It does not have to. Point the reader at the master file for the step; the shards are read for you. |
| `GenericIO2Cosmo` given only an input and an output file | Its usage is `<mpiioName> <cosmoName> <rank0> <rank1> ...` — it converts the shards named on the command line and nothing else, so two arguments convert no particles. List the `#`-suffixed shard files beside the master snapshot, count them, and pass every index from 0 to n-1; that count is a property of the file on disk, not of the rank count the simulation ran with. Then confirm the result rather than trusting it: the output size divided by `NP**3` must come out a whole number of bytes per record, and the number of records must be exactly `NP**3`. |
| Pointing the catalog reader at a per-rank shard (`#0`, `#1`, ...) | Use the single master halo-properties file for the step. |
| Starting the slice extraction before the halo's z-coordinate is known | The slab center comes from the analysis stage. Within a stage, parallelize freely — reading snapshot subfiles, for instance — but not across this dependency. |
| Parsing every particle in Python to keep the few percent that land in the slab | A 4 Mpc/h slab of a 128 Mpc/h box keeps about 3% of the rows, so almost all of the parsing is wasted. Filter the dumped text with `awk` before any Python reads it, printing only the x and y columns: take the column indices from the `#` header in the same program (`sub(/^#[ \t]*/,"",L); n=split(L,a," ")`), then per row apply the periodic z test — `d=$iz-zc; if(d<-RL/2)d+=RL; else if(d>RL/2)d-=RL` — and print `$ix, $iy` when `d` is within half the slab thickness. Python then reads a two-column file of tens of thousands of rows instead of millions. This needs the halo's z, so it runs after the halo stage rather than beside it. |
| `np.loadtxt`, or a hand-written `for line in f` loop, over the full particle dump | First, do not dump the particle snapshot as text at all — `gio2cosmo` gives binary that `numpy.fromfile` reads whole. Where text is genuinely unavoidable, both of these are per-row Python and cost minutes at NP=128 — more wall time than the simulation itself. `pandas` is already installed; use its C parser: `pandas.read_csv(path, sep=r"\s+", comment="#", header=None, usecols=[ix, iy], dtype="float32").to_numpy()`, with the indices taken from the `#` header. It is roughly an order of magnitude faster than `np.loadtxt` on the same file. With the `awk` pre-filter above the read becomes negligible; use it on its own wherever the full table genuinely is needed. |
| Using leftover `output/` or `analysis/` data from a previous run | That is not this run's result. Work only from the output this run produced. |
| The env file is not sourced in the same invocation as the executable, or the parameter file is given as a relative path from the wrong directory | Source the env file immediately before the executable in one combined invocation, and run from the directory the relative parameter path resolves against. Run the simulation exactly once per run. |
| The image or summary is missing after a run that reported success | The analysis or rendering stage failed after the simulation succeeded — read its log rather than assuming the simulation failed. |
| Re-running the simulation to fix an analysis or rendering bug | The simulation's output already exists. Fix and re-run only the stage that failed. |
| Clearing `output/` and `analysis/` at the start of every run | A workflow that deletes the producer's output as a precondition can never reuse it, so every downstream bug costs another full simulation and the rule above becomes impossible to obey. Clear only when the producer is actually going to run. Decide from the final-step snapshot and halo catalog: absent, empty, or older than the deck means leftover from another configuration and is cleared; newer than the deck means this configuration's own result and is reused, with the simulation stage skipped entirely. |
| The run's last words are that the image is missing | That is the symptom, not the fault, and whoever reads it next re-runs the whole workflow, simulation included. Raise on the first failing stage by name with its stderr tail, and make that the terminal message; the missing-deliverable check belongs before it, never after. |
| Launching `hacc_tpm` with the deck path and nothing else | Launch it with the deck path followed by the same positional arguments and flags used on the `hacc_tpm` launch line in `/lcrc/project/PEDAL/HACC/SampleRun_go/subme.pbs`; read that file, but do not submit or modify it. Given only the deck path, HACC prints its usage message and exits, so treat usage text in the HACC log as a failure. |
| Inferring which stage was slow from the size and number of output files | HACC already measures itself. `hacc.log` prints `max / avg / min` across ranks for every timer at every step — `step`, `m2_w` (the short-range walk), `m2_t` (the barrier the early-finishing ranks wait in), `sc`, `cic`, `fftf`, `fftb`, `xch`, `refreshExt` — and closes with a cumulative total that is easy to mistake for one more step. Sum the per-step `step` values for the simulation's own wall time and compare it against the whole workflow's before attributing cost to anything. |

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
