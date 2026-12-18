"""App-facing menu plan preview: menu name -> DB or external recipe -> Agent Planning summary.

The Backend C0 session contract cannot carry plan status, task DAG or sources, so this preview is
read-only: ``executable`` is always False and nothing here creates a cooking session or device
command. DB recipes keep their real id/version; external recipes stay unreviewed snapshots.
"""
from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 'menu-plan-preview/v1'


class MenuPlanRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    menu: str = Field(min_length=1, max_length=60)
    servings: int = Field(default=2, ge=1, le=4)
    allow_external: bool = True


def _task(task):
    return {k: task.get(k) for k in ('task_id', 'recipe_id', 'label', 'instruction', 'task_type',
                                     'depends_on', 'duration_sec')}


def summarize(menu, servings, out):
    source = out.get('menu_source') or {}
    planning = out.get('planning') or {}
    plan = planning.get('plan') or {}
    external = (out.get('planning_source') or {}).get('source') or {} if source.get('origin') == 'external' else {}
    return {
        'schema_version': SCHEMA_VERSION, 'menu': menu, 'servings': servings,
        'origin': source.get('origin'), 'source_status': source.get('status'),
        'recipe_id': source.get('recipe_id'), 'recipe_version': source.get('recipe_version'),
        'title': source.get('title'), 'source_issues': list(source.get('issues') or []),
        # P0 TASK 2: NO_SEARCH_RESULTS / NO_MATCHING_RESULTS / API_FAILED / EXTRACT_FAILED / VERIFICATION_REJECTED
        'source_failure': source.get('failure_kind'),
        'db_partial_titles': list(source.get('db_partial_titles') or []),
        'external_source': {'url': external.get('url'), 'page_title': external.get('page_title'),
                            'retrieved_at': external.get('retrieved_at'), 'human_reviewed': False} if external else None,
        'plan_status': planning.get('plan_status'),
        'executable': False,  # preview only until the Backend supports the planning-3.0 session contract
        'tasks': [_task(t) for t in plan.get('cooking_tasks', [])],
        # Original steps of the resolved source, shown as reference when Planning produced no tasks.
        'source_steps': [s.get('instruction') for s in (out.get('planning_source') or {}).get('steps', [])
                         if isinstance(s, dict) and isinstance(s.get('instruction'), str)][:40],
        'tools': [t.get('name') for t in plan.get('required_tools', []) if t.get('name')],
        'ingredients': [{'name': i.get('name'), 'amount': i.get('display_text') or i.get('display') or i.get('amount_text'),
                         'reference_only': not i.get('calculable', False)} for i in plan.get('ingredients', [])],
        'issues': [{k: i.get(k) for k in ('code', 'reason', 'severity')} for i in plan.get('validation_issues', [])],
        'api_usage': {k: (plan.get('api_usage') or {}).get(k) for k in ('llm_calls', 'search_calls', 'extract_calls', 'elapsed_sec')},
    }


def menu_plan_preview(data, *, repository=None, external_runtime=None, planning_runtime=None, now=None):
    from .menu_plan import plan_menu
    request = MenuPlanRequest.model_validate(data)
    out = plan_menu(request.menu, request.servings, repository=repository, external_runtime=external_runtime,
                    planning_runtime=planning_runtime, allow_external=request.allow_external, now=now)
    return summarize(request.menu, request.servings, out)
