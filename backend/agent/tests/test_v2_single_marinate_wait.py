"""Handover v2 (Streamlit live check, 닭날개튀김): a source "30분 가량 재워" step that the proposal splits into the
mixing and its own wait gets one 30-minute wait, not a second one split out of the mixing. No API calls."""
from copy import deepcopy

from agent.planning.graph import run_planning
from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.tests.test_parallel_cooking import Provider, Repository, by_id, proposals, source, task

WINGS = source('stir', ['닭고기에 칼집을 넣는다.', '밑간한 닭고기에 양념장을 버무려 30분 가량 재워 둔다.', '팬에 튀긴다.', '접시에 담는다.'],
               [{'key': 'pork', 'name': '닭고기', 'amount_text': '500g'}, {'key': 'soy', 'name': '간장', 'amount_text': '1큰술'}])


def run(tasks):
    stir = {**deepcopy(proposals()['stir']), 'tasks': tasks}

    class Wings(Provider):
        def structured(self, system, data, schema, timeout):
            self.calls += 1
            return {'recipes': [deepcopy(stir)]}, {}

    class Repo(Repository):
        def get_original(self, rid):
            return deepcopy(WINGS)
    request = {'recipe_ids': ['stir'], 'servings': 2, 'preferences': {}, 'appliance_ids': [],
               'auto_generate': True, 'base_servings': {'stir': 2}}
    result, _ = run_planning(request, repository=Repo(), runtime=RequestRuntime(llm=Wings(), limits=BudgetLimits(recipe_calls=2)))
    return result


def head():
    return task('prep', 1, 'PREP', '닭고기 앞뒤에 칼집을 넣으세요.', ['pork'], ['칼', '도마'], [])


def tail(parent):
    return [task('cook', 3, 'COOK', '팬에 닭고기를 넣고 튀기세요.', ['pork'], ['팬'], [parent]),
            task('serve', 4, 'SERVE', '접시에 담으세요.', ['pork'], ['접시'], ['cook'])]


def waits(result):
    return [t for t in result.cooking_tasks if t.label == 'WAIT' or t.task_type == 'PASSIVE']


def test_a_proposed_wait_is_the_only_wait_for_its_step():
    result = run([head(), task('mix', 2, 'PREP', '밑간한 닭고기에 양념장을 버무려 주세요.', ['pork', 'soy'], ['그릇'], ['prep']),
                  task('rest', 2, 'WAIT', '양념한 닭고기를 재워두세요.', ['pork'], ['그릇'], ['mix']), *tail('rest')])
    assert result.plan_status == 'READY', result.validation_issues
    tasks = by_id(result)
    assert 'stir:mix-rest' not in tasks
    rested = [t for t in waits(result)]
    assert [t.task_id for t in rested] == ['stir:rest'] and rested[0].duration_sec == 1800


def test_without_a_proposed_wait_the_rest_is_still_split_out():
    result = run([head(), task('mix', 2, 'OTHER', '양념장을 버무려 30분 가량 재워 두세요.', ['pork', 'soy'], ['그릇'], ['prep']),
                  *tail('mix')])
    assert result.plan_status == 'READY', result.validation_issues
    rest = by_id(result)['stir:mix-rest']
    assert rest.task_type == 'PASSIVE' and rest.duration_sec == 1800
