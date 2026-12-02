"""
Pydantic schema for MAW trace events and run metadata.

Single source of truth for the shape of trace.json. trace_logger.py validates
every event against these models before appending, and validates the full
payload again right before writing it to disk. Analysis scripts (phase 1/2
scoring, ablation comparisons) can import this module to validate any trace
file produced by a run.
"""

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field


# __ Per-event models __________________________________________________________

# Every event carries elapsed_s and an absolute ISO timestamp, so events order
# either relatively or against external logs (PBS, LangSmith).

class BaseEvent(BaseModel):
    elapsed_s: float
    timestamp: str


class AgentStartEvent(BaseEvent):
    type: Literal["agent_start"] = "agent_start"
    agent: str
    metadata: Optional[dict] = None


class AgentInputEvent(BaseEvent):
    type: Literal["agent_input"] = "agent_input"
    agent: str
    data: dict


class AgentOutputEvent(BaseEvent):
    type: Literal["agent_output"] = "agent_output"
    agent: str
    data: dict


class AgentEndEvent(BaseEvent):
    type: Literal["agent_end"] = "agent_end"
    agent: str
    duration_s: float


class RoutingEvent(BaseEvent):
    type: Literal["routing"] = "routing"
    from_agent: str = Field(alias="from")
    to: str
    reasoning: str
    feedback: str = ""
    payload_size: int = 0

    model_config = {"populate_by_name": True}


class ToolCallEvent(BaseEvent):
    type: Literal["tool_call"] = "tool_call"
    agent: str
    tool: str
    args: dict
    result: str
    succeeded: bool
    duration_s: float = 0
    iteration: Optional[int] = None
    # write_file/run_workflow only. engine_backend is what the server reports;
    # engine_verified is False when the file does not use the engine at all.
    engine_backend: Optional[str] = None
    engine_verified: Optional[bool] = None


class SkillLoadEvent(BaseEvent):
    type: Literal["skill_load"] = "skill_load"
    agent: str
    skill_path: str
    found: bool
    suppressed: bool = False  # True when the file exists but condition A withheld its content


class LLMCallEvent(BaseEvent):
    type: Literal["llm_call"] = "llm_call"
    agent: str
    model: str
    messages: list[dict]
    response: str
    tool_calls: list[dict] = []
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    latency_s: float = 0
    attempt: int = 1


class ReplanEvent(BaseEvent):
    type: Literal["replan"] = "replan"
    agent: str
    revision: int


class RunErrorEvent(BaseEvent):
    type: Literal["run_error"] = "run_error"
    error_type: str
    message: str
    traceback: str


class ArtifactManifestEvent(BaseEvent):
    type: Literal["artifact_manifest"] = "artifact_manifest"
    artifacts: list[dict]


class MessageEvent(BaseEvent):
    type: Literal["message"] = "message"
    from_agent: str = Field(alias="from")
    to: str
    message: str

    model_config = {"populate_by_name": True}


class TokenUsageEvent(BaseEvent):
    type: Literal["token_usage"] = "token_usage"
    agent: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model: str = ""


class UserVerificationEvent(BaseEvent):
    """The human's answer to 'has the workflow executed properly?' at end of run."""
    type: Literal["user_verification"] = "user_verification"
    succeeded: bool
    reported_issue: str = ""


class SkillRecommendationEvent(BaseEvent):
    """Post-run diagnosis: proposed skill-file additions to prevent a repeat."""
    type: Literal["skill_recommendation"] = "skill_recommendation"
    root_cause: str
    recommendations: list[dict] = []


Event = Annotated[
    Union[
        AgentStartEvent, AgentInputEvent, AgentOutputEvent, AgentEndEvent,
        RoutingEvent, ToolCallEvent, SkillLoadEvent, LLMCallEvent,
        ReplanEvent, RunErrorEvent, ArtifactManifestEvent, MessageEvent,
        TokenUsageEvent, UserVerificationEvent, SkillRecommendationEvent,
    ],
    Field(discriminator="type"),
]


# __ Run-level metadata _________________________________________________________

class RunMetadata(BaseModel):
    run_id: str
    condition: Literal["A", "B", "C"] = "B"
    combination: Literal["a", "b", "c", "d", ""] = ""
    trial: int = 1
    paper_id: str = ""
    paper_path: str = ""
    # A folder name under skills/use_cases/, verbatim and validated on disk
    # before the run starts, so it always names a directory that exists.
    domain: str = ""
    framework: str = ""
    env: str = ""
    goal: str = ""
    model: str = ""
    seed: Optional[int] = None
    start_time: str
    end_time: Optional[str] = None
    # The agent run's own window, inside [start_time, end_time]. None on a
    # trace written before the marks existed, or one that crashed before them.
    workflow_start_time: Optional[str] = None
    workflow_end_time: Optional[str] = None
    final_status: Literal["completed", "failed", "timeout", "unknown"] = "unknown"
    # The human's end-of-run verdict, separate from whether the graph ran to completion.
    # None when the run never reached the verification prompt (e.g. it crashed).
    user_verified: Optional[bool] = None
    reported_issue: str = ""
    config_spec_ref: Optional[str] = None
    code_commit: Optional[str] = None


class TraceSummary(BaseModel):
    total_events: int
    total_duration_s: float
    # Optional, so traces written before these existed still validate.
    # workflow_duration_s excludes process setup and the human verification
    # prompt; it is the figure to compare between runs.
    workflow_duration_s: Optional[float] = None
    setup_s: Optional[float] = None
    post_run_s: Optional[float] = None
    agents_involved: list[str]
    tool_calls: int
    tool_successes: int
    routing_path: list[str]
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    tokens_by_agent: dict[str, int] = {}


class TraceFile(BaseModel):
    run_metadata: RunMetadata
    trace: list[Event]
    summary: TraceSummary