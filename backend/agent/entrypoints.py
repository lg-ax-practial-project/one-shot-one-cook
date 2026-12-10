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


def start_cooking_session(data: dict, *, clock=None, allow_test_fixture=False) -> dict:
    """Propose an initial state. Backend validates and persists the proposal."""
    from .cooking.service import invoke
    return invoke(data,clock=clock,allow_test_fixture=allow_test_fixture)


def handle_cooking_event(data: dict, *, clock=None, allow_test_fixture=False, trusted_appliance_event=False,
                         image_resolver=None, vision_provider=None, trusted_check_result=False) -> dict:
    """Use a Backend-owned state snapshot; never store or send device commands.

    check_requested runs the optional photo check (image_resolver/vision_provider are server-injected;
    defaults: StoredImageResolver and COOKING_VISION_PROVIDER). trusted_check_result=True lets the Backend
    re-apply an earlier payload.check_result without a new provider call (STALE_CHECK_RESULT on revision change).
    """
    from .cooking.service import invoke
    return invoke(data,event=True,clock=clock,allow_test_fixture=allow_test_fixture,trusted_appliance_event=trusted_appliance_event,
                  image_resolver=image_resolver,vision_provider=vision_provider,trusted_check_result=trusted_check_result)


def run_ingredient_recognition(data: dict, *, resolver=None, provider=None, detailed=False, runtime=None) -> dict:
    """Separate ingredient-recognition/v1 contract; not the existing MenuResult."""
    from .recognition.service import recognize_ingredients
    return recognize_ingredients(data, resolver=resolver, provider=provider, detailed=detailed, runtime=runtime)


def run_menu_recognition_detailed(data: dict, *, repository=None, resolver=None, provider=None, runtime=None, compatibility=False) -> dict:
    """Recognition R1/R2; the existing operating MenuResult function is unchanged."""
    from .recognition.graph import recognize_menu
    return recognize_menu(data, repository=repository, resolver=resolver, provider=provider, runtime=runtime, compatibility=compatibility)


def run_menu_request(data: dict, **options) -> dict:
    """Agent common path (menu-request/v1): Recognition, then the identical DB menu or, when none exists for a
    specific menu, the existing menu-source step (external recipe under its own budget). Recognition output unchanged."""
    from .recognition.menu_flow import run_menu_request as run
    return run(data, **options)


def run_video_link_recognition(data: dict, **options) -> dict:
    """Shared YouTube link → Gemini menu identity → same-identity DB menus (video-link-recognition/v1)."""
    from .recognition.video_link import recognize_video_link
    return recognize_video_link(data["url"], **options)


def run_selected_menu_planning(data: dict, *, repository=None, **planning_options) -> dict:
    from .recognition.planning import plan_selected_menu
    return plan_selected_menu(data, repository=repository, **planning_options)


def run_menu_plan_preview(data: dict, **options) -> dict:
    """Read-only app preview (menu-plan-preview/v1): DB first, external fallback, never executable."""
    from .recognition.app_planning import menu_plan_preview
    return menu_plan_preview(data, **options)


def to_backend_output(plan) -> PlanOutput:
    # Even READY cannot be flattened into C0: it would discard execution DAG and
    # retain only labels. No unvalidated tasks or appliance commands can escape.
    raise PlanningContractNotSupported("Planning requires Backend plan status and DAG contract support")


def run_plan(data: dict) -> dict:
    request = AgentPlanInput.model_validate(data)
    plan, _ = run_planning(request.model_dump(), data_mode="live")
    return to_backend_output(plan).model_dump()


def run_plan_detailed(data: dict, *, data_mode="live", runtime=None, repository=None, appliance_provider=None, capacities=None) -> dict:
    """Internal detailed contract, not wired into the existing C0 Worker.

    Live callers explicitly choose this entrypoint. C0 run_plan remains fail-closed.
    """
    from .planning.enrichment import live_runtime
    from .planning.schemas import DetailedPlanningOutput
    if runtime is None and data.get('auto_generate'):
        from .planning.autogen import automatic_runtime
        runtime = automatic_runtime()
    runtime = runtime if runtime is not None else live_runtime() if data_mode == "live" else None
    plan, trace = run_planning(data, data_mode=data_mode, runtime=runtime, repository=repository,
                               appliance_provider=appliance_provider, capacities=capacities)
    return DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[], execution_trace=trace).model_dump(mode="json")
