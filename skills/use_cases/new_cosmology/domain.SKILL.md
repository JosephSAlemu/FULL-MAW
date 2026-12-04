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
paramfile=`/home/jalemu/FULL-MAW/inputs/data/indat.params`
output=`OUTPUT_BASE_NAME` from the deck, relative to the run directory
gioprint=`/lcrc/project/PEDAL/HACC/HACC_go/improv.cpu/mpi/bin/GenericIOPrint`

**HACC Path Explanations**

exe: the path of the HACC executable

envfile: the file of environment variables that must be loaded before using HACC

paramfile: the shipped input deck. Never modify it in place. When the goal asks for
different values, copy it into the run directory, change only the keys named, and
launch HACC with the copy — not with this path

output: HACC writes under `OUTPUT_BASE_NAME` from the deck, a relative path resolved
against the directory the simulation runs in, so the snapshots land beneath the run
directory and never under the read-only sample-run tree

gioprint: prints a GenericIO file as text. Handed a step's master file it reads across
all of that file's subfiles itself, on one core; handed a single `#`-suffixed subfile it
prints that subfile alone. Both the halo catalog and the particle snapshot are read
through it. The catalog holds one row per halo and is cheap either way; the snapshot
holds NP^3 rows, and how those rows are consumed is what decides the workflow's wall
time

**HACC Variables**

`CHAINING_MESH_THREADS` in the input deck sets the threads each rank runs on. Deck
lines can carry a trailing `#` comment holding an alternative value, so strip from
`#` onwards before reading the value or you will pick up the commented-out one. The
simulation needs both its ranks and its threads to run properly: give every rank
exactly this many OpenMP threads, so `OMP_NUM_THREADS` equals `CHAINING_MESH_THREADS`.
The rank count comes from the goal, not from the deck. Read it carefully: a goal
giving a node count and a rank count usually means ranks *per node*, and its prose
states the total — reconcile the two, and use the total for `-np` and the per-node
figure for the mapping.

`FULL_ALIVE_DUMP` lists the steps at which particle snapshots are written. The final
listed step is redshift 0 and is the one all downstream work uses.

Every other physical value the analysis needs — box size `RL`, particles per side
`NP`, the cosmology parameters, the FOF linking length and the SOD overdensity — is
read from HACC's own config files. The sample run is downscaled, so values from a
paper may not match it.

`NG` is the simulation's own force mesh. It is not an image resolution: the slice
grid is derived from the particles in the slab, as the visualization section sets
out. Report `NG` in the summary if you like, but never size the image from it.

---

# HACC Outputs & Analysis Inputs

HACC writes, per snapshot step:

- *Particle snapshot* (`output/full_snapshots/step_<S>/m000p.full.mpicosmo.<S>`) —
  particle positions, velocities, gravitational potentials and IDs, distributed
  across the ranks. All particles share one mass, which is **not**
  stored in the snapshot: derive it from the deck's cosmology, `RL` and `NP`, as
  `mp = Omega_m * rho_crit0 * (RL / NP)**3` with `rho_crit0 = 2.77536627e11`
  (h^2 Msun/Mpc^3). There is no `OMEGA_M` key — build it from the ones there are,
  `Omega_m = OMEGA_CDM + DEUT / HUBBLE**2 + OMEGA_NU`.
  Each step's snapshot is a master file beside one `#`-suffixed subfile per writing
  rank, all in the step's directory (`m000p.full.mpicosmo.<step>` next to
  `m000p.full.mpicosmo.<step>#0`, `#1`, and so on, one per rank). A dump's `#` header
  names the position columns plainly, `x`, `y` and `z`. The snapshot holds NP^3
  particles, so reading it is the workflow's hot spot and the rule is to move as
  little of it as possible:
  take x, y and z and no other field, cut the slab while the data streams, and never
  write an intermediate text file. `gioprint` is the only reader available here and it
  has no column selection, so the text dump is unavoidable — do not go looking for a
  direct GenericIO reader or try to build one. Pipe the dump's standard output straight
  into the parser and hand the surviving coordinates to the next stage as `.npy`.

  One `gioprint` over the master file is one core formatting every row, and that single
  serial dump is this workflow's scaling ceiling: the simulation spreads over every rank
  it is given, the dump does not, so doubling `NP` multiplies the post-simulation wall
  time by eight no matter how many nodes are allocated. Dump the subfiles instead — one
  `gioprint` per `#`-suffixed subfile, each its own task, cutting its own slab — and the
  one core becomes as many as the stage is given. The subfiles partition the particles,
  so the slabs concatenate with no overlap and no ordering requirement. Resolve the
  column indices from the `#` header of each dump separately rather than once for all
  of them, and require the rows seen across every subfile to total `NP**3` before
  rendering — a subfile quietly skipped is a hole in the image, not an error.

  Two details that bite here. The column header is buried in a block of `#` lines and
  is neither the first of them nor the last. Ahead of it come the file and its row
  count, the physical extent, and three lines of the form `# x variables: x` — those
  name a coordinate axis, not the columns, and a header test loose enough to match one
  of them (`"x" in tokens` alone) latches onto the wrong line, so require all three of
  `x`, `y` and `z` as bare tokens on the same line. Behind it come a line of type tags
  (`# (f32) (f32) ...`, the same token count as the header) and a per-rank row-count
  line, both still commented. So the first data row is not the line after the header:
  keep pulling lines until one does not begin with `#`, and remember that the line
  which ends that loop is a data row to be kept, not discarded. The columns themselves
  are `x y z vx vy vz phi id mask status`, positions first. And the
  subfiles do not hold equal shares — particles migrate between ranks as the
  simulation evolves, so one subfile can carry half again what an even split would
  give. Sum the rows each task actually saw; never infer a subfile's count by dividing
  `NP**3` by the number of subfiles.

  Size the concurrency from the right number. These tasks are ordinary single-process
  work, not MPI launches, so they run on the one node hosting the Parsl workers — the
  allocation's other nodes are reachable only through a launcher inside a `@bash_app`,
  and this stage has none. The ceiling is therefore that node's core count, not the
  node count: set `max_workers_per_node` to the number of subfiles, capped at the cores
  of a node. Leaving it at `1` turns the fan-out straight back into the serial dump it
  was meant to replace.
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

- its position, from `fof_halo_center_x/y/z` — the SOD sphere is grown around the FOF
  centre, so that point is the halo's position; any `sod_halo_center_*` columns name
  the same point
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
  `round(sqrt(N / n))` cells per side — round it, do not truncate — where `N` is the
  number of particles actually selected into the slab and `n` is the target mean
  particles per cell. Use `n = 1`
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
| `--bind-to core` with a `PE=` smaller than cores-per-node divided by ranks-per-node | OpenMPI walks the node's cores in order, so the ranks pack onto the first `PE x ranks` of them and leave the rest of the node idle — on a multi-socket node that means whole sockets, and their memory bandwidth, go unused. Size `PE` as cores-per-node over ranks-per-node; Improv compute nodes have 128 cores, so `PE = 128 / ranks-per-node` — this is a property of the machine, not something to go and measure. Do not add `--report-bindings`, and do not check the mapping at all — not before the run, not after. `OMP_NUM_THREADS` still comes from `CHAINING_MESH_THREADS`; it does not have to fill the core block. |
| `pygio` import fails (`No module named 'pygio._version'`) | Expected — it is not built. Use `GenericIOPrint` instead; do not build or install pygio. |
| No "mass" column in the snapshot | Mass is not stored per particle — derive it from `Omega_m`, `RL` and `NP`. |
| "Most massive halo" by FOF mass picks the wrong halo, or the whole catalog is held to find it | Select by SOD mass, excluding entries flagged invalid (`sod_halo_count == -101`). Only one row survives this stage, so scan the catalog once holding the running best and the counters; building a list of every row and then an array of every row keeps two full copies of a table that is immediately discarded. |
| A column name used directly as an array index (`IndexError: only integers, slices ... are valid indices`) | Every column goes through the name-to-index map built from the `#` header — `sod_halo_mass`, `sod_halo_count`, `sod_halo_radius` and the center coordinates alike. Raise if a name is missing rather than guessing its position. R_Delta is the column named `sod_halo_radius`; there is no column called `R_Delta` or `R_200c`. |
| Adding a stage that checks something before the simulation | Preparing the simulation's inputs beforehand is required — copying the deck, placing the files it points at, making the run directory. Checking is not. Never run `mpirun` across the nodes to count cores or sockets, never `pgrep` them for a running `hacc_tpm`, never make a trial launch to see whether the mapping takes, and do not add a stage to re-derive the layout. The node count and ranks come from the goal, the threads from the deck, and `PE` is arithmetic done once while building the launch line. The simulation's own failure — a non-zero exit, usage text in the log, a missing final-step output — is the only check there is. |
| Dumping the whole snapshot through one `gioprint` on the master file | That is a single core formatting `NP**3` rows while the rest of the allocation sits idle, and it is the ceiling on what this workflow can scale to — the simulation spreads across every rank, the dump does not. Enumerate the step's `#`-suffixed subfiles and give each one its own concurrent dump-and-cut task instead, raising `max_workers_per_node` to match (these are single-process tasks, so they share the one node hosting the workers and the cap is its core count, not the node count). Raise if the step directory holds no subfiles rather than quietly falling back to the master. Sum the rows every task saw and require the total to equal `NP**3` before rendering. The halo catalog is one row per halo and nothing like the same cost — read that through its master file and leave it alone. |
| Moving fields the image never uses, or holding all `NP**3` rows before cutting the slab | The snapshot carries velocities, potential and IDs; the image needs x, y and z, and after the slab cut only x and y. Everything else converted, written, parsed or copied is work thrown away, and on `NP**3` rows that is where the stage's wall time goes — not in the arithmetic, which is trivial beside it. Move the selection as early as it will go: resolve those three positions from the `#` header, pass them to the reader as `usecols`, and cut each block as it arrives rather than assembling the table first — take `d = z - z_c`, wrap it with `d -= RL * numpy.round(d / RL)` for periodicity, keep the rows where `abs(d)` is within half the slab thickness, concatenate only those. Peak memory then follows the slab, not the particle count. Read in fixed blocks straight off the dump's standard output — `subprocess.Popen(..., stdout=subprocess.PIPE)` into `numpy.loadtxt(f, comments="#", usecols=..., dtype="float32", max_rows=N)`, or `pandas.read_csv(..., sep=r"\s+", comment="#", header=None, usecols=..., chunksize=N)` — so nothing lands on disk and printing overlaps parsing. Reading the header is a step of its own: `comments="#"` makes the reader skip it, so the indices cannot come from the reader that needs them. Pull lines off the stream yourself until the `#` header appears, take the three indices from it, and note that doing so also consumes the first data row — handle that row separately rather than dropping it. Then `wait()` on the process and raise on a non-zero return code: a reader handed a broken pipe returns a short table and no error. Hand coordinates on as `.npy`, never as text. |
| Inventing parallelism because the goal permits it | The stages form one chain: the catalog cannot be read before the simulation writes it, the halo's z is not known until the catalog is read, the slab cannot be cut before that z is known, and the image needs the slab. That order is fixed — never start a stage on partial input to overlap it with the one before. The parallelism that is real lives inside two stages and nowhere else: across the MPI ranks of the simulation, and across the snapshot's subfiles in the slab cut, where dumps of disjoint subfiles genuinely do run at the same time. Spread those two; invent nothing further. |
| Draining a dump's standard output first and reading its standard error afterwards | Both on pipes, this deadlocks the moment the dump writes more to stderr than the pipe buffer holds: the writer blocks on stderr, stops producing stdout, and the reader waits forever on a stream that will never end. Nothing times out and nothing is logged — the stage just hangs until the allocation's walltime kills it, which looks exactly like a slow simulation. Send stderr to a file and read the file after `wait()`, or fold it into stdout; never leave it on a second pipe to be read second. |
| A command string that chains its setup with `&&` and then starts the launcher after a `;` | The `;` ends the chain, so the launcher still runs when the `cd`, a module load or the env file failed before it. HACC then starts in the wrong directory, where the deck's relative `INPUT_BASE_NAME` and `COSMOTOOLS_CONFIG` resolve to nothing, and the error that surfaces is about missing inputs rather than the step that actually broke. Join everything up to and including the launcher with `&&`, or put `set -e` ahead of the chain, so the stage dies where it failed. |
| The files the deck points at are missing from the run directory | The deck names relative paths besides its own: `INPUT_BASE_NAME` (the CAMB transfer function) and `COSMOTOOLS_CONFIG`. These resolve against HACC's working directory — the directory you launch it from — and **not** against the directory the deck itself sits in, which matters when the goal forbids copying the deck and you pass its original path. Copy or symlink each one, unmodified, from the sample-run tree into the matching relative location under the run directory before launching. HACC fails without them. |
| The env file is not sourced in the same invocation as the executable, or the parameter file is given as a relative path from the wrong directory | Source the env file immediately before the executable in one combined invocation. Launch from the run directory — that is what the deck's relative paths and its `OUTPUT_BASE_NAME` resolve against — and give the deck itself by absolute path, so the two never have to agree. Run the simulation exactly once per execution. |
| Re-running the simulation to reach a snapshot this same execution already produced | Inside one execution the producer runs exactly once and every later stage consumes what it wrote; never re-invoke it to recover from a failure downstream of it. Across executions the opposite holds: a previous run's `output/` and `analysis/` are never reused, whatever their timestamps say, so clearing them before the producer runs is correct and the simulation runs again. |
| The run's last words are that the image is missing | That is the symptom, not the fault, and whoever reads it next re-runs the whole workflow, simulation included. Raise on the first failing stage by name with its stderr tail, and make that the terminal message. Do not add a separate stage that checks the image exists — the render stage failing is that check, and a goal forbidding post-run verification forbids the extra stage, not the raise. |
| Launching `hacc_tpm` with the deck path and nothing else, or taking the whole launch line from `subme.pbs` | Two different sources feed one command. The deck path is your own — the shipped deck, or the copy the goal asked for. What comes from `/lcrc/project/PEDAL/HACC/SampleRun_go/subme.pbs` is only the flags that follow the deck path on its `hacc_tpm` launch line; read that file, but do not submit or modify it, do not take its deck path, and do not inherit its rank count or mapping flags. Everything *before* the executable is built fresh: the rank count from the goal, and the mapping and binding from the rule above. Given only the deck path HACC prints its usage and exits, so treat usage text in the HACC log as a failure. |
| Inferring which stage was slow from the size and number of output files | HACC measures itself: `hacc.log` carries `max / avg / min` across ranks for every timer at every step, and closes with a cumulative total that is easy to mistake for one more step. Sum the per-step `step` values, excluding that last line, for the simulation's own wall time, and compare it against the whole workflow's before attributing cost to anything. |

---

## Guidelines

- HACC is an existing, closed-source simulation — run it and read its results. Never
  rebuild, regenerate or reimplement its physics.
- The input deck is user-controlled. Never edit the shipped file. When a goal asks
  for different values, copy it into the run directory and change only the keys that
  goal names, leaving every other line byte-for-byte as it was.
- Physical values belong to HACC's config files, not to a paper or to this skill.
- The halo catalog HACC writes in-situ is the authority on what the halos are. Never
  hand-roll FOF or SOD halo finding.
- The final snapshot step — the last one listed in `FULL_ALIVE_DUMP`, at redshift 0 —
  is the one all downstream work uses.
- The density slice is the deliverable. A run that reports halo numbers but produces
  no image is incomplete.
- Reporting which stage failed is not verification. When a goal says not to verify or
  check anything after a completed run, that rules out re-reading the outputs to
  confirm them, re-opening the image, re-parsing the catalog or adding a validation
  stage — it does not rule out letting a failing stage raise with its own error. A
  successful run ends by naming what it wrote and stopping.
