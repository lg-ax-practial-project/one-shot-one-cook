"""Agent common path for a specific-menu request: Recognition -> (DB identical menu or) menu source.

Recognition Graph keeps its own job and its menu-recognition/v1 output (30 s, no web search). When a
specific menu (bare name, sentence naming one menu, or an identified finished-dish photo) has no identical
DB menu, the existing menu-source step (``resolve_menu_source`` -> ``find_external_recipe``) is run once
under its own external budget. Nothing here writes to the database, and a DB failure never becomes a
NO_MATCH (the Recognition error is raised and no web search runs).

Decisions (``decision``):
- DB_MATCH: a Recognition candidate is the same menu (title or curated alias) -> DB recipe, web 0.
- COMPONENT_DISHES: an identified composite dish photo whose components are DB menus (existing
  video/app policy) -> the user picks components, web 0.
- WEB_FALLBACK: a specific menu without an identical DB menu -> menu source (web only when allowed).
- NO_FALLBACK: ingredients/recommendation, retake, unclear, unrelated, condition-filtered or limited
  Recognition results keep their existing handling, web 0.
"""
import re
from time import perf_counter

from agent.planning.repository import CatalogUnavailable

from .errors import RecognitionTemporaryError
from .quality import title_order

SCHEMA_VERSION = 'menu-request/v1'
DISH_PHOTO = 'DISH_PHOTO'
LINK = re.compile(r'\s*(https?://|www\.)', re.I)


def _timed(trace, step, fn):
    started = perf_counter()
    try:
        return fn()
    finally:
        trace.append({'step': step, 'elapsed_ms': round((perf_counter() - started) * 1000, 3)})


def _same_menu_candidates(candidates, menu):
    return [c for c in candidates
            if title_order({'title': c.get('menu_name') or '', 'recipe_id': c.get('recipe_id', '')}, menu)[0] <= 1]


def _summary(resolved):
    return {k: v for k, v in resolved.items() if k != 'repository'}


def _recognize(data, *, repository, resolver, provider, runtime):
    from .graph import recognize_menu_state
    return recognize_menu_state(data, repository=repository, resolver=resolver, provider=provider, runtime=runtime)


def _specific_menu(state, output):
    """The menu name Recognition looked up as one specific menu, or None (ingredients, issues, ...)."""
    request = state.get('request')
    if request is None or request.kind != 'TEXT' or output['status'] not in {'NO_MATCH', 'CANDIDATES'}:
        return None
    if state.get('method') not in {'title', 'exact_title'} or not state.get('query'):
        return None
    if LINK.match(state['query']):
        return None  # a pasted link is not a menu name: never sent to the web recipe search (STEP 5-C TASK 6)
    return state['query']


def run_menu_request(data, *, allow_external=False, repository=None, resolver=None, provider=None,
                     recognition_runtime=None, external_runtime=None, dish_observer=None, now=None, check_spelling=True):
    """data: {'kind': 'TEXT', 'text': ...} | {'kind': 'DISH_PHOTO', 'image_ref': ...} | other
    menu-recognition/v1 inputs (passed through, no menu source step).

    allow_external defaults to False (D-007 G5): the DB is always searched first and an external web
    search runs only when the caller passes allow_external=True explicitly.

    Returns menu-request/v1: recognition output unchanged, plus the menu-source summary (with the
    external planning source when one was verified) and the executed steps."""
    trace = []
    out = {'schema_version': SCHEMA_VERSION, 'input_kind': data.get('kind'), 'dish_observation': None,
           'recognition': None, 'menu': None, 'decision': 'NO_FALLBACK', 'decision_reason': None,
           'menu_source': None, 'web_search': {'triggered': False, 'allowed': bool(allow_external)}, 'trace': trace}
    if repository is None:
        from .retrieval import CatalogRepository
        repository = CatalogRepository()
    recognition_input = data
    if data.get('kind') == DISH_PHOTO:
        from .dish import recognize_dish
        observe = dish_observer or (lambda ref: recognize_dish(ref, resolver=resolver, provider=provider))
        observation = _timed(trace, 'recognize_dish', lambda: observe(data['image_ref']))
        observed = observation.model_dump(mode='json') if hasattr(observation, 'model_dump') else dict(observation)
        out['dish_observation'] = observed
        if observed['status'] != 'identified':
            out['decision_reason'] = 'DISH_RETAKE' if observed['status'] == 'retake' else 'DISH_UNCLEAR'
            return out
        recognition_input = {'kind': 'TEXT', 'text': observed['dish_name']}
    from .nodes import identified_menus
    identified = [recognition_input['text']] if data.get('kind') == DISH_PHOTO else []
    with identified_menus(*identified):  # G01: a dish the photo step identified needs no second intent call
        result, state = _timed(trace, 'recognition_graph', lambda: _recognize(
            recognition_input, repository=repository, resolver=resolver, provider=provider, runtime=recognition_runtime))
    out['recognition'] = result
    menu = _specific_menu(state, result)
    out['menu'] = menu
    if menu is None:
        out['decision_reason'] = 'NOT_A_SPECIFIC_MENU' if not result.get('issues') else 'RECOGNITION_ISSUES'
        return out
    same = _same_menu_candidates(result['candidates'], menu)
    if same:
        out.update(decision='DB_MATCH', decision_reason='IDENTICAL_DB_MENU',
                   menu_source={'origin': 'db', 'status': 'FOUND', 'menu': menu,
                                'db_candidates': [{'recipe_id': c['recipe_id'], 'title': c.get('menu_name'),
                                                   'recipe_version': c.get('recipe_version')} for c in same]})
        return out
    if check_spelling and data.get('kind') == 'TEXT' and not result.get('candidates') and hasattr(repository, 'menu_titles'):
        # DEV-R02 (U-06): a misspelt menu ("김치찌게") is asked about first; the request keeps the user's own menu and
        # no web search runs until the user picks a suggestion or keeps the name (check_spelling=False).
        from .spelling import suggestions
        try:
            near = _timed(trace, 'spelling_check', lambda: suggestions(menu, repository.menu_titles()))
        except CatalogUnavailable:
            near = []
        if near:
            out.update(decision='NO_FALLBACK', decision_reason='SPELLING_CHECK_REQUIRED', spelling_suggestions=near)
            return out
    conditions = result.get('statistics', {}).get('text_conditions') or {}
    if conditions.get('excluded') or conditions.get('allergy_check'):
        # The user's conditions removed DB recipes of this menu; a web recipe of the same menu is not
        # checked against them, so it is not fetched automatically.
        out['decision_reason'] = 'CONDITIONS_FILTERED_DB_MENU'
        return out
    if data.get('kind') == DISH_PHOTO and len(menu.split()) >= 2:
        from .video_link import db_lookup

        def lookup_text(payload):  # the whole name was already looked up above: reuse that result
            if payload == recognition_input:
                return result
            return _recognize(payload, repository=repository, resolver=resolver, provider=provider, runtime=None)[0]
        lookup = _timed(trace, 'component_lookup', lambda: db_lookup({'menu_name': menu, 'uncertain': False}, lookup_text))
        if lookup.get('lookup_basis') == 'COMPONENT_DISHES' and lookup.get('candidates'):
            out.update(decision='COMPONENT_DISHES', decision_reason='COMPOSITE_DISH_COMPONENTS_IN_DB',
                       component_lookup={k: lookup.get(k) for k in ('identified_menu', 'components', 'candidates',
                                                                      'requires_user_confirmation')})
            return out
    # Recognition's title rows are reused unless a user condition filtered them (an empty condition record is none).
    title_rows = state.get('rows') if state.get('method') == 'title' and not any(conditions.values()) else None
    from .menu_plan import resolve_menu_source
    try:
        resolved = _timed(trace, 'resolve_menu_source', lambda: resolve_menu_source(
            menu, repository=repository, external_runtime=external_runtime, allow_external=allow_external,
            now=now, title_rows=title_rows))
    except CatalogUnavailable:
        raise RecognitionTemporaryError('CATALOG_UNAVAILABLE') from None
    summary = _summary(resolved)
    out['menu_source'] = summary
    out['web_search'] = {'triggered': resolved.get('origin') != 'db' and bool(allow_external), 'allowed': bool(allow_external),
                         'api_usage': resolved.get('api_usage'), 'candidates': resolved.get('candidates', []),
                         'failure_reasons': resolved.get('failure_reasons', {}), 'events': resolved.get('events', [])}
    if resolved.get('origin') == 'db':
        out.update(decision='DB_MATCH', decision_reason='IDENTICAL_DB_MENU_BY_ALIAS')
    elif not allow_external:
        out.update(decision='NO_FALLBACK', decision_reason='EXTERNAL_SEARCH_DISABLED')
    else:
        out.update(decision='WEB_FALLBACK', decision_reason='NO_IDENTICAL_DB_MENU')
    return out


def planning_repository(menu_request, db_repository=None):
    """Repository for Planning a selection that may include the verified external recipe
    (never written to the DB; DB recipes keep their own repository)."""
    from agent.planning.repository import InlineRecipeRepository, LiveRecipeRepository
    from .menu_plan import SelectedSourcesRepository
    db = db_repository or LiveRecipeRepository()
    source = ((menu_request or {}).get('menu_source') or {}).get('planning_source')
    if not source or ((menu_request or {}).get('menu_source') or {}).get('origin') != 'external':
        return db, None

    class Routes(SelectedSourcesRepository):
        def __init__(self):
            super().__init__({})
            self.external = InlineRecipeRepository(source)

        def get_original(self, recipe_id):
            return self.external.get_original(recipe_id) if recipe_id == source['recipe_id'] else db.get_original(recipe_id)

        def get_curated(self, recipe_id):
            return None if recipe_id == source['recipe_id'] else db.get_curated(recipe_id)
    return Routes(), source['recipe_id']
