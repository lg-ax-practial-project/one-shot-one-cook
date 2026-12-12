"""Doneness safety confirmation of heated meat/seafood (D-001·D-002). Code only; one policy for every recipe.

D-001 removed the required core-temperature measurement; D-002 replaced it with the existing explicit
user safety confirmation (SAFETY_REQUIRED, Backend SAFETY_CONFIRMATION). The gate never requires a
thermometer reading and thermometer availability never restricts the plan:
- every thermometer state: the user confirms the food is cooked through, guided by the officially published
  visual checks of the matched food category (guidance, not a measurement);
- OWNED: an optional thermometer tip (MFDS reference value) is added; it is not required or recorded.
The MFDS reference value is kept as reference only. The user's confirmation, a photo, colour or elapsed time
never certifies internal doneness or food safety. Minimum safety time stays with G3 (not set here).
No recipe id or menu name appears here: the same food category gets the same policy.
"""
import json
from pathlib import Path

ALTERNATIVES = json.loads(Path(__file__).with_name('safety_alternatives.json').read_text(encoding='utf-8'))


def risk_names(original, extra_names=()):
    """Risk ingredient names of the list, plus step-only names quoted from the source (extra ingredients)."""
    from .autogen import SAFETY
    names = []
    for name in [item.get('name', '') for item in original.get('ingredients', [])] + [n for n in extra_names if n]:
        if any(word in name for word in ['소스', '스톡', '육수', '가루', '분말', '액젓', '젓갈']):
            continue
        if any(term in name for kind in ('meat', 'seafood') for term in SAFETY[kind]['terms']):
            names.append(name)
    return names


def categories(original, kind, table=None, extra_names=()):
    """Matched categories for the recipe's risk ingredients; the kind's default when none matches."""
    table = table if table is not None else ALTERNATIVES['categories']
    names = ' '.join(risk_names(original, extra_names))
    matched = [c for c in table if c['risk_kind'] == kind and c['terms'] and any(t in names for t in c['terms'])]
    if not matched:
        matched = [c for c in table if c['risk_kind'] == kind and c.get('default_for_kind')]
    return matched


def alternative_check(original, kind, temp, hold, table=None, extra_names=()):
    matched = categories(original, kind, table, extra_names)
    if not matched:
        return None
    checks, seen = [], set()
    for category in matched:
        for check in category['checks']:
            if check['id'] not in seen:
                seen.add(check['id']); checks.append({**check, 'category': category['id']})
    source_ids = sorted({c['source'] for c in matched})
    return {
        'kind': 'ALTERNATIVE_VISUAL_PROCEDURE',
        'policy_version': ALTERNATIVES['version'],
        'categories': [c['id'] for c in matched],
        'checks': checks,
        'reheat_on_fail': '하나라도 충족하지 않으면 계속 가열한 뒤 같은 방법으로 다시 확인하세요.',
        'sources': [{**ALTERNATIVES['sources'][s], 'sections': [c['section'] for c in matched if c['source'] == s],
                     'checked_on': ALTERNATIVES['checked_on']} for s in source_ids],
        'notes': [c['note'] for c in matched if c.get('note')],
        'limitations': ALTERNATIVES['limitations'],
        'standard_not_confirmed': {'minimum_c': temp, 'hold_sec': hold, 'core_temperature_confirmed': False},
        # A user acknowledging the guide is not performing it: each check needs its own observed result.
        'result_record': {'kind': 'ALTERNATIVE_PROCEDURE_RESULT', 'separate_from_measurement': True,
                          'per_check_values': ['PERFORMED_OK', 'PERFORMED_NOT_OK', 'NOT_PERFORMED'],
                          'acknowledgement_is_not_performance': True,
                          'never_sets': ['core_temperature_confirmed', 'measurement']},
    }


CONFIRMATION_CODE = 'DONENESS_CONFIRMED'


def doneness_requirement(rule):
    """The planned safety requirement of the gate: an explicit user confirmation, never a measurement."""
    from .autogen import SAFETY
    return {'kind': 'DONENESS_CONFIRMATION', 'user_confirmation_required': True, 'measurement_required': False,
            'reference_standard': {'minimum_c': rule['temperature_c'], 'hold_sec': rule['hold_sec'],
                                   'source_url': SAFETY['source_url'], 'checked_on': SAFETY['checked_on'],
                                   'reference_only': True},
            'satisfied_during_planning': False}


def confirmation_plan(request, original, kind, rule, extra_names=()):
    """Returns (instruction, detail_extra, issues, notes) for the doneness confirmation gate (D-001·D-002)."""
    temp, hold = rule['temperature_c'], rule['hold_sec']
    thermometer = ((request.get('context') or {}).get('thermometer')) or 'UNKNOWN'
    names = list(dict.fromkeys(risk_names(original, extra_names))) or ['고기·해산물']
    guidance = alternative_check(original, kind, temp, hold, extra_names=extra_names)
    head = f'{"·".join(names[:3])} 속까지 충분히 익었는지 직접 확인하세요.'
    steps = ' '.join(f'{i}) {c["instruction"]}' for i, c in enumerate(guidance['checks'], 1)) if guidance else ''
    tail = ' 하나라도 덜 익어 보이면 더 가열한 뒤 다시 확인하세요. 사진이나 겉색만으로 익었다고 판단하지 마세요.'
    tip = ''
    if thermometer == 'OWNED':
        tip = (f' 식품용 온도계가 있다면 가장 두꺼운 부위의 중심온도가 {temp}℃ 이상에서 {hold}초 이상 유지됐는지 함께 확인하면 '
               '더 정확합니다(선택).')
    instruction = head + (' 확인 방법: ' + steps if steps else '') + tail + tip
    # Guidance only: the per-check result record of the phase-1 alternative procedure is not required (D-002).
    guide = {**{k: v for k, v in guidance.items() if k != 'result_record'}, 'records_required': False} if guidance else None
    extra = {'thermometer': thermometer, 'doneness_guidance': guide,
             'thermometer_tip': ({'required': False, 'minimum_c': temp, 'hold_sec': hold} if tip else None)}
    return instruction, extra, [], []


