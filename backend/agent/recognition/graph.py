from time import perf_counter
from langgraph.graph import StateGraph,START,END
from pydantic import ValidationError
from agent.planning.repository import CatalogUnavailable
from . import nodes
from . import recommendation_nodes
from . import recommendation_review
from .errors import RecognitionPermanentError,RecognitionTemporaryError
from .retrieval import CatalogRepository
from .runtime import recognition_runtime
from .state import RecognitionState


def build_graph(repository, resolver=None, provider=None, runtime=None):
    graph=StateGraph(RecognitionState)
    functions={
        'validate_input':nodes.validate_input,
        'inspect_text':lambda s:nodes.inspect_text(s,repository,runtime),
        'exact_lookup':lambda s:nodes.exact_lookup(s,repository),
        'retrieve_candidates':lambda s:nodes.retrieve_candidates(s,repository,runtime),
        'inspect_image':lambda s:nodes.inspect_image(s,resolver,provider,runtime),
        'validate_vision':nodes.validate_vision,
        'validate_candidates':lambda s:nodes.candidate_validation(s,repository),
        'finalize':lambda s:nodes.finalize(s,runtime),
        'recommendation_prepare':recommendation_nodes.prepare,
        'recommendation_retrieve':lambda s:recommendation_nodes.retrieve(s,repository,runtime),
        'recommendation_rank':recommendation_nodes.rank,
        'recommendation_review':lambda s:recommendation_review.review(s,runtime),
        'recommendation_finalize':lambda s:recommendation_nodes.finalize(s,runtime,repository),
    }
    def timed(name,fn):
        def call(state):
            started=perf_counter();update=fn(state)
            update['trace']=state.get('trace',[])+[{'node':name,'elapsed_ms':round((perf_counter()-started)*1000,3),
                'api_calls':{k:runtime.counts[k] for k in ['vision_calls','llm_calls','embedding_calls']}}]
            return update
        return call
    for name,fn in functions.items():graph.add_node(name,timed(name,fn))
    graph.add_edge(START,'validate_input')
    graph.add_conditional_edges('validate_input',lambda s:{'MENU_ID':'exact_lookup','TEXT':'inspect_text','IMAGE':'inspect_image','INGREDIENTS':'recommendation_prepare','RECOMMEND':'recommendation_prepare'}[s['route']])
    graph.add_conditional_edges('inspect_text',lambda s:s['route'])
    graph.add_conditional_edges('exact_lookup',lambda s:s['route'])
    graph.add_edge('inspect_image','validate_vision');graph.add_edge('validate_vision','finalize')
    graph.add_edge('retrieve_candidates','validate_candidates');graph.add_edge('validate_candidates','finalize')
    graph.add_edge('finalize',END)
    graph.add_conditional_edges('recommendation_prepare',lambda s:s['route'])
    graph.add_edge('recommendation_retrieve','recommendation_rank')
    graph.add_edge('recommendation_rank','recommendation_review')
    graph.add_edge('recommendation_review','recommendation_finalize')
    graph.add_edge('recommendation_finalize',END)
    return graph.compile()


def recognize_menu(data,*,repository=None,resolver=None,provider=None,runtime=None,compatibility=False):
    return recognize_menu_state(data,repository=repository,resolver=resolver,provider=provider,runtime=runtime,
                                compatibility=compatibility)[0]


def recognize_menu_state(data,*,repository=None,resolver=None,provider=None,runtime=None,compatibility=False):
    """Same run as recognize_menu, also returning the final graph state (query, method, title rows) for the
    Agent's menu-source step. The menu-recognition/v1 output itself is unchanged."""
    runtime=runtime or recognition_runtime()
    repository=repository or CatalogRepository()
    state={'input':data,'trace':[],'compatibility':compatibility}
    try:
        for update in build_graph(repository,resolver,provider,runtime).stream(state,stream_mode='updates'):
            for fields in update.values():state.update(fields)
    except ValidationError:
        raise RecognitionPermanentError('INVALID_INPUT') from None
    except CatalogUnavailable:
        raise RecognitionTemporaryError('CATALOG_UNAVAILABLE') from None
    result=state['output'];result['execution_trace']=state['trace'];result['statistics'].update(runtime.stats())
    return result,state
