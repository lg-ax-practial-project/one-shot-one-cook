"""STEP 5 TASK 6: photo check points of generated representative plans and the existing check flow.
Replay + Mock Vision only (no paid call). Photos never confirm inner doneness or safety."""
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from agent.cooking.vision import MockCookingVisionProvider
from agent.planning.evaluation.recorder import ReplayProvider
from agent.planning.evaluation.snapshot import SnapshotRepository
from agent.planning.graph import run_planning
from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.planning.schemas import DetailedPlanningOutput
from agent.planning.servings import ANALYSIS_CACHE
from agent.recognition.errors import RecognitionPermanentError

RECORDINGS = Path(__file__).resolve().parents[1] / 'planning' / 'evaluation' / 'data' / 'recordings' / 'final-20261211.jsonl'
KARAAGE, CURRY = 'maff-chicken-karaage-v1', 'MF-8-v1'
REF = 'photos/img_' + 'b' * 32 + '.jpg'


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setenv('COOKING_ENGINE', 'graph')
    monkeypatch.setenv('COOKING_GENERIC_PHOTO', '1')
    monkeypatch.delenv('COOKING_RETAKE_LIMIT', raising=False)
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


def plan(rid):
    request = {'recipe_ids': [rid], 'servings': 2, 'preferences': {}, 'appliance_ids': [], 'guide_mode': 'detailed',
               'auto_generate': True}
    runtime = RequestRuntime(llm=ReplayProvider([RECORDINGS], 'gpt-6.1-terra', allow_loose=True),
                             limits=BudgetLimits(llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0,
                                                 search_calls=0, extract_calls=0, documents=0))
    result, trace = run_planning(request, data_mode='live', repository=SnapshotRepository(), runtime=runtime)
    return DetailedPlanningOutput(plan=result, plan_status=result.plan_status, task_drafts=[], execution_trace=trace)


def local(task_id):
    return task_id.split(':', 1)[1]


@pytest.mark.parametrize('rid,expected', [
    (KARAAGE, {'t1', 't2', 't3', 't4', 't6', 't7', 't8', 't9', 't10'}),
    (CURRY, {'task-1-veg', 'task-1', 'task-2', 'task-3', 'task-4', 'task-5', 'task-6'})])
def test_photo_points_are_prep_and_heating_steps_only(rid, expected):
    out = plan(rid)
    analysis = out.plan.recipe_analysis[0]
    points = analysis['photo_checkpoints']
    assert {local(t) for t in points['task_ids']} == expected and points['optional'] is True
    policies = analysis['cooking_handoff']['task_policies']
    for task in out.plan.cooking_tasks:
        assert policies[task.task_id]['optional_vision'] is (task.task_id in points['task_ids'])
        if task.label == 'SAFETY' or task.task_type == 'CHECK' or task.task_type == 'PASSIVE':
            assert policies[task.task_id]['optional_vision'] is False


def test_heating_raw_chicken_is_marked_as_not_provable_by_photo():
    points = {p['task_id']: p for p in plan(KARAAGE).plan.recipe_analysis[0]['photo_checkpoints']['points']}
    assert points[KARAAGE + ':t10']['raw_animal_heating'] is True
    assert points[KARAAGE + ':t9']['raw_animal_heating'] is False


def png():
    out = BytesIO()
    Image.new('RGB', (64, 48), (200, 150, 60)).save(out, 'PNG')
    return out.getvalue()


class Resolver:
    def resolve(self, ref):
        if ref != REF:
            raise RecognitionPermanentError('IMAGE_REF_INVALID')
        return png()


def cooking(out, vision):
    from app.services.agent_cooking import agent_plan, context_for
    from playground.cooking_adapter import CookingTestAdapter
    data = agent_plan(out.model_dump(mode='json'))
    adapter = CookingTestAdapter({'session_id': 's', 'plan_id': 'p', 'plan_version': 0, 'plan': data,
                                  'context': context_for(data)}, image_resolver=Resolver(),
                                 vision_provider=MockCookingVisionProvider(vision))
    adapter.start()
    return adapter


def run_until_started(adapter, key):
    """Do every earlier task, then start `key`."""
    while True:
        view = adapter.view()
        ready = [x['task_id'] for x in view['upcoming_steps'] if x['can_start']]
        if key in ready:
            assert adapter.send('task_started', key)['event_result']['status'] == 'ACCEPTED'
            return
        if ready:
            assert adapter.send('task_started', ready[0])['event_result']['status'] == 'ACCEPTED'
            continue
        row = view['current_actions'][0]
        for check in row['pending_checks']:
            if check['check_type'] != 'OPTIONAL_VISION':
                adapter.send('check_confirmed', row['task_id'], check_id=check['check_id'], user_confirmed=True)
        assert adapter.send('task_completed', row['task_id'], user_confirmed=True)['event_result']['status'] == 'ACCEPTED'


def current(adapter, key):
    return next(r for r in adapter.view()['current_actions'] if r['task_id'] == key)


@pytest.mark.parametrize('vision,code', [
    ('expected', 'CHECK_EXPECTED_STATE'), ('not_yet', 'CHECK_NOT_YET'), ('overcooked', 'CHECK_POSSIBLE_OVERCOOKING'),
    ('blur', 'CHECK_RETAKE_REQUIRED'), ('uncertain', 'CHECK_UNCERTAIN')])
def test_coating_photo_outcomes_are_decided_by_rules(vision, code):
    adapter = cooking(plan(KARAAGE), vision)
    key = KARAAGE + ':t9'
    run_until_started(adapter, key)
    assert current(adapter, key)['photo_check_available'] is True
    before = adapter.progress(key)['state']
    response = adapter.send('check_requested', key, image_ref=REF)
    assert response['event_result']['code'] == code and response['external_api_calls'] == 1
    assert adapter.progress(key)['state'] == before == 'active'  # a photo never completes the step by itself


def test_frying_photo_never_stands_in_for_the_doneness_check():
    adapter = cooking(plan(KARAAGE), 'expected')
    key = KARAAGE + ':t10'
    run_until_started(adapter, key)
    response = adapter.send('check_requested', key, image_ref=REF)
    assert response['event_result']['status'] == 'ACCEPTED' and adapter.progress(key)['state'] == 'active'
    gate = KARAAGE + ':safety-core-temperature'
    assert gate in adapter.state['tasks'][-1]['task_id'] or any(t['task_id'] == gate for t in adapter.state['tasks'])
    assert next(t for t in adapter.state['tasks'] if t['task_id'] == gate)['state'] == 'pending'


def test_rest_and_serve_offer_no_photo_check():
    adapter = cooking(plan(KARAAGE), 'expected')
    key = KARAAGE + ':t5'
    run_until_started(adapter, key)
    assert current(adapter, key)['photo_check_available'] is False
    assert adapter.send('check_requested', key, image_ref=REF)['event_result']['code'] == 'CHECK_NOT_AVAILABLE'
    assert adapter.vision_provider.calls == 0


# Hotfix v4 T7: the generic photo path now counts retakes (was a strict xfail).
def test_initial_photo_plus_two_retakes_then_user_question():
    adapter = cooking(plan(CURRY), 'blur')
    key = CURRY + ':task-2'
    run_until_started(adapter, key)
    first = adapter.send('check_requested', key, image_ref=REF)['event_result']['code']
    second = adapter.send('check_requested', key, image_ref=REF)['event_result']['code']
    third = adapter.send('check_requested', key, image_ref=REF)['event_result']['code']
    assert (first, second) == ('CHECK_RETAKE_REQUIRED', 'CHECK_RETAKE_REQUIRED')
    assert third == 'CHECK_UNCERTAIN'  # third unusable photo: no further retake, ask the user
    assert adapter.vision_provider.calls == 3


def test_generic_retake_count_resets_after_a_usable_photo():
    # Hotfix v4 T7: blur, usable, blur, blur -> still a retake (the run restarted), not the limit.
    adapter = cooking(plan(CURRY), 'blur')
    key = CURRY + ':task-2'
    run_until_started(adapter, key)
    codes = []
    for scenario in ['blur', 'expected', 'blur', 'blur']:
        adapter.vision_provider.scenario = scenario
        codes.append(adapter.send('check_requested', key, image_ref=REF)['event_result']['code'])
    assert codes[0] == 'CHECK_RETAKE_REQUIRED' and codes[1] != 'CHECK_RETAKE_REQUIRED'
    assert codes[2:] == ['CHECK_RETAKE_REQUIRED', 'CHECK_RETAKE_REQUIRED']
    third = adapter.send('check_requested', key, image_ref=REF)
    assert third['event_result']['code'] == 'CHECK_UNCERTAIN'
    assert '직접' in third['notices'][0] and '필수 안전 확인' in third['notices'][0]
    assert adapter.progress(key)['state'] == 'active'  # the limit never completes or passes the step
