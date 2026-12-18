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
    assert any(t.label=='SAFETY' and t.task_id.endswith('safety-core-temperature') and '속까지' in t.instruction for t in plan.cooking_tasks)
    # Final hygiene simplification: no hand-wash / tool-wash / start hygiene tasks; the knife/board stays dirty.
    assert not any(t.task_id.split(':')[1].startswith(('wash-','handwash-','hygiene-')) for t in plan.cooking_tasks)
    knife=next(t for t in plan.required_tools if t.tool_id.endswith('ut-knife'))
    assert knife.cleaning_required is True and knife.cleaning_tasks==[] and knife.cleaning_instruction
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


def test_unknown_servings_keeps_original_quantities_without_claiming_scaling():
    # TASK-3 (approved 2026-12-11): unknown base servings is the KEEP_ORIGINAL mode, not a blocking issue.
    plan,_=run_planning(request(base_servings={}),repository=Repository(),runtime=runtime())
    carrot=next(x for x in plan.ingredients if x['key']=='carrot')
    assert carrot['original_quantity']==Decimal('0.5')==carrot['adjusted_quantity']
    analysis=next(x for x in plan.recipe_analysis if x.get('kind')=='autogenerated-plan/v1')
    base=analysis['base_servings']['unit-source']
    assert base['mode']=='KEEP_ORIGINAL' and base['amounts_scaled'] is False and base['value'] is None
    assert any(n['code']=='SERVINGS_KEPT_ORIGINAL' and n['kind']=='CONDITIONAL' for n in analysis['notices'])
    assert all('사용량: ' not in t.instruction for t in plan.cooking_tasks)
    assert any('사용량(원문 분량, 인분 환산 안 함)' in t.instruction for t in plan.cooking_tasks)


@pytest.mark.parametrize('bases',[{'other':2},{'unit-source':0},{'unit-source':-1},{'unit-source':'NaN'}])
def test_unconfirmed_or_invalid_base_cannot_enter_request(bases):
    with pytest.raises(ValidationError):PlanningRequest.model_validate(request(base_servings=bases))


def test_reference_only_contract_cannot_silently_become_executable():
    with pytest.raises(ValidationError):PlanningRequest.model_validate(request(guide_mode='reference'))


def test_missing_operation_repairs_once_without_weakening_validation():
    broken=proposal();broken['tasks']=[broken['tasks'][0],broken['tasks'][2]]
    p=Provider([broken,proposal()]);plan,_=run_planning(request(),repository=Repository(),runtime=runtime(p))
    assert p.calls==2 and plan.plan_status=='READY'


def test_persistent_omission_is_recovered_with_a_conditional_source_task():
    # TASK-2 (approved 2026-12-11): a persistent omission no longer discards the whole plan. The good
    # tasks are kept and the omitted heating operation is added verbatim from the source, CONDITIONAL.
    broken=proposal();broken['tasks'][1]['action']='OTHER'
    p=Provider([broken]);plan,_=run_planning(request(),repository=Repository(),runtime=runtime(p))
    assert p.calls==2
    analysis=next(x for x in plan.recipe_analysis if x.get('kind')=='autogenerated-plan/v1')
    fallback={k:v for k,v in analysis['tasks'].items() if v.get('recovery')}
    assert fallback and all(v['recovery']['status']=='CONDITIONAL' for v in fallback.values())
    assert {v['action'] for v in fallback.values()}=={'COOK'}
    assessment=analysis['execution_assessment']
    assert assessment['generation']['status']=='RECOVERED_WITH_SOURCE_FALLBACK'
    assert assessment['start']['agent']=='ALLOWED_WITH_CONDITIONS'
    gate=next(t for t in plan.cooking_tasks if t.task_id.endswith('safety-core-temperature'))
    assert set(fallback)<=set(gate.depends_on)
    assert all(t.task_id in {x.task_id for x in plan.cooking_tasks} for t in plan.cooking_tasks if t.label!='SAFETY')


def test_code_fixes_absorb_reference_errors_without_a_repair_call():
    # TASK-2: duplicate ids, dangling parents, an already-listed "extra" ingredient, a missing key that the
    # source names, and a safety claim in an observation are fixed in code. No model call is spent.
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
    provider=Provider([broken])
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(provider))
    assert provider.calls==1
    assert plan.plan_status=='READY'
    analysis=next(x for x in plan.recipe_analysis if x.get('kind')=='autogenerated-plan/v1')
    log=analysis['generation_recovery']['unit-source']
    assert {f['code'] for f in log['code_fixes']}>={'DUPLICATE_TASK','DEPENDENCY_REFERENCE','EXTRA_INGREDIENT_ALREADY_LISTED',
                                                    'INGREDIENT_COVERAGE','OBSERVATION_CANNOT_CERTIFY_SAFETY'}
    assert log['repair']=='NOT_NEEDED' and log['final_errors']==[]
    assert analysis['execution_assessment']['generation']['status']=='RECOVERED'
    assert not any('속까지' in d.get('completion_condition','') for d in analysis['tasks'].values())


def test_repair_receives_code_fixed_proposal_and_only_unfixable_targets():
    broken=proposal();broken['tasks'][1]['instruction']='팬의 재료를 저어 주세요.'
    broken['tasks'][1]['depends_on']=['missing']

    class InspectingProvider(Provider):
        def structured(self,system,data,schema,timeout):
            if self.calls:
                previous=data['previous']['recipes'][0]
                cook=next(t for t in previous['tasks'] if t['local_id']=='cook')
                assert 'missing' not in cook['depends_on']  # already fixed in code
                assert data['repair_only']=={'unit-source':['COOKING_INSTRUCTION_MISSING']}
                assert [t['task_id'] for t in data['repair_targets']['unit-source']]==['cook']
            return super().structured(system,data,schema,timeout)

    provider=InspectingProvider([broken,proposal()])
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(provider))
    assert provider.calls==2 and plan.plan_status=='READY'
    assert sum(task.task_id=='unit-source:prep-veg' for task in plan.cooking_tasks)==1


def test_failed_repair_call_keeps_good_tasks_and_falls_back_to_the_source():
    from agent.planning.runtime import ExternalFailure
    broken=proposal();broken['tasks'][1]['instruction']='팬의 재료를 저어 주세요.'

    class FailingRepair(Provider):
        def structured(self,system,data,schema,timeout):
            if self.calls:
                self.calls+=1;raise ExternalFailure('LLM_TIMEOUT_OR_CONNECTION')
            return super().structured(system,data,schema,timeout)

    provider=FailingRepair([broken])
    plan,_=run_planning(request(),repository=Repository(),runtime=runtime(provider))
    analysis=next(x for x in plan.recipe_analysis if x.get('kind')=='autogenerated-plan/v1')
    assert plan.cooking_tasks and analysis['generation_recovery']['unit-source']['repair']=='FAILED:LLM_TIMEOUT_OR_CONNECTION'
    cook=analysis['tasks']['unit-source:cook']
    assert cook['recovery']['status']=='CONDITIONAL'
    assert '볶는다' in next(t.instruction for t in plan.cooking_tasks if t.task_id=='unit-source:cook')
    assert 'unit-source:serve' in analysis['tasks'] and not analysis['tasks']['unit-source:serve'].get('recovery')


def test_unsafe_source_restricts_only_that_task_and_its_dependents():
    import agent.tests.test_autogen as mod
    raw=original();raw['steps'].append({'instruction':'락스로 그릇을 헹군다.'})
    broken=proposal()
    broken['tasks'].append({**broken['tasks'][2],'local_id':'rinse','source_step':3,'action':'OTHER',
                            'instruction':'락스로 그릇을 헹구세요.','depends_on':['serve'],'ingredient_keys':[]})

    class Repo(Repository):
        def get_original(self,rid):return deepcopy(raw)
    plan,_=run_planning(request(),repository=Repo(),runtime=runtime(Provider([broken])))
    analysis=next(x for x in plan.recipe_analysis if x.get('kind')=='autogenerated-plan/v1')
    assessment=analysis['execution_assessment']
    assert plan.plan_status=='LIMITED' and plan.cooking_tasks
    assert assessment['tasks']['unit-source:rinse']['status']=='RESTRICTED'
    assert assessment['tasks']['unit-source:cook']['status']=='OK'
    assert assessment['start']['agent']=='ALLOWED_UNTIL_RESTRICTION'
    assert assessment['start']['integration_gap'] is True
    assert '락스' not in next(t.instruction for t in plan.cooking_tasks if t.task_id=='unit-source:rinse')


def test_auxiliary_failure_does_not_block(monkeypatch):
    import agent.planning.appliance.guidance as guidance
    def boom(*args,**kwargs):raise RuntimeError('guide store down')
    monkeypatch.setattr(guidance,'plan_appliance_guidance',boom)
    plan,_=run_planning(request(appliance_ids=['catalog:BEF3WBQT']),repository=Repository(),runtime=runtime())
    analysis=next(x for x in plan.recipe_analysis if x.get('kind')=='autogenerated-plan/v1')
    assert plan.plan_status=='READY'
    assert any(n['code']=='AUXILIARY_FAILED' for n in analysis['notices'])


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
    assert any(i.code=='SAFETY_CONFIRMATION_MISSING' for i in validate_generated(state))
    # A knife that cut raw meat may not be reused for other food after it unless that task tells the user to wash
    # or swap it (the only allowed exception now that there is no wash task).
    state=generated_state();serve=next(t for t in state['cooking_tasks'] if t.task_id.endswith(':serve'))
    serve.tool_ids=serve.tool_ids+['unit-source:ut-knife']
    assert any(i.code=='CROSS_CONTAMINATION_ORDER' for i in validate_generated(state))
    state['recipe_analysis'][0]['tasks'][serve.task_id]['hygiene']={'reason':'RAW_CUT_TOOL_REUSE'}
    assert not any(i.code=='CROSS_CONTAMINATION_ORDER' for i in validate_generated(state))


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
