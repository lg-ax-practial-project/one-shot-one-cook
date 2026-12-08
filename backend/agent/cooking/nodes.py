from . import engine,check_flow
from .events import validate_snapshot_event
from .validator import validate_plan,validate_proposal


def load_context(state):
    return {'old_state':getattr(state['request'],'state',None),'commands':[],'notices':[],
            'rejected':False,'duplicate':False,'check_result':None,'external_calls':0,
            'services':state.get('services') or check_flow.CheckServices()}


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


def finish(state,result):
    proposed,commands,code,notices=result
    proposed.plan_version=state['old_state'].plan_version+1
    return {'proposed_state':proposed,'commands':commands,'code':code,'notices':notices}


def check_context(state):
    request=state['request']
    if request.state.session_status!='cooking':raise engine.CookingRejected('SESSION_NOT_COOKING')
    return {'check':check_flow.prepare(request,state['policies'],state['now'],state['services'])}


def check_placeholder(state):
    return finish(state,check_flow.unavailable(state['request'],state['now']))


def apply_supplied_result(state):
    result=check_flow.validate_supplied(state['request'],state['check'])
    return {**finish(state,check_flow.apply(state['request'],state['now'],result)),'check_result':result}


def resolve_image(state):
    return {'image':check_flow.load_image(state['check'],state['services'])}


def observe_image(state):
    try:observation,stats=check_flow.observe(state['check'],state['image'],state['services'])
    except engine.CookingRejected as exc:
        exc.external_calls=getattr(exc,'external_calls',0);raise
    return {'observation':observation,'provider_stats':stats,'external_calls':stats.calls,'node_calls':stats.calls}


def decide_check(state):
    result=check_flow.decide(state['request'],state['check'],state['image'],state['observation'],state['provider_stats'])
    return {'check_result':result}


def apply_check(state):
    result=state['check_result']
    update=finish(state,check_flow.apply(state['request'],state['now'],result))
    if isinstance(result,check_flow.GenericPhotoGuidance):
        update['check_result']=None
    return update


def compute_actions(state):
    return {'view':engine.compute_actions(state['request'],state['proposed_state'],state['policies'],state['now'])}


def proposal_validation(state):
    proposed=validate_proposal(state['request'],state['proposed_state'],state['policies'],state['now'],state['commands'])
    return {'proposed_state':proposed}


def build_response(state):
    return {'response':engine.build_response(state['request'],state['old_state'],state['proposed_state'],
        state['policies'],state['now'],state['commands'],state['code'],state['notices'],'graph',
        state.get('check_result'),state.get('external_calls',0))}


def reject_request(state):
    return {'response':engine.reject_response(state['request'],state['code'],'graph','DUPLICATE' if state.get('duplicate') else 'REJECTED',
        retryable=state.get('retryable',False),external_calls=state.get('external_calls',0))}
