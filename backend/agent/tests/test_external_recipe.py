"""External recipe fallback (PR-2). All providers are fakes: no network, no API budget."""
from copy import deepcopy
from decimal import Decimal

import pytest

from agent.planning.quantity import display_text
from agent.planning.runtime import BudgetLimits, ExternalFailure, RequestRuntime
from agent.recognition.external_recipe import (ExternalExtraction, URLGuard, find_external_recipe, menu_match,
                                               normalize_text, verify_extraction)
from agent.recognition.menu_plan import plan_menu, resolve_menu_source

BODY = '''사이트 메뉴 | 로그인 | 광고
# 바삭한 치킨 가라아게
2인분 기준입니다.
## 재료
- 닭다리살 300g
- 간장 1큰술
- 감자전분 4큰술
- 식용유 적당량
## 만드는 법
1. 닭다리살을 한입 크기로 썬다.
2. 간장에 버무려 10분 재운다.
3. 감자전분을 묻혀 식용유에 튀긴다.
'''

EXTRACTION = {'recipe_found': True, 'dish_name': '바삭한 치킨 가라아게', 'dish_name_quote': '바삭한 치킨 가라아게',
              'servings': '2', 'servings_quote': '2인분 기준입니다.',
              'ingredients': [{'name': '닭다리살', 'amount_text': '300g', 'group': None, 'quote': '닭다리살 300g'},
                              {'name': '간장', 'amount_text': '1큰술', 'group': None, 'quote': '간장 1큰술'},
                              {'name': '감자전분', 'amount_text': '4큰술', 'group': None, 'quote': '감자전분 4큰술'},
                              {'name': '식용유', 'amount_text': '적당량', 'group': None, 'quote': '식용유 적당량'}],
              'steps': [{'instruction': '1. 닭다리살을 한입 크기로 썬다.'}, {'instruction': '간장에 버무려 10분 재운다.'},
                        {'instruction': '3. 감자전분을 묻혀 식용유에 튀긴다.'}]}

SEARCH = {'results': [
    {'url': 'https://www.youtube.com/watch?v=abc', 'title': '치킨 가라아게 영상'},
    {'url': 'https://recipes.example.com/beef', 'title': '소고기 가라아게 레시피'},
    {'url': 'http://insecure.example.com/r', 'title': '치킨 가라아게'},
    {'url': 'https://recipes.example.com/chicken', 'title': '바삭한 치킨 가라아게 만들기'},
    {'url': 'https://recipes.example.com/stew', 'title': '김치찌개 황금레시피'}]}


def public_resolver(host, port, type=None):
    return [(None, None, None, None, ('93.184.216.34', port))]


class FakeWeb:
    def __init__(self, search=None, bodies=None, fail=None):
        self.search_response = deepcopy(SEARCH if search is None else search)
        self.bodies = {'https://recipes.example.com/chicken': BODY} if bodies is None else bodies
        self.fail, self.calls = fail, []
        self.guard = URLGuard(resolver=public_resolver)

    def ready(self):
        pass

    def search(self, query, timeout):
        self.calls.append(('search', query))
        if self.fail == 'search':
            raise ExternalFailure('TAVILY_REQUEST_FAILED')
        return self.search_response

    def extract(self, urls, timeout):
        self.calls.append(('extract', list(urls)))
        return {'results': [{'url': u, 'raw_content': self.bodies[u]} for u in urls if u in self.bodies],
                'failed_results': [{'url': u} for u in urls if u not in self.bodies]}


def task(key, step, action, tools, keys, parents, text):
    return {'local_id': key, 'source_step': step, 'action': action, 'instruction': text, 'ingredient_keys': keys,
            'tools': tools, 'depends_on': parents, 'estimated_min_sec': None, 'estimated_max_sec': None,
            'completion_condition': '원문에서 요구한 상태', 'completion_quote': None}


class FakeLLM:
    model = 'unit-test-no-api'

    def __init__(self, extraction=None):
        self.extraction, self.calls = deepcopy(EXTRACTION if extraction is None else extraction), []

    def ready(self):
        pass

    def structured(self, system, data, schema, timeout):
        self.calls.append(data)
        if 'requested_menu' in data:
            return deepcopy(self.extraction), {'input_tokens': 10, 'output_tokens': 5}
        recipe = data['recipes'][0]
        return {'recipes': [{'recipe_id': recipe['recipe_id'], 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
            task('prep', 1, 'PREP', ['칼', '도마'], ['ing-1'], [], '닭고기를 한입 크기로 써세요.'),
            task('marinate', 2, 'OTHER', ['볼'], ['ing-2'], ['prep'], '간장에 버무려 재우세요.'),
            task('fry', 3, 'COOK', ['냄비', '집게'], ['ing-3', 'ing-4'], ['marinate'], '전분을 묻혀 기름에 튀기세요.')]}]}, {}


def ext_runtime(web=None, llm=None):
    return RequestRuntime(llm=llm or FakeLLM(), web=web or FakeWeb(),
                          limits=BudgetLimits(llm_calls=2, recipe_calls=2, evidence_calls=0, search_calls=1,
                                              extract_calls=1, documents=2))


class Repo:
    data_mode = 'live'

    def __init__(self, rows=()):
        self.rows = list(rows)

    def search_titles(self, text):
        return deepcopy(self.rows)

    def get_original(self, rid):
        return {'recipe_id': rid, 'version': 3, 'title': '카레라이스', 'base_servings': None,
                'ingredients': [{'key': 'a', 'name': '감자', 'amount_text': '1개'}],
                'steps': [{'instruction': '감자를 썬다.'}]}

    def get_curated(self, rid):
        return None


def test_menu_match_is_generic_and_rejects_other_protein():
    assert menu_match('치킨 가라아게', '닭 가라아게 만들기')['matched']            # policy alias
    assert menu_match('치킨 가라아게', '바삭한 치킨 가라아게')['matched']
    beef = menu_match('치킨 가라아게', '소고기 가라아게', ['소고기', '전분'])
    assert not beef['matched'] and beef['reason'] == 'MODIFIER_UNSUPPORTED'
    assert menu_match('치킨 가라아게', '가라아게 만들기', ['닭다리살', '전분'])['matched']
    assert not menu_match('치킨 가라아게', '김치찌개')['matched']
    assert menu_match('돼지고기 김치찌개', '김치찌개', ['돼지고기 앞다리살', '김치'])['matched']


def test_verbatim_verification_rejects_paraphrase_invented_amount_and_servings():
    bad = deepcopy(EXTRACTION)
    bad['steps'][1]['instruction'] = '닭고기를 간장 양념에 충분히 재워 둔다.'
    bad['ingredients'][0]['amount_text'] = '500g'
    bad['ingredients'][1]['quote'] = '진간장 2큰술'
    bad['servings'] = '4'
    parts, issues = verify_extraction(ExternalExtraction.model_validate(bad), normalize_text(BODY), '치킨 가라아게')
    assert parts is None
    assert {'STEP_NOT_VERBATIM', 'INGREDIENT_QUOTE_REJECTED', 'AMOUNT_UNVERIFIED_KEPT_AS_UNKNOWN',
            'SERVINGS_UNVERIFIED', 'EXTRACTION_UNUSABLE'} <= set(issues)


def test_unproven_amount_keeps_ingredient_without_inventing_quantity():
    data = deepcopy(EXTRACTION)
    data['ingredients'][3]['amount_text'] = '500mL'
    parts, issues = verify_extraction(ExternalExtraction.model_validate(data), normalize_text(BODY), '치킨 가라아게')
    assert parts is not None and 'AMOUNT_UNVERIFIED_KEPT_AS_UNKNOWN' in issues
    oil = next(x for x in parts['ingredients'] if x.name == '식용유')
    assert oil.amount_text is None and parts['unverified_amounts'] == ['식용유']


def test_insufficient_source_is_not_planned():
    thin = deepcopy(EXTRACTION)
    thin['ingredients'] = thin['ingredients'][:1]
    parts, issues = verify_extraction(ExternalExtraction.model_validate(thin), normalize_text(BODY), '치킨 가라아게')
    assert parts is None and 'SOURCE_INSUFFICIENT' in issues


def test_external_search_extracts_only_matching_https_result_and_keeps_source():
    web = FakeWeb()
    result = find_external_recipe('치킨 가라아게', runtime=ext_runtime(web))
    assert result['status'] == 'FOUND'
    source = result['planning_source']
    assert source['recipe_id'].startswith('ext-') and 'dish_id' not in source
    assert source['version'] == 1 and source['source']['revision_semantics'] == 'external_snapshot_not_db_version'
    assert source['source']['url'] == 'https://recipes.example.com/chicken'
    assert source['source']['db_registered'] is False and source['source']['human_reviewed'] is False
    assert source['base_servings'] == Decimal(2) and source['source']['servings_origin'] == 'SOURCE'
    assert [x['amount_text'] for x in source['ingredients']] == ['300g', '1큰술', '4큰술', '적당량']
    assert source['steps'][0]['instruction'] == '닭다리살을 한입 크기로 썬다.'
    extract = [c for c in web.calls if c[0] == 'extract'][0][1]
    # youtube excluded, http rejected, unrelated stew skipped; beef kept only as an ingredient-proof candidate after chicken
    assert extract[0] == 'https://recipes.example.com/chicken'
    assert 'https://www.youtube.com/watch?v=abc' not in extract and all(u.startswith('https://') for u in extract)
    assert result['api_usage']['search_calls'] == 1 and result['api_usage']['extract_calls'] == 1


def test_search_failure_and_no_match_are_reported_without_planning():
    failed = find_external_recipe('치킨 가라아게', runtime=ext_runtime(FakeWeb(fail='search')))
    assert failed['status'] == 'UNAVAILABLE' and failed['issues'] == ['TAVILY_REQUEST_FAILED']
    none = find_external_recipe('치킨 가라아게', runtime=ext_runtime(FakeWeb(search={'results': [
        {'url': 'https://a.example.com/x', 'title': '김치찌개'}]})))
    assert none['status'] == 'NOT_FOUND' and none['issues'] == ['NO_MATCHING_SEARCH_RESULT']


def test_body_without_recipe_is_insufficient():
    llm = FakeLLM({**EXTRACTION, 'recipe_found': False, 'ingredients': [], 'steps': []})
    result = find_external_recipe('치킨 가라아게', runtime=ext_runtime(llm=llm))
    assert result['status'] == 'INSUFFICIENT' and 'RECIPE_NOT_FOUND_IN_PAGE' in result['issues']


def test_invalid_menu_text_is_not_sent_to_search():
    web = FakeWeb()
    result = find_external_recipe('치킨; DROP TABLE', runtime=ext_runtime(web))
    assert result['status'] == 'UNAVAILABLE' and result['issues'] == ['MENU_NAME_INVALID'] and not web.calls


def test_url_guard_rejects_unsafe_urls():
    guard = URLGuard(resolver=lambda *a, **k: [(None, None, None, None, ('10.0.0.1', 443))])
    for url in ['http://a.example.com/', 'https://user:pw@a.example.com/', 'https://a.example.com/?token=x',
                'https://127.0.0.1/', 'https://www.youtube.com/watch']:
        with pytest.raises(ExternalFailure):
            guard.canonical(url)
    with pytest.raises(ExternalFailure):
        guard.check_public('https://a.example.com/r')


def test_unregistered_menu_flows_into_existing_autogen_planning():
    llm = FakeLLM()
    out = plan_menu('치킨 가라아게', 2, repository=Repo([{'recipe_id': 'FS-2959-v1', 'version': 1, 'title': '소고기 가라아게'}]), allow_external=True,
                    external_runtime=ext_runtime(llm=llm),
                    planning_runtime=lambda: RequestRuntime(llm=llm, limits=BudgetLimits(recipe_calls=2)))
    assert out['menu_source']['origin'] == 'external'
    assert out['menu_source']['db_partial_titles'][0]['title'] == '소고기 가라아게'
    plan = out['planning']['plan']
    assert out['planning']['plan_status'] == 'READY', plan['validation_issues']
    assert plan['recipes'][0]['source']['url'] == 'https://recipes.example.com/chicken'
    chicken = next(x for x in plan['ingredients'] if x['name'] == '닭다리살')
    assert Decimal(str(chicken['adjusted_quantity'])) == Decimal(300)        # source 2인분 -> 2인분
    notices = plan['recipe_analysis'][0]['notices']
    assert any(n['code'] == 'EXTERNAL_SOURCE_UNREVIEWED' for n in notices)
    assert any(t['task_id'].endswith(':safety-core-temperature') and '속까지' in t['instruction'] for t in plan['cooking_tasks'])  # chicken -> doneness confirmation gate (D-002)
    assert plan['recipe_analysis'][0]['base_servings'][plan['recipes'][0]['recipe_id']]['origin'] == 'SOURCE'
    assert plan['recipe_analysis'][0]['base_servings'][plan['recipes'][0]['recipe_id']]['evidence']['kind'] == 'EXTERNAL_VERBATIM_QUOTE'


def test_db_registered_menu_never_calls_external_search():
    web = FakeWeb(fail='search')
    resolved = resolve_menu_source('카레라이스', repository=Repo([{'recipe_id': 'MF-8-v1', 'version': 1, 'title': '카레라이스'}]),
                                   external_runtime=ext_runtime(web))
    assert resolved['origin'] == 'db' and resolved['recipe_id'] == 'MF-8-v1' and not web.calls
    blocked = resolve_menu_source('치킨 가라아게', repository=Repo(), allow_external=False)
    assert blocked['status'] == 'NOT_FOUND' and blocked['issues'] == ['DB_NOT_REGISTERED']


def test_fraction_display_keeps_exact_value():
    assert display_text(Decimal('0.25'), '개') == '¼개'
    assert display_text(Decimal('1.5'), '큰술') == '1½큰술'
    assert display_text(Decimal('0.75'), '컵') == '¾컵'
    assert display_text(Decimal(2) / Decimal(3), '컵') == '⅔컵'
    assert display_text(Decimal('0.5'), 'g') == '0.5g'
    assert display_text(Decimal(100) / Decimal(3), 'g') == '약 33.3g'
    assert display_text(None, None, '약간') == '약간'


def test_approximate_amount_scales_and_stays_marked_approximate():
    from agent.planning.quantity import parse_quantity, scale_ingredient
    from agent.planning.schemas import Ingredient
    parsed = parse_quantity('약 500g')
    assert parsed['quantity'] == Decimal(500) and parsed['amount_text'] == '약 500g'
    item = Ingredient(key='c', name='닭다리살', amount_text='약 500g', quantity=parsed['quantity'], unit='g', scale='linear')
    row, _ = scale_ingredient(item, Decimal(2), 4)
    assert row['adjusted_quantity'] == Decimal(1000) and row['display_text'] == '약 1000g'


def test_recipe_like_body_is_structured_first_without_site_preference():
    thin = '치킨 가라아게 재료 기본재료 밑간 재료 레시피 STEP 1 닭다리살은 우유에 10분 정도 담갔다가 물에 씻어 주세요'
    web = FakeWeb(search={'results': [{'url': 'https://thin.example.com/1', 'title': '치킨 가라아게'},
                                      {'url': 'https://m.blog.naver.com/a/1', 'title': '치킨 가라아게'}]},
                  bodies={'https://thin.example.com/1': thin, 'https://m.blog.naver.com/a/1': BODY})
    llm = FakeLLM()
    result = find_external_recipe('치킨 가라아게', runtime=ext_runtime(web, llm))
    assert result['status'] == 'FOUND' and result['planning_source']['source']['url'] == 'https://m.blog.naver.com/a/1'
    assert len(llm.calls) == 1 and llm.calls[0]['page_url'] == 'https://m.blog.naver.com/a/1'


def test_time_or_cut_text_is_not_accepted_as_amount_and_unmeasured_page_keeps_amounts_unknown():
    data = deepcopy(EXTRACTION)
    body = BODY + '\n- 우유 10분 정도\n'
    data['ingredients'].append({'name': '우유', 'amount_text': '10분 정도', 'group': None, 'quote': '우유 10분 정도'})
    parts, issues = verify_extraction(ExternalExtraction.model_validate(data), normalize_text(body), '치킨 가라아게')
    assert parts is not None and next(x for x in parts['ingredients'] if x.name == '우유').amount_text is None
    for item in data['ingredients']:
        item['amount_text'] = None
    parts, issues = verify_extraction(ExternalExtraction.model_validate(data), normalize_text(body), '치킨 가라아게')
    # P0 TASK 2: a page without amounts is no longer thrown away; no amount is invented and Planning decides.
    assert parts is not None and 'AMOUNTS_INSUFFICIENT' in issues and 'SOURCE_INSUFFICIENT' not in issues
    assert all(x.amount_text is None for x in parts['ingredients'])


def test_page_title_proves_menu_when_dish_name_is_not_verbatim():
    data = deepcopy(EXTRACTION)
    data['dish_name'] = '바삭한 일본식 닭튀김'
    data['dish_name_quote'] = None
    parts, issues = verify_extraction(ExternalExtraction.model_validate(data), normalize_text(BODY), '치킨 가라아게')
    if parts is None:
        assert 'MENU_MISMATCH' in issues
    parts, issues = verify_extraction(ExternalExtraction.model_validate(data), normalize_text(BODY), '치킨 가라아게',
                                      page_title='치킨 가라아게 만드는 법')
    assert parts is not None and parts['menu_match']['title_source'] == 'page_title'
    parts, issues = verify_extraction(ExternalExtraction.model_validate(data), normalize_text(BODY), '치킨 가라아게',
                                      page_title='김치찌개 끓이는 법')
    assert parts is None or parts['menu_match'].get('title_source') != 'page_title'
