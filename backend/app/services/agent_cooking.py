"""Backend adapter for Agent Cooking (cooking-session/v1) on a detailed READY plan.

The Agent proposes the next CookingState; the Backend checks the proposal against the stored snapshot
(compare-and-set on the Agent version and task revisions) and stores it inside the request transaction.
The Agent version (`_cooking.state.plan_version`) is separate from the session `plan_version` the
client uses for its own compare-and-set, because one client action can map to several Agent events.

Client actions keep the existing session endpoints:
- start: start the Agent session, then start the first step that can start (serial progression).
- task_completed: confirm the step's required check (a tap, an explicit safety confirmation or a
  thermometer reading), complete the step, then start the next step that can start.
Parallel steps are started one at a time; the Agent keeps every dependency and resource gate.
"""
from uuid import uuid4

from app.core import config
from app.repositories.db import Failure, demand
from app.services.reference_photo import step_action_for, supports_photo

ENGINE = "agent"
TERMINAL = {"finished", "cancelled"}


def context_for(plan):
    capacities = {}
    for analysis in plan["plan"].get("recipe_analysis") or []:
        parallel = analysis.get("parallel_cooking") if isinstance(analysis, dict) else None
        if isinstance(parallel, dict) and isinstance(parallel.get("capacities"), dict):
            capacities = {k: v for k, v in parallel["capacities"].items() if type(v) is int and v >= 0}
    return {"data_origin": "LIVE", "capacities": capacities, "task_source_refs": {}}


def agent_plan(result):
    """The stored planning-3.0 result exactly as the Agent produced it (without the Backend start flag)."""
    return {key: value for key, value in result.items() if key != "start_allowed"}


def case_for(session, cooking):
    state = cooking.get("state")
    return {
        "session_id": session["session_id"],
        "plan_id": cooking["plan_id"],
        "plan_version": state["plan_version"] if state else 0,
        "plan": agent_plan(session["planning_result"]),
        "context": cooking["context"],
    }


def startable(result, *, session_id, plan_id):
    """Dry-run the Agent start on a fresh READY result. Nothing is stored; no external API is called."""
    if not config.AGENT_COOKING_ENABLED or result.get("plan_status") != "READY":
        return False
    from agent.entrypoints import start_cooking_session
    from agent.cooking.validator import CookingContractError

    plan = agent_plan(result)
    try:
        response = start_cooking_session({
            "session_id": session_id, "plan_id": plan_id, "plan_version": 0,
            "plan": plan, "context": context_for(plan),
        })
    except CookingContractError:
        return False
    return response["event_result"]["status"] == "ACCEPTED"


def step_pictures(plan):
    """{task_id: {image_url, image_alt}} from the Agent's fixed picture lookup; any failure means no pictures."""
    from agent.step_images import step_images

    return {task_id: {"image_url": picture["image_url"], "image_alt": picture["image_alt"]}
            for task_id, picture in step_images(plan).items()}


def _seconds(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 86400 else None


def step_details(plan):
    """{task_id: {time_min_sec, time_max_sec, preference_notes}} from the Agent plan; bad pieces are skipped."""
    out = {}
    try:
        analysis = {}
        for item in plan.get("recipe_analysis") or []:
            for task_id, info in ((item or {}).get("tasks") or {}).items():
                if isinstance(info, dict):
                    analysis[task_id] = info
        for task in plan.get("cooking_tasks") or []:
            info = analysis.get(task.get("task_id"), {})
            time = info.get("time") if isinstance(info.get("time"), dict) else {}
            low, high = _seconds(time.get("min_sec")), _seconds(time.get("max_sec"))
            planned = _seconds(task.get("duration_sec"))
            if low is None and high is None and planned:
                low = high = planned
            if low is not None and high is not None and low > high:
                low, high = high, low
            notes = [{"preference": n["preference"], "value": str(n.get("value", ""))[:20], "text": n["text"][:300]}
                     for n in info.get("preference_notes") or []
                     if isinstance(n, dict) and n.get("preference") in {"spicy", "salt"}
                     and isinstance(n.get("text"), str) and n["text"].strip()][:6]
            detail = {k: v for k, v in (("time_min_sec", low), ("time_max_sec", high)) if v}
            if notes:
                detail["preference_notes"] = notes
            if detail:
                out[task["task_id"]] = detail
    except (AttributeError, KeyError, TypeError):
        return {}
    return out


def prepare(session, job, result):
    """Turn a startable detailed result into a ready session that mirrors the Agent steps."""
    plan = result["plan"]
    pictures = step_pictures(plan)
    details = step_details(plan)
    session.update(
        state="ready", cooking_engine=ENGINE, planning_result=result,
        tasks=[{"task_id": t["task_id"], "recipe_id": t["recipe_id"], "label": t["instruction"],
                "title": t.get("title"), "ingredients": t.get("ingredients", []),
                "state": "pending", "extra_s": 0, "task_revision": 0,
                **pictures.get(t["task_id"], {}), **details.get(t["task_id"], {})} for t in plan["cooking_tasks"]],
    )
    session["_cooking"] = {"plan_id": job["job_id"], "context": context_for(agent_plan(result)), "state": None}
    session["cooking"] = None
    if session.get("video_analyses"):
        from app.services import video_links
        video_links.relink(session)


def _call(session, cooking, event=None):
    from agent.entrypoints import handle_cooking_event, start_cooking_session
    from agent.cooking.validator import CookingContractError

    data = case_for(session, cooking)
    try:
        if event is None:
            response = start_cooking_session(data)
        else:
            state = cooking["state"]
            progress = next((t for t in state["tasks"] if t["task_id"] == event.get("task_id")), None)
            data.update(state=state, event={
                "event_id": str(uuid4()), "session_id": session["session_id"],
                "plan_version": state["plan_version"],
                "task_revision": progress["task_revision"] if progress else None, **event,
            })
            response = handle_cooking_event(data)
    except CookingContractError as exc:
        raise Failure(500, "AGENT_CONTRACT_ERROR", exc.message) from None
    outcome = response["event_result"]
    if outcome["status"] != "ACCEPTED":
        raise Failure(409 if outcome["code"].endswith("CONFLICT") else 422, outcome["code"], outcome["message"])
    # Compare-and-set against the snapshot the Agent saw before storing its proposal.
    expected = cooking["state"]["plan_version"] if cooking["state"] else data["plan_version"]
    demand(response["expected_plan_version"] == expected, "VERSION_CONFLICT", "최신 조리 상태를 다시 불러와 주세요.")
    if cooking["state"]:
        current = {t["task_id"]: t["task_revision"] for t in cooking["state"]["tasks"]}
        demand(all(current.get(k) == v for k, v in response["expected_task_revisions"].items()),
               "VERSION_CONFLICT", "최신 조리 상태를 다시 불러와 주세요.")
    cooking["state"] = response["proposed_state"]
    return response


def photo_allowed(session, task_id):
    task = next((task for task in session["tasks"] if task["task_id"] == task_id), None)
    if not task or not supports_photo(task["label"], step_action_for(session, task_id)):
        return False
    return any(
        analysis.get("cooking_handoff", {}).get("task_policies", {})
        .get(task_id, {}).get("optional_vision") is True
        for analysis in session["planning_result"]["plan"].get("recipe_analysis", [])
        if isinstance(analysis, dict) and analysis.get("kind") == "autogenerated-plan/v1"
    )


def _view(response, state, session):
    checks = {t["task_id"]: t["checks"] for t in state["tasks"]}

    def requirement(check):
        if check["check_type"] == "SAFETY_REQUIRED":
            return "MEASUREMENT" if check["code"] == "CORE_MEASUREMENT_REQUIRED" else "SAFETY_CONFIRMATION"
        return "TAP"

    return {
        "schema_version": "agent-cooking-view/v1",
        "session_status": state["session_status"],
        # Cooking start and end on the server clock: the app shows the total cooking time when it finishes.
        "started_at": state.get("started_at"),
        "ended_at": state.get("ended_at"),
        "current_actions": [
            {"task_id": row["task_id"], "recipe_id": row["recipe_id"], "instruction": row["instruction"],
             "task_type": row["task_type"], "started_at": row.get("started_at"),
             "photo_allowed": photo_allowed(session, row["task_id"]),
             "required_confirmations": [
                 {"check_id": c["check_id"], "code": c["code"], "instruction": c["instruction"],
                  "requires": requirement(c)}
                 for c in checks[row["task_id"]] if c["check_status"] == "PENDING_CONFIRMATION"]}
            for row in response["current_actions"]],
        "upcoming_steps": [{"task_id": r["task_id"], "can_start": r.get("can_start", False),
                            "blocked_by": r.get("blocked_by")} for r in response["upcoming_steps"]],
        "completed_steps": response["completed_steps"],
        "notices": response["notices"],
    }


def _sync(session, response):
    state = session["_cooking"]["state"]
    progress = {t["task_id"]: t for t in state["tasks"]}
    for task in session["tasks"]:
        current = progress[task["task_id"]]
        task.update(state=current["state"], task_revision=current["task_revision"])
    session["cooking"] = _view(response, state, session)


def _start_next(session, response):
    cooking = session["_cooking"]
    if cooking["state"]["session_status"] != "cooking" or response["current_actions"]:
        return response
    order = [t["task_id"] for t in session["tasks"]]
    ready = {r["task_id"] for r in response["upcoming_steps"] if r.get("can_start")}
    following = next((key for key in order if key in ready), None)
    if following is None:
        return response
    return _call(session, cooking, {"type": "task_started", "task_id": following})


def start(session):
    cooking = session["_cooking"]
    demand(session["state"] == "ready" and cooking["state"] is None)
    response = _start_next(session, _call(session, cooking))
    session["state"] = "cooking"
    _sync(session, response)
    return session


def complete(session, body):
    cooking = session["_cooking"]
    demand(session["state"] == "cooking" and session["hold"] == "none")
    progress = next((t for t in cooking["state"]["tasks"] if t["task_id"] == body.task_id), None)
    demand(progress is not None and progress["state"] == "active")
    for check in [c for c in progress["checks"] if c["check_status"] == "PENDING_CONFIRMATION"]:
        payload = {"check_id": check["check_id"], "user_confirmed": True}
        if check["check_type"] == "SAFETY_REQUIRED":
            if check["code"] == "CORE_MEASUREMENT_REQUIRED":
                demand(body.measurement is not None, "SAFETY_MEASUREMENT_REQUIRED",
                       "식품용 온도계로 잰 중심온도와 유지 시간을 입력해 주세요.", 422)
                payload["measurement"] = body.measurement.model_dump()
            else:
                demand(body.safety_confirmed, "SAFETY_CONFIRMATION_REQUIRED",
                       "안전 확인 항목을 직접 확인했다고 선택해 주세요: " + check["instruction"], 422)
        elif check["check_type"] == "OPTIONAL_VISION":
            continue
        _call(session, cooking, {"type": "check_confirmed", "task_id": body.task_id, "payload": payload})
    response = _call(session, cooking, {"type": "task_completed", "task_id": body.task_id,
                                        "payload": {"user_confirmed": True}})
    _sync(session, _start_next(session, response))
    return session


def timer_elapsed(session, body):
    """The app's step timer reached the plan estimate: tell the Agent (it records it and adds a reminder notice)."""
    cooking = session["_cooking"]
    demand(session["state"] == "cooking")
    progress = next((t for t in cooking["state"]["tasks"] if t["task_id"] == body.task_id), None)
    demand(progress is not None and progress["state"] == "active")
    if progress.get("timer_notified"):
        return session
    _sync(session, _call(session, cooking, {"type": "timer_elapsed", "task_id": body.task_id}))
    return session


def finished(session):
    state = (session.get("_cooking") or {}).get("state")
    return bool(state) and state["session_status"] == "finished"
