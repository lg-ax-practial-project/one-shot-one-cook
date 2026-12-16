"""Execution assessment (planning-assessment/v1, TASK-2).

The legacy plan_status (READY/LIMITED/BLOCKED) is kept unchanged for compatibility. This assessment
separates its three meanings: how complete generation was, whether cooking may start from the Agent's
point of view, and which tasks are constrained. It never upgrades plan_status: Cooking still accepts
READY only, so an Agent-side "allowed" that the legacy status does not allow is reported as an
integration gap, not hidden.
"""

BLOCKING_LIMITATIONS = {"AUTOGEN_UNAVAILABLE", "AUTOGEN_SOURCE_VALIDATION", "AUTOGEN_RECIPE_SET", "REPLAY_MISS",
                        "LLM_TIMEOUT_OR_CONNECTION", "LLM_PROVIDER_TIMEOUT", "LLM_SERVER_ERROR", "LLM_BUDGET_EXHAUSTED",
                        # Phase 2: a source-only preview after a failed first call is never startable (G16).
                        "SOURCE_ONLY_PREVIEW"}


def tier(issue):
    if issue.severity in {"error", "system"} or issue.code in BLOCKING_LIMITATIONS or issue.code.startswith("AUTOGEN_"):
        return "blocking"
    return "conditional"


def assess(plan_status, issues, tasks, analysis):
    analysis = analysis or {}
    tiers = {"blocking": [], "conditional": [], "info": []}
    for issue in issues:
        tiers[tier(issue)].append({"code": issue.code, "location": issue.location, "source": "validation_issue"})
    for note in analysis.get("notices", []):
        tiers["conditional" if note.get("kind") == "CONDITIONAL" else "info"].append(
            {"code": note["code"], "location": note.get("location"), "source": "notice"})

    details = analysis.get("tasks", {})
    task_status = {}
    for task in tasks:
        detail = details.get(task.task_id, {})
        if detail.get("restriction"):
            task_status[task.task_id] = {"status": "RESTRICTED",
                                         "reasons": (detail.get("recovery") or {}).get("codes", ["DEPENDS_ON_RESTRICTED"])}
        elif detail.get("recovery"):
            task_status[task.task_id] = {"status": "CONDITIONAL", "reasons": detail["recovery"]["codes"]}
        else:
            task_status[task.task_id] = {"status": "OK", "reasons": []}

    recovery = analysis.get("generation_recovery", {})
    if not tasks:
        generation = "FAILED"
    elif any(log.get("source_only") for log in recovery.values()):
        generation = "SOURCE_ONLY_PREVIEW"
    elif any(log.get("marks") for log in recovery.values()):
        generation = "RECOVERED_WITH_SOURCE_FALLBACK"
    elif any(log.get("code_fixes") or log.get("repair") == "APPLIED" for log in recovery.values()):
        generation = "RECOVERED"
    else:
        generation = "COMPLETE"

    restricted = [tid for tid, s in task_status.items() if s["status"] == "RESTRICTED"]
    if not tasks or tiers["blocking"]:
        agent_start = "NOT_ALLOWED"
    elif restricted:
        agent_start = "ALLOWED_UNTIL_RESTRICTION"
    elif tiers["conditional"]:
        agent_start = "ALLOWED_WITH_CONDITIONS"
    else:
        agent_start = "ALLOWED"
    first_restricted = next((t.task_id for t in tasks if t.task_id in restricted), None)
    legacy_start = plan_status == "READY"
    return {
        "schema_version": "planning-assessment/v1",
        "legacy_plan_status": plan_status,
        "generation": {"status": generation,
                       "code_fixes": sum(len(log.get("code_fixes", [])) for log in recovery.values()),
                       "repair": {rid: log.get("repair") for rid, log in recovery.items()},
                       "fallback_tasks": sorted(tid for tid, s in task_status.items() if s["status"] == "CONDITIONAL")},
        "start": {"agent": agent_start, "cooking_contract_allows": legacy_start,
                  "runnable_until": first_restricted,
                  "integration_gap": agent_start != "NOT_ALLOWED" and not legacy_start},
        "tasks": task_status,
        "tiers": tiers,
    }
