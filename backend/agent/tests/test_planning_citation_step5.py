"""STEP 5 TASK 3: a completion quote grounds the condition when it is exact text of the task's own source step.
The condition itself is a readable restatement and is not required verbatim. Unit fixture, no paid call."""
import pytest

from agent.planning.graph import run_planning
from agent.tests.test_autogen import Provider, Repository, proposal, request, runtime


def detail_for(quote, condition='재료가 볶아져 색이 변했어요.', task_index=1):
    p = proposal()
    p['tasks'][task_index]['completion_quote'] = quote
    p['tasks'][task_index]['completion_condition'] = condition
    plan, _ = run_planning(request(), repository=Repository(), runtime=runtime(Provider([p])))
    analysis = plan.recipe_analysis[0]
    key = 'unit-source:' + p['tasks'][task_index]['local_id']
    rejected = [n for n in analysis['notices'] if n['code'] == 'COMPLETION_CITATION_REJECTED']
    return analysis['tasks'][key], rejected, plan


def test_exact_source_quote_with_a_restated_condition_is_source_grounded():
    detail, rejected, plan = detail_for('팬에 볶는다')
    assert detail['completion_origin'] == 'SOURCE' and detail['completion_quote'] == '팬에 볶는다'
    assert detail['completion_condition'] == '재료가 볶아져 색이 변했어요.' and rejected == []
    assert plan.plan_status == 'READY'


def test_spacing_differences_do_not_break_an_exact_quote():
    detail, rejected, _ = detail_for('팬에  볶는다')
    assert detail['completion_origin'] == 'SOURCE' and rejected == []


@pytest.mark.parametrize('quote', ['원본에 없는 관찰 문구', '그릇에 담는다', '볶', '다.'])
def test_quote_outside_the_task_step_or_too_short_stays_an_ai_suggestion(quote):
    # '그릇에 담는다' is source text, but of another step: it cannot ground this step.
    detail, rejected, _ = detail_for(quote)
    assert detail['completion_origin'] == 'AI_SUGGESTED' and detail['completion_quote'] is None
    assert len(rejected) == 1
