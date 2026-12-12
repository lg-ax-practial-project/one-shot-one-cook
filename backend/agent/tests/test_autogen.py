from copy import deepcopy
from decimal import Decimal
import pytest
from pydantic import ValidationError

from agent.planning.autogen import generate,validate_generated,proposal_errors,risk_rule
from agent.planning.autogen_models import RecipeProposal
from agent.planning.graph import run_planning
from agent.planning.runtime import RequestRuntime,BudgetLimits
from agent.planning.schemas import PlanningRequest


def original():
    return {'recipe_id':'unit-source','dish_id':'unit-dish','version':1,'title':'단위 테스트 조리법',
        'base_servings':None,'verification':'imported','source':{'kind':'unit_test_not_real_recipe'},
        'ingredients':[{'key':'beef','name':'쇠고기','amount_text':'200g'},
                       {'key':'potato','name':'감자','amount_text':'2개'},
                       {'key':'carrot','name':'당근','amount_text':'1/2개'}],
        'steps':[{'instruction':'쇠고기와 감자, 당근을 썰어 팬에 볶는다.'},{'instruction':'그릇에 담는다.'}]}


def proposal():
    def task(key,step,action,tools,parents):
        return {'local_id':key,'source_step':step,'action':action,'instruction':{'PREP':'재료를 썰어 별도 용기에 담으세요.',
            'COOK':'팬에 재료를 넣고 볶으세요.','SERVE':'그릇에 담으세요.'}[action],
            'ingredient_keys':['beef','potato','carrot'],'tools':tools,'depends_on':parents,
            'estimated_min_sec':None,'estimated_max_sec':None,'completion_condition':'원문에서 요구한 상태',
            'completion_quote':None}
    return {'recipe_id':'unit-source','recipe_version':1,'extra_ingredients':[],
            'tasks':[task('prep',1,'PREP',['칼','도마'],[]),task('cook',1,'COOK',['팬','주걱'],['prep']),
                     task('serve',2,'SERVE',['그릇'],['cook'])]}


class Provider:
    model='unit-test-no-api'
    def __init__(self,outputs=None):self.outputs=outputs or [proposal()];self.calls=0
    def ready(self):pass
    def structured(self,system,data,schema,timeout):
        self.calls+=1
        return {'recipes':[deepcopy(self.outputs[min(self.calls-1,len(self.outputs)-1)])]},{}


class Repository:
    data_mode='live'
    def get_original(self,rid):return original() if rid=='unit-source' else None
    def get_curated(self,rid):raise AssertionError('automatic mode must not require curated data')


def runtime(provider=None):return RequestRuntime(llm=provider or Provider(),limits=BudgetLimits(recipe_calls=2))
def request(**changes):return {'recipe_ids':['unit-source'],'servings':2,'preferences':{},'appliance_ids':[],
                             'auto_generate':True,'base_servings':{'unit-source':4},**changes}


def test_real_request_base_servings_and_fraction_scaling_without_llm_quantities():
    plan,trace=run_planning(request(),repository=Repository(),runtime=runtime())
    assert plan.plan_status=='READY' and plan.cooking_tasks
    amounts={x['key']:x['adjusted_quantity'] for x in plan.ingredients}
    assert amounts=={'beef':Decimal(100),'potato':Decimal(1),'carrot':Decimal('0.25')}
    assert original()['ingredients'][2]['amount_text']=='1/2개'
    assert any(t.label=='SAFETY' and '75℃' in t.instruction for t in plan.cooking_tasks)
    assert any(t.task_id.endswith('wash-prep') for t in plan.cooking_tasks)
    assert all(s.kind=='llm_extracted' for s in plan.sources)
    assert plan.recipe_analysis[0]['human_reviewed'] is False
    assert plan.recipe_analysis[0]['cooking_handoff']['status']=='ADAPTER_REQUIRED'
    assert [t['node'] for t in trace]==['load_context','resolve_recipes','generate_plan','validate_plan']


def test_fixed_recipe_cannot_be_scaled_by_overriding_its_servings():
    class FixedRepository(Repository):
        def get_original(self, rid):
            recipe = super().get_original(rid)
            recipe["source"]["scaling_mode"] = "고정"
            recipe["base_servings"] = 4
            return recipe

    provider = Provider()
    plan, _ = run_planning(
        request(servings=2, base_servings={"unit-source": 2}),
        repository=FixedRepository(), runtime=runtime(provider),
    )
    assert plan.plan_status == "LIMITED"
    assert any(issue.code == "FIXED_SERVINGS" for issue in plan.validation_issues)
    assert not plan.calculation_trace and not plan.cooking_tasks
    assert provider.calls == 0


def test_unknown_servings_keeps_original_quantities_and_nonempty_limited_tasks():
    plan,_=run_planning(request(base_servings={}),repository=Repository(),runtime=runtime())
    assert plan.plan_status=='LIMITED' and plan.cooking_tasks
    assert next(x for x in plan.ingredients if x['key']=='carrot')['original_quantity']==Decimal('0.5')
    assert any(x.code=='BASE_SERVINGS_UNKNOWN' for x in plan.validation_issues)


@pytest.mark.parametrize('bases',[{'other':2},{'unit-source':0},{'unit-source':-1},{'unit-source':'NaN'}])
def test_unconfirmed_or_invalid_base_cannot_enter_request(bases):
    with pytest.raises(ValidationError):PlanningRequest.model_validate(request(base_servings=bases))


def test_reference_only_contract_cannot_silently_become_executable():
    with pytest.raises(ValidationError):PlanningRequest.model_validate(request(guide_mode='reference'))


def test_missing_operation_repairs_once_without_weakening_validation():
    broken=proposal();broken['tasks']=[broken['tasks'][0],broken['tasks'][2]]
    p=Provider([broken,proposal()]);plan,_=run_planning(request(),repository=Repository(),runtime=runtime(p))
    assert p.calls==2 and plan.plan_status=='READY'


def test_persistent_omission_does_not_produce_ready():
    broken=proposal();broken['tasks'][1]['action']='OTHER'
    p=Provider([broken]);plan,_=run_planning(request(),repository=Repository(),runtime=runtime(p))
    assert p.calls==2 and not plan.execution_ready
    assert any(i.code=='AUTOGEN_SOURCE_VALIDATION' for i in plan.validation_issues)


def test_repair_receives_original_proposal_and_specific_validation_targets():
    broken=proposal()
    broken['tasks'][1].update(
        local_id='prep', depends_on=['missing'],
        completion_condition='속까지 익었는지 확인하세요.',
    )
    broken['extra_ingredients']=[{
        'name':'감자','step':1,'quote':'원문에 없는 재료 인용','amount_text':None,
    }]
    for task in broken['tasks']:
        task['ingredient_keys'].remove('carrot')

    class InspectingProvider(Provider):
        def structured(self,system,data,schema,timeout):
            if self.calls:
                assert data['previous']=={'recipes':[broken]}
                assert {target['field'] for target in data['repair_targets']['unit-source']} == {
                    'ingredient_keys','local_id,depends_on','extra_ingredients,ingredient_keys','completion_condition',
                }
            return super().structured(system,data,schema,timeout)

    provider=InspectingProvider([broken,proposal()])
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(provider))
    assert provider.calls==2
    assert plan.plan_status=='READY'
    assert sum(task.task_id=='unit-source:prep-veg' for task in plan.cooking_tasks)==1


def test_wrong_fraction_or_new_amount_cannot_be_injected_into_instructions():
    p=proposal();p['tasks'][0]['instruction']='당근을 1개 사용하세요.'
    assert 'INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED' in proposal_errors(RecipeProposal.model_validate(p),original())


def test_llm_free_text_dose_is_discarded_and_python_fraction_is_the_only_dose():
    p=proposal();p['tasks'][0]['instruction']='당근 1개를 썰어 준비하세요.'
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(Provider([p])))
    assert plan.execution_ready
    assert next(x for x in plan.ingredients if x['key']=='carrot')['adjusted_quantity']==Decimal('0.25')
    assert not any('당근 1개' in t.instruction for t in plan.cooking_tasks)


def test_inexact_optional_observation_quote_is_rejected_without_fabricating_source_fact():
    p=proposal();p['tasks'][1]['completion_quote']='원본에 없는 관찰 문구'
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(Provider([p])))
    assert plan.cooking_tasks
    detail=plan.recipe_analysis[0]['tasks']['unit-source:cook']
    assert detail['completion_origin']=='AI_SUGGESTED' and detail['completion_quote'] is None
    assert any(n['code']=='COMPLETION_CITATION_REJECTED' for n in plan.recipe_analysis[0]['notices'])


def generated_state():
    state={'request':PlanningRequest.model_validate(request()).model_dump(),'original_recipes':[original()],
           'validation_issues':[],'capacities':{},'data_mode':'live'}
    return {**state,**generate(state,runtime())}


def test_safety_record_and_hygiene_cannot_be_deleted_to_force_ready():
    state=generated_state()
    state['recipe_analysis'][0]['tasks']['unit-source:safety-core-temperature']['safety_requirements']=[]
    assert any(i.code=='SAFETY_MEASUREMENT_MISSING' for i in validate_generated(state))
    state=generated_state();state['cooking_tasks']=[t for t in state['cooking_tasks'] if not t.task_id.endswith('wash-prep')]
    assert any(i.code=='CROSS_CONTAMINATION_WASH_MISSING' for i in validate_generated(state))


def test_unsafe_graph_and_missing_tools_are_rejected():
    p=proposal();p['tasks'][0]['depends_on']=['serve'];p['tasks'][1]['tools']=[]
    errors=proposal_errors(RecipeProposal.model_validate(p),original())
    assert 'INVALID_DAG' in errors and 'TOOL_MISSING' in errors


def test_explicit_missing_tool_blocks_instead_of_faking_inventory():
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(),capacities={'tool:knife':0})
    assert plan.plan_status=='BLOCKED' and any(i.code=='RESOURCE_CAPACITY' for i in plan.validation_issues)


def test_mixed_raw_meat_and_vegetable_prep_is_separated_before_reuse():
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime())
    detail=plan.recipe_analysis[0]['tasks']
    prep=[v['ingredient_keys'] for v in detail.values() if v.get('action')=='PREP']
    assert ['beef'] in prep and ['potato','carrot'] in prep
    assert all(not ('beef' in keys and 'carrot' in keys) for keys in prep)


def test_seafood_condiment_is_not_mistaken_for_raw_shellfish():
    assert risk_rule({'ingredients':[{'name':'굴소스'}]}) is None
    assert risk_rule({'ingredients':[{'name':'연어'}]})[1]['temperature_c']==85


def test_free_text_digits_only_for_ordinals_and_source_quoted_times():
    from agent.planning.autogen import grounded_free_text
    steps=[{'instruction':'양념에 약 30분 재우고 3-4분 튀긴다.'}]
    assert not any(c.isdigit() for c in grounded_free_text('1차로 튀긴 뒤 2번째로 다시 튀기세요.',steps,1))
    assert not any(c.isdigit() for c in grounded_free_text('30분 이상 재우고 3-4분 튀기세요.',steps,1))
    assert '10분' in grounded_free_text('10분 재우세요.',steps,1)          # time not in the cited source step
    assert '200g' in grounded_free_text('닭고기 200g을 넣으세요.',steps,1)  # quantities remain code-owned


def test_listed_powder_is_not_duplicated_as_supplement():
    from agent.planning.autogen import bind_source_supplements
    from agent.planning.autogen_models import RecipeProposal
    raw=original();raw['ingredients'].append({'key':'starch','name':'전분가루','amount_text':'1컵'})
    raw['steps'][0]['instruction']='쇠고기와 감자, 당근을 썰어 전분가루와 섞고 팬에 볶는다.'
    bound=bind_source_supplements(RecipeProposal.model_validate(proposal()),raw)
    assert all(x.name!='전분' for x in bound.extra_ingredients)


def test_source_cut_length_is_allowed_and_heatless_cook_is_relabelled():
    from agent.planning.autogen import grounded_free_text,bind_source_supplements
    steps=[{'instruction':'굵은 파는 10㎝길이로 썬다.'}]
    assert not any(c.isdigit() for c in grounded_free_text('대파는 10cm 길이로 써세요.',steps,1))
    assert '5cm' in grounded_free_text('대파는 5cm 길이로 써세요.',steps,1)
    raw=original();raw['steps'].append({'instruction':'고기가 익으면 건져 결대로 찢는다.'})
    data=proposal();data['tasks'].append({**data['tasks'][2],'local_id':'shred','source_step':3,'action':'COOK',
        'instruction':'익은 고기를 건져 결대로 찢으세요.','ingredient_keys':['beef'],'depends_on':['serve']})
    bound=bind_source_supplements(RecipeProposal.model_validate(data),raw)
    assert next(t for t in bound.tasks if t.local_id=='shred').action=='OTHER'
    assert next(t for t in bound.tasks if t.local_id=='cook').action=='COOK'


def test_circled_step_reference_is_not_treated_as_quantity():
    from agent.planning.autogen import grounded_free_text
    assert grounded_free_text('②에서 풀어놓은 카레물을 부으세요.',[{'instruction':'②를 붓는다.'}],1)=='②에서 풀어놓은 카레물을 부으세요.'

@pytest.mark.parametrize("servings", [1, 2, 3, 4])
def test_verified_catalog_amount_takes_priority_over_original_text(servings):
    from agent.planning.repository import InlineRecipeRepository

    recipe = original()
    recipe['ingredients'][0].update(amount=0.2, unit='kg', amount_verified=True)
    recipe['ingredients'][1].update(amount=99, unit='개')
    recipe['ingredients'][2].update(amount=0, unit='개', amount_verified=True)

    plan, _ = run_planning({**request(), "servings": servings}, repository=InlineRecipeRepository(recipe), runtime=runtime())

    assert plan.plan_status == 'READY'
    rows = {row['key']: row for row in plan.ingredients}
    assert rows['beef']['amount_text'] == '200g'
    assert rows['beef']['adjusted_quantity'] == Decimal('0.2') * servings / 4
    assert rows['beef']['unit'] == 'kg'
    assert rows['potato']['adjusted_quantity'] == Decimal(2) * servings / 4
    assert rows['carrot']['adjusted_quantity'] == Decimal('0.5') * servings / 4
