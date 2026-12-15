"""STEP 5-B B06: general in-recipe parallel work during cold, hands-free waits (no recipe-specific code)."""
import pytest

from playground import planning_replay
from playground.cooking_adapter import CookingTestAdapter
from playground.test_users import user_context

RECIPES = sorted(p.stem for p in (planning_replay.DATA / 'recipes').glob('*.json'))


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setenv('COOKING_ENGINE', 'graph')


def plan(rid):
    return planning_replay.run(rid, 2, user_context('C'))['output']


def drive(out):
    """The STEP 5 evaluation drive (starts every startable task before completing one); returns the final
    status and every set of tasks that were current together."""
    from agent.planning.evaluation.step5_eval import simulate
    seen, original = [], CookingTestAdapter.view

    def view(self):
        shown = original(self)
        seen.append([x['task_id'] for x in shown['current_actions']])
        return shown
    CookingTestAdapter.view = view
    try:
        result = simulate(out)
    finally:
        CookingTestAdapter.view = original
    return ('finished' if result.get('finished') else 'cooking'), seen


@pytest.mark.parametrize('rid', RECIPES)
def test_one_person_never_has_two_hands_on_tasks(rid):
    out = plan(rid)
    types = {t['task_id']: t['task_type'] for t in out['plan']['cooking_tasks']}
    status, seen = drive(out)
    assert status == 'finished'
    assert all(sum(types[t] == 'ACTIVE' for t in current) <= 1 for current in seen)


def test_a_cold_wait_in_a_heated_source_step_is_judged_by_its_own_clause():
    # "쌀은 30분 정도 불린 뒤 ... 밥을 짓는다": the soak is hands-free; the later rice cooking is not part of it.
    out = plan('FS-216-v1')
    tasks = {t['task_id'].split(':')[1]: t for t in out['plan']['cooking_tasks']}
    assert tasks['t2']['task_type'] == 'PASSIVE'
    window = out['plan']['recipe_analysis'][0]['in_recipe_parallel']['windows'][0]
    assert window['applied'] and 'FS-216-v1:t8' in window['concurrent_task_ids']


def test_pickling_overlaps_independent_cutting_and_heating_is_never_a_wait():
    out = plan('FS-3171-v1')
    tasks = {t['task_id'].split(':')[1]: t for t in out['plan']['cooking_tasks']}
    assert tasks['task-4']['task_type'] == 'PASSIVE'
    assert all(t['task_type'] != 'PASSIVE' for t in tasks.values() if t['label'] == 'COOK')
    _, seen = drive(out)
    assert any({'FS-3171-v1:task-4', 'FS-3171-v1:task-6'} <= set(c) for c in seen)


def test_seasoning_the_dish_waits_for_the_dish():
    # "함초가루로 간을 맞춘다" acts on the soup: it must not run during the seaweed soak.
    out = plan('FS-2952-v1')
    view = out['plan']['recipe_analysis'][0]['dependency_view']
    season = next(t['task_id'] for t in out['plan']['cooking_tasks'] if t.get('title') == '간 맞추기')
    assert any(not p.endswith(('prepare-tools', 'hygiene-initial')) for p in view['direct'][season])
