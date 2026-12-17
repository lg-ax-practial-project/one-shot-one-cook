"""Pure candidate filtering/scoring/ranking. Recognition owns execution and retrieval."""
from collections import defaultdict
import json
import math
import re
from pathlib import Path
from statistics import median

from .labels import content_hash, ROLES
from .constraints import SAFETY, check_recipe
from .normalization import POLICY as NAMES, compact, ingredient_key

POLICY = json.loads(Path(__file__).with_name('policy.json').read_text(encoding='utf-8'))
PANTRY = None
AROMATICS = {'대파', '쪽파', '실파', '마늘', '생강'}  # ingredient_key values
# v3 TASK 2: an aromatic amount that only seasons (spoons, cloves, "약간", none) vs one that is a bulk ingredient.
SEASONING_AMOUNT = re.compile(r'약간|적당|조금|소량|큰술|작은술|스푼|숟가락|꼬집|쪽|톨|(?<![A-Za-z])[Tt](?![A-Za-z])')


def bulk_amount(item):
    """A stated amount that makes the aromatic a real ingredient of the dish (실파 1컵, 쪽파 1단), never a
    chopped garnish (다진파) or a seasoning-sized amount."""
    amount = str(item.get('amount_text') or '')
    name = compact(str(item.get('name') or ''))
    chopped = any(name.startswith(p) and len(name) > len(p) for p in NAMES.get('prep_prefixes', []))
    return bool(re.search(r'\d', amount)) and not SEASONING_AMOUNT.search(amount) and not chopped


def raw_name(name):
    """Compact name with a prep prefix removed, before aliases (keeps the cut: 닭가슴살, not 닭고기)."""
    key = compact(str(name))
    for prefix in NAMES.get('prep_prefixes', []):
        if key.startswith(prefix) and len(key) > len(prefix):
            return key[len(prefix):]
    return key


SUBSTITUTES = defaultdict(set)
for _group in NAMES.get('ingredient_substitutes', []):
    _keys = {ingredient_key(n) for n in _group}
    for _key in _keys:
        SUBSTITUTES[_key] |= _keys - {_key}


def cut(raw):
    """(alias family, cut) for a named cut, (family, None) for the family's generic names, else (None, None)."""
    for family, rule in NAMES.get('ingredient_parts', {}).items():
        if raw in rule.get('parts', {}):
            return family, rule['parts'][raw]
        if raw in rule.get('generic', []):
            return family, None
    return None, None


def relation(user_name, recipe_name, title_key):
    """EXACT (same ingredient after aliases), SUBSTITUTE (interchangeable in cooking, or another cut of the same
    meat) or None. A generic name on either side is exact unless the recipe title names another cut."""
    user_key, recipe_key = ingredient_key(user_name), ingredient_key(recipe_name)
    if user_key == recipe_key:
        family, user_cut = cut(raw_name(user_name))
        if family and user_cut:
            _, recipe_cut = cut(raw_name(recipe_name))
            if recipe_cut is None:
                named = {c for n, c in NAMES['ingredient_parts'][family]['parts'].items() if n in title_key}
                if named and user_cut not in named:
                    return 'SUBSTITUTE'
            elif recipe_cut != user_cut:
                return 'SUBSTITUTE'
        return 'EXACT'
    return 'SUBSTITUTE' if recipe_key in SUBSTITUTES.get(user_key, ()) else None


def pantry_key(name):
    """Display/heuristic key: drop bracketed prefixes and vague amounts ("[절임용] 소금 약간")."""
    name = re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', str(name))
    name = re.sub(r'(적당량|약간|조금|적당히)$', '', compact(name))
    return ingredient_key(name)


def whole_aromatic(name):
    """An unprocessed aromatic (마늘, 생강, not 다진마늘): its key matches a pantry entry only through the
    prep prefix, so it may be a dish ingredient rather than a seasoning."""
    key = compact(re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', str(name)))
    return ingredient_key(name) in AROMATICS and not any(key.startswith(p) and len(key) > len(p)
                                                          for p in NAMES.get('prep_prefixes', []))


def aromatic_main(item, title_key):
    """v3 TASK 2.2 (마늘장아찌, 마늘빵): a whole aromatic that the dish title names, or that the source files
    under 주재료 with a bulk amount, is a main ingredient even though its key is a pantry seasoning."""
    if not whole_aromatic(item.get('name', '')):
        return False
    key = ingredient_key(item['name'])
    named = key in title_key or compact(str(item['name'])) in title_key
    return named or (compact(str(item.get('group') or '')) == '주재료' and bulk_amount(item))


def is_pantry(name):
    global PANTRY
    if PANTRY is None:
        PANTRY = {ingredient_key(n) for n in POLICY['pantry_seasonings'] + NAMES['basic_seasonings']}
    return pantry_key(name) in PANTRY


def preference_terms(request, policy=None):
    """Recognised taste terms in the preference text. Keyword rules on dish title/ingredients only."""
    policy = policy or POLICY
    text = ' '.join([str(request.get('semantic_query') or '')] + [str(v) for v in (request.get('preferences') or {}).values()])
    tokens = {compact(t) for t in re.split(r'[\s,.;:!?/·]+', text) if t}
    joined = compact(text)
    found = []
    for name, rule in policy.get('preference_terms', {}).items():
        for trigger in rule['triggers']:
            key = compact(trigger)
            if (key in tokens) if len(key) == 1 else (key in joined):
                found.append(name)
                break
    if '순한맛' in found and '매운맛' in found:
        found.remove('순한맛')
    return found


def preference_hits(recipe, terms, policy=None):
    """(positive hits, violated negative terms)."""
    policy = policy or POLICY
    title = compact(str(recipe.get('title') or ''))
    keys = {pantry_key(i.get('name', '')) for i in recipe.get('ingredients') or [] if isinstance(i, dict)}
    hits, violated = [], []
    for name in terms:
        rule = policy['preference_terms'][name]
        if rule.get('ingredient_none'):
            if keys & {ingredient_key(n) for n in rule['ingredient_none']}:
                violated.append(name)
            continue
        ok = (any(title.endswith(compact(x)) for x in rule.get('title_suffix', []))
              or any(compact(x) in title for x in rule.get('title_any', []))
              or bool(keys & {ingredient_key(n) for n in rule.get('ingredient_any', [])})
              or ('max_steps' in rule and 0 < len(recipe.get('steps') or []) <= rule['max_steps']))
        ok = ok and not keys & {ingredient_key(n) for n in rule.get('exclude_ingredients', [])}
        (hits if ok else violated).append(name)
    return hits, violated


TRUST = {'MANUAL':0, 'SOURCE':1, 'LLM':2, 'MANUAL_UNVERIFIED':2, 'HEURISTIC':3, 'UNKNOWN':4}


def roles_for(recipe, labels, mode):
    """Labels must match immutable identity and content; never repair a stale label."""
    digest = content_hash(recipe)
    expected = {i['key'] for i in recipe['ingredients']}
    valid = {}
    for row in labels:
        if (row.get('recipe_id') == recipe['recipe_id'] and row.get('recipe_version') == recipe['version']
                and row.get('recipe_content_hash') == digest and row.get('ingredient_key') in expected
                and row.get('role') in ROLES and (row.get('is_required') is None or type(row['is_required']) is bool)
                and row.get('role_source') in {'LLM','MANUAL','SOURCE'}
                and (not row.get('role_verified') or row.get('role_source') == 'MANUAL')):
            key = row['ingredient_key']
            if key in valid:  # duplicated labels make the entire recipe ambiguous
                return None, 'UNKNOWN'
            valid[key] = row
    if mode == 'STRICT' and set(valid) != expected:
        return None, 'UNKNOWN'
    facts = []
    for item in recipe['ingredients']:
        row = valid.get(item['key'])
        if row:
            basis = 'MANUAL' if row.get('role_verified') else ('MANUAL_UNVERIFIED' if row['role_source']=='MANUAL' else row['role_source'])
            facts.append({**item, 'role':row['role'],'required':row.get('is_required'),'basis':basis})
            continue
        group = compact(str(item.get('group') or ''))
        optional = group == '선택재료' or '선택' in str(item.get('amount_text') or '')
        if aromatic_main(item, compact(str(recipe.get('title') or ''))):
            facts.append({**item,'role':'MAIN','required':not optional,'basis':'HEURISTIC','dish_ingredient':True})
            continue
        seasoning = is_pantry(item['name']) or group in {compact(g) for g in POLICY['seasoning_groups']}
        role = 'SEASONING' if seasoning else 'MAIN' if group == '주재료' else 'SUB'
        facts.append({**item,'role':role,'required':not optional,'basis':'HEURISTIC'})
    # A source that files an aromatic (파·마늘·생강) under 주재료 next to a real main (가지된장찜: 가지, 돼지고기, 다진파)
    # made the aromatic alone satisfy the main-usage rule, so any 대파 input surfaced the dish. Heuristic roles only:
    # it stays MAIN when the title names it (대파국, 마늘볶음) or when it is the only main.
    title_key = compact(str(recipe.get('title') or ''))
    heuristic_mains = [f for f in facts if f['basis'] == 'HEURISTIC' and f['role'] == 'MAIN']
    real_mains = [f for f in heuristic_mains if ingredient_key(f['name']) not in AROMATICS]
    if real_mains:
        for fact in heuristic_mains:
            key = ingredient_key(fact['name'])
            # v3 TASK 2: a bulk amount (실파 1컵 in 동래파전) keeps it MAIN; a garnish/seasoning amount does not.
            if key in AROMATICS and key not in title_key and compact(fact['name']) not in title_key and not bulk_amount(fact):
                fact['role'] = 'SUB'
    if not any(f['role'] == 'MAIN' for f in facts):
        # No group marks a main ingredient: an ingredient named in the dish title is the
        # estimated main (e.g. 연어 in 연어오븐구이). Still HEURISTIC, never verified.
        title = compact(str(recipe.get('title') or ''))
        for fact in facts:
            name = compact(fact['name'])
            if fact['basis'] == 'HEURISTIC' and fact['role'] == 'SUB' and len(name) >= 2 and name in title:
                fact['role'] = 'MAIN'
    basis = max((r['basis'] for r in facts), key=lambda b: TRUST[b], default='UNKNOWN')
    return facts, basis


def _popularity(rows, request):
    if not request.get('popularity_enabled'):
        return {}, None
    groups = defaultdict(dict)
    for row in rows:
        try:
            score = float(row['score'])
            if (row['status'] != 'MEASURED' or not math.isfinite(score) or not 0<=score<=100
                    or row.get('raw_ratio') is None or not row.get('raw_data') or not row.get('anchor_keyword')):
                continue
            cohort = tuple(str(row[k]) for k in ['source','region','period_start','period_end','normalization_version'])
            if row['menu_id'] in groups[cohort]:
                return {}, None  # no arbitrary winner for contradictory duplicate measurements
            groups[cohort][row['menu_id']] = {**row, 'score':score}
        except (KeyError, ValueError, TypeError):
            continue
    requested = request.get('popularity_cohort')
    if requested:
        cohort = tuple(str(requested[k]) for k in ['source','region','period_start','period_end','normalization_version'])
        measured = groups.get(cohort, {})
    elif len(groups) == 1:
        measured = next(iter(groups.values()))
    else:
        return {}, None
    return measured, median(r['score'] for r in measured.values()) if measured else None


def _hard_checks(recipe, names, request):
    hard = request.get('hard_constraints') or {}
    required = {ingredient_key(n) for n in hard.get('required_ingredients', [])}
    found = check_recipe(recipe, request)
    if found['confirmed']:
        return 'REJECTED', 'EXPLICIT_CONSTRAINT_CONFIRMED:' + ','.join(found['confirmed'][:3]), found
    if not required.issubset(names):
        return 'REJECTED', 'EXPLICIT_INGREDIENT_CONSTRAINT', found
    # Evidence must be supplied by validated source data, never inferred from preferences.
    evidence = recipe.get('verified_conditions') or {}
    for key, value in hard.items():
        if key in {'excluded_ingredients','required_ingredients','allergens','spicy'}:
            continue
        if key not in evidence:
            return 'REVIEW_REQUIRED', 'CONDITION_UNVERIFIED:' + key, found
        if evidence[key] != value:
            return 'REJECTED', 'EXPLICIT_CONDITION_MISMATCH:' + key, found
    return None, None, found


def _candidate(recipe, request, label_rows, minimum_use, maximum_missing, policy, allow_main_unused=False):
    rid = recipe.get('recipe_id')
    base = {'recipe_id':rid, 'dish_id':recipe.get('dish_id'), 'recipe_version':recipe.get('version'),
            'menu_name':recipe.get('title'), 'llm_review_status':'NOT_REVIEWED', 'relaxed_conditions':[],
            'quantity_sufficiency':'NOT_VERIFIED', 'ready_to_cook_claimed':False}
    ingredients = recipe.get('ingredients')
    if (not rid or not recipe.get('dish_id') or type(recipe.get('version')) is not int
            or not ingredients or not recipe.get('steps') or recipe.get('verification') not in {'imported','verified','fixture'}
            or any(not isinstance(i,dict) or not i.get('key') or not i.get('name') for i in ingredients)):
        return {**base,'recommendation_status':'REJECTED','reasons':['SOURCE_DATA_INVALID']}
    names = {ingredient_key(i['name']):i['name'] for i in ingredients}
    have = {ingredient_key(n) for n in request.get('confirmed_ingredients', [])}
    # v3 TASK 2: which recipe ingredients the user's ingredients cover, exactly or as a substitute.
    title_key = compact(str(recipe.get('title') or ''))
    covered = {}
    seasoning_groups = {compact(g) for g in POLICY['seasoning_groups']}
    used_as_itself = set()  # user names matched exactly to a non-seasoning ingredient of this recipe
    for item in ingredients:
        key = ingredient_key(item['name'])
        if covered.get(key, ('',))[0] == 'EXACT':
            continue
        for user_name in request.get('confirmed_ingredients', []):
            kind = relation(user_name, item['name'], title_key)
            if kind == 'EXACT' or (kind and key not in covered):
                covered[key] = (kind, user_name)
            if kind == 'EXACT':
                if compact(str(item.get('group') or '')) not in seasoning_groups and not is_pantry(item['name']):
                    used_as_itself.add(user_name)
                break
    # One user ingredient stands in at most once, and never when it is already a main/sub ingredient of this
    # recipe as itself. A seasoning use (다진파 양념) does not stop it standing in for 실파.
    seen = set()
    for key, (kind, user_name) in list(covered.items()):
        if kind == 'SUBSTITUTE':
            if user_name in used_as_itself or user_name in seen:
                del covered[key]
            seen.add(user_name)
    exact = {k for k, (kind, _) in covered.items() if kind == 'EXACT'}
    usable = set(covered)
    weight_of = lambda keys: sum(1 if k in exact else policy.get('substitute_weight', 0.5) for k in keys)  # noqa: E731
    substituted = [{'recipe_ingredient': names[k], 'confirmed_ingredient': u} for k, (kind, u) in covered.items()
                   if kind == 'SUBSTITUTE' and k in names]
    if substituted:
        base['substituted_ingredients'] = substituted
    basics = {ingredient_key(n) for n in NAMES['basic_seasonings']}
    owned = [n for n in dict.fromkeys(request.get('confirmed_ingredients', [])) if ingredient_key(n) not in basics]
    covering = {u for _, u in covered.values()}
    base.update(owned_ingredients=owned, used_owned_ingredients=[n for n in owned if n in covering])
    base.update(matched_ingredients=[v for k,v in names.items() if k in usable],
                missing_ingredients=[v for k,v in names.items() if k not in usable and not is_pantry(v)],
                missing_seasonings=[v for k,v in names.items() if k not in usable and is_pantry(v)])
    status, reason, found = _hard_checks(recipe, set(names), request)
    if status:
        return {**base,'recommendation_status':status,'reasons':[reason]}
    if found['unknown'] or found['allergy_unknown']:
        # D3/D4: cannot be confirmed safe from the registered data. Kept, but never ahead of clean candidates.
        base['constraint_check'] = {'status':'CHECK_REQUIRED','unknown':found['unknown'],
                                    'allergy_unknown':found['allergy_unknown']}
    distance = recipe.get('cosine_distance')
    semantic = None
    terms = preference_terms(request, policy)
    hits, violated = preference_hits(recipe, terms, policy) if terms else ([], [])
    base.update(preference_terms=terms, preference_hits=hits)
    if terms and violated:
        # Irrelevant to the stated taste (e.g. 무침 for "국물"): never recommend, whatever the embedding says.
        return {**base,'recommendation_status':'REJECTED','reasons':['PREFERENCE_MISMATCH:'+','.join(violated)]}
    if request.get('semantic_query'):
        measured = isinstance(distance,(int,float)) and math.isfinite(distance)
        if measured and 0<=distance<=policy['max_cosine_distance']:
            semantic = 1-distance
        elif measured or not hits:
            # An explicit far distance, or no keyword evidence for an unretrieved recipe, is unverified taste.
            return {**base,'recommendation_status':'REVIEW_REQUIRED','reasons':['SEMANTIC_MATCH_UNVERIFIED']}
    base['semantic_score'] = semantic
    taste = (' · 취향 ' + '·'.join(hits) + ' (요리명·재료 기준 추정)') if hits else ''
    if not have:
        return {**base,'fit_score':None,'fit_tier':None,'role_basis':'UNKNOWN',
                'recommendation_status':'ESTIMATED' if hits else 'NORMAL','matched_core_count':0,'missing_core_count':0,
                'reasons':['등록 원본 데이터 확인' + (' · 의미 검색 기준 통과' if semantic is not None else '') + taste]}
    mode = request.get('role_mode','HEURISTIC')
    facts, basis = roles_for(recipe, label_rows, mode)
    base['role_basis'] = basis
    if facts is None or any(i['role']=='UNKNOWN' or (i['role'] in {'MAIN','SUB'} and i['required'] is None) for i in facts):
        return {**base,'recommendation_status':'REVIEW_REQUIRED','reasons':['ROLE_OR_REQUIRED_UNKNOWN']}
    staple = lambda i: is_pantry(i['name']) and not i.get('dish_ingredient')  # noqa: E731
    base.update(missing_ingredients=[i['name'] for i in facts if i['role'] in {'MAIN','SUB'}
                                     and ingredient_key(i['name']) not in usable and not staple(i)],
                missing_seasonings=[i['name'] for i in facts if (i['role'] == 'SEASONING' or staple(i))
                                    and ingredient_key(i['name']) not in usable])
    core = {ingredient_key(i['name']) for i in facts if i['role'] in {'MAIN','SUB'}}
    main = {ingredient_key(i['name']) for i in facts if i['role']=='MAIN'}
    required = {ingredient_key(i['name']) for i in facts if i['role'] in {'MAIN','SUB'} and i['required'] is True}
    staples = {ingredient_key(n) for n in NAMES['basic_seasonings']} | ({ingredient_key(i['name']) for i in facts if staple(i)}
                                                                 - {ingredient_key(i['name']) for i in facts if i.get('dish_ingredient')})
    core -= staples; main -= staples; required -= staples
    seasonings = {ingredient_key(i['name']) for i in facts if i['role']=='SEASONING'} - core
    available_core = have-staples-seasonings
    matched, missing = core & usable, core - usable
    base.update(matched_core_count=len(matched),missing_core_count=len(missing),missing_main_count=len(main-usable),
                missing_main_ingredients=[i['name'] for i in facts if i['role'] == 'MAIN' and ingredient_key(i['name']) in main - usable])
    if not matched:
        return {**base,'recommendation_status':'REJECTED','reasons':['NO_CORE_INGREDIENT_MATCH']}
    selected = {ingredient_key(n) for n in request.get('main_ingredients', [])}
    if request.get('selection_mode') == 'MAIN_SELECTED':
        if not selected or not selected.issubset(have):
            return {**base,'recommendation_status':'REJECTED','reasons':['INVALID_MAIN_SELECTION']}
        # D2 ("꼭 사용하고 싶은 재료"): every selected ingredient is in the recipe and at least one of them is
        # MAIN; a single selection must be MAIN. ALL_MAIN is the pre-v1 rule, kept only for comparison runs.
        rule = request.get('main_selected_rule') or policy.get('main_selected_rule', 'ANY_MAIN')
        # Each selected ingredient maps to the recipe ingredients it covers (exactly or as a substitute).
        mapped = {s: {k for k, (_, u) in covered.items() if ingredient_key(u) == s} for s in selected}
        if not all(mapped.values()):
            return {**base,'recommendation_status':'REJECTED','reasons':['SELECTED_INGREDIENT_MISSING']}
        in_main = [bool(keys & main) for keys in mapped.values()]
        ok = all(in_main) if rule == 'ALL_MAIN' or len(selected) == 1 else any(in_main)
        if not ok:
            uncertain = basis=='HEURISTIC' and all(keys & core for keys in mapped.values())
            return {**base,'recommendation_status':'REVIEW_REQUIRED' if uncertain else 'REJECTED',
                    'reasons':['MAIN_ROLE_UNCONFIRMED' if uncertain else 'SELECTED_MAIN_MISMATCH']}
    else:
        if not main:
            return {**base,'recommendation_status':'REVIEW_REQUIRED','reasons':['MAIN_ROLE_UNCONFIRMED']}
        # STEP 5-C TASK 3: the last relaxation keeps a recipe that uses enough of the user's core ingredients
        # even when none of them is its main one (e.g. 감자·양파 for a curry whose mains are the roux and rice).
        # The missing mains stay listed as missing; this never applies to MAIN_SELECTED or hard constraints.
        main_unused = allow_main_unused and not main & usable and len(matched) >= policy['minimum_core_use']
        if (not main & usable and not main_unused) or len(main-usable)>maximum_missing:
            return {**base,'recommendation_status':'REJECTED','reasons':['MAIN_USAGE_CONSTRAINT']}
        if len(matched)<min(minimum_use,len(available_core)):
            return {**base,'recommendation_status':'REJECTED','reasons':['MINIMUM_CORE_USAGE']}
        if main_unused:
            base['main_unused'] = True
            base['missing_main_ingredients'] = [i['name'] for i in facts if i['role'] == 'MAIN' and ingredient_key(i['name']) not in usable]
    if not core or not required:
        return {**base,'fit_score':None,'fit_tier':None,'recommendation_status':'REVIEW_REQUIRED',
                'reasons':['FIT_DENOMINATOR_UNKNOWN_OR_ZERO']}
    # A substitute covers a required ingredient only in part (coverage); the user's own ingredient is still fully
    # used (utilization counts it whole).
    c = weight_of(required & usable)/len(required)*100
    u = min(100, len(matched)/max(1, min(len(available_core),len(core)))*100)
    score = policy['coverage_weight']*c + policy['utilization_weight']*u
    tier = next((key for key,value in policy['tiers'].items() if score>=value),None)
    base.update(fit_score=round(score,6),fit_tier=tier,
                fit_components={'coverage':c,'utilization':u,'required_matched':len(required&usable),
                                'substitute_matched':len(matched-exact),
                                'required_count':len(required),'matched_core_count':len(matched),
                                'utilization_denominator':min(len(available_core),len(core))},
                recommendation_status=('ESTIMATED' if basis=='HEURISTIC' else 'NORMAL') if tier else 'REJECTED',
                reasons=[f'핵심 재료 {len(matched)}종 활용 · 필수 핵심 {len(required&usable)}/{len(required)}종 · 핵심 부족 {len(missing)}종'
                         + (' · 대체 재료(' + ', '.join(f"{x['recipe_ingredient']}←{x['confirmed_ingredient']}" for x in substituted) + ')' if substituted else '')
                         + (' · 역할/필수 여부 추정' if basis=='HEURISTIC' else '')
                         + (' · 주재료(' + ', '.join(base['missing_main_ingredients']) + ') 추가 필요' if base.get('main_unused') else '') + taste])
    return base


def _josa(word, pair):
    last = word[-1] if word else ''
    return pair[0] if '가' <= last <= '힣' and (ord(last) - 0xAC00) % 28 else pair[1]


def _names(items, limit=4):
    items = list(dict.fromkeys(items))
    text = ', '.join(items[:limit])
    return text + (f' 외 {len(items) - limit}개' if len(items) > limit else '')


def _last(items, limit=4):
    items = list(dict.fromkeys(items))
    return '개' if len(items) > limit else items[-1]  # "외 2개" ends the list


def _display_name(name):
    """A source group label glued to the name ("[절임용 소금물] 소금") is not part of the ingredient name."""
    return re.sub(r'^\s*\[[^\]]*\]\s*', '', str(name or '')).strip() or str(name or '')


def explain(row):
    """F10: the user-facing reason, built only from the row's own score data (no model call).
    F09: a missing main ingredient (the dish needs it) is told apart from other missing ingredients and from
    basic seasonings, whose availability at home is never assumed."""
    owned, used = row.get('owned_ingredients') or [], row.get('used_owned_ingredients') or []
    parts = []
    if owned:
        parts.append(f'보유 재료 {len(owned)}개 중 {len(used)}개를 활용할 수 있어요' + (f'({_names(used)}).' if used else '.'))
    subs = row.get('substituted_ingredients') or []
    if subs:
        parts.append(' '.join(f"{x['confirmed_ingredient']}{_josa(x['confirmed_ingredient'], ('으로', '로'))} "
                              f"{x['recipe_ingredient']}{_josa(x['recipe_ingredient'], ('을', '를'))} 대신할 수 있어요." for x in subs[:2]))
    mains = list(row.get('missing_main_ingredients') or [])
    others = [x for x in row.get('missing_ingredients') or [] if x not in mains]
    if mains:
        parts.append(f'이 요리의 주재료 {_names(mains)}{_josa(_last(mains), ("이", "가"))} 꼭 필요해요.')
    if others:
        parts.append(f'추가로 {_names(others)}{_josa(_last(others), ("이", "가"))} 필요해요.')
    if not mains and not others and owned:
        parts.append('가진 재료로 주요 재료를 모두 갖출 수 있어요.')
    # F10: only the pantry list (policy pantry_seasonings + basic_seasonings) is a "기본 양념" the user may already
    # have. Other seasoning-role items (다시마, 멸치, 월계수잎, 미소) are named as ingredients to prepare.
    seasonings = list(dict.fromkeys(_display_name(x) for x in row.get('missing_seasonings') or []))
    basic = [x for x in seasonings if is_pantry(x)]
    extra = [x for x in seasonings if x not in basic and x not in mains and x not in others]
    if extra:
        parts.append(f'양념·부재료 {_names(extra, 5)}도 준비해야 해요.')
    if basic:
        parts.append(f'기본 양념 {_names(basic, 5)}{_josa(_last(basic, 5), ("은", "는"))} 집에 있는지 확인해 주세요.')
    if row.get('role_basis') == 'HEURISTIC' and (mains or others):
        parts.append('주재료 구분은 레시피 재료 목록으로 추정했어요.')
    return ' '.join(parts) or None


def _with_popularity(row, p, fallback):
    row.update(popularity_score=p['score'] if p else None,
               popularity_status='MEASURED' if p else 'UNMEASURED',
               popularity_source=p['source'] if p else None,
               popularity_period=[str(p['period_start']),str(p['period_end'])] if p else None,
               popularity_sort_value=p['score'] if p else fallback,
               popularity_sort_basis='MEASURED' if p else 'COHORT_MEDIAN' if fallback is not None else 'DISABLED_OR_NO_COMPARABLE_DATA')


def rank_recipes(recipes, request, *, labels=(), popularity=(), policy=None):
    policy = policy or POLICY
    if request.get('role_mode','HEURISTIC') not in {'HEURISTIC','STRICT'}:
        raise ValueError('INVALID_ROLE_MODE')
    labels_by_id = defaultdict(list)
    for label in labels:
        labels_by_id[label.get('recipe_id')].append(label)
    measured, fallback = _popularity(popularity, request)
    accepted, held, rejected = {}, {}, {}
    stages = [(policy['minimum_core_use'],policy['maximum_missing_main'],[])]
    if request.get('selection_mode') == 'ALL_AVAILABLE':
        stages += [(policy['relaxed_minimum_core_use'],policy['maximum_missing_main'],['minimum_core_use']),
                   (policy['relaxed_minimum_core_use'],policy['relaxed_maximum_missing_main'],['minimum_core_use','maximum_missing_main'])]
        # STEP 5-C (PC live DB): a recipe that uses at least the minimum of the user's core ingredients but none of
        # its main ones (감자·양파 → 카레라이스 under heuristic roles) is offered in its own pass. As a count-gated
        # last stage it never ran on the real catalog, where the earlier stages already filled the target.
        # It still ranks after every main-using candidate (see _order) and is never used for MAIN_SELECTED.
        stages += [(policy['minimum_core_use'],policy['relaxed_maximum_missing_main'],['main_unused'])]
    filled = False
    for minimum, maximum, relaxed in stages:
        if filled and 'main_unused' not in relaxed:
            continue  # count-gated relaxations stop once the target is reached
        if 'main_unused' in relaxed:
            for recipe in recipes:
                rid = recipe.get('recipe_id')
                if rid in accepted:
                    continue
                row = _candidate(recipe,request,labels_by_id[rid],minimum,maximum,policy,allow_main_unused=True)
                if row.get('main_unused') and row['recommendation_status'] in {'NORMAL','ESTIMATED'}:
                    row['relaxed_conditions'] = ['main_unused'] + (['maximum_missing_main'] if row.get('missing_main_count',0)>policy['maximum_missing_main'] else [])
                    _with_popularity(row, measured.get(recipe.get('dish_id')), fallback)
                    accepted[rid] = row
                    held.pop(rid,None);rejected.pop(rid,None)
            continue
        for recipe in recipes:
            rid = recipe.get('recipe_id')
            if rid in accepted:
                continue
            row = _candidate(recipe,request,labels_by_id[rid],minimum,maximum,policy,allow_main_unused='main_unused' in relaxed)
            if row['recommendation_status'] in {'NORMAL','ESTIMATED'}:
                effective_relaxation = []
                if 'minimum_core_use' in relaxed and row['matched_core_count'] < min(policy['minimum_core_use'],len({ingredient_key(n) for n in request.get('confirmed_ingredients',[])} - {ingredient_key(n) for n in NAMES['basic_seasonings']})):
                    effective_relaxation.append('minimum_core_use')
                if 'maximum_missing_main' in relaxed and row.get('missing_main_count',0)>policy['maximum_missing_main']:
                    effective_relaxation.append('maximum_missing_main')
                if row.get('main_unused'):
                    effective_relaxation.append('main_unused')
                row['relaxed_conditions'] = effective_relaxation
                _with_popularity(row, measured.get(recipe.get('dish_id')), fallback)
                accepted[rid] = row
                held.pop(rid,None);rejected.pop(rid,None)
            elif row['recommendation_status']=='REVIEW_REQUIRED':
                held[rid] = row
            else:
                rejected[rid] = row
        if len(accepted)>=policy['target_candidates']:
            filled = True
    def order(row):
        return (1 if row.get('constraint_check') else 0,) + _order(row)
    def _order(row):
        tier = {'A':0,'B':1,'C':2,None:3}[row['fit_tier']]
        trust = TRUST[row['role_basis']]
        pop = -(row['popularity_sort_value'] if row['popularity_sort_value'] is not None else 0)
        fit = -(row['fit_score'] or 0)
        semantic = -(row['semantic_score'] or 0)
        taste = -len(row.get('preference_hits') or [])
        rid = row['recipe_id']
        if request.get('semantic_query'):
            return (tier,taste,semantic,trust,pop,rid) if request.get('confirmed_ingredients') else (taste,semantic,pop,rid)
        if not request.get('confirmed_ingredients'):
            return pop,rid
        # A candidate that uses none of its main ingredients goes after every one that does (same tier rules after).
        unused = 1 if row.get('main_unused') else 0
        # v3 TASK 2: a recipe that still needs a main ingredient the user lacks (장어 in 장어계란말이 for 계란) is
        # not ahead of one the user can make with what they have, whatever its ratio score.
        mm = row.get('missing_main_count') or 0
        mode = 'ALL_AVAILABLE' if request.get('selection_mode')=='ALL_AVAILABLE' else 'MAIN_SELECTED'
        rank = (policy.get('missing_main_rank') or {}).get(mode, 'OFF')
        if mode == 'ALL_AVAILABLE':
            # Using more of the user's ingredients still comes first; a missing main breaks the tie.
            if rank == 'AFTER_MATCHED':
                return (unused,tier,trust,-row['matched_core_count'],mm,pop,fit,rid)
            return (unused,tier,trust,-row['matched_core_count'],pop,fit,rid)
        if rank == 'BEFORE_TIER':
            return (mm,tier,trust,pop,fit,rid)
        if rank == 'AFTER_TIER':
            return (tier,trust,mm,pop,fit,rid)
        return (tier,trust,pop,fit,rid)
    ranked = sorted(accepted.values(),key=order)
    for row in ranked:
        row['explanation'] = explain(row)
    # D4: allergy-unconfirmed candidates are never auto-selectable; they travel separately with a notice.
    allergy = [r for r in ranked if (r.get('constraint_check') or {}).get('allergy_unknown')]
    ranked = [r for r in ranked if r not in allergy]
    return {'policy_version':policy['version'],'safety_policy_version':SAFETY['version'],'ranked_candidates':ranked,
            'allergy_check_candidates':allergy,'safety_notice':SAFETY['allergy_notice'] if allergy else None,
            'candidates':[r for r in ranked if r['recommendation_status']=='NORMAL'],
            'estimated_candidates':[r for r in ranked if r['recommendation_status']=='ESTIMATED'],
            'review_candidates':sorted(held.values(),key=lambda r:r['recipe_id']),
            'rejected_count':len(rejected),'popularity_comparable':bool(measured)}
