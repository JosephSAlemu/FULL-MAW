"""
Academy Approach -- Multi-Agent Workflow (Academy Runtime)

Every agent (orchestrator / planner / installer / explorer) is an Academy agent
behind an exchange, coordinated by an Academy Manager:

    orchestrator -> planner -> orchestrator -> installer -> orchestrator
    -> installer -> orchestrator -> explorer -> orchestrator -> end

Environments (--env). On LCRC, `spack env activate .` from the repo root first;
it sets MAW_PYTHON and the non-MPI library paths, and configures no MPI -- each
task loads the module its own tool needs.

    local       every agent in this process, on this machine.
    hpc         every agent in this process, inside a `qsub -I` job you already
                hold. Nothing is submitted.
    multi-node  Orchestrator/Planner/Installer here; the Explorer on the first
                node of a PBS job this script submits. Its output and trace go
                to runs/<run_id>_explorer.{log,_trace.jsonl} on the shared
                filesystem, and this process prints the log as it grows.

The three LLM-bound agents never go to a compute node: one reserved for them is
one reserved to idle. There is no MPIExecutor because the Explorer submits to no
executor -- it drives an MCP server under src/servers/, and the generated
workflow builds its own Config and mpirun line.

The multi-node chunk: --nodes sets select, --ranks sets mpiprocs, and ncpus is
always CORES_PER_NODE (whole nodes -- parsl's template emits an ncpus whatever
happens, and LCRC bills a whole node per chunk regardless). Both flags are
optional, defaulting to select=1 and no mpiprocs (one rank per node).

SingleNodeLauncher is deliberate: one worker pool on the head node, where
$PBS_NODEFILE is readable, leaving the other nodes to the workflow's own mpirun
as one MPI world. MpiExecLauncher would start a pool per node, and non-head
pools may not be able to read $PBS_NODEFILE at all.

Usage:
    python academy_agents.py --paper 1 --combination b --env local --goal "..."

    # inside `qsub -I ...`, after `spack env activate .`
    python academy_agents.py --paper 1 --combination b --env hpc --goal "..."

    # from a login node; submits the Explorer's job itself
    python academy_agents.py --paper 1 --combination b --env multi-node \\
        --nodes 2 --ranks 4 --goal "..."

--goal must be wrapped in STRAIGHT double quotes ("), not curly ones. Curly
quotes are not quotes to the shell: it word-splits the goal, which parse_args
below stitches back together -- but a curly-quoted goal containing ( ) $ ` or !
dies with `syntax error near unexpected token '('` in the shell, before Python
starts, and no code here can catch that.
"""

import argparse
import asyncio
import contextlib
import os
import re
import shutil
import sys
from datetime import datetime

# src/ on sys.path BEFORE the local imports. Never `from src.x import`: src/
# imports itself bare, and two spellings gave the tracer two singletons.
_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
for _p in (_REPO_ROOT, os.path.join(_REPO_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from pathlib import Path

import parsl
from parsl import Config, HighThroughputExecutor
from parsl.concurrent import ParslPoolExecutor
from parsl.launchers import SingleNodeLauncher
from parsl.providers import PBSProProvider

from academy.exchange import LocalExchangeFactory
from academy.exchange.cloud.client import HttpExchangeFactory
from academy.manager import Manager

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel

from common.consts import (
    CORES_PER_NODE,
    LITERATURE_PATH, RUN_PATH, IMAGE_PATH, DATA_PATH,
    DEFAULT_WALLTIME, HPC_MODULES, PROJECT_DIR, SRC_DIR, SPACK_ENV_PATH,
    SPACK_SETUP_PATH,
    WORK_DIR, SKILLS_PATH,
)
from common.exceptions import exception_message
from mcp_explorer import post_run_review
from tracing.merge_explorer_trace import merge_into_tracer
from tracing.run_archiver import archive_run
from tracing.trace_logger import tracer
from agents import Planner, Installer, Explorer, Orchestrator
from states import AgentState, AgentSteps, UserInput

load_dotenv()

console = Console()


# No spare node: the block is exactly --nodes wide, so $PBS_NODEFILE and
# get_resources report the same shape the agent was told in prose.


# __ Helpers ___________________________________________________________________

def _slugify(path: str) -> str:
    """Turn a file path into a stable run-metadata id, e.g. for paper_id."""
    base = os.path.splitext(os.path.basename(path))[0] if path else "no_paper"
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_")
    return slug or "no_paper"


def available_domains() -> list[str]:
    """The domains: folder names under skills/use_cases/, sorted. [] if none.

    A folder is offered whether it holds the current single domain.SKILL.md or
    the older per-agent files -- which of those it is, is the skill loader's
    problem, not the user's.
    """
    uc_dir = os.path.join(SKILLS_PATH, "use_cases")
    if not os.path.isdir(uc_dir):
        return []
    return sorted(
        name for name in os.listdir(uc_dir)
        if os.path.isdir(os.path.join(uc_dir, name)) and not name.startswith(".")
    )


def resolve_domain(requested: str) -> str:
    """Validate a --domain value, or ask which domain to use.

    The name must match a folder under skills/use_cases/ exactly. It used to be
    matched as a substring, in both directions, against every folder name, and
    then -- failing that -- guessed at by sniffing the first 500 characters of
    each candidate skill for a package name out of the installer's stack
    decision. Both of those could pick the wrong folder, and when they picked
    nothing the run simply proceeded with no domain knowledge and said nothing
    about it. An exact name that is checked before the run starts cannot do
    either.

    Returns the folder name, or "" for a run with no domain skill.
    """
    choices = available_domains()

    if requested:
        if requested in choices:
            return requested
        exception_message(
            f"No such domain: {requested!r}.\n"
            f"Expected one of: {', '.join(choices) or '(none found)'}\n"
            f"Looked in {os.path.join(SKILLS_PATH, 'use_cases')}"
        )

    if not choices:
        console.print("[yellow]No domains under skills/use_cases/ -- running "
                      "without a domain skill.[/yellow]")
        return ""

    console.print("\n[bold]Available domains:[/bold]")
    for i, name in enumerate(choices, 1):
        console.print(f"  {i}. {name}")
    console.print(f"  {len(choices) + 1}. (none -- run without a domain skill)")

    while True:
        raw = input("\nSelect a domain by number: ").strip()
        try:
            idx = int(raw)
        except ValueError:
            console.print("[red]Invalid selection. Please input a number[/red]")
            continue
        if 1 <= idx <= len(choices):
            console.print(f"[dim]Selected: {choices[idx - 1]}[/dim]")
            return choices[idx - 1]
        if idx == len(choices) + 1:
            console.print("[dim]Running without a domain skill.[/dim]")
            return ""
        console.print("[red]Invalid selection. Choose a listed domain[/red]")


def make_run_dir(work_dir: Path) -> Path:
    """Prepare work/run0 for this run and return it. Nothing outside it is touched.

    This used to `shutil.rmtree(work_dir)` outright. The intent was narrow --
    discard the previous run's submit scripts and block logs so only the
    current run's are there to look at -- but work/ holds far more than that:
    work/run0 is where the Explorer writes workflow.py and every output the
    run produces, and run_archiver's own docstring explains at length why it
    deliberately does NOT clear work/run0. The two contradicted each other,
    and anything you renamed to keep (work/run0_hacc_good) was deleted too.

    Everything this run produces now lives under work/run0 -- the Explorer's
    outputs, the generated workflow.py, and Parsl's scratch at
    work/run0/runinfo. That makes work/run0 the one directory a run writes to,
    so anything you rename to keep it (work/run0_hacc_good) sits beside it and
    is never touched. It also matches where the MCP servers already point:
    DEFAULT_WORK_DIR is REPO_ROOT/work/run0 and the skills say /app/work/run0,
    whereas Parsl's scratch used to land one level up in work/runinfo.

    Within run0 only the scratch is cleared, since nothing in it is run output
    and Parsl recreates it. The rest is overwritten file-by-file as the run
    writes it.

    MAW_ROTATE_RUN0=1 moves a non-empty work/run0 aside to
    work/run0_prev_<timestamp> so this run starts clean instead of writing
    over it -- worth considering as a default, because a stale output left in
    place can make a @bash_app that ends on `test -s <output>` report success
    without having run.

    MAW_WIPE_WORK=1 restores the old behaviour of clearing all of work/.
    """
    work_dir.mkdir(parents=True, exist_ok=True)

    if os.getenv("MAW_WIPE_WORK") == "1":
        shutil.rmtree(work_dir, ignore_errors=True)

    run0 = work_dir / "run0"
    if os.getenv("MAW_ROTATE_RUN0") == "1" and run0.is_dir() and any(run0.iterdir()):
        kept = work_dir / f"run0_prev_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        run0.rename(kept)
        console.print(f"[dim]Previous outputs moved to {kept}[/dim]")

    run0.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(run0 / "runinfo", ignore_errors=True)
    return run0


def spack_env_dir() -> Path:
    """The Spack environment the PBS workers activate.

    Not a constant and not a search: it is the environment this process is
    already running under. You activate it before launching, so the
    interpreter on PATH is exactly the one that has parsl and academy
    installed -- necessarily the right one, since this code could not have
    imported them otherwise.

    SPACK_ENV is set by `spack env activate` and is the whole test. The old
    sys.prefix/sys.base_prefix comparison is gone: maw.env activates the
    venv itself, and the workers activate the Spack environment rather than
    the venv, so what matters is whether the environment is live and its
    hook ran -- not whether this interpreter happens to be inside a venv.

    Raising here is deliberate. Activating a wrong path fails inside the PBS
    submit script, where the only symptom is `process_worker_pool.py:
    command not found` and a job marked MISSING a minute later. Failing at
    startup costs nothing and says what is actually wrong.
    """
    active = os.environ.get("SPACK_ENV")
    if not active:
        raise RuntimeError(
            "No Spack environment is active, so the PBS workers have "
            "nothing to activate. Activate it first:\n"
            f"    spack env activate {PROJECT_DIR}"
        )

    prefix = Path(active)
    if not (prefix / ".spack-env").is_dir():
        raise RuntimeError(
            f"SPACK_ENV points at {prefix}, which has no .spack-env -- it is "
            f"not an installed environment. Build it:\n"
            f"    spack -e {prefix} install"
        )

    if not os.environ.get("JAVA_HOME"):
        raise RuntimeError(
            f"{prefix} is active but JAVA_HOME is unset, so maw.env's "
            f"setup_run_environment did not run. The workers would get no "
            f"compiler, no JAVA_HOME and no library paths. Check that the "
            f"env package is installed in it:\n"
            f"    spack find -e {prefix} maw.env"
        )

    if not os.environ.get("MAW_PYTHON"):
        raise RuntimeError(
            f"{prefix} is active and maw.env ran, but MAW_PYTHON is unset, "
            f"which means it found no venv. The workers would have no parsl. "
            f"Run bootstrap.sh."
        )

    return prefix


def make_worker_init(run_dir: Path, engine: str = "parsl") -> str:
    """Shell prelude for the Explorer's worker pool, run before the launcher.

    It activates the same Spack environment you activate before running this,
    so the Explorer's node has the same interpreter and non-MPI library paths
    as an --env hpc run. Neither that script nor this prelude configures an
    MPI -- the worker starts with `module purge`, and a task loads the module
    its own tool needs in its own command string. A module left loaded here
    would be inherited by every task, including the ones that want none. That node never saw your shell, so nothing you exported
    there reaches it any other way. `spack env activate` sets no shell
    options, so nothing it leaves behind can abort this submit script on the
    unset $PYTHONPATH two commands later.

    PROJECT_DIR goes on PYTHONPATH as well as SRC_DIR: the repo root is
    only on sys.path automatically for the launching process, because
    Python adds the main script's directory. On a worker the main script
    is Parsl's process_worker_pool.py, so without this the root-level
    modules (mcp_explorer, and academy_agents itself) are not importable
    and the Explorer fails to unpickle before any of our code runs.

    SRC_DIR carries the rest: src/agents.py, src/utility.py and the
    src/tracing/ package, which is why `from tracing.trace_logger import
    tracer` resolves on a worker at all. The four tracing modules used to
    sit at the repo root and be imported by bare name.
    """
    # os.path.isdir, not Path.is_dir(): consts.py builds every path as an
    # f-string, so these are str and not Path.
    if not os.path.isdir(os.path.join(SPACK_ENV_PATH, ".spack-env")):
        raise RuntimeError(
            f"{SPACK_ENV_PATH} is not an installed Spack environment. The "
            f"multi-node Explorer activates it on its compute node for "
            f"MAW_PYTHON and the non-MPI library paths. Build it first:\n"
            f"    spack -e {SPACK_ENV_PATH} install"
        )

    prelude = ['[ -z "$(type -t module)" ] && source /etc/profile.d/modules.sh']

    # START WITH NOTHING LOADED: an inherited module is an MPI no task asked
    # for, and every task inherits it. `|| true` -- some lmod builds error here.
    prelude.append("module purge 2>/dev/null || true")

    if HPC_MODULES:
        # Empty by default -- see consts.py. A module needed in the WORKER
        # environment goes in that constant; an MPI never does.
        prelude.append(f"module load {HPC_MODULES}")

    # `spack` is a shell function the purge above may have removed, and
    # nothing inside Spack can source Spack -- so this line has to be shell.
    if SPACK_SETUP_PATH:
        prelude.append(f"source {SPACK_SETUP_PATH}")

    prelude += [
        # Activation runs maw.env's setup_run_environment and puts venv3/bin
        # first on PATH, so there is no separate venv line to add.
        f"spack env activate {SPACK_ENV_PATH}",
        "spack load openjdk",
        f"cd {run_dir}",
        f"export PYTHONPATH={PROJECT_DIR}:{SRC_DIR}:$PYTHONPATH",
        # Where the MCP server writes and runs: a per-run decision made in THIS
        # process, so it is exported rather than read from the environment.
        f"export MAW_REPO_ROOT={PROJECT_DIR}",
        f"export MAW_WORK_DIR={run_dir}",
        f"export MAW_DATA_DIR={DATA_PATH}",
    ]

    # No engine-specific tail: the Spack environment above is the one place any
    # engine's is built. `engine` is accepted so the call sites need not care.
    return "; ".join(prelude)


def user_input():
    parser = argparse.ArgumentParser(description="MAW -- Multi-Agent Workflow (Academy Approach)")
    parser.add_argument("--paper", type=int, help="Path to the PDF paper or paper index (1-based)")
    parser.add_argument("--image", type=str, help="Path to image file (diagram/figure) to use for planning")
    parser.add_argument("--goal", type=str, help="Goal for the workflow")
    parser.add_argument("--engine", type=str, default="parsl",
                        choices=["parsl", "pycompss", "adios", "wilkins"],
                        help="Workflow engine to use (default: parsl)")
    parser.add_argument("--env", type=str, default="local",
                        choices=["local", "hpc", "multi-node"],
                        help="local: this machine. hpc: inside a PBS job you already "
                             "hold (qsub -I), everything in one process. multi-node: "
                             "submit a separate PBS job for the Explorer. On LCRC, "
                             "spack env activate . first (from the repo root)")
    parser.add_argument("--condition", type=str, default="B",
                        choices=["A", "B", "C"],
                        help="Ablation condition: A=no-skills, B=full (default), C=single-agent")
    parser.add_argument("--trial", type=int, default=1,
                        help="Trial number for repeated (paper, condition) runs (default: 1)")
    parser.add_argument("--domain", type=str, default="",
                        help="The domain: a folder name under skills/use_cases/, by "
                             "exact name (e.g. new_molecular_nucleation). It both "
                             "selects the domain skill and labels the run trace. Omit "
                             "to be asked; --list-domains shows what is there")
    parser.add_argument("--list-domains", action="store_true",
                        help="Print the available domains and exit")
    parser.add_argument("--combination", type=str, required=True,
                        choices=["a", "b", "c", "d"],
                        help="Planner input combination: a=PDF+Image+DataFile+Desc, "
                             "b=PDF+DataFile+Desc, c=Image+DataFile+Desc, d=DataFile+Desc")
    parser.add_argument("--nodes", type=int, default=0,
                        help="multi-node only: nodes the Explorer's MPI application "
                             "runs across. The allocation is exactly this wide. "
                             "Omit it for a one-node allocation (select=1)")
    parser.add_argument("--ranks", type=int, default=0,
                        help="multi-node only: MPI ranks per node. Sets mpiprocs and "
                             "nothing else -- the chunk asks for a whole node either "
                             "way -- so it is the cap on ranks the agent can place on "
                             "any one node, and --nodes x --ranks is the rank ceiling "
                             "for the run. Omit it and the chunk carries no mpiprocs, "
                             "which PBS lists as one rank per node")
    # parse_known_args, not parse_args: a goal wrapped in curly quotes reaches
    # us word-split, and those words are recoverable rather than a usage error.
    # Anything else still exits with argparse's own message.
    args, extras = parser.parse_known_args()
    recover_smart_quoted_goal(args, extras, parser)

    if args.list_domains:
        names = available_domains()
        console.print("\n[bold]Available domains:[/bold]")
        for name in names:
            console.print(f"  {name}")
        if not names:
            console.print(f"  (none found under {os.path.join(SKILLS_PATH, 'use_cases')})")
        raise SystemExit(0)

    # A negative count is a typo, not a default, and the only thing here still
    # worth refusing outright.
    if args.nodes < 0 or args.ranks < 0:
        parser.error("--nodes and --ranks cannot be negative")

    # Neither flag is required: unspecified --nodes becomes 1 (PBS rejects
    # select=0), and --ranks stays 0, read downstream as nodes x 1.
    if args.env == "multi-node" and args.nodes < 1:
        args.nodes = 1
    if args.env == "multi-node" and not os.getenv("PBS_ACCOUNT"):
        parser.error("--env multi-node needs PBS_ACCOUNT set (in .env or the environment)")

    # Checked here, not by get_resources: by then two LLM sessions have run for
    # nothing. PBS_JOBID, not PBS_ACCOUNT -- a login shell has the account too.
    if args.env == "hpc" and not os.getenv("PBS_JOBID"):
        parser.error(
            "--env hpc means 'inside a PBS job I already hold', but PBS_JOBID is "
            "unset, so this is a login shell.\n\n"
            "  Either get an allocation first and re-run in it:\n"
            "      qsub -I -l select=1:ncpus=<ranks>:mpiprocs=<ranks> \\\n"
            "           -l walltime=HH:MM:SS -A $PBS_ACCOUNT\n\n"
            "  Or have the Explorer submit its own job, which is what you want\n"
            "  from a login node:\n"
            "      --env multi-node [--nodes <N>] [--ranks <per-node>]\n\n"
            "  Use --env local only for a machine with no scheduler."
        )
    return args


def _listdir_sorted(path: str) -> list[str]:
    """Directory entries in the order a person reads them.

    Sorted, because os.listdir returns filesystem order and all three of the
    menus below are picked from BY NUMBER -- so an unsorted listing makes
    `--paper 2` mean a different file on another machine, silently, when the
    menu is never shown. Case-blind, because plain sorted() is ASCII: every
    capitalised name sorts ahead of every lowercase one, which put
    MOLECULAR.pdf before eddy-nekrs.pdf.
    """
    return sorted(os.listdir(path), key=str.lower)


# Quote pairs the shell does NOT strip. A goal typed in a word processor, a
# chat window or an editor with smart quotes keeps these characters: to bash
# they are ordinary letters, so they arrive glued to the goal text.
_SMART_OPEN = "\u201c\u2018"
_SMART_CLOSE = "\u201d\u2019"
_QUOTE_PAIRS = (('"', '"'), ("'", "'"), ("\u201c", "\u201d"), ("\u2018", "\u2019"))


def strip_wrapping_quotes(text: str) -> str:
    """Drop wrapping quotes, straight or curly."""
    text = text.strip()
    for opener, closer in _QUOTE_PAIRS:
        if len(text) >= 2 and text.startswith(opener) and text.endswith(closer):
            return text[1:-1].strip()

    # No matched pair. A lone curly quote at either end is still shell debris
    # -- the other half was lost with the words the shell ate -- and a curly
    # quote cannot open anything inside a goal, so it is safe to drop. An
    # unmatched straight quote is left alone: it may be an apostrophe.
    text = text.lstrip(_SMART_OPEN).rstrip(_SMART_CLOSE)
    return text.strip()


def recover_smart_quoted_goal(args, extras: list[str], parser) -> None:
    """Re-join a --goal the shell tore apart because it was in curly quotes.

    `--goal "<text>"` arrives as one argv entry: the shell strips the quotes.
    Curly quotes are not quotes to the shell, so `--goal <open>a b c<close>`
    arrives as `--goal <open>a`, then `b`, then `c<close>` -- argparse keeps
    the first word and reports the rest as unrecognized. Stitch them back
    together, then let strip_wrapping_quotes take the curly pair off.

    Only a goal that actually starts with a curly quote is treated this way;
    anything else keeps argparse's own unrecognized-arguments error, because
    then the stray words are a typo, not a mangled goal.

    Nothing here can rescue a curly-quoted goal containing ( ) $ ` or !: the
    shell parses those as live syntax and fails before Python starts. That is
    what `syntax error near unexpected token '('` means -- retype the goal in
    straight double quotes.
    """
    if not extras:
        return

    goal = (args.goal or "").lstrip()
    if not goal.startswith(tuple(_SMART_OPEN)):
        parser.error("unrecognized arguments: " + " ".join(extras))

    args.goal = " ".join([args.goal, *extras])

    if not args.goal.rstrip().endswith(tuple(_SMART_CLOSE)):
        console.print(
            "[yellow]--goal was quoted with curly quotes, which the shell does not "
            "treat as quotes. Recovered the text, but part of it may be missing; "
            "use straight double quotes (\") to be sure.[/yellow]"
        )


def resolve_goal(args) -> str:
    """The goal, from --goal or the prompt, with any stray quotes removed."""
    goal = args.goal if args.goal else input("\nDescribe your goal for this workflow: ")

    # Collapse the newlines a pasted goal carries: the agents read it as one
    # paragraph, and a raw \n would land in the prompt as a line break.
    goal = " ".join(strip_wrapping_quotes(goal).split())

    if not goal:
        exception_message("[red]Goal cannot be empty.[/red]")
    return goal


def collect_inputs(args) -> UserInput:
    """Resolve paper / image / data-file / goal selections (interactive fallbacks)."""

    inputs = UserInput()

    # Which domain skill this run loads. Resolved first: an unknown name is a
    # typo worth reporting before the user has picked a paper and typed a goal.
    inputs.domain = resolve_domain(args.domain)

    # Paper selection
    if args.combination == "a" or args.combination == "b":
        pdf_list = []

        pdfs_path = _listdir_sorted(LITERATURE_PATH)
        if not pdfs_path:
            exception_message("No PDFs found in the inputs/literature/ folder. Add a paper and try again.")

        console.print("\n[bold]Available papers:[/bold]")
        for pdf in pdfs_path:
            if Path(pdf).suffix.lower() == ".pdf":
                pdf_list.append(pdf)
                console.print(f"  {len(pdf_list)}. {pdf}")

        while args.paper is None or args.paper < 1 or args.paper > len(pdf_list):
            choice = input("\nSelect a paper by number: ").strip()
            try:
                idx = int(choice)
                if 1 <= idx <= len(pdf_list):
                    args.paper = idx
                else:
                    console.print("[red]Invalid selection. Choose a proper paper[/red]")
            except ValueError:
                console.print("[red]Invalid selection. Please input a number[/red]")

        inputs.pdf = os.path.join(LITERATURE_PATH, pdf_list[args.paper - 1])
        console.print(f"[dim]Selected: {pdf_list[args.paper - 1]}[/dim]")

    # __ Image selection __
    if args.combination == "a" or args.combination == "c":
        _IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
        os.makedirs(IMAGE_PATH, exist_ok=True)

        # similar to paper selection except you can give a path instead of a number
        if args.image:
            image_path = args.image if os.path.isabs(args.image) else os.path.join(IMAGE_PATH, args.image)
            if not os.path.isfile(image_path) or Path(image_path).suffix.lower() not in _IMAGE_EXTS:
                exception_message(f"Image not found: {args.image}")
            console.print(f"[dim]Image: {os.path.basename(image_path)}[/dim]")
            inputs.image = image_path

        else:
            images_list = []

            image_dir_entries = _listdir_sorted(IMAGE_PATH)
            if not image_dir_entries:
                exception_message("No Images found in the inputs/images/ folder. Add an image and try again.")

            console.print("\n[bold]Available Images:[/bold]")
            for image in image_dir_entries:
                if Path(image).suffix.lower() in _IMAGE_EXTS:
                    images_list.append(image)
                    console.print(f"{len(images_list)}. {image}")

            if not images_list:
                exception_message("No Images found in the inputs/images/ folder. Add an image and try again.")

            while inputs.image == "":
                choice = input("\nSelect an image by number: ").strip()
                try:
                    idx = int(choice)
                    if 1 <= idx <= len(images_list):
                        inputs.image = os.path.join(IMAGE_PATH, images_list[idx - 1])
                    else:
                        console.print("[red]Invalid selection. Choose a proper image[/red]")
                except ValueError:
                    console.print("[red]Invalid selection. Please input a number[/red]")

            console.print(f"[dim]Selected: {os.path.basename(inputs.image)}[/dim]")

    # __ Data file selection __
    data_dir = DATA_PATH
    all_data_files = [f for f in _listdir_sorted(DATA_PATH)
                      if os.path.isfile(os.path.join(data_dir, f))] if os.path.isdir(data_dir) else []

    if not all_data_files:
        console.print("[yellow]No files found in data/ -- agents will have no input data.[/yellow]")
        selected_data_files = []
    else:
        console.print("\n[bold]Available data files:[/bold]")
        for i, name in enumerate(all_data_files, 1):
            console.print(f"  {i}. {name}")
        raw = input("\nSelect files by number (comma-separated, or Enter for all): ").strip()
        if not raw:
            selected_data_files = all_data_files
            console.print("[dim]Using all data files.[/dim]")
        else:
            selected_data_files = []
            for token in raw.split(","):
                token = token.strip()
                try:
                    selected_data_files.append(all_data_files[int(token) - 1])
                except (ValueError, IndexError):
                    console.print(f"[yellow]Skipping invalid selection: {token!r}[/yellow]")
            if not selected_data_files:
                console.print("[yellow]No valid files selected -- using all.[/yellow]")
                selected_data_files = all_data_files
            else:
                console.print(f"[dim]Selected: {', '.join(selected_data_files)}[/dim]")

    inputs.data_files = selected_data_files

    # __ Goal __
    inputs.goal = resolve_goal(args)

    inputs.nodes = args.nodes
    inputs.ranks = args.ranks
    # Needed by make_worker_init: only pycompss gets an engine prelude on the
    # Explorer's node.
    inputs.engine = args.engine

    return inputs


# __ Parsl configuration (multi-node only) ______________________________________

def make_config(nodes: int, ranks: int, run_dir: Path, engine: str = "parsl") -> Config:
    """Build the config: one block, for the Explorer.

    `nodes` becomes select and `ranks` becomes mpiprocs. Neither moves ncpus,
    which is always CORES_PER_NODE -- a whole node per chunk, a constant of the
    machine rather than anything the caller chose.

    With `ranks >= 1` the chunk is `select=<nodes>:ncpus=128:mpiprocs=<ranks>`,
    i.e. nodes x ranks rank slots on whole nodes. mpiprocs rides in on
    select_options because the provider has no parameter of its own for it.

    `ranks == 0` means --ranks was not given, so select_options is left out too
    and the chunk is `select=<nodes>:ncpus=128`; PBS then lists one rank per
    node. `nodes` is already at least 1 by the time it gets here (user_input
    normalises an unspecified --nodes to 1), so the narrowest block this can
    build is one whole node and never select=0.

    The block is exactly --nodes wide; the "+1" earlier versions of this
    docstring described was removed along with the spare node -- see the note
    above.

    `run_dir` is work/run0, so Parsl's scratch goes to work/run0/runinfo and
    everything this run produces is under one directory. That is also where the
    MCP server writes -- MAW_WORK_DIR is exported to the same path by
    make_worker_init -- so no worker's cwd can affect it.
    """
    # mpiprocs, and only mpiprocs: omitted when --ranks was not given. No
    # cpus_per_node in either branch -- ncpus is passed once, below.
    rank_options = {}
    if ranks >= 1:
        rank_options["select_options"] = f"mpiprocs={ranks}"

    return Config(
        # Pinned, not left to ./runinfo, and OUT of work/run0: the Explorer
        # walks work/ for the manifest, and this tree would bury the outputs.
        run_dir=str(run_dir / "runinfo"),
        executors=[
            # allocation this block holds.
            # ---------------------------------------------------------------
            HighThroughputExecutor(
                label="Explorer",
                max_workers_per_node=1,
                provider=PBSProProvider(
                    account=os.getenv("PBS_ACCOUNT"),
                    worker_init=make_worker_init(run_dir, engine),
                    launcher=SingleNodeLauncher(),
                    nodes_per_block=nodes,
                    # Whole nodes, from the machine's geometry, not either
                    # flag: LCRC bills a whole node per chunk regardless.
                    cpus_per_node=CORES_PER_NODE,
                    **rank_options,
                    walltime=DEFAULT_WALLTIME,
                    # Fixed topology: no scaling in or out.
                    init_blocks=1,
                    min_blocks=1,
                    max_blocks=1,
                ),
            ),
        ],
    )


def make_state(args, inputs) -> AgentState:
    multi_node = args.env == "multi-node"
    # The shape the allocation really has: with no mpiprocs PBS writes one
    # node-list line per node, so an unspecified --ranks is nodes x 1, not 0.
    ranks_per_node = inputs.ranks if inputs.ranks >= 1 else 1
    return AgentState(
        messages=[],
        goal=inputs.goal,
        pdf_path=inputs.pdf,
        literature_findings=[],
        stack_decision=[],
        modules=[],            # filled by the planner from the domain skill
        tasks=[],
        exploration_log=[],
        selected_data_files=inputs.data_files,
        requirements_content="",
        requirements_approved=False,
        requirements_override=[],
        image_path=inputs.image,
        current_step=AgentSteps.START,
        orchestrator_feedback="",
        next="",
        planner_revisions=0,
        installer_revisions=0,
        explorer_revisions=0,
        engine=args.engine,
        # "hpc" for multi-node too: both are LCRC under PBS, and an unknown
        # key falls back to knowledge/local, which denies PBS exists.
        env="hpc" if multi_node else args.env,
        condition=args.condition,
        domain=inputs.domain,
        explorer_summary="",
        run_succeeded=True,
        reported_issue="",
        skill_recommendations=[],
        skill_edits_applied=False,
        # Capacity of the allocation this script submits -- multi-node only.
        # Under hpc the Explorer reads PBS itself through get_resources.
        mpi_nodes=inputs.nodes if multi_node else 0,
        mpi_ranks_per_node=ranks_per_node if multi_node else 0,
        mpi_slots=inputs.nodes * ranks_per_node if multi_node else 0,
    )


def make_summary(run_log_path, final_state):
    summary = tracer.get_summary()

    verified = getattr(tracer.run_metadata, "user_verified", None)
    if verified is False:
        console.print("\n[bold yellow]User reported the workflow did not execute properly.[/bold yellow]")
        console.print(f"[dim]Issue: {tracer.run_metadata.reported_issue}[/dim]")
        recs_path = os.path.splitext(run_log_path)[0] + "_skill_recommendations.md"
        if os.path.isfile(recs_path):
            console.print(f"[dim]Skill recommendations: {recs_path}[/dim]")
        if final_state.get("skill_edits_applied"):
            console.print("[dim]Suggested skill edits were applied to the skill file(s).[/dim]")
    elif verified:
        console.print("\n[bold green]User confirmed the workflow executed properly.[/bold green]")

    console.print("\n[bold]Trace Summary:[/bold]")
    console.print(f"  Agents: {', '.join(summary['agents_involved'])}")
    console.print(f"  Routing path: {' -> '.join(summary['routing_path'])}")
    console.print(f"  Tool calls: {summary['tool_calls']} ({summary['tool_successes']} succeeded)")
    _wf = summary.get("workflow_duration_s")
    if _wf is None:
        console.print(f"  Total time: {summary['total_duration_s']}s")
    else:
        # The workflow figure leads: it is the one comparable between runs.
        console.print(f"  Workflow time: {_wf}s  [dim](agents only)[/dim]")
        _setup = summary.get("setup_s")
        _post = summary.get("post_run_s")
        _excl = " + ".join(filter(None, [
            f"{_setup}s setup" if _setup is not None else "",
            f"{_post}s verification" if _post is not None else "",
        ]))
        console.print(f"  Total time: {summary['total_duration_s']}s"
                      + (f"  [dim](incl. {_excl})[/dim]" if _excl else ""))

    total_in = summary.get('total_input_tokens', 0)
    total_out = summary.get('total_output_tokens', 0)
    if total_in or total_out:
        console.print("\n[bold]Token Usage:[/bold]")
        console.print(f"  Input tokens:  {total_in:,}")
        console.print(f"  Output tokens: {total_out:,}")
        console.print(f"  Total tokens:  {total_in + total_out:,}")
        tokens_by_agent = summary.get('tokens_by_agent', {})
        if tokens_by_agent:
            console.print("  By agent:")
            for agent, count in sorted(tokens_by_agent.items()):
                console.print(f"    {agent}: {count:,}")


# __ Academy workflow __________________________________________________________

async def follow(path: str, prefix: str, poll_s: float = 0.5) -> None:
    """Print lines appended to `path` until cancelled, then flush the rest.

    This is how the multi-node Explorer's output reaches this terminal: it
    runs on another node, writes its log on the shared filesystem, and this
    reads it as it grows. The file need not exist yet -- it appears when the
    Explorer's PBS job starts.

    Writes straight to sys.__stdout__ with plain text rather than through
    rich: log lines can contain [brackets] that rich would take as markup,
    and this must never write into a redirected sys.stdout.
    """
    out = sys.__stdout__
    pos, partial = 0, ""

    def drain() -> None:
        nonlocal pos, partial
        try:
            with open(path) as f:
                f.seek(pos)
                chunk = f.read()
                pos = f.tell()
        except FileNotFoundError:
            return
        if not chunk:
            return
        lines = (partial + chunk).split("\n")
        partial = lines.pop()          # keep an unfinished last line for later
        for line in lines:
            out.write(f"{prefix} {line}\n")
        out.flush()

    try:
        while True:
            drain()
            await asyncio.sleep(poll_s)
    except asyncio.CancelledError:
        drain()                        # whatever was written before the stop
        if partial:
            out.write(f"{prefix} {partial}\n")
            out.flush()
        raise


async def run_workflow(args, inputs, run_log_path: str) -> dict:
    initial_state = make_state(args, inputs)

    if args.env == "multi-node":
        return await run_multi_node(inputs, initial_state, run_log_path)

    # local and hpc: every agent in this event loop, no DFK and no job
    # submitted, so the Explorer shares this terminal and this tracer.
    async with await Manager.from_exchange_factory(
        factory=LocalExchangeFactory(),
        executors=None,
    ) as manager:
        explorer = await manager.launch(
            Explorer,
            name="explorer",
            executor="event_loop",
        )
        return await run_agents(manager, explorer, initial_state, run_log_path)


async def run_multi_node(inputs, initial_state, run_log_path: str) -> dict:
    """Run with the Explorer on its own PBS allocation; the rest stay here.

    The Explorer is in another process on another node, so its terminal
    and its tracer are not this one's: its output goes to a log file and
    its events to a JSONL trace, both beside the run log on the shared
    filesystem. follow() prints the log here as it grows, so the run still
    reads as one terminal.
    """
    base = os.path.splitext(run_log_path)[0]
    explorer_log = base + "_explorer.log"
    explorer_trace = base + "_explorer_trace.jsonl"

    # make_run_dir returns work/run0 -- the whole run lives there now.
    run_dir = make_run_dir(Path(WORK_DIR))
    console.print(f"[dim]Project dir:    {PROJECT_DIR}[/dim]")
    console.print(f"[dim]Spack env:      {spack_env_dir()}[/dim]")
    console.print(f"[dim]Run dir:        {run_dir}[/dim]")
    console.print(f"[dim]Parsl scratch:  {run_dir / 'runinfo'}[/dim]")
    console.print(f"[dim]Explorer log:   {explorer_log}[/dim]")
    console.print(f"[dim]Explorer trace: {explorer_trace}[/dim]")
    if inputs.ranks >= 1:
        console.print(
            f"[dim]Explorer allocation: {inputs.nodes} nodes "
            f"x mpiprocs={inputs.ranks} -> up to "
            f"{inputs.nodes * inputs.ranks} ranks across {inputs.nodes} nodes[/dim]"
        )
    else:
        console.print(
            f"[dim]Explorer allocation: select={inputs.nodes}:ncpus={CORES_PER_NODE}, "
            f"no mpiprocs (--ranks not given) -> up to {inputs.nodes} ranks, "
            f"one per node[/dim]"
        )

    dfk = parsl.load(make_config(inputs.nodes, inputs.ranks, run_dir, inputs.engine))
    follower = asyncio.create_task(follow(explorer_log, "[explorer]"))
    # Http, not Local: the local exchange passes messages within one process
    # and the Explorer is on another node. No argument = Academy's hosted one.
    exchange_url = os.getenv("ACADEMY_EXCHANGE_URL", "")
    factory = HttpExchangeFactory(exchange_url) if exchange_url else HttpExchangeFactory()
    console.print(f"[dim]Exchange:       {exchange_url or 'Academy default'}[/dim]")

    try:
        async with await Manager.from_exchange_factory(
            factory=factory,
            executors={
                "explorer": ParslPoolExecutor(dfk=dfk, executors=["Explorer"]),
            },
        ) as manager:
            # Returns once submitted, not once running: the job queues while
            # the Planner and Installer work, and the first call waits on it.
            explorer = await manager.launch(
                Explorer,
                name="explorer",
                executor="explorer",
                kwargs={"log_path": explorer_log, "trace_path": explorer_trace},
            )
            return await run_agents(manager, explorer, initial_state, run_log_path)
    finally:
        follower.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await follower
        dfk.cleanup()


async def run_agents(manager, explorer, initial_state, run_log_path) -> dict:
    """Launch the Orchestrator, Planner and Installer, then run the graph.

    All three are Academy agents in this process's event loop. `explorer`
    is a handle to the Explorer agent, already launched by the caller on
    whichever executor this --env calls for.
    """
    console.print("[dim cyan][academy] launching worker agents...[/dim cyan]")
    planner = await manager.launch(Planner, name="planner", executor="event_loop")
    installer = await manager.launch(Installer, name="installer", executor="event_loop")

    console.print("[dim cyan][academy] launching orchestrator...[/dim cyan]")
    orchestrator = await manager.launch(
        Orchestrator,
        kwargs={
            "model": os.getenv("MODEL_NAME"),
            "base_url": os.getenv("OPENAI_BASE_URL"),
            "api_key": os.getenv("OPENAI_API_KEY"),
            "agents": {
                "planner": planner,
                "installer": installer,
                "explorer": explorer,
            },
            "run_log": run_log_path,
            "agent_state": initial_state,
        },
        executor="event_loop",
        name="orchestrator",
    )

    console.print("[dim cyan][academy] workflow running -- waiting for completion...[/dim cyan]")
    # The comparable window starts here, not at process start: everything above
    # is Academy and parsl setup, which the LangGraph run this is measured
    # against never paid. It closes before post_run_review, which blocks on a
    # human and would otherwise bill their reaction time to the system.
    tracer.mark_workflow_start()
    try:
        final_state = await orchestrator.agentic_workflow()
    finally:
        tracer.mark_workflow_end()
    console.print("[dim cyan][academy] orchestrator finished.[/dim cyan]")

    # Once, against the finished state -- not inside the explorer, which the
    # orchestrator can route back to several times.
    review = await post_run_review(
        {**(final_state or {}), "run_log": run_log_path}
    )
    return {**(final_state or {}), **review}


# __ Run _______________________________________________________________________

def _merge_sidecar(trace_path: str) -> None:
    """Fold the multi-node Explorer's side-car trace into this run's tracer.

    Called on both the success and failure paths, and before tracer.save() and
    archive_run() -- so the saved trace.json, the archived copy, and the
    summary printed at the end all include the Explorer, rather than reporting
    `Tool calls: 0` and omitting it from `agents_involved` because its events
    were logged by a different process's tracer.

    A no-op under --env local and --env hpc, where the Explorer shares this
    process's tracer and writes no side-car.
    """
    added = merge_into_tracer(tracer, trace_path)
    if added:
        console.print(f"[dim]Merged {added} explorer event(s) from side-car trace[/dim]")


def main():
    args = user_input()

    console.print(Panel(
        f"[bold blue]MAW -- Multi-Agent Workflow (Academy Approach)[/bold blue]\n"
        f"[dim]Engine: {args.engine} | Env: {args.env}[/dim]",
        border_style="blue",
    ))

    inputs = collect_inputs(args)

    os.makedirs(RUN_PATH, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_log_path = os.path.join(RUN_PATH, run_id + ".jsonl")
    trace_path = os.path.join(RUN_PATH, run_id + "_trace.json")
    console.print(f"[dim]Run log: {run_log_path}[/dim]")

    tracer.reset()  # clear any previous run from the dashboard before starting
    tracer.start_run(
        run_id=run_id,
        condition=args.condition,
        combination=args.combination,
        trial=args.trial,
        paper_id=_slugify(inputs.pdf) if inputs.pdf else "no_paper",
        paper_path=inputs.pdf,
        domain=inputs.domain,
        framework=args.engine,
        env=args.env,
        goal=inputs.goal,
        model=os.getenv("MODEL_NAME", "claudeopus48"),
    )

    final_state = {}
    try:
        final_state = asyncio.run(run_workflow(args, inputs, run_log_path)) or {}
        # The verification says whether the result was usable; the graph
        # completing only means the agents stopped.
        verified = getattr(tracer.run_metadata, "user_verified", None)
        tracer.finalize_run("completed" if verified is not False else "failed")
    except Exception as e:
        import traceback as _traceback
        tracer.log_run_error(type(e).__name__, str(e), _traceback.format_exc())
        tracer.finalize_run("failed")
        _merge_sidecar(trace_path)
        tracer.save(trace_path)
        console.print(f"[red]Run failed: {e}[/red]")
        console.print(f"[dim]Trace saved (partial): {trace_path}[/dim]")
        archive_path = archive_run(tracer.run_metadata, trace_path)
        if archive_path:
            console.print(f"[dim]Run archived (failed): {archive_path}[/dim]")
        raise

    _merge_sidecar(trace_path)
    tracer.save(trace_path)
    console.print(f"[dim]Trace saved: {trace_path}[/dim]")

    archive_path = archive_run(tracer.run_metadata, trace_path)
    if archive_path:
        console.print(f"[dim]Run archived: {archive_path}[/dim]")

    # __ Summary __
    make_summary(run_log_path, final_state)


if __name__ == "__main__":
    main()
