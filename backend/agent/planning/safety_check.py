"""Core-temperature gate by thermometer availability (TASK-4). Code only; one policy for every recipe.

- OWNED / UNKNOWN: measure at the thickest part, compare with the MFDS rule, keep heating and re-measure.
- NOT_OWNED: an officially published visual procedure for the matched food category, recorded separately
  from a measurement. The core temperature requirement stays unsatisfied: the procedure never confirms it.
  Without an official procedure for the category the gate is RESTRICTED (with its dependents).
No recipe id or menu name appears here: the same food category gets the same policy.
"""
import json
from pathlib import Path

ALTERNATIVES = json.loads(Path(__file__).with_name('safety_alternatives.json').read_text(encoding='utf-8'))


def risk_names(original):
    from .autogen import SAFETY
    names = []
    for item in original.get('ingredients', []):
        name = item.get('name', '')
        if any(word in name for word in ['소스', '스톡', '육수', '가루', '분말', '액젓', '젓갈']):
            continue
        if any(term in name for kind in ('meat', 'seafood') for term in SAFETY[kind]['terms']):
            names.append(name)
    return names


def categories(original, kind, table=None):
    """Matched categories for the recipe's risk ingredients; the kind's default when none matches."""
    table = table if table is not None else ALTERNATIVES['categories']
    names = ' '.join(risk_names(original))
    matched = [c for c in table if c['risk_kind'] == kind and c['terms'] and any(t in names for t in c['terms'])]
    if not matched:
        matched = [c for c in table if c['risk_kind'] == kind and c.get('default_for_kind')]
    return matched


def measurement_procedure(temp, hold):
    return {'kind': 'CORE_TEMPERATURE_MEASUREMENT', 'steps': [
        {'id': 'probe_thickest', 'instruction': '깨끗한 식품용 온도계를 가장 두꺼운 부위의 가운데에 꽂으세요(뼈·팬 바닥에 닿지 않게).'},
        {'id': 'compare', 'instruction': f'측정값이 {temp}℃ 이상인지 확인하세요.'},
        {'id': 'hold', 'instruction': f'{temp}℃ 이상에서 {hold}초 이상 유지되었는지 확인하세요.'},
        {'id': 'reheat_recheck', 'instruction': '기준에 못 미치면 계속 가열한 뒤 같은 부위를 다시 측정하세요.'},
        {'id': 'clean_probe', 'instruction': '측정 후 온도계 탐침을 세척하세요.'}],
        'record_fields': ['temperature_c', 'held_sec', 'probe_location', 'attempt'],
        'source_url': 'https://www.mfds.go.kr/brd/m_827/view.do?seq=3609'}


def alternative_check(original, kind, temp, hold, table=None):
    matched = categories(original, kind, table)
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


def gate_plan(request, original, kind, rule):
    """Returns (instruction, tool_name, detail_extra, issues, notes) for the core-temperature gate."""
    from .schemas import Issue
    temp, hold = rule['temperature_c'], rule['hold_sec']
    thermometer = ((request.get('context') or {}).get('thermometer')) or 'UNKNOWN'
    rid = original['recipe_id']
    if thermometer != 'NOT_OWNED':
        notes = []
        if thermometer == 'UNKNOWN':
            notes.append(('THERMOMETER_UNKNOWN', '식품용 온도계 보유 여부가 확인되지 않았습니다. 없으면 알려 주세요. 공식 대체 확인 절차로 안내합니다.', 'CONDITIONAL'))
        instruction = (f'식품용 온도계로 가장 두꺼운 부위의 중심온도 {temp}℃ 이상을 확인하고 그 상태로 {hold}초 이상 가열 유지했는지 '
                       '측정·기록하세요. 미충족이면 계속 가열하고 재확인하세요. 사진·색상만으로 완료하지 마세요.')
        return instruction, '온도계', {'thermometer': thermometer, 'measurement_procedure': measurement_procedure(temp, hold)}, [], notes
    alternative = alternative_check(original, kind, temp, hold)
    if alternative is None:
        issue = Issue(code='NO_OFFICIAL_ALTERNATIVE', location=rid,
                      reason='온도계가 없고 이 식품에 대한 공식 대체 확인 절차가 없어 안전 확인 단계와 그 뒤 단계를 제한합니다.')
        instruction = '식품용 온도계가 없어 이 식품의 익힘을 안전하게 확인할 방법을 안내할 수 없습니다. 온도계를 준비한 뒤 진행하세요.'
        return instruction, None, {'thermometer': thermometer, 'alternative_check': None, 'restrict_gate': True}, [issue], []
    steps = ' '.join(f'{i}) {c["instruction"]}' for i, c in enumerate(alternative['checks'], 1))
    instruction = ('식품용 온도계가 없으므로 공식 안내의 대체 확인 절차를 직접 수행하세요: ' + steps + ' '
                   + alternative['reheat_on_fail'] + f' 이 절차는 온도 측정이 아니며 중심온도 {temp}℃ 충족으로 기록되지 않습니다.')
    issue = Issue(code='CORE_TEMPERATURE_ALTERNATIVE_NEEDS_COOKING_SUPPORT', location=rid,
                  reason='온도계 없는 대체 확인 절차는 현재 Cooking 실행 계약이 기록할 수 없습니다(통합 미완료).')
    notes = [('THERMOMETER_ALTERNATIVE', '온도계 없이 공식 대체 확인 절차로 안내합니다. 이 결과는 중심온도 측정으로 기록되지 않습니다.', 'CONDITIONAL')]
    return instruction, '깨끗한 칼', {'thermometer': thermometer, 'alternative_check': alternative}, [issue], notes
