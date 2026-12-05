"""Dependency-injected synthetic proof only. Never imported by live repositories."""
from copy import deepcopy
import json
from pathlib import Path
from agent.planning.appliances import FixtureApplianceProvider
from agent.planning.runtime import RequestRuntime
from agent.entrypoints import run_plan_detailed

ROOT=Path(__file__).resolve().parents[1]


class TestRepository:
    data_mode='live'
    def __init__(self,recipes):self.recipes={r['recipe_id']:deepcopy(r) for r in recipes}
    def get_original(self,rid):return deepcopy(self.recipes.get(rid))
    def get_curated(self,rid):return deepcopy(self.recipes.get(rid))


def proof(recipe,scenario):
    recipe=deepcopy(recipe)
    recipe['source'].update(kind='team_curated',reference='TEST_FIXTURE/'+scenario,checked_by='synthetic-cooking-contract-test')
    recipe['verification']['scope']='TEST_FIXTURE: not a cooking recipe or real device proof'
    policies={t['task_id']:{'min_elapsed_sec':0,'confirmation':'NONE','optional_vision':True,'appliance_finish_required':True}
              for t in recipe['planning']['tasks']}
    checkpoints=json.loads((Path(__file__).with_name('vision_checkpoints.json')).read_text(encoding='utf-8'))
    for local in policies:
        checkpoint=checkpoints.get(recipe['recipe_id']+':'+local)
        if checkpoint:policies[local]['vision_checkpoint']=deepcopy(checkpoint)  # TEST_FIXTURE checkpoint data
    recipe['cooking']={'schema_version':'cooking-policy/v1','recipe_version':recipe['recipe_version'],
        'source':deepcopy(recipe['source']),'verification':{'verified':True},'task_policies':policies}
    for req in recipe['planning'].get('appliance_requirements',[]):
        req['cooking_condition']['source'].update(kind='team_curated',reference='TEST_FIXTURE/'+scenario)
    return recipe


def read_recipe(name):return json.loads((ROOT/'recipes'/name).read_text(encoding='utf-8'))


def build_test_case(scenario):
    if scenario not in {'F1','F2','F3','F4','F5','F6','F7','F8'}:raise ValueError('unknown scenario')
    capacities={};provider=None;appliance_ids=[]
    if scenario in {'F2','F4'}:
        oven=proof(read_recipe('fixture-oven-plan.json'),scenario)
        recipes=[oven];provider=FixtureApplianceProvider()
        for raw in provider.specs:
            raw['source'].update(kind='team_curated',reference='TEST_FIXTURE/'+scenario)
            raw['_selection_origin']='registered'
        for rule in provider.rules:
            rule.source.kind='team_curated';rule.source.reference='TEST_FIXTURE/'+scenario
        appliance_ids=['fixture:oven']
        if scenario=='F4':
            microwave=proof(read_recipe('fixture-oven-plan.json'),scenario)
            microwave['recipe_id']='test-microwave-plan'
            condition=json.loads((ROOT/'appliance_conditions/microwave.json').read_text(encoding='utf-8'))
            condition['source'].update(kind='team_curated',reference='TEST_FIXTURE/'+scenario)
            condition['weight_ingredient_keys']=['food']
            microwave['planning']['appliance_requirements']=[{'requirement_id':'mw-setting','appliance_type':'microwave',
                'task_ids':['heat-a','heat-b'],'cooking_condition':condition}]
            recipes.append(microwave);appliance_ids.append('fixture:mw')
    else:
        first=proof(read_recipe('fixture-prep-a.json'),scenario)
        first['planning']['tasks'][1]['required_resources']={'manual:burner:1':1}
        first['planning']['tasks'][1]['duration_sec']=5
        recipes=[first]
        if scenario=='F3':recipes.append(proof(read_recipe('fixture-prep-b.json'),scenario))
        if scenario=='F5':
            first['cooking']['task_policies']['wait'].update(min_elapsed_sec=30,confirmation='SAFETY_REQUIRED',
                confirmation_code='TEST_SAFETY_CONFIRMATION',confirmation_instruction='가상 시험의 안전 확인 항목을 명시적으로 확인합니다.')
        if scenario=='F6':
            first['cooking']['task_policies']['prep'].update(confirmation='USER_CONFIRMATION',
                confirmation_code='TEST_USER_CONFIRMATION',confirmation_instruction='합성 시험의 준비 상태를 직접 확인합니다.')
    payload={'recipe_ids':[r['recipe_id'] for r in recipes],'servings':2,'preferences':{},'appliance_ids':appliance_ids}
    if scenario=='F7':
        output=run_plan_detailed(payload,data_mode='fixture')
    elif scenario=='F8':
        output=run_plan_detailed({**payload,'servings':0},data_mode='fixture')
    else:
        output=run_plan_detailed(payload,repository=TestRepository(recipes),appliance_provider=provider,
                                 capacities=capacities,runtime=RequestRuntime())
    return {'session_id':'test-session-'+scenario,'plan_id':'test-planning-job-'+scenario,'plan_version':0,
            'plan':output,'context':{'data_origin':'TEST_FIXTURE','capacities':capacities}}
