"""STEP 5-C PC live plan (카레라이스 MF-8-v3): step 3 "①의 냄비에 완두를 넣고 ... ②를 붓고" showed only the
knife/board wash as its prerequisite, because circled step numbers were not read as step references."""
from agent.planning.dependencies import task_links

CARRIED = {1: {'쇠고기', '감자', '양파'}, 2: {'카레'}}


def test_circled_step_numbers_are_source_references():
    found = task_links('볶은 재료가 든 냄비에 완두콩을 넣으세요.', 3, CARRIED, source_text='①의 냄비에 완두를 넣고 물을 붓고 끓이다가 ②를 붓고 더 끓인다.',
                       opens_step=True)
    assert found[1] == 'SOURCE_REFERENCE' and found[2] == 'SOURCE_REFERENCE'


def test_a_prepared_result_named_by_its_participle_continues_the_previous_step():
    found = task_links('볶아 놓은 재료가 든 냄비에 완두콩을 넣으세요.', 3, CARRIED, source_text='냄비에 완두를 넣는다.', opens_step=True)
    assert found == {2: 'CONTINUATION'}


def test_circled_numbers_of_later_steps_are_ignored():
    assert task_links('완두콩을 넣으세요.', 2, CARRIED, source_text='③에 넣는다.', opens_step=True) == {}
