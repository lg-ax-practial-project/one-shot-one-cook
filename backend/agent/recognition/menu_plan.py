"""Menu name -> recipe source (DB first, external fallback) -> automatic Planning.

DB recipes keep their real recipe_id/version. External recipes are used only
when no DB recipe matches the requested menu by exact title or listed alias;
they are never written to the DB and never receive a DB-looking identity.
"""
from decimal import Decimal

from agent.planning.repository import InlineRecipeRepository
from .external_recipe import SCHEMA_VERSION, find_external_recipe, planning_source_from_db
from .quality import title_order


def db_match(menu, repository):
    """Exact title or curated alias only; partial titles (other protein etc.) are not a match."""
    rows = repository.search_titles(menu)
    return [row for row in rows if title_order(row, menu)[0] <= 1]


def resolve_menu_source(menu, *, repository=None, external_runtime=None, allow_external=True, now=None):
    if repository is None:
        from .retrieval import CatalogRepository
        repository = CatalogRepository()
    matches = db_match(menu, repository)
    if matches:
        row = matches[0]
        original = repository.get_original(row['recipe_id'])
        return {'schema_version': SCHEMA_VERSION, 'menu': menu, 'origin': 'db', 'status': 'FOUND',
                'recipe_id': row['recipe_id'], 'recipe_version': row['version'], 'title': row['title'],
                'planning_source': planning_source_from_db(original), 'repository': repository,
                'db_candidates': [{'recipe_id': x['recipe_id'], 'title': x['title']} for x in matches[:3]]}
    partial = [{'recipe_id': x['recipe_id'], 'title': x['title']} for x in repository.search_titles(menu)[:5]]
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
              external_runtime=None, planning_runtime=None, allow_external=True, now=None):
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
