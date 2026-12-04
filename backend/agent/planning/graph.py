"""Explicit LangGraph nodes and conditional edges, executed exactly once per request."""
from copy import deepcopy
from functools import wraps
from time import perf_counter

from langgraph.graph import END, START, StateGraph

from . import nodes
from .repository import FixtureRecipeRepository, LiveRecipeRepository
from .state import PlanningState


def build_graph(repository, appliance_provider=None):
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
                event["branch"] = "customize_recipes" if update["curated_complete"] else "limited"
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
    }
    for name, function in functions.items():
        graph.add_node(name, timed(name, function))
    graph.add_edge(START, "load_context")
    graph.add_conditional_edges("load_context", lambda s: "resolve_recipes" if s["input_valid"] else "blocked",
                               {"resolve_recipes": "resolve_recipes", "blocked": "blocked"})
    graph.add_conditional_edges("resolve_recipes", lambda s: "customize_recipes" if s["curated_complete"] else "limited",
                               {"customize_recipes": "customize_recipes", "limited": "limited"})
    path = ["customize_recipes", "prepare_tools", "adapt_appliances", "build_cooking_plan", "validate_plan"]
    for left, right in zip(path, path[1:]):
        graph.add_edge(left, right)
    graph.add_edge("limited", "validate_plan")
    graph.add_edge("blocked", "validate_plan")
    graph.add_edge("validate_plan", END)
    return graph.compile()


def run_planning(request, *, data_mode="live", repository=None, capacities=None, appliance_provider=None):
    if data_mode not in {"live", "fixture"}:
        raise ValueError("data_mode must be live or fixture")
    repository = repository or (FixtureRecipeRepository() if data_mode == "fixture" else LiveRecipeRepository())
    if repository.data_mode != data_mode:
        raise ValueError("repository and data_mode disagree")
    graph = build_graph(repository, appliance_provider)
    state = {"request": deepcopy(request), "data_mode": data_mode, "capacities": deepcopy(capacities or {}),
             "trace": [], "validation_issues": []}
    # Single execution supplies both the trace and final state. Never invoke again.
    for update in graph.stream(state, stream_mode="updates"):
        for fields in update.values():
            state.update(fields)
    return state["result"], state["trace"]
