"""Session-local invalidation. No global result cache and no provider calls here."""
from hashlib import sha256
import json


def signature(*parts):return sha256(json.dumps(parts,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()


def invalidate(state,from_stage):
    stages={'input':['recognition_menu_request','recognition_result','recognition_vision','recognition_confirmed','recognition_candidates','recognition_plan','recognition_pending_ingredients','recognition_recommendation_set','recognition_recommendation_page'],
            'ingredients':['recognition_candidates','recognition_plan','recognition_recommendation_set','recognition_recommendation_page'],
            'selection':['recognition_plan']}
    for key in stages[from_stage]:state.pop(key,None)


def new_input(state,token):
    if state.get('recognition_input_token')!=token:
        invalidate(state,'input');state['recognition_input_token']=token
        return True
    return False


def add_usage(state,stats):
    totals=state.setdefault('recognition_totals',{})
    for key in ['vision_calls','llm_calls','embedding_calls','search_calls','extract_calls','elapsed_sec']:
        totals[key]=round(totals.get(key,0)+stats.get(key,0),3)
