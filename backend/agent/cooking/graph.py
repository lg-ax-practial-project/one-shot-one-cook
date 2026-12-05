"""Finite event-driven LangGraph. One stream run, no checkpoint/state owner."""
from time import perf_counter
from langgraph.graph import StateGraph,START,END
from . import nodes
from .state import CookingGraphState
from .validator import CookingRejected

CHECK_NODES=['check_context','resolve_image','observe_image','decide_check','apply_check','apply_supplied_result','check_placeholder']


def build_graph():
    graph=StateGraph(CookingGraphState)
    reducers=['apply_step_event','apply_approval_event','apply_progress_event','apply_check_answer','abort_session']
    functions={'load_context':nodes.load_context,'validate_plan':nodes.plan_validation,
        'validate_event':nodes.event_validation,'initialize':nodes.initialize,'compute_actions':nodes.compute_actions,
        'validate_proposal':nodes.proposal_validation,'build_response':nodes.build_response,'reject_request':nodes.reject_request,
        **{name:nodes.apply_event for name in reducers},**{name:getattr(nodes,name) for name in CHECK_NODES}}
    def measured(name,function):
        def call(state):
            started=perf_counter()
            try:update=function(state)
            except CookingRejected as exc:
                calls=getattr(exc,'external_calls',0)
                update={'rejected':True,'code':exc.code,'retryable':getattr(exc,'retryable',False),'node_calls':calls,
                        'external_calls':state.get('external_calls',0)+calls if name!='observe_image' else calls}
            node_calls=update.pop('node_calls',0)
            update['trace']=state.get('trace',[])+[{'node':name,'elapsed_ms':round((perf_counter()-started)*1000,3),
                'changed_fields':sorted(update),'external_api_calls':node_calls}]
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
        if kind=='check_requested':return 'check_context'
        if kind.startswith('check_'):return 'apply_check_answer'
        if kind=='abort':return 'abort_session'
        return 'apply_step_event'
    graph.add_conditional_edges('validate_event',route)
    def ok(target):return lambda s:'reject_request' if s.get('rejected') else target(s) if callable(target) else target
    # REQUEST_CHECK: task id/revision → Image Resolver/preprocess → structured observation → rules → proposal.
    graph.add_conditional_edges('check_context',ok(lambda s:'check_placeholder' if not s['check']['available']
        else 'apply_supplied_result' if s['check']['supplied'] is not None else 'resolve_image'))
    graph.add_conditional_edges('resolve_image',ok('observe_image'))
    graph.add_conditional_edges('observe_image',ok('decide_check'))
    graph.add_conditional_edges('decide_check',ok('apply_check'))
    for name in ['initialize',*reducers,'apply_check','apply_supplied_result','check_placeholder']:
        graph.add_conditional_edges(name,ok('compute_actions'))
    graph.add_edge('compute_actions','validate_proposal')
    graph.add_conditional_edges('validate_proposal',ok('build_response'))
    graph.add_edge('build_response',END);graph.add_edge('reject_request',END)
    return graph.compile()


_GRAPH=None


def execute(request,now,*,allow_test_fixture=False,trusted_appliance_event=False,services=None):
    global _GRAPH
    _GRAPH=_GRAPH or build_graph()
    state={'request':request,'now':now,'allow_test_fixture':allow_test_fixture,'services':services,
           'trusted_appliance_event':trusted_appliance_event,'trace':[]}
    for update in _GRAPH.stream(state,stream_mode='updates'):
        for fields in update.values():state.update(fields)
    response=state['response'];response.execution_trace=state['trace']
    return response
