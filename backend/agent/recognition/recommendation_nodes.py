"""Recognition owns recommendation execution. Pure policy lives in recommendation/."""
import os

from agent.recommendation.engine import is_pantry, rank_recipes, whole_aromatic
from agent.recommendation.normalization import ingredient_key


def prepare(state):
    legacy=state['request'].kind!='RECOMMEND'
    if legacy:
        from .recommendation_schemas import RecommendationRequest
        names=state.get('ingredients') or [i.name for i in state['request'].ingredients]
        body=RecommendationRequest(confirmed_ingredients=names,selection_mode='ALL_AVAILABLE',
                                   hard_constraints=state.get('text_conditions') or {},
                                   semantic_query=state.get('semantic_query')).model_dump()
    else:
        body=state['request'].recommendation.model_dump()
    names=list({ingredient_key(n):n.strip() for n in body['confirmed_ingredients']}.values())
    body['confirmed_ingredients']=names
    if body['intent']=='OUT_OF_SCOPE':
        return {'recommendation_result':{'status':'OUT_OF_SCOPE','issues':['FOOD_REQUEST_REQUIRED']},'route':'recommendation_finalize'}
    if body['intent'] in {'GENERAL','DISH'}:
        return {'recommendation_result':{'status':'WAIT_INPUT','issues':['DISH_OR_RECOMMENDATION_DETAILS_REQUIRED']},'route':'recommendation_finalize'}
    if len(names)>=2 and body['selection_mode'] is None:
        return {'recommendation_result':{'status':'WAIT_INPUT','issues':[],
                'selection':{'modes':['MAIN_SELECTED','ALL_AVAILABLE'],'ingredients':names,
                             'suggested_main_ingredients':names[:1],'suggestion_verified':False}},
                'route':'recommendation_finalize'}
    aromatics=[n for n in names if whole_aromatic(n)]
    if names and all(is_pantry(n) for n in names) and aromatics:
        # v3 TASK 2.2: a whole aromatic (마늘) can be the main ingredient of a dish (마늘장아찌). Search only for
        # recipes that use it as their main ingredient; with none, fall back to asking for a main ingredient below.
        body.update(selection_mode='MAIN_SELECTED',main_ingredients=aromatics,aromatic_probe=True)
    elif names and all(is_pantry(n) for n in names):
        # Only salt/sugar/oil-like staples: no dish can be chosen from them, so ask for a main ingredient.
        # v3 TASK 1.1: the recognised staples are kept so the next input can add a main ingredient to them.
        return {'recommendation_result':{'status':'WAIT_INPUT','issues':['NON_SEASONING_INGREDIENT_REQUIRED'],
                                         'confirmed_ingredients':names},
                'legacy_recommendation':legacy,'route':'recommendation_finalize'}
    origin='COMPATIBILITY' if state.get('compatibility') or legacy else 'USER'
    if body.get('aromatic_probe'):
        origin='AROMATIC_ONLY'
    elif len(names)==1 and body['selection_mode'] is None:
        body.update(selection_mode='MAIN_SELECTED',main_ingredients=names);origin='DEFAULT_SINGLE_INGREDIENT'
    elif not names:
        origin='NO_INGREDIENTS'
    body['role_mode']=os.getenv('RECOMMEND_ROLE_MODE','HEURISTIC').strip().upper()
    body['popularity_enabled']=os.getenv('RECOGNITION_POPULARITY_ENABLED','false').lower()=='true'
    if not names and not body.get('semantic_query') and not body['popularity_enabled']:
        # Without ingredients, taste or measured popularity the order would be catalog ID order:
        # ask for input instead of presenting an arbitrary list as a recommendation.
        return {'recommendation_result':{'status':'WAIT_INPUT','issues':['INGREDIENTS_OR_PREFERENCES_REQUIRED']},
                'route':'recommendation_finalize'}
    return {'recommendation_request':body,'legacy_recommendation':legacy,
            'recommendation_selection':{'origin':origin,'user_confirmed':origin=='USER'},
            'route':'recommendation_retrieve'}


def retrieve(state,repository,runtime):
    data=repository.recommendation_data(state['recommendation_request'],runtime)
    return {'recommendation_data':data}


def rank(state):
    data=state['recommendation_data']
    result=rank_recipes(data['recipes'],state['recommendation_request'],
                        labels=data.get('labels',[]),popularity=data.get('popularity',[]))
    ranked=result['ranked_candidates']
    request=state['recommendation_request']
    if not request['confirmed_ingredients'] and not request.get('semantic_query') and not result['popularity_comparable']:
        ranked=result['ranked_candidates']=result['candidates']=result['estimated_candidates']=[]
        result.update(status='WAIT_INPUT',selection=state.get('recommendation_selection',{}),
                      data_status=data.get('data_status',{}),issues=['INGREDIENTS_OR_PREFERENCES_REQUIRED'],
                      recipe_snapshots={})
        return {'recommendation_result':result}
    if request.get('aromatic_probe') and not ranked:
        # No recipe uses the aromatic as its main ingredient: same guide as a seasoning-only input.
        return {'recommendation_result':{'status':'WAIT_INPUT','issues':['NON_SEASONING_INGREDIENT_REQUIRED'],
                                         'confirmed_ingredients':request['confirmed_ingredients']}}
    result.update(status='CANDIDATES' if ranked else 'REVIEW_REQUIRED' if result['review_candidates'] else 'NO_MATCH',
                  selection=state.get('recommendation_selection',{}),
                  data_status=data.get('data_status',{}),issues=[])
    accepted={r['recipe_id']:r['recipe_version'] for r in ranked}
    result['recipe_snapshots']={r['recipe_id']:r for r in data['recipes']
                                if accepted.get(r['recipe_id'])==r['version']}
    return {'recommendation_result':result}


def finalize(state,runtime,repository):
    if state.get('legacy_recommendation'):
        from .schemas import MenuCandidate,MenuRecognitionOutput
        from .retrieval import review_status
        results=state['recommendation_result'];candidates=[];details={}
        for row in results.get('ranked_candidates',[])[:3]:
            original=results['recipe_snapshots'][row['recipe_id']]
            candidates.append(MenuCandidate(dish_id=row['dish_id'],recipe_id=row['recipe_id'],
                recipe_version=row['recipe_version'],menu_name=row['menu_name'],
                matched_ingredients=row['matched_ingredients'],additional_ingredients=row['missing_ingredients']+row.get('missing_seasonings',[]),
                retrieval_method='exact_id',review_status=review_status(repository,original)))
            details[row['recipe_id']]={**row,'reason':' · '.join(row['reasons']),
                'missing_basic_seasonings':row.get('missing_seasonings',[]),
                'candidate_source':'db_ingredient_match'}
        issues=(['INGREDIENT_ROLES_REQUIRE_REVIEW'] if not candidates and results.get('review_candidates') else
                list(results.get('issues') or []) if results.get('status')=='WAIT_INPUT' else [])
        if results.get('allergy_check_candidates'):
            issues.append('ALLERGY_CHECK_REQUIRED')
        return {'output':MenuRecognitionOutput(status='CANDIDATES' if candidates else 'LIMITED' if issues else 'NO_MATCH',
            candidates=candidates,issues=issues,statistics={**runtime.stats(),'recommendation_details':details,
            'selection':results.get('selection',{}),'policy_version':results.get('policy_version'),
            **({'confirmed_ingredients':results['confirmed_ingredients']} if results.get('confirmed_ingredients') else {}),
            **({'allergy_check_candidates':[{'recipe_id':r['recipe_id'],'menu_name':r['menu_name']} for r in results['allergy_check_candidates']],
                'safety_notice':results.get('safety_notice')} if results.get('allergy_check_candidates') else {})}).model_dump(mode='json')}
    result={'schema_version':'recommendation/v1','ranked_candidates':[],'candidates':[],
            'estimated_candidates':[],'review_candidates':[],**state['recommendation_result'],
            'statistics':runtime.stats(),'execution_trace':state.get('trace',[])}
    return {'output':result}
