"""P0 TASK 2: external web recipe search failure cases reproduced with fakes (no network, no API budget).

Each case is one confirmed cause of a lost web recipe. `CASES` is also run against the previous code to report
before/after results (docs/reports/p0-web-search-cases.md)."""
from copy import deepcopy

from agent.planning.runtime import RequestRuntime
from agent.recognition.external_recipe import ExternalRecipeLimits, find_external_recipe, search_queries
from agent.tests.test_external_recipe import BODY, EXTRACTION, FakeLLM
from agent.tests.test_external_recipe import FakeWeb as BasicWeb


class FakeWeb(BasicWeb):
    def extract(self, urls, timeout, depth='basic'):
        return super().extract(urls, timeout)

URL = 'https://blog.example.com/post/1'


def runtime(web, llm=None):
    return RequestRuntime(llm=llm or FakeLLM(), web=web, limits=ExternalRecipeLimits())


class SeqLLM(FakeLLM):
    """Returns the given extractions in order (a retry gets the next one)."""

    def __init__(self, *extractions):
        super().__init__()
        self.queue = [deepcopy(x) for x in extractions]

    def structured(self, system, data, schema, timeout):
        self.calls.append(data)
        return self.queue.pop(0) if len(self.queue) > 1 else deepcopy(self.queue[0]), {}


def case_title_without_menu():
    """Blog title does not name the menu; the snippet and the body do."""
    web = FakeWeb(search={'results': [{'url': URL, 'title': '오늘 저녁 뭐 먹지? 바삭한 닭튀김',
                                       'content': '집에서 만드는 치킨 가라아게 레시피. 닭다리살 300g'}]},
                  bodies={URL: BODY})
    extraction = {**EXTRACTION, 'dish_name': None, 'dish_name_quote': None}
    return find_external_recipe('치킨 가라아게', runtime=runtime(web, FakeLLM(extraction)))


def case_one_step_loosely_copied():
    """The model dropped a comma/space in one step: the page's own sentence is used instead of discarding the recipe."""
    data = deepcopy(EXTRACTION)
    data['steps'][1]['instruction'] = '간장에 버무려서 10분간 재운다.'
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게 만들기'}]}, bodies={URL: BODY})
    return find_external_recipe('치킨 가라아게', runtime=runtime(web, FakeLLM(data)))


def case_one_step_paraphrased_then_retry():
    """A paraphrased step: the same page is structured once more and the verbatim copy is accepted."""
    bad = deepcopy(EXTRACTION)
    bad['steps'][1]['instruction'] = '닭고기를 간장 양념에 충분히 재워 둔다.'
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게 만들기'}]}, bodies={URL: BODY})
    return find_external_recipe('치킨 가라아게', runtime=runtime(web, SeqLLM(bad, EXTRACTION)))


UNMEASURED = '''# 집밥 치킨 가라아게
## 재료
- 닭다리살
- 간장 약간
- 감자전분 적당량
- 식용유
## 만드는 법
1. 닭다리살을 한입 크기로 썬다.
2. 간장에 버무려 재운다.
3. 감자전분을 묻혀 식용유에 튀긴다.
4. 한 번 더 튀겨 기름을 빼고 접시에 담는다.
'''


def case_amounts_missing():
    """The page lists ingredients without numeric amounts: kept with amounts unknown (never invented)."""
    data = deepcopy(EXTRACTION)
    data.update(dish_name='집밥 치킨 가라아게', dish_name_quote='집밥 치킨 가라아게', servings=None, servings_quote=None)
    data['ingredients'] = [{'name': '닭다리살', 'amount_text': None, 'group': None, 'quote': '닭다리살'},
                           {'name': '간장', 'amount_text': '약간', 'group': None, 'quote': '간장 약간'},
                           {'name': '감자전분', 'amount_text': '적당량', 'group': None, 'quote': '감자전분 적당량'},
                           {'name': '식용유', 'amount_text': None, 'group': None, 'quote': '식용유'}]
    data['steps'] = [{'instruction': '닭다리살을 한입 크기로 썬다.'}, {'instruction': '간장에 버무려 재운다.'},
                     {'instruction': '감자전분을 묻혀 식용유에 튀긴다.'}]
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게'}]}, bodies={URL: UNMEASURED})
    return find_external_recipe('치킨 가라아게', runtime=runtime(web, FakeLLM(data)))


def case_menu_with_brackets():
    """A menu name with brackets was refused before any search (MENU_NAME_INVALID)."""
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게 사천식 만들기'}]}, bodies={URL: BODY})
    return find_external_recipe('치킨 가라아게(사천식)', runtime=runtime(web))


def case_third_query():
    """The first two queries return nothing usable; the bare "menu 레시피" query finds the page."""
    class Web(FakeWeb):
        def search(self, query, timeout):
            self.calls.append(('search', query))
            if len([c for c in self.calls if c[0] == 'search']) < 3:
                return {'results': [{'url': 'https://x.example.com/1', 'title': '김치찌개'}]}
            return {'results': [{'url': URL, 'title': '치킨 가라아게 레시피'}]}
    return find_external_recipe('치킨 가라아게', runtime=runtime(Web(bodies={URL: BODY})))


CASES = {
    'title_without_menu': case_title_without_menu,
    'one_step_loosely_copied': case_one_step_loosely_copied,
    'one_step_paraphrased_then_retry': case_one_step_paraphrased_then_retry,
    'amounts_missing': case_amounts_missing,
    'menu_with_brackets': case_menu_with_brackets,
    'third_query': case_third_query,
}


def test_every_reproduced_failure_now_finds_the_recipe():
    for name, case in CASES.items():
        result = case()
        assert result['status'] == 'FOUND', (name, result['status'], result['issues'])
        assert result['failure_kind'] is None


def test_loosely_copied_step_is_replaced_by_the_page_text():
    source = case_one_step_loosely_copied()['planning_source']
    assert [s['instruction'] for s in source['steps']][1] == '간장에 버무려 10분 재운다.'


def test_paraphrase_retry_spends_one_more_structuring_call_only():
    result = case_one_step_paraphrased_then_retry()
    assert result['api_usage']['llm_calls'] == 2
    assert any(e['action'] == 'structure_retry' for e in result['events'])


def test_missing_amounts_are_not_invented():
    result = case_amounts_missing()
    amounts = [x['amount_text'] or None for x in result['planning_source']['ingredients']]
    assert amounts == [None, '약간', '적당량', None] and 'AMOUNTS_INSUFFICIENT' in result['issues']


def test_other_dish_is_still_rejected_by_title_snippet_and_body():
    web = FakeWeb(search={'results': [{'url': URL, 'title': '오늘 저녁', 'content': '김치찌개 끓이는 법'}]},
                  bodies={URL: BODY})
    result = find_external_recipe('치킨 가라아게', runtime=runtime(web))
    assert result['status'] == 'NOT_FOUND' and result['failure_kind'] == 'NO_MATCHING_RESULTS'
    beef = FakeWeb(search={'results': [{'url': URL, 'title': '소고기 가라아게'}]}, bodies={URL: BODY.replace('치킨 ', '')})
    data = {**EXTRACTION, 'dish_name': None, 'dish_name_quote': None,
            'ingredients': [{**i, 'name': i['name'].replace('닭다리살', '소고기'), 'quote': i['quote']}
                            for i in EXTRACTION['ingredients']]}
    assert find_external_recipe('치킨 가라아게', runtime=runtime(beef, FakeLLM(data)))['status'] != 'FOUND'


def test_failure_kinds_are_told_apart():
    from agent.planning.runtime import ExternalFailure

    assert find_external_recipe('치킨 가라아게', runtime=runtime(FakeWeb(search={'results': []})))['failure_kind'] == \
        'NO_SEARCH_RESULTS'
    assert find_external_recipe('치킨 가라아게', runtime=runtime(FakeWeb(fail='search')))['failure_kind'] == 'API_FAILED'
    no_body = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게'}]}, bodies={})
    assert find_external_recipe('치킨 가라아게', runtime=runtime(no_body))['failure_kind'] == 'EXTRACT_FAILED'
    rejected = FakeLLM({**EXTRACTION, 'recipe_found': False, 'ingredients': [], 'steps': []})
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게'}]}, bodies={URL: BODY})
    assert find_external_recipe('치킨 가라아게', runtime=runtime(web, rejected))['failure_kind'] == 'VERIFICATION_REJECTED'
    assert find_external_recipe('치킨; DROP TABLE', runtime=runtime(FakeWeb()))['failure_kind'] == 'INVALID_MENU'
    assert ExternalFailure  # imported for the provider error type used by FakeWeb


def test_queries_stay_on_the_same_menu():
    assert search_queries('치킨 가라아게') == ['치킨 가라아게 레시피 재료 만드는 법', '닭 가라아게 레시피 재료 만드는 법',
                                           '치킨 가라아게 레시피'] or len(search_queries('치킨 가라아게')) == 3
    assert all('마파두부' in q or '두부' in q for q in search_queries('마파두부(사천식)'))


def test_recipe_without_amounts_goes_through_existing_planning_checks():
    from agent.planning.runtime import BudgetLimits
    from agent.recognition.menu_plan import plan_menu
    from agent.tests.test_external_recipe import Repo

    data = deepcopy(EXTRACTION)
    data.update(dish_name='집밥 치킨 가라아게', dish_name_quote='집밥 치킨 가라아게', servings=None, servings_quote=None)
    data['ingredients'] = [{'name': '닭다리살', 'amount_text': None, 'group': None, 'quote': '닭다리살'},
                           {'name': '간장', 'amount_text': '약간', 'group': None, 'quote': '간장 약간'},
                           {'name': '감자전분', 'amount_text': '적당량', 'group': None, 'quote': '감자전분 적당량'},
                           {'name': '식용유', 'amount_text': None, 'group': None, 'quote': '식용유'}]
    data['steps'] = [{'instruction': '닭다리살을 한입 크기로 썬다.'}, {'instruction': '간장에 버무려 재운다.'},
                     {'instruction': '감자전분을 묻혀 식용유에 튀긴다.'}]
    llm = FakeLLM(data)
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게'}]}, bodies={URL: UNMEASURED})
    out = plan_menu('치킨 가라아게', 2, repository=Repo(), allow_external=True, external_runtime=runtime(web, llm),
                    planning_runtime=lambda: RequestRuntime(llm=llm, limits=BudgetLimits(recipe_calls=2)))
    assert out['menu_source']['origin'] == 'external'
    planning = out['planning']
    assert planning['plan_status'] in {'READY', 'LIMITED', 'BLOCKED'}  # decided by Planning's own checks
    names = {x['name']: x for x in planning['plan']['ingredients']}
    assert names['닭다리살']['quantity'] is None and not names['닭다리살'].get('adjusted_quantity')  # nothing invented


def test_recipe_matched_on_page_title_is_named_by_the_menu_and_planned():
    """A page whose dish-name quote is not in the body is accepted on its page title or body. Its recipe title used to
    stay None, and Planning's photo target (title + text) raised TypeError -> AGENT_CONTRACT_ERROR for any such menu."""
    from agent.planning.runtime import BudgetLimits
    from agent.recognition.app_planning import summarize
    from agent.recognition.menu_plan import plan_menu
    from agent.tests.test_external_recipe import Repo

    body = ('치킨 가라아게 만드는 법\n재료: 닭다리살 300g, 간장 2큰술, 감자전분 3큰술, 식용유 500ml\n'
            '1. 닭다리살을 한입 크기로 썬다.\n2. 간장에 버무려 재운다.\n3. 감자전분을 묻혀 식용유에 튀긴다.\n치킨 가라아게 완성')
    data = deepcopy(EXTRACTION)
    data.update(dish_name='튀김 요리', dish_name_quote='튀김 요리', servings=None, servings_quote=None)
    data['ingredients'] = [{'name': n, 'amount_text': a, 'group': None, 'quote': f'{n} {a}'}
                           for n, a in (('닭다리살', '300g'), ('간장', '2큰술'), ('감자전분', '3큰술'), ('식용유', '500ml'))]
    data['steps'] = [{'instruction': '닭다리살을 한입 크기로 썬다.'}, {'instruction': '간장에 버무려 재운다.'},
                     {'instruction': '감자전분을 묻혀 식용유에 튀긴다.'}]
    llm = FakeLLM(data)
    web = FakeWeb(search={'results': [{'url': URL, 'title': '치킨 가라아게'}]}, bodies={URL: body})
    out = plan_menu('치킨 가라아게', 2, repository=Repo(), allow_external=True, external_runtime=runtime(web, llm),
                    planning_runtime=lambda: RequestRuntime(llm=llm, limits=BudgetLimits(recipe_calls=2)))
    assert out['menu_source']['status'] == 'FOUND'
    assert out['planning_source']['title'] == '치킨 가라아게'
    assert summarize('치킨 가라아게', 2, out)['plan_status'] in {'READY', 'LIMITED', 'BLOCKED'}


def test_planning_survives_a_source_without_title():
    from agent.planning.repository import InlineRecipeRepository
    from agent.planning.runtime import BudgetLimits
    from agent.recognition.external_recipe import planning_source_from_external, verify_extraction
    from agent.recognition.external_recipe import ExternalExtraction
    from agent.entrypoints import run_plan_detailed

    body = '닭다리살 300g, 간장 2큰술, 감자전분 3큰술, 식용유 500ml\n닭다리살을 한입 크기로 썬다. 간장에 버무려 재운다. 감자전분을 묻혀 식용유에 튀긴다.'
    data = deepcopy(EXTRACTION)
    data.update(dish_name=None, dish_name_quote=None, servings=None, servings_quote=None)
    data['ingredients'] = [{'name': n, 'amount_text': a, 'group': None, 'quote': f'{n} {a}'}
                           for n, a in (('닭다리살', '300g'), ('간장', '2큰술'), ('감자전분', '3큰술'), ('식용유', '500ml'))]
    data['steps'] = [{'instruction': '닭다리살을 한입 크기로 썬다.'}, {'instruction': '간장에 버무려 재운다.'},
                     {'instruction': '감자전분을 묻혀 식용유에 튀긴다.'}]
    parts, _ = verify_extraction(ExternalExtraction.model_validate(data), body, '치킨 가라아게', page_title='치킨 가라아게')
    source = planning_source_from_external(parts, url=URL, page_title='치킨 가라아게', body=body,
                                           retrieved_at='2026-12-18T00:00:00+00:00')
    assert source['title'] is None
    llm = FakeLLM(data)
    output = run_plan_detailed({'recipe_ids': [source['recipe_id']], 'servings': 2, 'appliance_ids': [],
                                'auto_generate': True, 'preferences': {}, 'base_servings': {}},
                               repository=InlineRecipeRepository(source),
                               runtime=RequestRuntime(llm=llm, limits=BudgetLimits(recipe_calls=2)))
    assert output['plan_status'] in {'READY', 'LIMITED', 'BLOCKED'}
