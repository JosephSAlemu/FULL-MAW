"""Project constants. Paths are absolute because workers run in tmp/run_N, where
a relative input path has nothing to resolve against. PROJECT_DIR is the root
everything follows from; MAW_PROJECT_DIR overrides it.
"""

import os

# __ Paths ______________________________________________________________________

# THREE levels up from src/common/, not two: two gives src/src and src/work,
# every one of which fails silently rather than erroring.
PROJECT_DIR = os.environ.get(
    "MAW_PROJECT_DIR",
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

SRC_DIR = f"{PROJECT_DIR}/src"

# One parent for all three input trees, matching the agents' /app/inputs/*.
INPUTS_PATH = f"{PROJECT_DIR}/inputs"
WORK_DIR = f"{PROJECT_DIR}/work"
LITERATURE_PATH = f"{INPUTS_PATH}/literature"
SKILLS_PATH = f"{PROJECT_DIR}/skills"
DATA_PATH = f"{INPUTS_PATH}/data"
RUN_PATH = f"{PROJECT_DIR}/runs"
IMAGE_PATH = f"{INPUTS_PATH}/images"
# Generated per run under work/ (gitignored): requirements.txt is rewritten
# every run, so a leftover file is how a stale package reaches the venv.
BUILDS_PATH = f"{WORK_DIR}/builds"
# The repo root IS the Spack environment (spack.yaml lives there); activating it
# runs maw.env's setup_run_environment, so no separate setup script exists.
SPACK_ENV_PATH = PROJECT_DIR

# Sourced before activating on a worker: `spack` is a shell function the
# prelude's `module purge` may have removed. Empty means "already on PATH".
SPACK_SETUP_PATH = os.environ.get("MAW_SPACK_SETUP", "")

# __ Engine environment: deliberately absent ____________________________________

# No COMPSS_HOME/ADIOS2_HOME/MPI paths: a default path is a claim about one
# machine, wrong silently. The servers read what they need; see server.py.

# No VENV_DIR either: workers activate whichever virtualenv the launching
# process is in, which academy_agents.spack_env_dir() reads from SPACK_ENV.


# __ ADIOS2 variant _____________________________________________________________

ADIOS_DEFAULT_VARIANT = "serial"
ADIOS_VARIANTS = ("serial", "mpi")


def adios_variant(value: str | None = None) -> str:
    """MAW_ADIOS as exactly "serial" (the default) or "mpi".

    The one expression both sides of the MCP boundary use: the client binds the
    engine-only tools from it and the server picks its class from it, so they
    cannot disagree. Unrecognised falls back to serial, which runs everywhere.
    """
    raw = os.environ.get("MAW_ADIOS", "") if value is None else value
    normalised = (raw or "").strip().lower()
    return normalised if normalised in ADIOS_VARIANTS else ADIOS_DEFAULT_VARIANT


# __ Skills _____________________________________________________________________

ENV_KNOWLEDGE = {
    "local":      "knowledge/local",
    "hpc":        "knowledge/lcrc",
    # Not written yet and never looked up: make_state passes env="hpc" for
    # multi-node, so this key is inert until the file and that change land.
    "multi-node": "knowledge/multi_node_lcrc",
}

# __ Use-case skill redirects ___________________________________________________

# Empty: --domain names the folder outright now, so nothing is redirected.
# Kept only so the import keeps working.
USE_CASE_SKILL_REDIRECTS: dict[str, str] = {}


# __ Condition-A substitute for env knowledge ___________________________________
# B/C load the real knowledge/local|lcrc skill file, unchanged. A doesn't get that
# file, just these few bare facts about the machine, so it's not permanently stuck.
ENV_NOTES = {
    "local": (
        "Environment: a single local machine, no job scheduler. No PBS/LSF, no multi-node "
        "MPI. /app/ paths are resolved to the repo root at runtime."
    ),
    "hpc": (
        "Environment: an HPC cluster, presumably inside a job allocation. /app/ paths are "
        "resolved to the repo root at runtime; never hardcode cluster-specific absolute paths."
    ),
    "multi-node": (
        "Environment: an HPC cluster under PBS. The Explorer's allocation was submitted by "
        "the agent code itself, and the allocation is exactly as wide as what its MPI application "
        "may use, so size mpiexec from the MPI capacity stated in the task context, not from "
        "get_resources. /app/ paths are resolved to the repo root at runtime; never hardcode "
        "cluster-specific absolute paths."
    ),
}


# __ PBS Pro constants __________________________________________________________

# Modules the worker loads before the venv, verbatim. EMPTY BY DESIGN, and
# never an MPI: a worker's MPI is inherited by every task, and two majors hang.
HPC_MODULES = ""

# Removed: DEFAULT_NCPUS. Nothing reserves cores per agent now -- the block
# asks for select/mpiprocs from the CLI and ncpus from CORES_PER_NODE.

# PBS walltime for every block, bounding the whole run: on expiry the agents
# die mid-workflow. The 8-rank reference run took ~6.5 min in the explorer.
DEFAULT_WALLTIME = "01:00:00"

# Cores per node (Improv: 2x EPYC 7713). make_config passes it as cpus_per_node
# so every chunk asks for a whole node; it is not a rank count -- see make_config.
CORES_PER_NODE = 128