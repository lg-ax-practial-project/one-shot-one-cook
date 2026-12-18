"""G02 (12/18): each task gets only the video scene that shows its own food and action.
Hand-made v1.3 analyses only: nothing calls YouTube or Gemini."""
from agent.planning.video_link import match_tasks
from agent.reference_video.analysis import PROMPT_VERSION, SCHEMA_VERSION, VideoStep

VIDEO = {'video_id': 'eIo2BaE6LxI', 'url': 'https://www.youtube.com/watch?v=eIo2BaE6LxI', 'duration_sec': 300}


def ts(sec):
    return f'{sec // 60:02d}:{sec % 60:02d}'


def analysis(scenes, step_map, segments):
    return {'video': dict(VIDEO),
            'observation': {'video_steps': [{'video_step_id': v, 'start_timestamp': ts(a), 'end_timestamp': ts(b),
                                             'action': text, 'visual_evidence': text, 'audio_evidence': None,
                                             'ingredients': foods, 'actions': kinds, 'confidence': conf}
                                            for v, a, b, text, foods, kinds, conf in scenes],
                            'step_map': [{'recipe_step_id': k, 'video_step_id': v} for k, v in step_map]},
            'step_map': [{'recipe_step_id': k, 'video_start_sec': a, 'video_end_sec': b, 'evidence': 'x'}
                         for k, a, b in segments]}


def task(tid, step, action, targets):
    return {'task_id': tid, 'step_key': step, 'action': action, 'targets': targets}


def by_id(rows):
    return {r['task_id']: r for r in rows}


KARAAGE = analysis(
    [('v1', 10, 40, '닭다리살 한입 크기로 썰기', ['닭고기'], ['cut_meat'], 'HIGH'),
     ('v2', 40, 70, '닭고기에 간장·마늘 양념 버무리기', ['닭고기', '간장', '마늘'], ['marinate'], 'HIGH'),
     ('v3', 70, 90, '전분 묻히기', ['닭고기', '전분'], ['coat'], 'HIGH'),
     ('v4', 90, 150, '기름에 튀기기', ['닭고기', '식용유'], ['deep_fry'], 'HIGH')],
    [('s1', 'v1'), ('s2', 'v3'), ('s3', 'v4')],
    [('s1', 10, 40), ('s2', 70, 90), ('s3', 90, 150)])


def test_split_tasks_of_one_step_never_share_a_scene_blindly():
    rows = by_id(match_tasks(KARAAGE, [task('marinate', 's2', 'marinate', ['닭고기', '간장']),
                                       task('coat', 's2', 'coat', ['닭고기', '전분'])]))
    assert (rows['coat']['video_start_sec'], rows['coat']['match_basis']) == (70, 'SOURCE_STEP_SCENE')
    assert (rows['marinate']['video_start_sec'], rows['marinate']['video_end_sec']) == (40, 70)
    assert rows['marinate']['match_basis'] == 'NEIGHBOR_SCENE'
    assert all(r['match_status'] != 'MATCHED_STEP_SHARED' for r in rows.values())


def test_scene_found_elsewhere_in_the_video_when_cooked_in_another_order():
    rows = by_id(match_tasks(KARAAGE, [task('fry', 's1', 'deep_fry', ['닭고기'])]))
    assert rows['fry']['match_basis'] == 'VIDEO_SCENE' and rows['fry']['scene_id'] == 'v4'


def test_wrong_food_or_action_stays_unmatched_with_a_reason():
    rows = by_id(match_tasks(KARAAGE, [task('onion', 's1', 'dice', ['양파']),
                                       task('boil', 's3', 'boil', ['닭고기'])]))
    for r in rows.values():
        assert r['match_status'] == 'UNMATCHED' and r['video_start_sec'] is None
        assert r['unmatched_reason'] == 'NO_SCENE_WITH_TASK_FOOD_AND_ACTION'


def test_uncertain_or_out_of_range_scene_is_never_used():
    bad = analysis([('v1', 10, 40, '썰기', ['닭고기'], ['cut_meat'], 'UNCERTAIN'),
                    ('v2', 280, 400, '썰기', ['닭고기'], ['cut_meat'], 'HIGH')],
                   [('s1', 'v1')], [('s1', 10, 40)])
    row = match_tasks(bad, [task('cut', 's1', 'cut_meat', ['닭고기'])])[0]
    assert row['match_status'] == 'UNMATCHED'


def test_task_without_visible_action_is_not_given_a_scene():
    row = match_tasks(KARAAGE, [task('check', 's3', None, [])])[0]
    assert (row['match_status'], row['unmatched_reason']) == ('UNMATCHED', 'NO_VISIBLE_ACTION')


def test_two_tasks_share_only_a_scene_that_shows_both_actions():
    both = analysis([('v1', 10, 60, '양파와 당근 깍둑썰기', ['양파', '당근'], ['dice'], 'HIGH')],
                    [('s1', 'v1')], [('s1', 10, 60)])
    rows = match_tasks(both, [task('onion', 's1', 'dice', ['양파']), task('carrot', 's1', 'dice', ['당근'])])
    assert all(r['match_status'] == 'MATCHED' for r in rows)
    assert by_id(rows)['onion']['shared_scene_with'] == ['carrot']


def test_schema_records_scene_facts_and_new_version():
    assert PROMPT_VERSION == 'reference-video/1.3' and SCHEMA_VERSION == 'reference-video-map/v1.3'
    assert {'ingredients', 'actions', 'confidence', 'start_timestamp', 'end_timestamp'} <= set(VideoStep.model_fields)


def test_hands_free_wait_or_safety_task_gets_no_scene():
    """P0 12/18 TASK 2: "양념한 닭을 그대로 두세요" was linked to the mixing clip of the step before it."""
    from agent.planning.video_link import task_facts
    plan = {'ingredients': [{'name': '닭고기', 'recipe_id': 'r'}]}
    rest = {'task_id': 'r:t2-rest', 'recipe_id': 'r', 'task_type': 'PASSIVE', 'instruction': '양념에 버무린 닭고기를 30분 두세요.',
            'ingredients': [{'name': '닭고기'}]}
    assert task_facts(rest, {'action': 'WAIT', 'source_instruction': '양념에 버무려 30분 재운다.'}, plan) == \
        {'action': None, 'targets': []}
    safety = {**rest, 'task_id': 'r:safety-x', 'task_type': 'ACTIVE', 'instruction': '닭고기가 속까지 익었는지 확인하세요.'}
    assert task_facts(safety, {'action': 'SAFETY'}, plan)['action'] is None
    mix = {**rest, 'task_id': 'r:t2', 'task_type': 'ACTIVE', 'instruction': '닭고기를 양념에 버무리세요.'}
    assert task_facts(mix, {'action': 'PREP', 'source_instruction': '양념에 버무린다.'}, plan)['action'] is not None
    rows = by_id(match_tasks(KARAAGE, [task('rest', 's2', None, []), task('marinate', 's2', 'marinate', ['닭고기', '간장'])]))
    assert rows['rest']['video_start_sec'] is None and rows['rest']['unmatched_reason'] == 'NO_VISIBLE_ACTION'
    assert rows['marinate']['video_start_sec'] == 40
