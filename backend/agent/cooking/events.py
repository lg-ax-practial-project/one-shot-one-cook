"""Snapshot/event validation shared by Graph and explicit development Mock."""
from .validator import validate_state,validate_event,CookingRejected,fingerprint


def validate_snapshot_event(request,policies,now):
    validate_state(request,policies,now)
    if request.receipt:
        receipt=request.receipt;event=request.event
        if receipt.event_id!=event.event_id or receipt.session_id!=request.session_id or receipt.event_hash!=fingerprint(event):
            raise CookingRejected('EVENT_ID_CONFLICT')
        if receipt.applied_plan_version>request.state.plan_version:raise CookingRejected('RECEIPT_STATE_MISMATCH')
        return True
    validate_event(request)
    return False
