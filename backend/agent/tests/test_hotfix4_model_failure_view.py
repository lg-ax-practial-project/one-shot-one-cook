"""Hotfix v4 item 3: a model failure is explained on the plan screen, the preview is told apart from a
startable plan, and the retry is manual and capped. Scripted provider, no paid call."""
import pytest

from agent.planning.runtime import ExternalFailure
from agent.planning.servings import ANALYSIS_CACHE
from agent.tests.test_planning_phase2_refinement import Scripted, plan_with, recorded_proposal
from playground.plan_view import preview_status


@pytest.fixture(autouse=True)
def fresh_cache():
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


def output_of(plan):
    return {'plan': plan.model_dump(mode='json'), 'plan_status': plan.plan_status}


def test_timeout_preview_is_explained_and_retryable():
    provider = Scripted(ExternalFailure('LLM_TIMEOUT_OR_CONNECTION', transient=True))
    plan, _ = plan_with(provider)
    status = preview_status(output_of(plan))
    assert provider.calls == 1  # no automatic second call
    assert status['retryable'] and status['codes'] == ['LLM_TIMEOUT_OR_CONNECTION']
    assert '시작할 수 없어요' in status['text'] and '일시적으로 응답하지 않았습니다' in status['reason']


def test_configuration_failure_preview_is_not_offered_a_retry():
    plan, _ = plan_with(Scripted(ExternalFailure('LLM_AUTHENTICATION')))
    status = preview_status(output_of(plan))
    assert status and not status['retryable']


def test_model_analysed_plan_is_not_a_preview():
    plan, _ = plan_with(Scripted(recorded_proposal()))
    assert preview_status(output_of(plan)) is None


def test_plan_tab_video_search_runs_only_on_the_button():
    from unittest.mock import MagicMock
    from playground import user_flow_panel
    output = {'plan': {'recipes': [{'recipe_id': 'MF-8-v1', 'version': 1}, {'recipe_id': 'ext-1', 'origin': 'external'}]}}
    assert user_flow_panel.plan_recipes(output) == [{'recipe_id': 'MF-8-v1', 'recipe_version': 1}]
    st = MagicMock()
    st.session_state = {}
    st.button.return_value = False
    user_flow_panel.render_plan_videos(st, output)
    assert 'flow_video_requested' not in st.session_state
