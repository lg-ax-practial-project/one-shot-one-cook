"""Menu name -> recipe source (DB first, external fallback) -> automatic Planning.

DB recipes keep their real recipe_id/version. External recipes are used only
when no DB recipe matches the requested menu by exact title or listed alias;
they are never written to the DB and never receive a DB-looking identity.
"""
from decimal import Decimal

from agent.planning.repository import InlineRecipeRepository
from .external_recipe import SCHEMA_VERSION, find_external_recipe, planning_source_from_db
from .quality import title_order


def db_match(menu, repository, rows=None):
    """Exact title or curated alias only; partial titles (other protein etc.) are not a match."""
    rows = repository.search_titles(menu) if rows is None else rows
    return [row for row in rows if title_order(row, menu)[0] <= 1]


def resolve_menu_source(menu, *, repository=None, external_runtime=None, allow_external=False, now=None,
                        title_rows=None):
    """title_rows: the same read-only title lookup already made for this menu (Recognition), reused so
    one request does not query the catalog twice."""
    if repository is None:
        from .retrieval import CatalogRepository
        repository = CatalogRepository()
    rows = repository.search_titles(menu) if title_rows is None else title_rows
    matches = db_match(menu, repository, rows)
    if matches:
        row = matches[0]
        original = repository.get_original(row['recipe_id'])
        return {'schema_version': SCHEMA_VERSION, 'menu': menu, 'origin': 'db', 'status': 'FOUND',
                'recipe_id': row['recipe_id'], 'recipe_version': row['version'], 'title': row['title'],
                'planning_source': planning_source_from_db(original), 'repository': repository,
                'db_candidates': [{'recipe_id': x['recipe_id'], 'title': x['title'], 'recipe_version': x.get('version')}
                                  for x in matches[:3]]}
    partial = [{'recipe_id': x['recipe_id'], 'title': x['title']} for x in rows[:5]]
    if not allow_external:
        return {'schema_version': SCHEMA_VERSION, 'menu': menu, 'origin': None, 'status': 'NOT_FOUND',
                'planning_source': None, 'db_partial_titles': partial, 'issues': ['DB_NOT_REGISTERED']}
    found = find_external_recipe(menu, runtime=external_runtime, now=now)
    found.update(origin='external' if found['status'] == 'FOUND' else None, db_partial_titles=partial)
    if found['status'] == 'FOUND':
        source = found['planning_source']
        found.update(recipe_id=source['recipe_id'], recipe_version=None, title=source['title'],
                     repository=InlineRecipeRepository(source))
    return found


def plan_menu(menu, servings, *, base_servings=None, preferences=None, appliance_ids=None, repository=None,
              external_runtime=None, planning_runtime=None, allow_external=False, now=None):
    from agent.entrypoints import run_plan_detailed
    resolved = resolve_menu_source(menu, repository=repository, external_runtime=external_runtime,
                                   allow_external=allow_external, now=now)
    summary = {k: v for k, v in resolved.items() if k not in {'repository', 'planning_source'}}
    if resolved['status'] != 'FOUND':
        return {'menu_source': summary, 'planning': None}
    rid = resolved['recipe_id']
    request = {'recipe_ids': [rid], 'servings': servings, 'appliance_ids': list(appliance_ids or []), 'auto_generate': True,
               'preferences': {rid: preferences} if preferences else {},
               'base_servings': {rid: Decimal(str(base_servings))} if base_servings is not None else {}}
    # The Planning request budget (60s) starts after source resolution, not before search.
    runtime = planning_runtime() if callable(planning_runtime) else planning_runtime
    output = run_plan_detailed(request, repository=resolved['repository'], runtime=runtime)
    return {'menu_source': summary, 'planning_source': resolved['planning_source'], 'planning': output}


class SelectedSourcesRepository:
    """Routes each resolved recipe ID to the repository that resolved it (DB or external snapshot)."""
    data_mode = 'live'

    def __init__(self, routes):
        self.routes = dict(routes)

    def get_original(self, recipe_id):
        repository = self.routes.get(recipe_id)
        return repository.get_original(recipe_id) if repository is not None else None

    def get_curated(self, recipe_id):
        repository = self.routes.get(recipe_id)
        return repository.get_curated(recipe_id) if repository is not None else None


def plan_menus(menus, servings, *, base_servings=None, appliance_ids=None, capacities=None, repository=None,
               external_runtime=None, planning_runtime=None, allow_external=False, now=None):
    """Two menus cooked together: each menu resolves on its own (DB first), then one generated plan merges them."""
    from agent.entrypoints import run_plan_detailed
    if not 1 <= len(menus) <= 2 or len(set(menus)) != len(menus):
        raise ValueError('one or two distinct menus')
    base_servings = base_servings or {}
    resolved = [resolve_menu_source(menu, repository=repository, external_runtime=external_runtime,
                                    allow_external=allow_external, now=now) for menu in menus]
    summaries = [{k: v for k, v in item.items() if k not in {'repository', 'planning_source'}} for item in resolved]
    if any(item['status'] != 'FOUND' for item in resolved):
        return {'menu_sources': summaries, 'planning': None}
    ids = [item['recipe_id'] for item in resolved]
    if len(set(ids)) != len(ids):
        return {'menu_sources': summaries, 'planning': None, 'issues': ['SAME_RECIPE_FOR_TWO_MENUS']}
    request = {'recipe_ids': ids, 'servings': servings, 'appliance_ids': list(appliance_ids or []), 'auto_generate': True,
               'preferences': {},
               'base_servings': {rid: Decimal(str(base_servings[menu])) for rid, menu in zip(ids, menus)
                                 if base_servings.get(menu) is not None}}
    routes = SelectedSourcesRepository({item['recipe_id']: item['repository'] for item in resolved})
    runtime = planning_runtime() if callable(planning_runtime) else planning_runtime
    output = run_plan_detailed(request, repository=routes, runtime=runtime, capacities=capacities)
    return {'menu_sources': summaries, 'planning_sources': [item['planning_source'] for item in resolved], 'planning': output}
