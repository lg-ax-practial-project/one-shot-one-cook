"""Agent common path: Recognition -> identical DB menu or menu source (web fallback). Fakes only: no network."""
from copy import deepcopy

import pytest

from agent.entrypoints import run_menu_request, run_selected_menu_planning
from agent.planning.repository import CatalogUnavailable
from agent.planning.runtime import ExternalFailure, RequestRuntime
from agent.recognition.errors import RecognitionTemporaryError
from agent.recognition.external_recipe import ExternalRecipeLimits, find_external_recipe
from agent.recognition.menu_flow import planning_repository
from agent.tests.test_external_recipe import BODY, EXTRACTION, FakeLLM, FakeWeb
from agent.recognition.runtime import recognition_runtime
from agent.tests.test_recognition_text_conditions import LLM as IntentLLM


def menu_intent(name='치킨 가라아게'):
    """G01: a name with no identical or alias DB title is a menu only when the intent step says so."""
    return recognition_runtime(llm=IntentLLM(intent='MENU', menu_name=name))

CURRY = {'recipe_id': 'R-CURRY', 'dish_id': 'D-CURRY', 'version': 2, 'title': '카레라이스', 'verification': 'imported',
         'ingredients': [{'key': 'a', 'name': '감자', 'amount_text': '1개'}], 'steps': [{'instruction': '감자를 썬다.'}]}
KARAAGE = {'recipe_id': 'R-KARA', 'dish_id': 'D-KARA', 'version': 1, 'title': '치킨 가라아게', 'verification': 'imported',
           'ingredients': [{'key': 'a', 'name': '닭다리살', 'amount_text': '300g'}], 'steps': [{'instruction': '튀긴다.'}]}
PARTIAL = {'recipe_id': 'R-KIMCHI', 'dish_id': 'D-KIMCHI', 'version': 1, 'title': '김치치킨 가라아게볶음',
           'verification': 'imported', 'ingredients': [{'key': 'a', 'name': '김치', 'amount_text': '1컵'}],
           'steps': [{'instruction': '볶는다.'}]}


class Repo:
    data_mode = 'live'
    max_distance = .5

    def __init__(self, rows=(), fail=False):
        self.rows, self.fail, self.title_calls, self.vector_calls = [deepcopy(x) for x in rows], fail, [], 0

    def search_titles(self, text):
        self.title_calls.append(text)
        if self.fail:
            raise CatalogUnavailable()
        key = text.replace(' ', '')
        return [deepcopy(r) for r in self.rows if key in r['title'].replace(' ', '')]

    def by_title(self, q, exact=True):
        return []

    def vector_search(self, q, runtime):
        self.vector_calls += 1
        return []

    def get_original(self, rid):
        return next((deepcopy(r) for r in self.rows if r['recipe_id'] == rid), None)

    def get_curated(self, rid):
        return None


class Dish:
    def __init__(self, status='identified', name='치킨 가라아게'):
        self.status, self.name, self.calls = status, name, 0

    def __call__(self, ref):
        self.calls += 1
        retake = {'reason_code': 'BLURRY', 'reason': '흐림', 'guidance': '다시 찍기'} if self.status == 'retake' else None
        return {'status': self.status, 'dish_name': self.name if self.status == 'identified' else None, 'retake': retake}


def ext(web=None, llm=None):
    return RequestRuntime(llm=llm or FakeLLM(), web=web or FakeWeb(), limits=ExternalRecipeLimits())


def test_db_identical_menu_never_searches_the_web():
    web, repo = FakeWeb(), Repo([CURRY])
    out = run_menu_request({'kind': 'TEXT', 'text': '카레라이스'}, repository=repo, external_runtime=ext(web))
    assert out['decision'] == 'DB_MATCH' and out['recognition']['status'] == 'CANDIDATES'
    assert out['menu_source']['db_candidates'][0]['recipe_id'] == 'R-CURRY'
    assert web.calls == [] and out['web_search']['triggered'] is False
    assert repo.title_calls == ['카레라이스'] and repo.vector_calls == 0


def test_unregistered_text_menu_falls_back_to_web_once_without_second_db_query():
    web, repo = FakeWeb(), Repo([CURRY])
    out = run_menu_request({'kind': 'TEXT', 'text': '치킨 가라아게'}, recognition_runtime=menu_intent(), repository=repo, external_runtime=ext(web), allow_external=True)
    assert out['recognition']['status'] == 'NO_MATCH' and out['recognition']['schema_version'] == 'menu-recognition/v1'
    assert out['decision'] == 'WEB_FALLBACK' and out['menu_source']['status'] == 'FOUND'
    assert out['menu_source']['origin'] == 'external'
    assert out['menu_source']['planning_source']['source']['url'] == 'https://recipes.example.com/chicken'
    assert 'repository' not in out['menu_source']
    assert repo.title_calls == ['치킨 가라아게']  # Recognition's lookup reused by the menu source step
    assert [c[0] for c in web.calls] == ['search', 'extract'] and out['web_search']['triggered'] is True
    assert [t['step'] for t in out['trace']] == ['recognition_graph', 'resolve_menu_source']


def test_partial_title_candidates_are_not_the_same_menu():
    web = FakeWeb()
    out = run_menu_request({'kind': 'TEXT', 'text': '치킨 가라아게'}, recognition_runtime=menu_intent(), repository=Repo([PARTIAL]), external_runtime=ext(web), allow_external=True)
    assert out['recognition']['status'] == 'CANDIDATES'  # Recognition output itself is unchanged
    assert out['decision'] == 'WEB_FALLBACK' and out['menu_source']['status'] == 'FOUND'


def test_external_search_disabled_keeps_db_only_policy():
    web = FakeWeb()
    out = run_menu_request({'kind': 'TEXT', 'text': '치킨 가라아게'}, recognition_runtime=menu_intent(), repository=Repo(), allow_external=False,
                           external_runtime=ext(web))
    assert out['menu_source']['status'] == 'NOT_FOUND' and out['menu_source']['issues'] == ['DB_NOT_REGISTERED']
    assert out['decision'] == 'NO_FALLBACK' and out['decision_reason'] == 'EXTERNAL_SEARCH_DISABLED'
    assert web.calls == [] and out['web_search']['triggered'] is False


@pytest.mark.parametrize('text', ['치킨 가라아게', '바보'])
def test_intent_step_unavailable_never_searches_by_partial_title_or_web(text):
    """G01 TASK 1.3: a text without an identical/alias title is not treated as food when the intent step fails."""
    web, repo = FakeWeb(), Repo([PARTIAL])
    out = run_menu_request({'kind': 'TEXT', 'text': text}, repository=repo, external_runtime=ext(web), allow_external=True)
    assert out['recognition']['status'] == 'LIMITED' and out['recognition']['candidates'] == []
    assert out['recognition']['issues'][0] == 'TEXT_INTENT_UNAVAILABLE'
    assert out['menu'] is None and out['decision'] == 'NO_FALLBACK' and out['menu_source'] is None
    assert web.calls == [] and out['web_search']['triggered'] is False and repo.vector_calls == 0


def test_db_failure_is_an_error_not_no_match_and_never_searches():
    web = FakeWeb()
    with pytest.raises(RecognitionTemporaryError) as error:
        run_menu_request({'kind': 'TEXT', 'text': '치킨 가라아게'}, repository=Repo(fail=True), external_runtime=ext(web))
    assert error.value.code == 'CATALOG_UNAVAILABLE' and web.calls == []


def test_ingredients_input_keeps_recommendation_and_no_web():
    web = FakeWeb()
    with pytest.MonkeyPatch.context() as mp:
        from agent.recognition import menu_flow
        fake = ({'schema_version': 'menu-recognition/v1', 'status': 'CANDIDATES', 'candidates': [{'recipe_id': 'R1'}],
                 'issues': [], 'statistics': {}}, {'request': type('R', (), {'kind': 'INGREDIENTS'})(), 'method': 'exact_id'})
        mp.setattr(menu_flow, '_recognize', lambda *a, **k: fake)
        out = run_menu_request({'kind': 'INGREDIENTS', 'ingredients': [{'name': '감자'}]}, repository=Repo(),
                               external_runtime=ext(web))
    assert out['decision'] == 'NO_FALLBACK' and out['recognition'] is fake[0] and web.calls == []


@pytest.mark.parametrize('status', ['retake', 'unclear'])
def test_dish_photo_retake_or_unclear_stops_before_db_and_web(status):
    web, repo, dish = FakeWeb(), Repo([CURRY]), Dish(status)
    out = run_menu_request({'kind': 'DISH_PHOTO', 'image_ref': 'img'}, repository=repo, dish_observer=dish,
                           external_runtime=ext(web))
    assert out['decision'] == 'NO_FALLBACK' and out['recognition'] is None
    assert repo.title_calls == [] and web.calls == [] and dish.calls == 1


def test_identified_dish_photo_without_db_menu_falls_back_to_web():
    web, dish = FakeWeb(), Dish('identified', '치킨 가라아게')
    out = run_menu_request({'kind': 'DISH_PHOTO', 'image_ref': 'img'}, repository=Repo([CURRY]), dish_observer=dish,
                           external_runtime=ext(web), allow_external=True)
    assert out['dish_observation']['dish_name'] == '치킨 가라아게' and out['decision'] == 'WEB_FALLBACK'
    assert out['menu_source']['status'] == 'FOUND' and dish.calls == 1


def test_composite_dish_photo_keeps_component_policy_without_web():
    web, dish = FakeWeb(), Dish('identified', '치킨 가라아게 카레라이스')
    repo = Repo([CURRY, KARAAGE])
    out = run_menu_request({'kind': 'DISH_PHOTO', 'image_ref': 'img'}, repository=repo, dish_observer=dish,
                           external_runtime=ext(web))
    assert out['decision'] == 'COMPONENT_DISHES' and web.calls == []
    ids = [c['recipe_id'] for c in out['component_lookup']['candidates']]
    assert set(ids) == {'R-KARA', 'R-CURRY'} and out['component_lookup']['requires_user_confirmation'] is True
    assert repo.title_calls.count('치킨 가라아게 카레라이스') == 1  # whole name looked up once


def test_external_recipe_plans_through_existing_selected_menu_planning():
    out = run_menu_request({'kind': 'TEXT', 'text': '치킨 가라아게'}, recognition_runtime=menu_intent(), repository=Repo(), external_runtime=ext(), allow_external=True)
    repository, external_id = planning_repository(out, db_repository=Repo())
    assert external_id == out['menu_source']['planning_source']['recipe_id']
    payload = {'recipe_ids': [external_id], 'selected_recipes': [{'recipe_id': external_id, 'recipe_version': 1}],
               'servings': 2, 'appliance_ids': []}
    plan = run_selected_menu_planning(payload, repository=repository, runtime=RequestRuntime())
    assert plan['plan']['plan_status'] in {'READY', 'LIMITED', 'BLOCKED'}


# ---- external search loop (TASK-2) ----

def search(*rows):
    return {'results': [{'url': u, 'title': t} for u, t in rows]}


class DepthWeb(FakeWeb):
    def __init__(self, *a, advanced=None, **k):
        super().__init__(*a, **k)
        self.advanced = advanced or {}

    def extract(self, urls, timeout, depth='basic'):
        if depth == 'basic':
            return super().extract(urls, timeout)
        self.calls.append(('extract_advanced', list(urls)))
        return {'results': [{'url': u, 'raw_content': self.advanced[u]} for u in urls if u in self.advanced],
                'failed_results': [{'url': u} for u in urls if u not in self.advanced]}


def test_next_candidate_is_tried_when_top_body_lost_the_recipe():
    urls = [f'https://r{i}.example.com/x' for i in range(5)]
    web = DepthWeb(search=search(*[(u, '치킨 가라아게 레시피') for u in urls]),
                   bodies={urls[0]: '치킨 가라아게 맛있어요', urls[1]: '치킨 가라아게 후기', urls[2]: BODY})
    result = find_external_recipe('치킨 가라아게', runtime=ext(web))
    assert result['status'] == 'FOUND' and result['planning_source']['source']['url'] == urls[2]
    assert [c[0] for c in web.calls] == ['search', 'extract']
    assert len(web.calls[1][1]) == 4  # basic extract: at most 4 relevant pages
    assert result['api_usage']['llm_calls'] == 1  # incomplete bodies are not sent to the LLM


def test_advanced_extract_only_for_incomplete_relevant_pages():
    urls = ['https://a.example.com/1', 'https://b.example.com/2']
    web = DepthWeb(search=search((urls[0], '치킨 가라아게'), (urls[1], '치킨 가라아게 만들기')),
                   bodies={urls[0]: '치킨 가라아게 짧은 본문', urls[1]: '치킨 가라아게 짧은 본문 2'},
                   advanced={urls[0]: BODY})
    result = find_external_recipe('치킨 가라아게', runtime=ext(web))
    assert result['status'] == 'FOUND' and result['planning_source']['source']['url'] == urls[0]
    assert ('extract_advanced', urls) in web.calls
    assert result['api_usage']['advanced_documents'] == 2 and result['api_usage']['basic_documents'] == 2


def test_all_candidates_fail_within_limits_with_reasons():
    urls = [f'https://r{i}.example.com/x' for i in range(8)]
    web = DepthWeb(search=search(*[(u, '치킨 가라아게') for u in urls]), bodies={u: BODY for u in urls})
    llm = FakeLLM({**EXTRACTION, 'recipe_found': False, 'ingredients': [], 'steps': []})
    result = find_external_recipe('치킨 가라아게', runtime=ext(web, llm))
    # P0 TASK 2 limits: 12 candidates, 8 results per search, 4 structuring calls, 8 documents.
    assert result['status'] == 'INSUFFICIENT' and len(result['candidates']) == 8
    assert result['failure_kind'] == 'VERIFICATION_REJECTED'
    assert result['api_usage']['llm_calls'] == 4 and result['api_usage']['search_calls'] <= 3
    assert result['api_usage']['documents'] <= 8 and 'CALL_LIMIT_REACHED' in result['issues']
    assert result['failure_reasons'].get('RECIPE_NOT_FOUND_IN_PAGE') == 4


def test_second_query_uses_rephrasing_when_first_finds_nothing_relevant():
    class TwoSearchWeb(DepthWeb):
        def search(self, query, timeout):
            self.calls.append(('search', query))
            if len([c for c in self.calls if c[0] == 'search']) == 1:
                return search(('https://x.example.com/1', '김치찌개'))
            return search(('https://recipes.example.com/chicken', '치킨 가라아게 만들기'))
    web = TwoSearchWeb()
    result = find_external_recipe('치킨 가라아게', runtime=ext(web))
    queries = [c[1] for c in web.calls if c[0] == 'search']
    assert result['status'] == 'FOUND' and len(queries) == 2 and queries[0] != queries[1]


def test_deadline_ends_the_search_with_a_reason():
    clock = iter([0, 0] + [100] * 50)
    runtime = RequestRuntime(llm=FakeLLM(), web=DepthWeb(), limits=ExternalRecipeLimits(), clock=lambda: next(clock))
    result = find_external_recipe('치킨 가라아게', runtime=runtime)
    assert result['status'] == 'UNAVAILABLE' and result['issues'] == ['EXTERNAL_DEADLINE']


def test_external_api_error_is_unavailable():
    class Down(DepthWeb):
        def extract(self, urls, timeout, depth='basic'):
            raise ExternalFailure('TAVILY_REQUEST_FAILED')
    result = find_external_recipe('치킨 가라아게', runtime=ext(Down()))
    assert result['status'] == 'UNAVAILABLE' and 'TAVILY_REQUEST_FAILED' in result['issues']


# ---- D-007 G5: allow_external defaults to False ----


def test_default_call_never_searches_the_web_for_an_unregistered_menu():
    web = FakeWeb()
    out = run_menu_request({'kind': 'TEXT', 'text': '치킨 가라아게'}, recognition_runtime=menu_intent(), repository=Repo([CURRY]), external_runtime=ext(web))
    assert out['web_search']['triggered'] is False and out['web_search']['allowed'] is False
    assert out['decision'] == 'NO_FALLBACK' and out['decision_reason'] == 'EXTERNAL_SEARCH_DISABLED'
    assert out['menu_source']['status'] == 'NOT_FOUND' and web.calls == []


def test_default_dish_photo_never_searches_the_web():
    web, dish = FakeWeb(), Dish('identified', '치킨 가라아게')
    out = run_menu_request({'kind': 'DISH_PHOTO', 'image_ref': 'img'}, repository=Repo([CURRY]), dish_observer=dish,
                           external_runtime=ext(web))
    assert out['decision'] == 'NO_FALLBACK' and web.calls == [] and out['web_search']['allowed'] is False


def test_explicit_opt_in_keeps_db_first_and_condition_limits():
    web = FakeWeb()
    out = run_menu_request({'kind': 'TEXT', 'text': '카레라이스'}, repository=Repo([CURRY]), external_runtime=ext(web),
                           allow_external=True)
    assert out['decision'] == 'DB_MATCH' and web.calls == []  # DB first even when the web is allowed


def test_agent_defaults_are_false_everywhere():
    import inspect
    from agent.recognition import menu_flow, menu_plan
    for fn in (menu_flow.run_menu_request, menu_plan.resolve_menu_source, menu_plan.plan_menu, menu_plan.plan_menus):
        assert inspect.signature(fn).parameters['allow_external'].default is False, fn.__name__


@pytest.mark.parametrize('request_data', [{'kind': 'TEXT', 'text': '카레라이스'},
                                          {'kind': 'DISH_PHOTO', 'image_ref': 'img'}])
def test_db_candidates_carry_their_own_recipe_version(request_data):
    # 12/12 integration: Backend jobs.py reads each candidate's recipe_version; it must not fall back to another's.
    out = run_menu_request(request_data, repository=Repo([CURRY]), dish_observer=Dish('identified', '카레라이스'),
                           external_runtime=ext(FakeWeb()))
    assert out['decision'] == 'DB_MATCH'
    assert [(c['recipe_id'], c['recipe_version']) for c in out['menu_source']['db_candidates']] == [('R-CURRY', 2)]


def test_resolve_menu_source_db_candidates_carry_versions():
    from agent.recognition.menu_plan import resolve_menu_source
    out = resolve_menu_source('카레라이스', repository=Repo([CURRY]))
    assert out['status'] == 'FOUND' and out['recipe_version'] == 2
    assert all(c['recipe_version'] == 2 for c in out['db_candidates'])
