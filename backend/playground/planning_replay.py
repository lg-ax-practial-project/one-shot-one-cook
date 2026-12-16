"""Planning without paid calls: the current Planning graph runs on saved evaluation recipes and replays recorded
LLM answers (`agent.planning.evaluation`). The graph, rules and validators are the real ones; only the model
answer is read from a recording.

- The request is the Backend's auto_generate request (`detailed_planning.run`): guide_mode=detailed,
  auto_generate=True, the same LLM/time budget and the selected user's appliances mapped to `catalog:<model>`.
- Recipes come from the evaluation snapshot (`agent/planning/evaluation/data/recipes`), not from the catalog DB.
  A recipe there is not evidence that the same recipe is registered in the service DB.
- The existing recordings match only loosely (same recipe set and call kind, prompt changed since recording).
  Every run reports exact / loose / miss. Loose results are for debugging, not a verified baseline.
- A missing recording is reported as a miss; the graph handles it like a failed model answer (REPLAY_MISS
  issue, non-READY preview). Nothing falls back to a live model call.
"""
import json
import os
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / 'agent/planning/evaluation/data'
RECORDINGS = DATA / 'recordings/final-20261211.jsonl'


def recipes():
    """Evaluation snapshot recipes: id -> title (local files; exported read-only from the catalog on 2026-12-10)."""
    out = {}
    for path in sorted((DATA / 'recipes').glob('*.json')):
        recipe = json.loads(path.read_text(encoding='utf-8'))['recipe']
        out[recipe['recipe_id']] = recipe.get('title') or recipe['recipe_id']
    return out


def recorded_recipe_ids(path=RECORDINGS):
    """Recipes that have at least one completed recording (others will end in REPLAY_MISS)."""
    found = set()
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if line.strip():
            record = json.loads(line)
            if record.get('status') == 'completed':
                found.update(x for x in record['loose_key'].split(':', 1)[1].split(',') if x)
    return found


def request_for(recipe_id, servings, user, preferences=None, base_servings=None, induction_levels=None, tool_capacities=None):
    """The Backend auto_generate request, validated with the Backend contract model."""
    from app.schemas.contracts import SessionCreateRequest
    body = SessionCreateRequest.model_validate({
        'recipe_ids': [recipe_id], 'servings': servings,
        'preferences': {recipe_id: preferences} if preferences else {},
        'appliance_ids': [a['appliance_id'] for a in user['appliances']],
        'guide_mode': 'detailed', 'auto_generate': True,
        'base_servings': {recipe_id: base_servings} if base_servings else None})
    agent_input = body.model_dump()
    if agent_input.get('base_servings') is None:
        agent_input.pop('base_servings', None)
    # detailed_planning.run: registered appliance -> catalog:<model_code> for generated guidance.
    agent_input['appliance_ids'] = list(user['planning_appliance_ids'])
    # STEP 6 item (not sent by Backend yet): Backend-verified ownership and the user's induction level choices.
    # The Playground adds them the way STEP 6 will, so approval-gated Mock settings can be tested here.
    registered = {'catalog:' + a['model_code']: a['appliance_id'] for a in user['appliances']}
    if registered:
        agent_input['context'] = {'registered_appliances': registered,
                                  **({'induction_levels': dict(induction_levels)} if induction_levels else {})}
    if tool_capacities:
        # Hotfix v4: container counts the user confirmed on the plan screen (answer to the plan's resource question).
        agent_input.setdefault('context', {})['tool_capacities'] = dict(tool_capacities)
    return agent_input


def recording_files():
    """Saved recordings, newest first. STEP 5 live recordings match the current prompt exactly."""
    return sorted((DATA / 'recordings').glob('*.jsonl'), key=lambda p: p.name, reverse=True)


def run(recipe_id, servings, user, *, preferences=None, base_servings=None, induction_levels=None, recordings=RECORDINGS, allow_loose=True,
        tool_capacities=None):
    """Returns {'output', 'start', 'replay', 'request', 'usage'}; graph errors are raised as they are.
    allow_loose=False is the exact replay mode: a request with no exact recording ends in REPLAY_MISS."""
    from agent.planning.evaluation.recorder import ReplayProvider
    from agent.planning.evaluation.runner import backend_limits, cooking_dry_run
    from agent.planning.evaluation.snapshot import SnapshotRepository
    from agent.planning.graph import run_planning
    from agent.planning.runtime import RequestRuntime
    from agent.planning.schemas import DetailedPlanningOutput

    request = request_for(recipe_id, servings, user, preferences, base_servings, induction_levels, tool_capacities)
    provider = ReplayProvider([recordings], os.getenv('PLANNING_LLM_MODEL', 'replay'), allow_loose=allow_loose)
    runtime = RequestRuntime(llm=provider, limits=backend_limits())
    plan, trace = run_planning(request, data_mode='live', repository=SnapshotRepository(), runtime=runtime)
    output = DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[],
                                    execution_trace=trace).model_dump(mode='json')
    matches = [e['match'] for e in provider.events]
    return {'output': output, 'start': cooking_dry_run(output), 'request': request,
            'mode': 'loose' if allow_loose else 'exact', 'source': 'EVALUATION_SNAPSHOT',
            'replay': {'recordings': Path(recordings).name, 'model': provider.model, 'events': provider.events,
                       'exact': matches.count('exact'), 'loose': matches.count('loose'), 'miss': matches.count('miss')},
            'usage': {k: v for k, v in runtime.stats().items() if k != 'events'}}


def search_catalog(query):
    """User mode: read-only title search in the recipe catalog DB (no model call). Raises CatalogUnavailable."""
    from agent.planning.repository import LiveRecipeRepository
    return [dict(row) for row in LiveRecipeRepository().list_recipes(query.strip())]


def run_live(recipe_id, servings, user, *, preferences=None, base_servings=None, induction_levels=None, tool_capacities=None):
    """User mode: the real Planning graph on the catalog DB recipe with the real model, under the Backend
    detailed-planning budget. Called only from a button. Never falls back to a recording."""
    from agent.planning.evaluation.runner import backend_limits, cooking_dry_run
    from agent.planning.graph import run_planning
    from agent.planning.llm.provider import OpenAIProvider
    from agent.planning.repository import LiveRecipeRepository
    from agent.planning.runtime import RequestRuntime
    from agent.planning.schemas import DetailedPlanningOutput

    request = request_for(recipe_id, servings, user, preferences, base_servings, induction_levels, tool_capacities)
    provider = OpenAIProvider()
    runtime = RequestRuntime(llm=provider, limits=backend_limits())
    plan, trace = run_planning(request, data_mode='live', repository=LiveRecipeRepository(), runtime=runtime)
    output = DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[],
                                    execution_trace=trace).model_dump(mode='json')
    stats = {k: v for k, v in runtime.stats().items() if k != 'events'}
    return {'output': output, 'start': cooking_dry_run(output), 'request': request, 'mode': 'user',
            'source': 'CATALOG_DB', 'replay': None, 'model': getattr(provider, 'model', None), 'usage': stats}
