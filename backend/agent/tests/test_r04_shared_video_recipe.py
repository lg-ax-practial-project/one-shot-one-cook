"""R04: a shared video gives its own recipe (description first, then the video itself in the same single Gemini
call); the DB never stands in for it, the web is searched only on the user's choice, and numbers without video
evidence stay empty. Offline: fake YouTube, Gemini and LLM."""
import json
from decimal import Decimal
from time import monotonic, sleep

import pytest

from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.recognition.external_recipe import ExternalRecipeLimits
from agent.reference_video.analysis import GeminiVideoProvider
from agent.reference_video.search import canonical_video_url
from agent.reference_video.video_recipe import VIDEO_KINDS, video_recipe_source
from agent.tests.test_external_recipe import FakeLLM
from playground.video_adapter import DevelopmentVideoJobs, job_key, shared_operation
from playground.video_panel import OTHER_RECIPE, other_recipes, shared_menu_request, video_reference

VID = 'abcdefghijk'
URL = 'https://www.youtube.com/watch?v=' + VID

DESCRIPTION = '''오늘은 바삭한 치킨 가라아게를 만들어 볼게요! 구독 좋아요 부탁드려요
[재료] 2인분
닭다리살 300g
간장 1큰술
감자전분 4큰술
식용유 적당량
[만드는 법]
1. 닭다리살을 한입 크기로 썬다.
2. 간장에 버무려 10분 재운다.
3. 감자전분을 묻혀 식용유에 튀긴다.
#가라아게 #치킨'''

DESCRIPTION_EXTRACTION = {
    'recipe_found': True, 'dish_name': '치킨 가라아게', 'dish_name_quote': '바삭한 치킨 가라아게', 'servings': '2', 'servings_quote': '[재료] 2인분',
    'ingredients': [{'name': '닭다리살', 'amount_text': '300g', 'group': None, 'quote': '닭다리살 300g'},
                    {'name': '간장', 'amount_text': '1큰술', 'group': None, 'quote': '간장 1큰술'},
                    {'name': '감자전분', 'amount_text': '4큰술', 'group': None, 'quote': '감자전분 4큰술'},
                    {'name': '식용유', 'amount_text': '적당량', 'group': None, 'quote': '식용유 적당량'}],
    'steps': [{'instruction': '닭다리살을 한입 크기로 썬다.'}, {'instruction': '간장에 버무려 10분 재운다.'},
              {'instruction': '감자전분을 묻혀 식용유에 튀긴다.'}]}


def video_recipe(**changes):
    recipe = {
        'recipe_found': True, 'servings': None,
        'ingredients': [{'name': '닭다리살', 'amount_text': '300g', 'note': None},
                        {'name': '간장', 'amount_text': '1큰술', 'note': None},
                        {'name': '감자전분', 'amount_text': '4큰술', 'note': None},   # not said or shown: dropped
                        {'name': '식용유', 'amount_text': None, 'note': '튀김용'}],
        'steps': [
            {'video_step_id': 'v1', 'start_timestamp': '00:10', 'end_timestamp': '00:40', 'action': '닭다리살을 한입 크기로 썬다',
             'visual_evidence': '도마에서 닭을 썬다', 'audio_evidence': None, 'heat_text': None, 'time_text': None, 'temperature_text': None},
            {'video_step_id': 'v2', 'start_timestamp': '00:41', 'end_timestamp': '01:20', 'action': '간장에 버무려 10분 재운다',
             'visual_evidence': '볼에서 버무린다', 'audio_evidence': '간장 한 큰술 넣고 10분 재워 주세요', 'heat_text': None,
             'time_text': '10분', 'temperature_text': None},
            {'video_step_id': 'v3', 'start_timestamp': '01:21', 'end_timestamp': '03:00', 'action': '감자전분을 묻혀 170도 기름에 5분 튀긴다',
             'visual_evidence': '기름에 튀긴다', 'audio_evidence': '중불에서 튀겨요', 'heat_text': '중불',
             'time_text': '5분', 'temperature_text': '170도'}],
        'numeric_evidence': [{'value_text': '300g', 'quote': '닭다리살 300g', 'at_sec': 12, 'modality': 'ON_SCREEN_TEXT'},
                             {'value_text': '1큰술', 'quote': '간장 1큰술', 'at_sec': 45, 'modality': 'ON_SCREEN_TEXT'},
                             {'value_text': '10분', 'quote': '10분 재워 주세요', 'at_sec': 60, 'modality': 'AUDIO'}],
        'unconfirmed': ['감자전분 분량', '튀김 온도']}
    recipe.update(changes)
    return recipe


def identity(recipe=None, **changes):
    value = {'media_observed': True, 'cooking_observed': True, 'menu_name': '치킨 가라아게', 'visual_evidence': '닭을 튀긴다',
             'audio_evidence': None, 'uncertain': False, 'other_names': [], **changes}
    if recipe is not None:
        value['recipe'] = recipe
    return json.dumps(value, ensure_ascii=False)


def item(description=''):
    return {'id': VID, 'snippet': {'title': '바삭한 치킨 가라아게 만들기', 'description': description, 'channelTitle': '채널',
                                   'liveBroadcastContent': 'none'},
            'status': {'privacyStatus': 'public', 'embeddable': True, 'uploadStatus': 'processed'},
            'contentDetails': {'duration': 'PT4M'}, 'statistics': {'viewCount': '10'}}


class YouTube:
    def __init__(self, description=''):
        self.description, self.counts = description, {'search_calls': 0, 'details_calls': 0}

    def details(self, ids, region='KR'):
        self.counts['details_calls'] += 1
        return [item(self.description)]


class Gemini(GeminiVideoProvider):
    def __init__(self, answer):
        super().__init__(model='gemini-3.5-flash-lite', client=object())
        self.answer, self.bodies = answer, []

    def _generate(self, body, timeout):
        self.bodies.append(body)
        return self.answer


class NoWeb:
    """Any web search is a failure of this test."""
    def __getattr__(self, name):
        raise AssertionError('web search must not run: ' + name)


def run(description, answer, *, db=None, llm=None):
    gemini, youtube = Gemini(answer), YouTube(description)
    llm = llm or FakeLLM(DESCRIPTION_EXTRACTION)
    runtime = RequestRuntime(llm=llm, web=NoWeb(), limits=ExternalRecipeLimits(search_calls=0, extract_calls=0, documents=0,
                                                                                 llm_calls=1, recipe_calls=1))
    recognize = lambda request: {'status': 'CANDIDATES' if db else 'NO_MATCH', 'candidates': db or [], 'statistics': {}}
    jobs = DevelopmentVideoJobs()
    key = job_key('shared', canonical_video_url(URL), gemini.model)
    jobs.submit(key, shared_operation(URL, gemini.model, client=youtube, provider=gemini, recognize=recognize,
                                      description_runtime=runtime), shared=True)
    end = monotonic() + 5
    while jobs.snapshot(key)['status'] not in {'DONE', 'FAILED'} and monotonic() < end:
        sleep(0.01)
    snap = jobs.snapshot(key)
    assert snap['status'] == 'DONE', snap
    return snap['result'], gemini, llm


def test_t05_description_recipe_one_identity_call_and_no_web_search():
    result, gemini, llm = run(DESCRIPTION, identity())
    recipe = result['video_recipe']
    assert recipe['origin'] == 'video_description' and len(gemini.bodies) == 1 and len(llm.calls) == 1
    # One Gemini call (identity + video recipe); the verified description recipe comes first.
    source = recipe['planning_source']
    assert source['source']['kind'] == 'video_description' and source['source']['url'] == URL
    assert source['source']['db_registered'] is False and source['source']['human_reviewed'] is False
    assert [x['amount_text'] for x in source['ingredients']] == ['300g', '1큰술', '4큰술', '적당량']
    assert source['base_servings'] == Decimal(2) and source['verification'] == 'external_unreviewed'


def test_t06_video_recipe_from_the_same_single_call():
    result, gemini, llm = run('', identity(video_recipe()))
    assert len(gemini.bodies) == 1 and not llm.calls
    assert 'numeric_evidence' in json.dumps(gemini.bodies[0]['generationConfig']['responseJsonSchema'])
    assert gemini.bodies[0]['generationConfig']['maxOutputTokens'] == 8192
    recipe = result['video_recipe']
    assert recipe['origin'] == 'shared_video'
    source = recipe['planning_source']
    assert source['source']['kind'] == 'shared_video' and source['title'] == '치킨 가라아게'
    assert source['source']['step_times'][0] == {'seq': 1, 'video_start_sec': 10, 'video_end_sec': 40}


def test_t09_numbers_without_video_evidence_are_dropped_not_guessed():
    source, report = video_recipe_source(video_recipe(), video(), '치킨 가라아게')
    amounts = {x['name']: x['amount_text'] for x in source['ingredients']}
    assert amounts == {'닭다리살': '300g', '간장': '1큰술', '감자전분': '', '식용유': ''}
    steps = [x['instruction'] for x in source['steps']]
    assert steps[1] == '간장에 버무려 10분 재운다 (영상: 10분)'
    # "170도", "5분" were not heard or read: removed from the step; the heard heat word 중불 stays.
    assert '170' not in steps[2] and '5분' not in steps[2] and steps[2].endswith('(영상: 중불)')
    assert source['base_servings'] is None and source['source']['servings_origin'] == 'UNKNOWN'
    assert report['dropped_amounts'] == ['감자전분'] and report['numeric_backed'] == 3 and report['numeric_total'] == 6
    assert '3:time_text' in report['dropped_step_values'] and '3:temperature_text' in report['dropped_step_values']


def test_servings_only_with_evidence():
    with_evidence = video_recipe(servings='2', numeric_evidence=video_recipe()['numeric_evidence'] + [
        {'value_text': '2인분', 'quote': '2인분 기준이에요', 'at_sec': 5, 'modality': 'AUDIO'}])
    assert video_recipe_source(with_evidence, video(), '치킨 가라아게')[0]['base_servings'] == 2
    assert video_recipe_source(video_recipe(servings='2'), video(), '치킨 가라아게')[0]['base_servings'] is None


def video():
    from agent.reference_video.search import VideoCandidate
    return VideoCandidate(video_id=VID, url=URL, title='바삭한 치킨 가라아게 만들기', channel='c', description='', view_count=1,
                          duration_sec=240, embeddable=True, menu_match=True, selection_reason='s',
                          fetched_at='2026-12-17T00:00:00+00:00', rank=1)


def test_t08_little_recipe_is_never_presented_as_complete():
    sparse = video_recipe(recipe_found=False, ingredients=[{'name': '닭', 'amount_text': None, 'note': None}], steps=[])
    result, _, _ = run('', identity(sparse))
    assert result['video_recipe']['origin'] is None and result['video_recipe']['planning_source'] is None
    assert {'VIDEO_RECIPE_NOT_FOUND', 'INGREDIENTS_INSUFFICIENT', 'STEPS_INSUFFICIENT'} <= set(result['video_recipe']['report']['issues'])
    assert shared_menu_request(result) is None and video_reference(result) is None


def test_t07_db_recipe_of_the_same_name_is_only_a_different_recipe_choice():
    db = [{'recipe_id': 'maff-chicken-karaage-v1', 'recipe_version': 1, 'menu_name': '치킨 가라아게'}]
    result, _, _ = run('', identity(video_recipe()), db=db)
    request = shared_menu_request(result)
    assert request['menu_source']['planning_source']['source']['kind'] == 'shared_video'  # the video's recipe first
    assert other_recipes(result['db_lookup']['candidates'])[0]['menu_name'] == f'[{OTHER_RECIPE}] 치킨 가라아게'
    from playground.menu_source_view import external_candidate
    assert external_candidate(request)['menu_name'] == '[영상] 치킨 가라아게'


def test_a_description_with_ingredients_only_falls_back_to_the_video_recipe_of_the_same_call():
    # Live 12/17 (NIrS9_MMII8): the description listed ingredients but no steps -> STEPS_INSUFFICIENT.
    ingredients_only = dict(DESCRIPTION_EXTRACTION, steps=[])
    result, gemini, llm = run(DESCRIPTION, identity(video_recipe()), llm=FakeLLM(ingredients_only))
    assert len(gemini.bodies) == 1 and len(llm.calls) == 1
    assert result['video_recipe']['origin'] == 'shared_video'
    assert 'STEPS_INSUFFICIENT' in result['video_recipe']['report']['description_issues']


def test_description_that_is_not_a_recipe_goes_to_the_video_itself():
    result, gemini, llm = run('맛있게 만들어 봤어요. 구독 부탁해요!', identity(video_recipe()))
    assert result['video_recipe']['origin'] == 'shared_video' and not llm.calls and len(gemini.bodies) == 1


@pytest.mark.parametrize('kind', VIDEO_KINDS)
def test_video_recipes_plan_through_the_existing_external_planning_path(kind):
    from agent.entrypoints import run_plan_detailed
    from agent.planning.repository import InlineRecipeRepository
    if kind == 'shared_video':
        source, _ = video_recipe_source(video_recipe(), video(), '치킨 가라아게')
    else:
        result, _, _ = run(DESCRIPTION, identity())
        source = result['video_recipe']['planning_source']
    llm = FakeLLM()
    request = {'recipe_ids': [source['recipe_id']], 'servings': 2, 'appliance_ids': [], 'auto_generate': True,
               'preferences': {}, 'base_servings': {}}
    out = run_plan_detailed(request, repository=InlineRecipeRepository(source),
                            runtime=RequestRuntime(llm=llm, limits=BudgetLimits(recipe_calls=2)))
    plan = out['plan']
    assert plan['cooking_tasks'], plan['validation_issues']
    notices = plan['recipe_analysis'][0]['notices']
    note = next(n for n in notices if n['code'] == 'EXTERNAL_SOURCE_UNREVIEWED')
    assert '영상 기준 레시피' in note['message'] and URL in note['message']
    rows = {x['name']: x for x in plan['ingredients']}
    if kind == 'shared_video':
        assert not rows['감자전분'].get('display_text') and not rows['감자전분'].get('amount_text')  # never filled in
    else:
        assert Decimal(str(rows['닭다리살']['adjusted_quantity'])) == Decimal(300)  # stated 2인분 -> 2인분


def test_service_path_returns_the_video_recipe_only_when_asked():
    """recognize_video_link (the worker's path) carries the same R04 recipe; off by default."""
    from agent.recognition.video_link import recognize_video_link

    recognize = lambda request: {'status': 'NO_MATCH', 'candidates': [], 'statistics': {}}
    plain = recognize_video_link(URL, client=YouTube(''), provider=Gemini(identity()), recognize=recognize)
    assert 'video_recipe' not in plain
    gemini = Gemini(identity(video_recipe()))
    found = recognize_video_link(URL, client=YouTube(''), provider=gemini, recognize=recognize, extract_recipe=True)
    assert len(gemini.bodies) == 1
    recipe = found['video_recipe']
    assert recipe['origin'] == 'shared_video' and found['identity']['menu_name'] == '치킨 가라아게'
    assert recipe['planning_source']['source']['step_times'][0] == {'seq': 1, 'video_start_sec': 10, 'video_end_sec': 40}
