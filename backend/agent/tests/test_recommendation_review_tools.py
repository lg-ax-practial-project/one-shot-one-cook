import copy
import pytest

from agent.recommendation.labels import content_hash, validate_labels
from scripts.convert_recommendation_review import convert_roles, convert_evaluation
from scripts.prepare_recommendation_review import review_rows, representatives


def recipe(rid='R', title='감자요리'):
    return {'recipe_id':rid,'dish_id':'dish-'+rid,'version':1,'title':title,
            'ingredients':[{'key':'potato','name':'감자','amount_text':'1개','group':'주재료'},
                           {'key':'salt','name':'소금','amount_text':'조금','group':'양념'}],
            'steps':[{'instruction':'감자를 익힌다.'}]}


def filled_rows(r):
    rows=list(review_rows([r]))
    for row in rows:
        row.update(role='MAIN' if row['ingredient_key']=='potato' else 'SEASONING',
                   is_required='true', reason='사람이 원문을 확인')
    return rows


def test_roles_roundtrip_preserves_original_and_context():
    r=recipe(); before=copy.deepcopy(r)
    rows=filled_rows(r)
    assert '소금' in rows[0]['all_ingredients'] and '익힌다' in rows[0]['cooking_steps']
    result=convert_roles(rows,[r],'reviewer','snapshot')
    assert result['independently_labeled'] and result['label_author']=='reviewer'
    assert validate_labels(r,result['recipes'][0])['salt']['role']=='SEASONING'
    assert r==before


@pytest.mark.parametrize('failure', ['tamper','duplicate','missing','invalid_bool','blank_role'])
def test_roles_reject_corrupt_or_incomplete_human_input(failure):
    r=recipe(); rows=filled_rows(r)
    if failure=='tamper':rows[0]['amount_text']='100개'
    if failure=='duplicate':rows.append(rows[0])
    if failure=='missing':rows.pop()
    if failure=='invalid_bool':rows[0]['is_required']='yes'
    if failure=='blank_role':rows[0]['role']=''
    with pytest.raises(ValueError):convert_roles(rows,[r],'reviewer','snapshot')


def evaluation_rows():
    return [{'case_id':str(i),'input_kind':'INGREDIENTS','intent':'RECOMMEND',
             'confirmed_ingredients':'감자','selection_mode':'MAIN_SELECTED','main_ingredients':'감자',
             'expected_action':'CANDIDATES','acceptable_menus':'R','evidence':'독립 판단'} for i in range(30)]


def test_evaluation_requires_thirty_real_cases_and_resolves_only_unambiguous_names():
    rows=evaluation_rows(); catalog=[recipe()]
    assert len(convert_evaluation(rows,catalog,'human','snapshot'))==30
    with pytest.raises(ValueError):convert_evaluation(rows[:29],catalog,'human','snapshot')
    rows[0]['acceptable_menus']='감자요리'
    with pytest.raises(ValueError):convert_evaluation(rows,[recipe(),recipe('R2')],'human','snapshot')


def test_evaluation_rejects_duplicate_ids_and_conflicting_gold():
    rows=evaluation_rows(); rows[0]['forbidden_menus']='R'
    with pytest.raises(ValueError):convert_evaluation(rows,[recipe()],'human','snapshot')
    rows=evaluation_rows();rows[1]['case_id']=rows[0]['case_id']
    with pytest.raises(ValueError):convert_evaluation(rows,[recipe()],'human','snapshot')


def test_label_mapping_rejects_stale_hash_and_fake_verification():
    r=recipe(); result=convert_roles(filled_rows(r),[r],'human','snapshot')['recipes'][0]
    result['recipe_content_hash']='0'*64
    with pytest.raises(ValueError):validate_labels(r,result)
    result['recipe_content_hash']=content_hash(r);result['ingredients'][0]['role_verified']=True
    with pytest.raises(ValueError):validate_labels(r,result)


def test_sample_selection_is_stable_and_does_not_mutate_source():
    rows=[recipe(str(i),str(i)) for i in range(40)]; before=copy.deepcopy(rows)
    assert representatives(rows)==representatives(list(reversed(rows)))
    assert len(representatives(rows))==25 and rows==before
