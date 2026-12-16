"""Handover v2 live E03 (photo of onions → 양파전): the plan was BLOCKED with RAW_FOOD_WITHOUT_HEAT although the
recipe pan-fries the beef-filled onion ("노릇하게 지져낸다"). 지지다·부치다 were not heat verbs, so the model's
COOK task was relabelled OTHER and the plan had no heating task. No API call here."""
from agent.planning.autogen import HEAT, HEAT_ACTION, bind_source_supplements
from agent.planning.autogen_models import RecipeProposal
from agent.tests.test_autogen import original, proposal


def test_pan_frying_is_heating_and_keeps_its_cook_task():
    raw = original()
    raw['steps'] = [{'instruction': '다진 쇠고기와 두부를 섞어 양파 링에 채운다.'},
                    {'instruction': '양파에 밀가루, 계란물을 묻혀 기름 두른 팬에 노릇하게 지져낸다.'},
                    {'instruction': '접시에 담는다.'}]
    data = proposal()
    cook = next(t for t in data['tasks'] if t['action'] == 'COOK')
    cook['source_step'] = 2
    cook['instruction'] = '팬에 기름을 두르고 옷을 입힌 양파를 올려 노릇하게 지지세요.'
    bound = bind_source_supplements(RecipeProposal.model_validate(data), raw)
    assert next(t for t in bound.tasks if t.local_id == cook['local_id']).action == 'COOK'


def test_pan_fry_verbs_match_only_as_verbs():
    for text in ['노릇하게 지진다.', '앞뒤로 지져낸다.', '지단을 부친다.', '지단을 부쳐 채썬다.', '노릇하게 지지세요.']:
        assert HEAT.search(text) and HEAT_ACTION.search(text), text
    for text in ['유부가 넘어지지 않게 담는다.', '알이 깨지지 않게 올린다.', '멍울이 지지 않도록 푼다.', '응어리지지 않게 섞는다.']:
        assert not HEAT.search(text) and not HEAT_ACTION.search(text), text
    # A purpose clause ("부치기 쉽도록") grounds heating but is not itself a heating operation.
    assert HEAT.search('전으로 부치기 쉽도록 썬다.') and not HEAT_ACTION.search('전으로 부치기 쉽도록 썬다.')
