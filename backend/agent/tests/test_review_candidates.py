from copy import deepcopy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.cooking.check_schemas import VisionCheckpoint
from agent.planning.schemas import CuratedRecipe
from agent.review.candidates import (ReviewNotes,Fact,CheckProposal,checkpoint_candidate,validate_facts,collect_candidate)
from agent.review.candidates import CandidateRepository,CandidateCheckpoint
from agent.entrypoints import run_plan_detailed
from agent.planning.runtime import RequestRuntime


def test_official_quote_and_variant_scope_never_silently_upgrade():
    notes=ReviewNotes(facts=[Fact(kind='BASE_SERVINGS',value='2인분',quote='준비재료 2인분',source_url='https://example.org/recipe',locator='재료',applicability='EXACT_DB')],checkpoints=[],missing=[])
    valid,rejected=validate_facts(notes,[{'url':'https://example.org/recipe','body':'준비재료 2인분','scope':'RELATED_VARIANT'}])
    assert not rejected and valid[0]['applicability']=='RELATED_VARIANT'
    notes.facts[0].value='3인분'
    assert validate_facts(notes,[{'url':'https://example.org/recipe','body':'준비재료 2인분'}])[0]==[]


def test_checkpoint_keeps_candidate_gate_and_actual_step_reference():
    raw={'recipe_id':'DB-R','steps':[{'step_key':'step-1','instruction':'양파를 투명하게 볶는다.'}]}
    p=CheckProposal(local_task_id='step-1',source_quote='투명하게 볶는다',target='양파',goal='투명하게 볶음',not_yet='흰 양파',expected='투명한 양파',overcook='검은 탄 부분',photo_unverifiable_safety=[])
    item=checkpoint_candidate(p,raw)
    assert item['checkpoint']['source']['kind']=='CANDIDATE'
    assert item['checkpoint']['allowed_extension'] is None
    with pytest.raises(ValidationError):VisionCheckpoint.model_validate(item['checkpoint'])
    p.local_task_id='invented';assert checkpoint_candidate(p,raw) is None


def test_review_package_runs_actual_planning_without_promoting(monkeypatch,repo):
    import agent.review.candidates as module
    raw=repo.get_curated('fixture-prep-a')
    candidate={k:deepcopy(v) for k,v in raw.items() if k in CuratedRecipe.model_fields};candidate['source']={'kind':'llm_extracted'};candidate['verification']={'verified':False}
    original={**raw,'version':raw['recipe_version'],'title':'검수 후보','steps':[{'step_key':t['task_id'],'instruction':t['instruction']} for t in raw['planning']['tasks']]}
    monkeypatch.setattr(module,'structure_recipes',lambda *args:([CuratedRecipe.model_validate(candidate)],[]))
    monkeypatch.setattr(module,'ask',lambda *args:ReviewNotes(facts=[],checkpoints=[],missing=['실조리 검수']))
    result=collect_candidate(original,[],RequestRuntime())
    assert result['review_status']=='CANDIDATE'
    assert result['planning_validation']['plan_status']=='LIMITED'
    assert result['planning_validation']['execution_ready'] is False
    assert result['official_applicable_setting'] is None and result['appliance_model'] is None


@pytest.mark.parametrize('rid',['MF-8-v1','MF-320-v1','FS-2958-v1','FS-1031-v1','FS-1013-v1'])
def test_real_candidate_snapshots_remain_nonready_without_external_calls(rid):
    path=Path(__file__).resolve().parents[1]/'data/review_candidates'/('official-review-'+rid+'.json')
    candidate=json.loads(path.read_text(encoding='utf-8'))
    assert candidate['review_status']=='CANDIDATE'
    repo=CandidateRepository(candidate['original'],candidate['curated_candidate'])
    out=run_plan_detailed({'recipe_ids':[rid],'servings':2,'preferences':{},'appliance_ids':[]},repository=repo,runtime=RequestRuntime())
    assert out['plan_status']=='LIMITED' and not out['plan']['execution_ready']
    for checkpoint in candidate['vision_checkpoint_candidates']:
        CandidateCheckpoint.model_validate(checkpoint['checkpoint'])
        with pytest.raises(ValidationError):VisionCheckpoint.model_validate(checkpoint['checkpoint'])
