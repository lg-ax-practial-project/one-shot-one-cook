"""Finite event-driven LangGraph. One stream run, no checkpoint/state owner."""
from time import perf_counter
from langgraph.graph import StateGraph,START,END
from . import nodes
from .state import CookingGraphState
from .validator import CookingRejected


def build_graph():
    graph=StateGraph(CookingGraphState)
    reducers=['apply_step_event','apply_approval_event','apply_progress_event','check_placeholder','abort_session']
    functions={'load_context':nodes.load_context,'validate_plan':nodes.plan_validation,
        'validate_event':nodes.event_validation,'initialize':nodes.initialize,'compute_actions':nodes.compute_actions,
        'validate_proposal':nodes.proposal_validation,'build_response':nodes.build_response,'reject_request':nodes.reject_request,
        **{name:nodes.apply_event for name in reducers}}
    def measured(name,function):
        def call(state):
            started=perf_counter()
            try:update=function(state)
            except CookingRejected as exc:update={'rejected':True,'code':exc.code}
            update['trace']=state.get('trace',[])+[{'node':name,'elapsed_ms':round((perf_counter()-started)*1000,3),
                'changed_fields':sorted(update),'external_api_calls':0}]
            return update
        return call
    for name,function in functions.items():graph.add_node(name,measured(name,function))
    graph.add_edge(START,'load_context');graph.add_edge('load_context','validate_plan')
    graph.add_conditional_edges('validate_plan',lambda s:'reject_request' if s.get('rejected') else 'validate_event')
    def route(state):
        if state.get('rejected') or state.get('duplicate'):return 'reject_request'
        if state['old_state'] is None:return 'initialize'
        kind=state['request'].event.type
        if kind in {'appliance_approved','appliance_rejected'}:return 'apply_approval_event'
        if kind in {'appliance_status','timer_elapsed','appliance_started'}:return 'apply_progress_event'
        if kind.startswith('check_'):return 'check_placeholder'
        if kind=='abort':return 'abort_session'
        return 'apply_step_event'
    graph.add_conditional_edges('validate_event',route)
    for name in ['initialize',*reducers]:
        graph.add_conditional_edges(name,lambda s:'reject_request' if s.get('rejected') else 'compute_actions')
    graph.add_edge('compute_actions','validate_proposal')
    graph.add_conditional_edges('validate_proposal',lambda s:'reject_request' if s.get('rejected') else 'build_response')
    graph.add_edge('build_response',END);graph.add_edge('reject_request',END)
    return graph.compile()


def execute(request,now,*,allow_test_fixture=False,trusted_appliance_event=False):
    state={'request':request,'now':now,'allow_test_fixture':allow_test_fixture,
           'trusted_appliance_event':trusted_appliance_event,'trace':[]}
    for update in build_graph().stream(state,stream_mode='updates'):
        for fields in update.values():state.update(fields)
    response=state['response'];response.execution_trace=state['trace']
    return response
