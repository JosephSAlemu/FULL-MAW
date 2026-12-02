from dataclasses import dataclass, field
from typing_extensions import TypedDict
from typing import Annotated, Literal, Sequence
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from enum import Enum
from pydantic import BaseModel


class AgentSteps(str, Enum):
    START = "start"
    PLANNER_COMPLETE = "planner_complete"
    # Pass 1 reports and stops, pass 2 installs. Routed back to the installer
    # by _ROUTE, not by a decision; the only input is requirements_override.
    INSTALLER_REQUIREMENTS_PENDING_APPROVAL = "installer_requirements_pending_approval"
    INSTALLER_COMPLETE = "installer_complete"
    EXPLORER_COMPLETE = "explorer_complete"


class AgentState(TypedDict):
    messages:              Annotated[Sequence[BaseMessage], add_messages]
    goal:                  str
    pdf_path:              str
    literature_findings:   list[str]
    stack_decision:        list[str]
    modules:               list[str]        # environment modules this run's tools need,
                                            # read by the planner from the domain skill; the
                                            # installer builds compiled packages under them.
    tasks:                 list[str]
    exploration_log:       list[dict]       # explorer output (tool call records)
    selected_data_files:   list[str]        # filenames chosen from inputs/data/ at startup
    requirements_content:  str
    requirements_approved: bool
    #: The orchestrator's corrected package list, if it supplied one. The
    #: installer prefers this over stack_decision.
    requirements_override: list[str]
    image_path:            str              # path to user-uploaded image for planning (optional)
    current_step:          str
    orchestrator_feedback: str
    next:                  str
    #: Revisions used, each capped at MAX_REVISIONS. installer_revisions stays
    #: 0: with no model, the installer is corrected by requirements_override.
    planner_revisions:     int
    installer_revisions:   int
    explorer_revisions:    int
    engine:                str              # workflow engine: "parsl", "pycompss", etc.
    env:                   str              # execution environment: "local" or "hpc"
    condition:             str              # ablation condition: "A" (no-skills), "B" (full), "C" (single-agent)
    domain:                str              # skills/use_cases/<folder>, exact name; "" for none.
                                            # Selects the domain skill AND labels the trace.
    explorer_summary:      str              # explorer's own closing summary of the run
    run_succeeded:         bool             # user's answer to "has the workflow executed properly?"
    reported_issue:        str              # user's description of the issue, when run_succeeded is False
    skill_recommendations: list[dict]       # explorer's suggested skill-file edits
    skill_edits_applied:   bool             # whether the user let the explorer append them,
    mpi_nodes:         int   # nodes the MPI application may use = the whole allocation
    mpi_ranks_per_node: int  # mpiprocs per node -- the rank slots on each
    mpi_slots:         int   # mpi_nodes * mpi_ranks_per_node -- the rank ceiling


class OrchestratorOutput(BaseModel):
    #: What the orchestrator observed. THE ONLY FIELD THAT REACHES A HUMAN --
    #: it goes to the run log and the console, not to another agent.
    reasoning:             str

    #: Revision requests only ("planner" at planner_complete, "explorer" at
    #: explorer_complete); the forward route comes from current_step instead.
    next:                  Literal["planner", "installer", "explorer", "end"]

    #: What the agent being revised must change. REQUIRED: an empty one would
    #: regenerate the same output, so it is refused and the run goes forward.
    feedback:              str

    #: Whether the pending requirements.txt installs as written. Set true at
    #: the approval step either way: withholding approval achieves nothing.
    requirements_approved: bool = False

    #: The corrected package list. The installer only writes a list and runs
    #: pip, so a different list is the one thing that changes the outcome.
    requirements_override: list[str] = []

    #: First call only.
    skill_requests:        list[str] = []


class PlannerOutput(BaseModel):
    literature_findings: list[str]
    stack_decision:      list[str]
    #: Modules the domain skill says this run's tools need, e.g. ["lammps"].
    #: Names only; a planner output because it reads the skill. [] if none.
    modules:             list[str] = []
    tasks:               list[str]
    skill_requests:      list[str] = []


class InstallerOutput(BaseModel):
    requirements_content: str


@dataclass
class UserInput:
    pdf: str = ""
    image: str = ""
    goal: str = ""
    domain: str = ""
    engine: str = "parsl"
    nodes: int = 1
    ranks: int = 1
    data_files: list[str] = field(default_factory=list)