"""Phase 2 follow-up: hand-wash after raw-food hand contact, and parallel cooking run to the end.

Recorded answers (final-20261211) are replayed in-process; no paid call. The Agent Cooking engine runs the plans
end to end; the Backend session service is driven to show what the service can run today (one active task).
"""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agent.entrypoints import handle_cooking_event, start_cooking_session
from agent.planning.evaluation.snapshot import SnapshotRepository
from agent.planning.graph import run_planning
from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.planning.schemas import DetailedPlanningOutput
from agent.planning.servings import ANALYSIS_CACHE
from agent.planning.utensils import is_ancestor
from agent.tests.test_planning_phase2_parallel import OneRecipe, no_wait_recipe, task as proposal_task
from agent.tests.test_planning_phase2_refinement import Scripted

RECORDING = Path(__file__).resolve().parents[1] / 'planning/evaluation/data/recordings/final-20261211.jsonl'
KARAAGE, BEEF_SOUP, CURRY = 'maff-chicken-karaage-v1', 'MF-202-v1', 'MF-8-v1'


@pytest.fixture(autouse=True)
def fresh_cache():
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


def answers(rid):
    """The first recorded proposal and repair for one recipe (the order the graph asks for them)."""
    found = {}
    for line in RECORDING.read_text(encoding='utf-8').splitlines():
        record = json.loads(line)
        kind, _, key = record['loose_key'].partition(':')
        if key == rid and kind not in found:
            found[kind] = record['response']['recipes'][0]
    out = [found['proposal']] + ([found['repair']] if 'repair' in found else [])
    for answer in out:
        for t in answer['tasks']:
            t['tools'] = t['tools'] or ['그릇']
    return out


class PerRecipe(Scripted):
    """Answers by the recipe named in the request data (multi-menu plans ask once per recipe)."""

    def __init__(self, by_recipe):
        super().__init__()
        self.by_recipe, self.used = by_recipe, {}

    def structured(self, system, data, schema, timeout):
        rid = next(r for r in self.by_recipe if r in json.dumps(data, ensure_ascii=False))
        n = self.used.get(rid, 0)
        self.used[rid] = n + 1
        self.calls += 1
        return {'recipes': [deepcopy(self.by_recipe[rid][min(n, len(self.by_recipe[rid]) - 1)])]}, {}


def planned(rids, capacities=None, repository=None, provider=None):
    provider = provider or PerRecipe({r: answers(r) for r in rids})
    runtime = RequestRuntime(llm=provider, limits=BudgetLimits(llm_calls=3, recipe_calls=2, evidence_calls=0, retries=0,
                                                               search_calls=0, extract_calls=0, documents=0))
    request = {'recipe_ids': list(rids), 'servings': 2, 'preferences': {}, 'appliance_ids': [], 'guide_mode': 'detailed',
               'auto_generate': True, 'base_servings': {}}
    plan, _ = run_planning(request, repository=repository or SnapshotRepository(), runtime=runtime, capacities=capacities)
    return plan


def output_of(plan):
    return DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[], execution_trace=[]).model_dump(mode='json')


def by_id(plan):
    return {t.task_id: t for t in plan.cooking_tasks}


# --- hygiene -------------------------------------------------------------------------------------------------

def test_soaking_raw_beef_by_hand_adds_no_hand_wash_task():
    # Final hygiene simplification: no hand-wash / tool-wash tasks. The beef never touches the knife/board, so the
    # radish is cut with a clean knife and no note is needed.
    plan = planned([BEEF_SOUP])
    tasks = by_id(plan)
    assert not any(t.split(':')[1].startswith(('handwash-', 'wash-', 'hygiene-')) for t in tasks)
    assert 'ut-knife' in ' '.join(tasks[BEEF_SOUP + ':t3'].tool_ids)
    assert '세척' not in tasks[BEEF_SOUP + ':t3'].instruction
    assert plan.plan_status == 'READY'


def test_karaage_cuts_ginger_and_garlic_before_the_raw_chicken_instead_of_a_wash():
    plan = planned([KARAAGE])
    tasks = by_id(plan)
    details = plan.recipe_analysis[0]['tasks']
    assert not any(t.split(':')[1].startswith(('handwash-', 'wash-', 'hygiene-')) for t in tasks)
    # t2 (생강·마늘 다지기) and t1 (닭다리살 손질) share the knife/board: the clean cutting goes first.
    assert is_ancestor(KARAAGE + ':t2', KARAAGE + ':t1', tasks)
    assert details[KARAAGE + ':t1']['hygiene']['reason'] == 'RAW_HANDLING_CUT_TOOLS'
    assert not any((details.get(t) or {}).get('hygiene', {}).get('reason') == 'RAW_CUT_TOOL_REUSE' for t in tasks)
    knife = next(t for t in plan.required_tools if t.tool_id.endswith('ut-knife'))
    assert knife.cleaning_required and knife.cleaning_tasks == []
    assert plan.plan_status == 'READY'


def test_a_recipe_without_raw_meat_or_fish_gets_no_hand_wash_task():
    raw = no_wait_recipe()
    proposal = {'recipe_id': raw['recipe_id'], 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
        proposal_task('cut', 1, 'PREP', '감자를 채 써세요.', ['potato'], ['칼', '도마'], []),
        proposal_task('fry', 2, 'COOK', '팬에 식용유를 두르고 감자를 볶으세요.', ['oil'], ['팬', '주걱'], ['cut']),
        proposal_task('serve', 3, 'SERVE', '그릇에 담으세요.', [], ['그릇'], ['fry'])]}
    plan = planned([raw['recipe_id']], repository=OneRecipe(raw), provider=Scripted(proposal))
    assert not [t for t in plan.cooking_tasks if ':handwash-' in t.task_id]


# --- Agent Cooking engine: run to the end -------------------------------------------------------------------

def engine(plan, capacities=None):
    output = output_of(plan)
    from app.services.agent_cooking import agent_plan, context_for
    data = {'session_id': 's1', 'plan_id': 'p1', 'plan_version': 0, 'plan': agent_plan(output), 'context': context_for(output)}
    if capacities:
        data['context']['capacities'] = {**data['context']['capacities'], **capacities}
    response = start_cooking_session(deepcopy(data))
    assert response['event_result']['status'] == 'ACCEPTED', response['event_result']
    box = {'state': response['proposed_state']}
    types = {t['task_id']: t['task_type'] for t in output['plan']['cooking_tasks']}

    def send(kind, task_id, **payload):
        state = box['state']
        progress = next(t for t in state['tasks'] if t['task_id'] == task_id)
        event = {'event_id': str(uuid4()), 'session_id': 's1', 'plan_version': state['plan_version'], 'type': kind,
                 'task_id': task_id, 'task_revision': progress['task_revision'], 'payload': payload}
        result = handle_cooking_event({**deepcopy(data), 'plan_version': state['plan_version'], 'state': state, 'event': event})
        if result['event_result']['status'] == 'ACCEPTED':
            box['state'] = result['proposed_state']
        return result['event_result']

    def complete(task_id):
        progress = next(t for t in box['state']['tasks'] if t['task_id'] == task_id)
        for check in [c for c in progress['checks'] if c['check_status'] == 'PENDING_CONFIRMATION']:
            assert send('check_confirmed', task_id, check_id=check['check_id'], user_confirmed=True)['status'] == 'ACCEPTED'
        return send('task_completed', task_id, user_confirmed=True)

    def active():
        return [t['task_id'] for t in box['state']['tasks'] if t['state'] == 'active']

    def run_all():
        """Start every task the engine accepts; when none starts, finish one active task (a wait last)."""
        overlaps, refused = [], set()
        for _ in range(600):
            if box['state']['session_status'] == 'finished':
                break
            started = False
            for t in [t['task_id'] for t in box['state']['tasks'] if t['state'] == 'pending']:
                result = send('task_started', t)
                if result['status'] == 'ACCEPTED':
                    started = True
                    if len(active()) > 1:
                        overlaps.append(sorted(active()))
                else:
                    refused.add(result['code'])
            if not started:
                current = sorted(active(), key=lambda a: types[a] == 'PASSIVE')
                assert current, 'no task can start and none is active'
                assert complete(current[0])['status'] == 'ACCEPTED'
        return overlaps, refused

    return SimpleNamespace(send=send, complete=complete, active=active, run_all=run_all, box=box, types=types)


def test_engine_runs_wait_and_egg_prep_together_then_joins_and_finishes():
    plan = planned([KARAAGE], capacities={'tool:bowl': 2})
    run = engine(plan, {'tool:bowl': 2})
    hold = {KARAAGE + ':t5', KARAAGE + ':t6'}
    progressed = True
    while progressed:  # everything before the window, one task at a time
        progressed = False
        for t in [t['task_id'] for t in run.box['state']['tasks'] if t['state'] == 'pending' and t['task_id'] not in hold]:
            if run.send('task_started', t)['status'] == 'ACCEPTED':
                assert run.complete(t)['status'] == 'ACCEPTED', t
                progressed = True
    assert run.send('task_started', KARAAGE + ':t5')['status'] == 'ACCEPTED'
    assert run.send('task_started', KARAAGE + ':t6')['status'] == 'ACCEPTED'
    assert sorted(run.active()) == [KARAAGE + ':t5', KARAAGE + ':t6']
    assert run.complete(KARAAGE + ':t6')['status'] == 'ACCEPTED'  # finished while the chicken still rests
    assert run.active() == [KARAAGE + ':t5']
    assert run.send('task_started', KARAAGE + ':t7')['code'] == 'DEPENDENCY_UNMET'  # join waits for the rest
    assert run.complete(KARAAGE + ':t5')['status'] == 'ACCEPTED'  # completion is the user's, not elapsed time
    _, refused = run.run_all()
    assert run.box['state']['session_status'] == 'finished'
    assert refused <= {'DEPENDENCY_UNMET', 'RESOURCE_CONFLICT', 'RESOURCE_UNAVAILABLE', 'TASK_NOT_PENDING'}


def test_engine_runs_the_beef_soup_overlap_to_the_end():
    run = engine(planned([BEEF_SOUP]))
    overlaps, _ = run.run_all()
    assert run.box['state']['session_status'] == 'finished'
    assert [BEEF_SOUP + ':t2', BEEF_SOUP + ':t3'] in overlaps


def test_curry_and_karaage_run_together_and_hands_on_tasks_never_overlap():
    plan = planned([CURRY, KARAAGE])
    assert plan.plan_status == 'READY'
    run = engine(plan)
    overlaps, _ = run.run_all()
    assert run.box['state']['session_status'] == 'finished'
    assert any({t.split(':')[0] for t in o} == {CURRY, KARAAGE} for o in overlaps)
    for o in overlaps:
        assert sum(1 for t in o if run.types[t] == 'ACTIVE') <= 1  # one pair of hands


# --- Backend session service today ---------------------------------------------------------------------------

def test_backend_session_service_runs_one_task_at_a_time(monkeypatch):
    from app.core import config
    from app.services import agent_cooking
    monkeypatch.setattr(config, 'AGENT_COOKING_ENABLED', True)
    output = output_of(planned([CURRY, KARAAGE]))
    output['start_allowed'] = agent_cooking.startable(output, session_id='s1', plan_id='j1')
    assert output['start_allowed'] is True
    session = {'session_id': 's1', 'hold': 'none'}
    agent_cooking.prepare(session, {'job_id': 'j1'}, output)
    session = agent_cooking.start(session)
    most, done = 1, 0
    while session['cooking']['current_actions']:
        most = max(most, [t['state'] for t in session['tasks']].count('active'))
        action = session['cooking']['current_actions'][0]
        body = SimpleNamespace(task_id=action['task_id'], measurement=None, safety_confirmed=True)
        session = agent_cooking.complete(session, body)
        done += 1
    assert done == len(output['plan']['cooking_tasks']) and agent_cooking.finished(session)
    assert most == 1  # _start_next starts the next task only when none is active (change request pending)
