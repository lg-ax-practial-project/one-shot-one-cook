"""Explicit LangGraph nodes and conditional edges, executed exactly once per request."""
from copy import deepcopy
from functools import wraps
from time import perf_counter

from langgraph.graph import END, START, StateGraph

from . import nodes
from .repository import FixtureRecipeRepository, LiveRecipeRepository
from .state import PlanningState
from .enrichment import gather_evidence, gaps, needs_evidence, route_recipes, structure_recipe
from .autogen import generate


def build_graph(repository, appliance_provider=None, runtime=None):
    def timed(name, function):
        @wraps(function)
        def execute(state):
            started = perf_counter()
            update = function(state)
            # Only state field names/counts, never request values, secrets or raw
            # exception text. Node time covers actual node work, not inter-yield UI time.
            event = {"node": name, "elapsed_ms": round((perf_counter() - started) * 1000, 3),
                     "changed_fields": sorted(update),
                     "counts": {k: len(v) for k, v in update.items() if isinstance(v, list)}}
            if name == "load_context":
                event["branch"] = "resolve_recipes" if update["input_valid"] else "blocked"
            if name == "resolve_recipes":
                event["branch"] = route_recipes({**state, **update}, runtime)
            if runtime is not None:
                event["api_calls"] = {key: runtime.counts[key] for key in ["llm_calls", "search_calls", "extract_calls"]}
            update["trace"] = state.get("trace", []) + [event]
            return update
        return execute

    graph = StateGraph(PlanningState)
    functions = {
        "load_context": nodes.load_context,
        "resolve_recipes": lambda s: nodes.resolve_recipes(s, repository),
        "customize_recipes": nodes.customize_recipes,
        "prepare_tools": nodes.prepare_tools,
        "adapt_appliances": lambda s: nodes.adapt_appliances(s, appliance_provider),
        "build_cooking_plan": nodes.build_cooking_plan,
        "validate_plan": nodes.validate_plan, "limited": nodes.limited, "blocked": nodes.blocked,
        "structure_recipe": lambda s: structure_recipe(s, runtime),
        "gather_evidence": lambda s: gather_evidence(s, runtime),
        "generate_plan": lambda s: generate(s, runtime),
    }
    for name, function in functions.items():
        graph.add_node(name, timed(name, function))
    graph.add_edge(START, "load_context")
    graph.add_conditional_edges("load_context", lambda s: "resolve_recipes" if s["input_valid"] else "blocked",
                               {"resolve_recipes": "resolve_recipes", "blocked": "blocked"})
    graph.add_conditional_edges("resolve_recipes", lambda s: route_recipes(s, runtime),
                               {key: key for key in ["customize_recipes", "limited", "structure_recipe", "generate_plan"]})
    graph.add_edge('generate_plan', 'validate_plan')
    graph.add_conditional_edges("structure_recipe", lambda s: "customize_recipes" if s["extraction_usable"] else "limited",
                               {"customize_recipes": "customize_recipes", "limited": "limited"})
    path = ["customize_recipes", "prepare_tools", "adapt_appliances"]
    for left, right in zip(path, path[1:]):
        graph.add_edge(left, right)
    graph.add_conditional_edges("adapt_appliances", lambda s: "gather_evidence" if needs_evidence(s, runtime) else "build_cooking_plan",
                               {"gather_evidence": "gather_evidence", "build_cooking_plan": "build_cooking_plan"})
    graph.add_edge("gather_evidence", "build_cooking_plan")
    graph.add_edge("build_cooking_plan", "validate_plan")
    graph.add_edge("limited", "validate_plan")
    graph.add_edge("blocked", "validate_plan")
    graph.add_edge("validate_plan", END)
    return graph.compile()


def run_planning(request, *, data_mode="live", repository=None, capacities=None, appliance_provider=None, runtime=None):
    if data_mode not in {"live", "fixture"}:
        raise ValueError("data_mode must be live or fixture")
    if runtime is None and request.get('auto_generate'):
        from .autogen import automatic_runtime
        runtime = automatic_runtime()
    repository = repository or (FixtureRecipeRepository() if data_mode == "fixture" else LiveRecipeRepository())
    if repository.data_mode != data_mode:
        raise ValueError("repository and data_mode disagree")
    graph = build_graph(repository, appliance_provider, runtime)
    state = {"request": deepcopy(request), "data_mode": data_mode, "capacities": deepcopy(capacities or {}),
             "trace": [], "validation_issues": []}
    # Single execution supplies both the trace and final state. Never invoke again.
    for update in graph.stream(state, stream_mode="updates"):
        for fields in update.values():
            state.update(fields)
    result = state["result"]
    result.missing_fields = state.get("missing_fields", []) or gaps(state)
    result.api_usage = runtime.stats() if runtime is not None else {"llm_calls": 0, "search_calls": 0, "extract_calls": 0}
    return result, state["trace"]
