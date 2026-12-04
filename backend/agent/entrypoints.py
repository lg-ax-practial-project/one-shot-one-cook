"""Backend C0 boundary and internal Planning entrypoint.

C0 cannot carry execution status, task IDs, dependencies or stages. Fail closed
until the Backend supports the proposed versioned contract. Other algorithms
remain the existing explicitly synthetic contract doubles.
"""
from app.schemas.contracts import AgentPlanInput, PlanOutput
from app.services.fixture_agent import run_menu_recognition, run_photo_check, resume_photo_check
from .planning import run_planning


class PlanningContractNotSupported(RuntimeError):
    pass


def to_backend_output(plan) -> PlanOutput:
    # Even READY cannot be flattened into C0: it would discard execution DAG and
    # retain only labels. No unvalidated tasks or appliance commands can escape.
    raise PlanningContractNotSupported("Planning requires Backend plan status and DAG contract support")


def run_plan(data: dict) -> dict:
    request = AgentPlanInput.model_validate(data)
    plan, _ = run_planning(request.model_dump(), data_mode="live")
    return to_backend_output(plan).model_dump()
