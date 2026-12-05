from . import engine
from .events import validate_snapshot_event
from .validator import validate_plan,validate_proposal


def load_context(state):
    return {'old_state':getattr(state['request'],'state',None),'commands':[],'notices':[],
            'rejected':False,'duplicate':False}


def plan_validation(state):
    return {'policies':validate_plan(state['request'],state['allow_test_fixture'])}


def event_validation(state):
    if state['old_state'] is None:return {}
    duplicate=validate_snapshot_event(state['request'],state['policies'],state['now'])
    return {'duplicate':duplicate,'code':'DUPLICATE_EVENT'} if duplicate else {}


def initialize(state):
    proposed,commands,code,notices=engine.initialize(state['request'],state['policies'],state['now'])
    return {'proposed_state':proposed,'commands':commands,'code':code,'notices':notices}


def apply_event(state):
    proposed,commands,code,notices=engine.apply_event(state['request'],state['policies'],state['now'],
        trusted_appliance_event=state['trusted_appliance_event'])
    proposed.plan_version=state['old_state'].plan_version+1
    return {'proposed_state':proposed,'commands':commands,'code':code,'notices':notices}


def compute_actions(state):
    return {'view':engine.compute_actions(state['request'],state['proposed_state'],state['policies'],state['now'])}


def proposal_validation(state):
    proposed=validate_proposal(state['request'],state['proposed_state'],state['policies'],state['now'],state['commands'])
    return {'proposed_state':proposed}


def build_response(state):
    return {'response':engine.build_response(state['request'],state['old_state'],state['proposed_state'],
        state['policies'],state['now'],state['commands'],state['code'],state['notices'],'graph')}


def reject_request(state):
    return {'response':engine.reject_response(state['request'],state['code'],'graph','DUPLICATE' if state.get('duplicate') else 'REJECTED')}
