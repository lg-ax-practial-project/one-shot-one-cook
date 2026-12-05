"""Check metadata and the separate extension record policy.

Extension policy (contract §6): an extension is recorded next to the task, never written back to the plan.
Planned duration, timeline, stage start times and the safety minimum stay unchanged. Extra time only
lengthens cooking; completion is still checked against the original server-clock safety minimum.
"""
from uuid import uuid5,NAMESPACE_URL
from .schemas import TaskCheck


def required_check(state,task,policy):
    if policy.confirmation=='NONE':return
    if any(c.check_type==policy.confirmation for c in task.checks):return
    identity=str(uuid5(NAMESPACE_URL,f'{state.session_id}:{task.task_id}:required:{policy.confirmation_code}'))
    task.checks.append(TaskCheck(check_id=identity,task_id=task.task_id,task_revision=task.task_revision,
        check_type=policy.confirmation,check_status='PENDING_CONFIRMATION',code=policy.confirmation_code,
        instruction=policy.confirmation_instruction))


def extension_summary(task_progress):
    """Total user-confirmed extra seconds, for display only. Never used to relax min_elapsed_sec."""
    return sum(e.confirmed_extra_sec or 0 for e in task_progress.extensions if e.status=='CONFIRMED')
