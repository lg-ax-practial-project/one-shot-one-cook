"""Phase 2 TASK-6: spicy/salt preferences reflected on the actual plan (planning-preference/v1).

Only the two items the app sends (spicy, salt: low/normal/high). Code finds the recipe's own spicy or salty
seasonings and the tasks that use them, and attaches a specific adjustment guide to those tasks. No amount is
changed: the source gives no ratio, so no number is decided (the guide says how to adjust while tasting).
Main ingredients (the dish identity) and salt used for curing/pickling are never adjusted. No new ingredient,
substitute, nutrition claim or safety change. No model call.
"""
import re

SCHEMA = 'planning-preference/v1'
SPICY = re.compile(r'고춧가루|고추가루|고추장|청양고추|홍고추|풋고추|건고추|베트남고추|페페론치노|고추기름|고추|후추|후춧가루|통후추|겨자|와사비|칠리|핫소스|산초|마라|두반장|라유|스리라차')
SALTY = re.compile(r'소금|간장|된장|쌈장|고추장|액젓|어간장|새우젓|멸치젓|젓갈|굴소스|쯔유|맛간장|피시소스|치킨스톡|다시다|맛소금')
NOT_SEASONING = re.compile(r'파프리카|피망|오이고추|꽈리고추')  # vegetables, not heat/salt seasonings
CURING = re.compile(r'절이|절여|절인|염장|소금물에\s*담|삼투')
DIRECTION = {'low': 'REDUCE', 'high': 'INCREASE'}
LABEL = {'spicy': '맵기', 'salt': '짠맛'}


def _josa(word, pair):
    """은/는, 을/를 by the last syllable's final consonant (non-Hangul: the first form with a slash)."""
    last = (word or ' ')[-1]
    if '가' <= last <= '힣':
        return pair[0] if (ord(last) - 0xAC00) % 28 else pair[1]
    return pair[0] + '/' + pair[1]


def _guide(item, value, amount, raw_contact=False):
    if raw_contact:
        # Never ask the user to taste a mixture that touches raw meat or fish before it is cooked.
        return (f"{item}{' ' + amount if amount else ''}{_josa(amount or item, ('은', '는'))} 생고기·생선과 섞이는 양념이라 맛보지 마세요. "
                + ("처음에 일부만 넣고, 간은 다 익힌 뒤 확인하세요." if value == 'low' else "원문 양을 넣고, 더 필요하면 다 익힌 뒤 따로 곁들이세요.")
                + " 정확한 비율은 원문에 없어 정하지 않았습니다.")
    if value == 'low':
        return (f"{item} {amount}{_josa(amount, ('은', '는'))} 처음에 일부만 넣고 맛을 본 뒤 필요하면 더하세요. 정확한 감량 비율은 원문에 없어 정하지 않았습니다."
                if amount else f"{item}{_josa(item, ('은', '는'))} 처음에 적게 넣고 맛을 본 뒤 필요하면 더하세요.")
    return (f"{item} {amount}{_josa(amount, ('을', '를'))} 넣고 맛을 본 뒤 조금씩 더하세요. 추가량 상한은 원문에 없어 정하지 않았습니다."
            if amount else f"{item}{_josa(item, ('은', '는'))} 맛을 보며 조금씩 더하세요.")


def adjust(rid, preferences, rows, details, original):
    """Returns (block, notes). rows: ingredient rows of this recipe; details: task details of the whole plan."""
    wanted = {k: v for k, v in (preferences or {}).items() if k in LABEL and v in DIRECTION}
    if not wanted:
        return None, []
    source = ' '.join(s.get('instruction', '') for s in original.get('steps', []))
    users = {}
    for tid, detail in details.items():
        if tid.startswith(rid + ':'):
            for key in detail.get('ingredient_keys', []):
                users.setdefault(key, []).append(tid)
    groups = {x.get('key'): x.get('group') or '' for x in original.get('ingredients', [])}
    from .autogen import risk_rule
    order = [tid for tid in details if tid.startswith(rid + ':')]
    heating = [order.index(tid) for tid in order if details[tid].get('action') == 'COOK']
    raw_food = risk_rule(original) is not None
    items, notes, excluded = [], [], []
    for row in rows:
        if row.get('recipe_id') != rid:
            continue
        name = row.get('name') or ''
        for kind, value in wanted.items():
            pattern = SPICY if kind == 'spicy' else SALTY
            if not pattern.search(name) or NOT_SEASONING.search(name):
                continue
            if '주재료' in (row.get('group') or groups.get(row['key']) or ''):
                excluded.append({'key': row['key'], 'name': name, 'preference': kind, 'reason': 'MAIN_INGREDIENT_IDENTITY'})
                continue
            steps = [s.get('instruction', '') for s in original.get('steps', []) if name and name in s.get('instruction', '')]
            if kind == 'salt' and any(CURING.search(text) for text in steps):
                excluded.append({'key': row['key'], 'name': name, 'preference': kind, 'reason': 'CURING_OR_PRESERVATION_USE'})
                continue
            amount = (row.get('display_text') or row.get('display') or row.get('amount_text') or '').strip() or None
            tasks = users.get(row['key'], [])
            # Used only before the first heating of a raw meat/fish recipe: it may touch raw food, so no tasting.
            raw_contact = raw_food and bool(tasks) and bool(heating) and all(order.index(t) < min(heating) for t in tasks if t in order)
            guide = _guide(name, value, amount, raw_contact)
            items.append({'key': row['key'], 'name': name, 'preference': kind, 'value': value, 'direction': DIRECTION[value],
                          'source_amount_text': row.get('amount_text') or '', 'planned_amount_text': amount,
                          'amount_changed': False, 'basis': 'NO_SOURCE_RATIO_GUIDANCE_ONLY', 'task_ids': tasks,
                          'raw_contact': raw_contact, 'guidance': guide})
            for tid in tasks:
                details[tid].setdefault('preference_notes', []).append({'preference': kind, 'value': value, 'text': guide})
    for kind, value in wanted.items():
        mine = [x for x in items if x['preference'] == kind]
        if mine:
            notes.append({'code': 'PREFERENCE_ADJUSTMENT', 'location': rid, 'kind': 'INFO',
                          'message': f"{LABEL[kind]} {'낮게' if value == 'low' else '높게'}: "
                                     + ', '.join(x['name'] for x in mine) + _josa(mine[-1]['name'], ('을', '를'))
                                     + (' 조절하세요. 생고기·생선과 섞는 양념은 맛보지 말고 다 익힌 뒤 간을 확인하세요.'
                                        if any(x['raw_contact'] for x in mine) else ' 맛을 보며 조절하세요.')
                                     + ' 분량 수치는 바꾸지 않았습니다.'})
        else:
            notes.append({'code': 'PREFERENCE_NO_ADJUSTABLE_INGREDIENT', 'location': rid, 'kind': 'INFO',
                          'message': f"{LABEL[kind]}{_josa(LABEL[kind], ('을', '를'))} 조절할 수 있는 양념이 원문에 없어 원문대로 안내합니다."})
    return {'schema_version': SCHEMA, 'recipe_id': rid, 'requested': wanted, 'items': items, 'excluded': excluded,
            'policy': {'amounts_changed': False, 'new_ingredients': False, 'substitution': False, 'model_call': False,
                       'safety_changed': False}}, notes
