"""Model-specific appliance guidance for generated tasks.

Facts come only from hand-checked official guide files captured at development
time (agent/appliance_guides). Nothing is searched at service time. Heat
levels are official usage ranges, never derived from burner power, and cooking
times are never scaled from heat data. Induction is manual guidance only; oven
settings may be packaged for a MOCK transport that never starts heating.
"""
from functools import lru_cache
import json
from pathlib import Path
import re

GUIDE_DIR = Path(__file__).resolve().parents[2] / 'appliance_guides'
SCHEMA_VERSION = 'appliance-guidance/v1'
STATUSES = ('AI_SUGGESTED', 'VALIDATED', 'MANUAL_GUIDANCE', 'BLOCKED')

# Usage categories of the official guide, matched on the task instruction. Completed
# participles (볶은 재료, 구운 연어, 녹인 버터) describe earlier results, not this task's action.
CATEGORY_PATTERNS = [
    ('BOIL_BLANCH', re.compile(r'데치|데쳐|데친(?=다|\s*(?:뒤|후|다음))|끓는\s*물|물(?:을|이)?\s*끓')),
    ('STEW_FRY', re.compile(r'튀기|튀겨|튀긴(?=다|\s*(?:뒤|후|다음))|튀김(?!옷|가루)|찌개|전골')),
    # R05: "부친다/지진다" are the same pan action as 부치다/지지다 ("부친 전" names an earlier result and stays out).
    # Hotfix v4: "볶아 놓은/구워 둔" also name an earlier result (curry "볶아 놓은 … 끓인다" is a simmering step).
    ('STIR_GRILL_PAN', re.compile(r'볶(?!은|아\s*(?:놓|둔))|굽|구워(?!\s*(?:놓|둔))|구이|부치|부쳐|부친(?=다)|지지|지져|지진(?=다)|후라이|프라이(?!팬)')),
    ('PORRIDGE_SOUP', re.compile(r'(?<!반)죽(?!순)|스프|수프')),
    ('MELT', re.compile(r'녹이|녹여|녹인(?=다|\s*(?:뒤|후|다음))')),
    ('KEEP_WARM', re.compile(r'보온|온도\s*유지')),
]
# Heating verbs that the official usage table does not classify (simmer, reduce, cook through).
# '가열 온도/시간' etc. is a noun phrase in a note about the source, not a heating action.
GENERIC_HEAT = re.compile(r'끓|졸|익히|익혀|익을|가열(?!\s*(?:온도|시간|조건|정도|여부|방법))|데우|데워')
# Heating the oil is the warm-up of the same frying/pan phase, not a separate unmapped heating action.
OIL_WARMUP = re.compile(r'기름(?:을|이|은)?\s*(?:충분히\s*|미리\s*)?(?:데우|데워|가열)')
HEAT_WORD = re.compile(r'(?:아주\s*)?(?:센|강한|약한|중간|중간\s*정도의)\s*불|중강불|중약불|강불|중불|약불|불(?:을|의)?\s*세기를?\s*(?:줄|낮|올|높)\S*|불을\s*(?:줄|낮|올|높)\S*')
HEAT_CHANGE = re.compile(r'(?:줄|낮|올|높)(?:여|이|춰|추|려|게|고)|(?:으로|로)\s*(?:줄|낮|올|높)')
EXPLICIT_LEVEL = re.compile(r'(?:화력|출력|불\s*세기|인덕션)\D{0,4}?(\d{1,2})\s*단')
LOW_WORD = re.compile(r'약')
MID_WORD = re.compile(r'중')
HIGH_WORD = re.compile(r'센|강')
TURBO = re.compile(r'터보|부스터')
OVEN = re.compile(r'오븐|에어\s*프라이|광파')
# v3 TASK 7: a signed value (-18℃ freezer) is never read as an oven temperature of 18℃.
TEMPERATURE = re.compile(r'(?<![-−－–\d.])(\d{2,3})\s*(?:℃|°C|도(?![록가착]))')
DURATION = re.compile(r'(약\s*)?(\d+(?:\.\d+)?)\s*(분|시간)(\s*(?:정도|내외|가량|쯤))?')
PREHEAT = re.compile(r'예열')
UNSUPPORTED_OVEN_WORDS = {'슬로우쿡': '슬로우쿡', '스팀': '스팀요리', '토스트': '토스트', '수비드': '에어수비드'}

REASONS = {
    'OFFICIAL_USAGE_RANGE': '모델 공식 사용 가이드의 요리 종류별 출력 범위입니다. 매뉴얼에 참고용이라고 명시되어 있어 설정값은 이 범위의 시작 단계(서비스 규칙, 제조사 권장값 아님)로 하나만 정합니다.',
    'USAGE_CATEGORY_NOT_IN_OFFICIAL_GUIDE': '이 단계의 가열 표현 중 모델 공식 가이드에 대응 항목이 없는 것(끓이기·졸이기·익히기 등)이 있어 숫자를 제안하지 않습니다.',
    'SOURCE_HEAT_CHANGE_NOT_MAPPED': '원문이 불 세기를 바꾸라고 하지만, 원문 표현(강불·중불·약불)과 모델 단계의 공식 대응표가 없어 단계를 정하지 않습니다.',
    'SOURCE_HEAT_WORD_CONFLICTS_WITH_USAGE_RANGE': '원문 불 세기 표현과 공식 요리 종류별 범위가 어긋날 수 있어 원문을 우선 확인하고 직접 조절합니다.',
    'AI_HEAT_WORD_NOT_IN_SOURCE': '작업 문장의 불 세기 표현이 원문에 없는 AI 추가 표현이라 설정 근거로 쓰지 않습니다.',
    'AI_PREHEAT_NOT_IN_SOURCE': '작업 문장의 예열 표현은 원문에 없는 AI 추가 표현입니다. 예열 여부는 사용자가 정합니다.',
    'SOURCE_HEAT_WORD_RECORDED': '원문 불 세기 표현은 그대로 보여 주며 단계 범위를 좁히는 데 쓰지 않습니다.',
    'SOURCE_LEVEL_WITHIN_MODEL_RANGE': '원문이 지정한 단계가 이 모델의 설정 범위 안에 있습니다.',
    'LEVEL_OUT_OF_RANGE': '원문 단계가 이 모델의 설정 범위를 벗어나 설정할 수 없습니다.',
    'TURBO_FORBIDDEN_FOR_STIR_GRILL': '제조사 매뉴얼이 볶음·구이에 터보 사용을 금지합니다.',
    'TURBO_SINGLE_BURNER_ONLY': '터보는 단독 버너에서만 쓰이고 최대 7분 뒤 이전 단계로 돌아갑니다.',
    'TIMER_EXCEEDS_LEVEL_MAX': '원문 시간이 이 단계의 타이머 최대 설정 시간을 넘어 타이머로 설정할 수 없습니다.',
    'TIMER_WITHIN_LEVEL_MAX': '원문 시간이 단계별 타이머 최대 설정 시간 안에 있습니다.',
    'STOVETOP_APPLIANCE_NOT_SELECTED': '선택한 가전 중 이 작업에 쓸 가열 기기 가이드가 없어 수동으로 조절합니다.',
    'OVEN_NOT_SELECTED': '선택한 가전 중 오븐 가이드가 없어 오븐 설정을 확인할 수 없습니다.',
    'SOURCE_TEMPERATURE_MISSING': '원문에 오븐 온도가 없어 설정을 제안하지 않습니다.',
    'SOURCE_VALUES_AMBIGUOUS': '원문 단계에 온도나 시간이 둘 이상 있어 이 작업의 값을 정하지 않습니다.',
    'TEMPERATURE_CONFIRMED_FOR_MODEL': '원문 온도가 이 모델 매뉴얼에서 설정 가능한 값으로 확인됩니다.',
    'TEMPERATURE_NOT_CONFIRMED_FOR_MODEL': '원문 온도가 이 모델 매뉴얼에서 설정 가능한 값으로 확인되지 않아 직접 확인이 필요합니다.',
    'OVEN_TIME_STEP_UNCONFIRMED': '오븐 기능의 시간 설정 단위를 매뉴얼에서 확인하지 못해 원문 시간을 그대로 안내합니다.',
    'MODE_UNSUPPORTED': '이 모델이 지원하지 않는 조리 모드입니다.',
    'PREHEAT_SOURCE_UNSPECIFIED': '원문에 예열 여부가 없습니다. 이 모델은 예열 후 조리와 예열 없이 조리를 모두 지원합니다.',
    'CONCURRENT_BURNERS': '병렬 조리 계획에서 다른 화구 작업과 동시에 진행됩니다.',
    'TURBO_UNAVAILABLE_CONCURRENT': '다른 화구를 함께 쓰는 동안에는 터보를 쓸 수 없어(단독 버너 전용) 직접 조절합니다.',
    'THREE_BURNER_POWER_LIMIT': '3개 화구를 동시에 쓰면 출력 제어로 최대 단계가 낮아져(예: 8·7·7) 공식 범위 상단을 쓸 수 없을 수 있습니다.',
    'MODEL_GUIDE_UNAVAILABLE': '이 모델은 검수한 공식 가이드가 없어 자동 설정을 만들지 않습니다.',
}


@lru_cache(maxsize=1)
def load_guides():
    guides = {}
    for path in sorted(GUIDE_DIR.glob('*.json')):
        raw = json.loads(path.read_text(encoding='utf-8'))
        if raw.get('schema_version') != 'appliance-guide/v1':
            continue
        if raw.get('source', {}).get('kind') != 'manufacturer':
            raise ValueError('appliance guide must be manufacturer evidence')
        for model in raw['models']:
            if model in guides:
                raise ValueError('duplicate model guide')
            guides[model] = raw
    return guides


SIMILAR_RULES = Path(__file__).with_name('similar_cooking_rules.json')  # not in appliance_rules: ConversionRule only


@lru_cache(maxsize=4)
def approved_similar_rules(path=None):
    """F16/F19: similar-cooking rules a person approved. A pending, rejected or malformed rule is never used."""
    try:
        raw = json.loads(Path(path or SIMILAR_RULES).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ()
    if raw.get('schema_version') != 'similar-cooking-rules/v1':
        return ()
    out = []
    for rule in raw.get('rules', []):
        approval = rule.get('approval') or {}
        low, high = (rule.get('supported_range') or [None, None])[:2]
        if (approval.get('status') == 'APPROVED' and approval.get('approved_by') and approval.get('approved_on')
                and isinstance(low, int) and isinstance(high, int) and low <= high and rule.get('pattern')
                and rule.get('start_setting') is None):
            out.append({**rule, 'compiled': re.compile(rule['pattern']),
                        'excluded': re.compile(rule['exclude_pattern']) if rule.get('exclude_pattern') else None})
    return tuple(out)


def similar_phase(instruction, guide, rules=None):
    """The one approved similar rule for an unmapped heating step on this guide's model, else None."""
    rules = approved_similar_rules() if rules is None else rules
    rows = {row['category_id']: row for row in guide['usage_guide']}
    hits = [r for r in rules if set(r['models']) & set(guide['models']) and r['compiled'].search(instruction)
            and not (r.get('excluded') and r['excluded'].search(instruction))
            and r['official_category'] in rows and 'level_min' in rows[r['official_category']]]
    if len({r['official_category'] for r in hits}) != 1:
        return None  # none, or rules that disagree: keep manual guidance
    rule, row = hits[0], rows[hits[0]['official_category']]
    low = max(rule['supported_range'][0], row['level_min'], guide['levels']['minimum'])
    high = min(rule['supported_range'][1], row['level_max'], guide['levels']['maximum'])
    if low > high:
        return None
    return {'category_id': row['category_id'], 'official_label': row['label'], 'official_example': row['example'],
            'matched_text': rule['source_action'], 'level_min': low, 'level_max': high,
            'origin': 'APPROVED_SIMILAR_RULE', 'rule_id': rule['rule_id'], 'rule_version': rule['rule_version'],
            'approved_by': rule['approval']['approved_by'], 'approved_on': rule['approval']['approved_on']}


def model_code(appliance_id):
    value = str(appliance_id).strip()
    for prefix in ('catalog:', 'model:'):
        value = value.removeprefix(prefix)
    return value.upper()


def resolve_appliances(appliance_ids):
    guides, rows = load_guides(), []
    for appliance_id in dict.fromkeys(appliance_ids or []):
        code = model_code(appliance_id)
        guide = guides.get(code)
        rows.append({'appliance_id': appliance_id, 'model_code': code,
                     'appliance_type': guide['appliance_type'] if guide else None,
                     'guide_id': guide['guide_id'] if guide else None,
                     'guide_version': guide['guide_version'] if guide else None,
                     'status': 'SUPPORTED' if guide else 'UNSUPPORTED_MODEL',
                     'reason': None if guide else REASONS['MODEL_GUIDE_UNAVAILABLE']})
    return rows


def _reason(code):
    return {'code': code, 'message': REASONS[code]}


def _overall(fields):
    statuses = [f['status'] for f in fields if f]
    if 'BLOCKED' in statuses:
        return 'BLOCKED'
    if statuses and all(s == 'VALIDATED' for s in statuses):
        return 'VALIDATED'
    if 'MANUAL_GUIDANCE' in statuses or not statuses:
        return 'MANUAL_GUIDANCE'
    return 'AI_SUGGESTED'


def phases(text):
    """Official usage categories in text order, plus heating verbs the guide does not classify."""
    found, covered = [], []
    for category, pattern in CATEGORY_PATTERNS:
        for match in pattern.finditer(text):
            found.append((match.start(), category, match[0]))
            covered.append(match.span())
    if any(c in {'STEW_FRY', 'STIR_GRILL_PAN'} for _, c, _ in found):
        covered += [m.span() for m in OIL_WARMUP.finditer(text)]
    unmapped = [m for m in GENERIC_HEAT.finditer(text) if not any(a <= m.start() < b for a, b in covered)]
    ordered, seen = [], set()
    for _, category, word in sorted(found):
        if category not in seen:
            seen.add(category)
            ordered.append({'category_id': category, 'matched': word})
    return ordered, [m[0] for m in unmapped]


def single_duration(text):
    values = [m for m in DURATION.finditer(text)]
    if len(values) != 1:
        return None, len(values) > 1
    match = values[0]
    minutes = float(match[2]) * (60 if match[3] == '시간' else 1)
    return {'minutes': minutes, 'text': match[0].strip(), 'approximate': bool(match[1] or match[4])}, False


def stovetop_guidance(instruction, guide, source_step='', similar_rules=None):
    category_rows = {row['category_id']: row for row in guide['usage_guide']}
    ordered, unmapped = phases(instruction)
    # F16: an unmapped simmer/reduce step on its own may use one approved similar-cooking rule.
    similar = similar_phase(instruction, guide, similar_rules) if unmapped and not ordered else None
    # Heat words count only when the source step itself says them; generated wording is flagged.
    source_words = [m[0] for m in HEAT_WORD.finditer(source_step or '')]
    key = lambda w: re.sub(r'\s+', '', w)
    words = [w for w in source_words if key(w) in key(instruction)] if source_step else []
    ai_added = [m[0] for m in HEAT_WORD.finditer(instruction) if key(m[0]) not in {key(w) for w in source_words}]
    if not ordered and not unmapped and not words and not ai_added:
        return None
    if similar:
        unmapped = []
    reasons, items = [], []
    for phase in ordered:
        row = category_rows[phase['category_id']]
        item = {'category_id': row['category_id'], 'official_label': row['label'], 'official_example': row['example'],
                'matched_text': phase['matched']}
        if row.get('level') == 'TURBO':
            item.update(level='TURBO', fallback_level=guide['turbo']['first_use_level_after'],
                        conditions=[REASONS['TURBO_SINGLE_BURNER_ONLY']])
        else:
            item.update(level_min=row['level_min'], level_max=row['level_max'])
        items.append(item)
    heat = {'status': 'AI_SUGGESTED', 'phases': items, 'source_heat_words': words,
            'basis': guide['usage_guide_evidence']}
    if ai_added:
        heat['ai_added_heat_words'] = ai_added
    if similar:
        items.append(similar)
        heat['basis'] = {**guide['usage_guide_evidence'], 'similar_rule': similar['rule_id']}
        reasons.append({'code': 'APPROVED_SIMILAR_RULE', 'message': f"공식 가이드에 없는 조리라 승인된 유사 조리 규칙({similar['rule_id']})으로 '{similar['official_label']}' 범위를 근거로 그 시작 단계를 설정값으로 정합니다(제조사 권장값 아님)."})
    elif items:
        reasons.append(_reason('OFFICIAL_USAGE_RANGE'))
    if words:
        reasons.append(_reason('SOURCE_HEAT_WORD_RECORDED'))
    if ai_added:
        reasons.append(_reason('AI_HEAT_WORD_NOT_IN_SOURCE'))
    if unmapped or not items:
        heat['status'] = 'MANUAL_GUIDANCE'
        heat['unmapped_heat_verbs'] = unmapped
        reasons.append(_reason('USAGE_CATEGORY_NOT_IN_OFFICIAL_GUIDE'))
    if len(set(words)) > 1 or any(HEAT_CHANGE.search(w) for w in words):
        heat['status'] = 'MANUAL_GUIDANCE'
        reasons.append(_reason('SOURCE_HEAT_CHANGE_NOT_MAPPED'))
    ranged = [item for item in items if 'level_min' in item]
    for word in words:
        # Only used to downgrade to manual guidance, never to produce a number.
        low, mid = bool(LOW_WORD.search(word)) and not HIGH_WORD.search(word), bool(MID_WORD.search(word))
        high = bool(HIGH_WORD.search(word)) and not low and not mid
        if any(((low or mid) and item['level_min'] >= 8) or (high and item['level_max'] <= 3) for item in ranged) or (
                (low or mid) and any(item.get('level') == 'TURBO' for item in items)):
            heat['status'] = 'MANUAL_GUIDANCE'
            reasons.append(_reason('SOURCE_HEAT_WORD_CONFLICTS_WITH_USAGE_RANGE'))
            break
    levels = [int(m[1]) for m in EXPLICIT_LEVEL.finditer(instruction)]
    if levels:
        low, high = guide['levels']['minimum'], guide['levels']['maximum']
        if all(low <= level <= high for level in levels) and len(set(levels)) == 1:
            heat.update(status='VALIDATED', source_level=levels[0])
            reasons.append(_reason('SOURCE_LEVEL_WITHIN_MODEL_RANGE'))
        elif any(not low <= level <= high for level in levels):
            heat.update(status='BLOCKED', source_level=levels)
            reasons.append(_reason('LEVEL_OUT_OF_RANGE'))
    if TURBO.search(instruction) and any(p['category_id'] in guide['turbo']['forbidden_categories'] for p in items):
        heat['status'] = 'BLOCKED'
        heat['turbo_evidence'] = guide['turbo']['evidence']
        reasons.append(_reason('TURBO_FORBIDDEN_FOR_STIR_GRILL'))
    heat['reasons'] = reasons
    timer = None
    duration, _ = single_duration(instruction)
    if duration:
        if heat.get('source_level') and isinstance(heat['source_level'], int):
            top = [heat['source_level']]
        else:
            top = [item['level_max'] if 'level_max' in item else guide['turbo']['first_use_level_after'] for item in items]
        if top:
            limit = min(guide['timer']['max_minutes_by_level'][str(level)] for level in top)
            exceeds = duration['minutes'] > limit
            timer = {'status': 'BLOCKED' if exceeds else 'AI_SUGGESTED', 'source_time': duration,
                     'max_minutes_at_level': limit, 'levels_checked': top, 'basis': guide['timer']['evidence'],
                     'reasons': [_reason('TIMER_EXCEEDS_LEVEL_MAX' if exceeds else 'TIMER_WITHIN_LEVEL_MAX')]}
    safety = [note for note in guide.get('safety_notes', [])
              if note['code'] == 'OIL_UNATTENDED' and any(p['category_id'] == 'STEW_FRY' and '튀' in p['matched_text'] for p in items)]
    return {'kind': 'STOVETOP', 'heat': heat, 'timer': timer, 'safety_notes': safety,
            'execution': {'type': 'MANUAL', 'device_command': None,
                          'note': '사용자가 조작부에서 직접 설정합니다. 원격 가열 시작은 지원하지 않습니다.'},
            'status': _overall([heat, timer])}


def oven_guidance(instruction, source_step, guide, model):
    text = source_step or instruction
    lowered = instruction + ' ' + text
    for word, label in UNSUPPORTED_OVEN_WORDS.items():
        if word in lowered and label in guide.get('unsupported_modes', []):
            return {'kind': 'OVEN', 'mode': label, 'status': 'BLOCKED', 'reasons': [_reason('MODE_UNSUPPORTED')],
                    'mock_command': None}
    mode_id = 'AIR_FRY' if re.search(r'에어\s*프라이', lowered) else 'OVEN_BAKE'
    mode = guide['modes'][mode_id]
    temperatures = sorted({int(m[1]) for m in TEMPERATURE.finditer(text)})
    duration, ambiguous_time = single_duration(text)
    result = {'kind': 'OVEN', 'mode': mode_id, 'mode_label': mode['label'], 'model_code': model,
              'source_text': text, 'accessories': mode.get('accessories'), 'containers': mode.get('containers'),
              'safety_notes': guide.get('safety_notes', []), 'mock_command': None}
    if len(temperatures) > 1 or ambiguous_time:
        result.update(status='MANUAL_GUIDANCE', reasons=[_reason('SOURCE_VALUES_AMBIGUOUS')])
        return result
    if not temperatures:
        result.update(status='MANUAL_GUIDANCE', reasons=[_reason('SOURCE_TEMPERATURE_MISSING')])
        return result
    value = temperatures[0]
    confirmed = value in mode['confirmed_temperatures_c']
    temperature = {'value_c': value, 'status': 'VALIDATED' if confirmed else 'MANUAL_GUIDANCE',
                   'reasons': [_reason('TEMPERATURE_CONFIRMED_FOR_MODEL' if confirmed else 'TEMPERATURE_NOT_CONFIRMED_FOR_MODEL')],
                   'basis': [e for e in mode['evidence'] if '℃' in e['excerpt']]}
    time = None
    if duration:
        time = {'source_time': duration, 'duration_sec': int(duration['minutes'] * 60),
                'status': 'VALIDATED' if mode['time_step_confirmed'] else 'MANUAL_GUIDANCE',
                'reasons': [] if mode['time_step_confirmed'] else [_reason('OVEN_TIME_STEP_UNCONFIRMED')]}
    preheat = {'source_says_preheat': bool(PREHEAT.search(text)), 'model_support': mode['preheat'],
               'reasons': [] if PREHEAT.search(text) else [_reason('PREHEAT_SOURCE_UNSPECIFIED')]}
    if PREHEAT.search(instruction) and not PREHEAT.search(text):
        preheat['reasons'].append(_reason('AI_PREHEAT_NOT_IN_SOURCE'))
    result.update(temperature=temperature, time=time, preheat=preheat, status=_overall([temperature, time]))
    if confirmed:
        pending = [name for name, field in [('duration_sec', time)] if field and field['status'] != 'VALIDATED']
        if not preheat['source_says_preheat']:
            pending.append('preheat')
        result['mock_command'] = {'transport': 'MOCK', 'model_code': model, 'mode': mode_id,
                                  'temperature_c': value, 'duration_sec': time['duration_sec'] if time else None,
                                  'preheat': True if preheat['source_says_preheat'] else None,
                                  'start_heating': False, 'requires_user_confirmation': pending}
    return result


def is_oven_task(instruction, source_step):
    return bool(OVEN.search(instruction)) or (bool(OVEN.search(source_step or '')) and bool(re.search(r'굽|구워|구운|구이', instruction)))


START_RULE = 'OFFICIAL_RANGE_START'


def decided_heat(guidance, guide):
    """G03: the one induction level of a heating task, or None when no level is supported by evidence.

    Same rule as the approval-gated default (#293/#296): the source's own level when it is inside the model range,
    otherwise the start (lowest level) of the one official usage range (or of an approved similar-cooking rule's
    range), clamped to the model's level range. Never for TURBO, several phases, a source heat change, a conflicting
    heat word, a concurrency downgrade or a blocked step (those stay manual guidance). No model call."""
    heat = (guidance or {}).get('heat') or {}
    if (guidance or {}).get('kind') != 'STOVETOP' or guide is None or heat.get('status') not in {'AI_SUGGESTED', 'VALIDATED'}:
        return None
    lowest, highest = guide['levels']['minimum'], guide['levels']['maximum']
    level = heat.get('source_level')
    if heat.get('status') == 'VALIDATED':
        if not isinstance(level, int) or not lowest <= level <= highest:
            return None
        return {'heat_level': level, 'origin': 'SOURCE_LEVEL', 'display_text': f'인덕션 {level}단'}
    ranged = [p for p in heat.get('phases') or [] if 'level_min' in p]
    if len(heat.get('phases') or []) != 1 or len(ranged) != 1:
        return None
    phase = ranged[0]
    low, high = max(phase['level_min'], lowest), min(phase['level_max'], highest)
    if low > high:
        return None
    return {'heat_level': low, 'origin': START_RULE, 'display_text': f'인덕션 {low}단',
            'basis_origin': phase.get('origin', 'OFFICIAL_USAGE_RANGE'),
            **({'rule_id': phase['rule_id']} if phase.get('rule_id') else {}),
            # Reference data kept for the detail view and validation; never the user's main line (G03).
            'reference_range': {'category_id': phase['category_id'], 'official_label': phase['official_label'],
                                'level_min': low, 'level_max': high}}


def plan_appliance_guidance(tasks, details, originals, appliance_ids, stages=None):
    """Attach guidance to heating tasks. Never changes task order, quantities or safety gates."""
    appliances = resolve_appliances(appliance_ids)
    guides = load_guides()
    by_type = {}
    for row in appliances:
        if row['status'] == 'SUPPORTED':
            by_type.setdefault(row['appliance_type'], (row['model_code'], guides[row['model_code']]))
    unsupported = [row['model_code'] for row in appliances if row['status'] != 'SUPPORTED']
    missing = 'MODEL_GUIDE_UNAVAILABLE' if unsupported else None
    steps = {raw['recipe_id']: [s.get('instruction', '') for s in raw.get('steps', [])] for raw in originals}
    per_task = {}
    for task in tasks:
        detail = details.get(task.task_id, {})
        if detail.get('action') != 'COOK':
            continue
        number = detail.get('source_step')
        recipe_steps = steps.get(task.recipe_id, [])
        source = recipe_steps[number - 1] if isinstance(number, int) and 1 <= number <= len(recipe_steps) else ''
        if is_oven_task(task.instruction, source):
            if 'oven' in by_type:
                model, guide = by_type['oven']
                guidance = oven_guidance(task.instruction, source, guide, model)
            else:
                guidance = {'kind': 'OVEN', 'status': 'MANUAL_GUIDANCE', 'reasons': [_reason(missing or 'OVEN_NOT_SELECTED')], 'mock_command': None}
        elif 'induction' in by_type:
            model, guide = by_type['induction']
            guidance = stovetop_guidance(task.instruction, guide, source)
            if guidance:
                guidance['model_code'] = model
        else:
            guidance = {'kind': 'STOVETOP', 'status': 'MANUAL_GUIDANCE', 'reasons': [_reason(missing or 'STOVETOP_APPLIANCE_NOT_SELECTED')],
                        'execution': {'type': 'MANUAL', 'device_command': None}}
        if guidance:
            if 'model_code' not in guidance and unsupported:
                guidance['unsupported_models'] = unsupported
            guidance['task_id'] = task.task_id
            per_task[task.task_id] = guidance
    for stage in stages or []:
        burners = [per_task[t] for t in stage.task_ids if t in per_task and per_task[t].get('kind') == 'STOVETOP' and per_task[t].get('heat')]
        if len(burners) < 2:
            continue
        guide = by_type.get('induction', (None, None))[1]
        for item in burners:
            heat = item['heat']
            heat['concurrent_with'] = [x['task_id'] for x in burners if x is not item]
            heat['reasons'].append(_reason('CONCURRENT_BURNERS'))
            if any(p.get('level') == 'TURBO' for p in heat['phases']):
                heat['status'] = 'MANUAL_GUIDANCE'
                heat['reasons'].append(_reason('TURBO_UNAVAILABLE_CONCURRENT'))
            if len(burners) >= 3 and any(p.get('level_max', 0) > 8 for p in heat['phases']):
                heat['status'] = 'MANUAL_GUIDANCE'
                heat['reasons'].append(_reason('THREE_BURNER_POWER_LIMIT'))
                if guide:
                    heat['power_limit_evidence'] = guide['simultaneous_max_levels']['evidence']
            item['status'] = _overall([heat, item.get('timer')])
    induction = by_type.get('induction', (None, None))[1]
    for item in per_task.values():
        decided = decided_heat(item, induction)
        if decided:
            item['decided_setting'] = decided  # G03: the one level shown to the user and used by the Mock setting
    counts = {status: sum(1 for g in per_task.values() if g['status'] == status) for status in STATUSES}
    return {'schema_version': SCHEMA_VERSION, 'appliances': appliances, 'tasks': per_task, 'status_counts': counts,
            'policy': {'runtime_search': False, 'time_scaled_from_power': False, 'remote_heat_start': False,
                       'oven_transport': 'MOCK', 'induction_execution': 'MANUAL',
                       'team_experiment_data_used': False}}


def mock_send(command, confirmed_fields=()):
    """MOCK transport only: validates confirmations, never contacts a device or starts heating."""
    if not command or command.get('transport') != 'MOCK' or command.get('start_heating') is not False:
        return {'accepted': False, 'reason': 'INVALID_MOCK_COMMAND', 'device_contacted': False, 'heating_started': False}
    missing = [field for field in command.get('requires_user_confirmation', []) if field not in set(confirmed_fields)]
    if missing:
        return {'accepted': False, 'reason': 'USER_CONFIRMATION_REQUIRED', 'missing': missing,
                'device_contacted': False, 'heating_started': False}
    return {'accepted': True, 'transport': 'MOCK', 'payload': {k: v for k, v in command.items() if k != 'requires_user_confirmation'},
            'device_contacted': False, 'heating_started': False,
            'note': '사용자 확인은 설정값 전달 동의일 뿐 조리 안전 조건 충족을 뜻하지 않습니다.'}


# --- TASK-5: control classification, plan/task binding and freshness --------------------------------
import hashlib as _hashlib

BINDING_VERSION = 'appliance-binding/v1'


def _digest(value):
    return _hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:24]


def task_fingerprint(task, detail):
    return _digest([task.task_id, task.instruction, detail.get('source_step'), detail.get('action'), task.duration_sec])


def plan_fingerprint(tasks):
    return _digest([[t.task_id, t.instruction, sorted(t.depends_on), t.duration_sec] for t in tasks])


def control_of(guidance):
    """Three separate facts: can it be set on this model, is the value verified, can it be sent automatically."""
    status = guidance.get('status')
    supported = bool(guidance.get('model_code')) and status != 'BLOCKED'
    finals = {}
    if guidance.get('kind') == 'OVEN':
        temperature, time = guidance.get('temperature') or {}, guidance.get('time') or {}
        if temperature.get('status') == 'VALIDATED':
            finals['temperature_c'] = temperature['value_c']
        if time.get('status') == 'VALIDATED':
            finals['duration_sec'] = time['duration_sec']
        if guidance.get('mode') and finals:
            finals['mode'] = guidance['mode']
    else:
        heat = guidance.get('heat') or {}
        if heat.get('status') == 'VALIDATED' and heat.get('source_level') is not None:
            finals['heat_level'] = heat['source_level']
    return {'settable': supported and status in {'VALIDATED', 'AI_SUGGESTED', 'MANUAL_GUIDANCE'},
            'setting_verified': status == 'VALIDATED',
            'auto_control': guidance.get('kind') == 'OVEN' and guidance.get('mock_command') is not None,
            'auto_control_transport': 'MOCK' if guidance.get('mock_command') else None,
            # No evidence, no final value: unverified numbers stay as suggestions in the guidance body.
            'final_values': finals,
            'manual_path_available': True}


def bind_guidance(bundle, tasks, details):
    """Attach task/plan fingerprints and control facts; called by Planning after guidance is built."""
    plan_fp = plan_fingerprint(tasks)
    by_id = {t.task_id: t for t in tasks}
    for task_id, guidance in bundle.get('tasks', {}).items():
        task = by_id.get(task_id)
        if task is None:
            continue
        binding = {'version': BINDING_VERSION, 'task_id': task_id,
                   'task_fingerprint': task_fingerprint(task, details.get(task_id, {})),
                   'plan_fingerprint': plan_fp, 'plan_version': None,
                   'valid_while': 'task_fingerprint and plan_fingerprint unchanged'}
        guidance['binding'] = binding
        guidance['control'] = control_of(guidance)
        guidance['manual_instruction'] = task.instruction
        if guidance.get('mock_command'):
            guidance['mock_command'] = {**guidance['mock_command'], 'binding': dict(binding)}
    bundle['plan_fingerprint'] = plan_fp
    bundle['policy'] = {**bundle.get('policy', {}), 'control_scope': 'OVEN_MOCK_SETTINGS_ONLY',
                        'send_requires': ['cooking_approval', 'backend_validation', 'fresh_binding', 'user_confirmed_fields'],
                        'auto_failure_keeps_manual_path': True}
    return bundle


def revalidate(bundle, tasks, details):
    """After any plan change: guidance whose task or plan changed becomes STALE and loses its command."""
    plan_fp = plan_fingerprint(tasks)
    by_id = {t.task_id: t for t in tasks}
    stale = []
    for task_id, guidance in bundle.get('tasks', {}).items():
        binding = guidance.get('binding') or {}
        task = by_id.get(task_id)
        fresh = task is not None and binding.get('plan_fingerprint') == plan_fp and \
            binding.get('task_fingerprint') == task_fingerprint(task, details.get(task_id, {}))
        if not fresh:
            stale.append(task_id)
            guidance.update(status='STALE', mock_command=None,
                            control={**guidance.get('control', {}), 'auto_control': False, 'auto_control_transport': None,
                                     'final_values': {}, 'setting_verified': False})
    return {'plan_fingerprint': plan_fp, 'stale_task_ids': stale}


def send_guarded(command, confirmed_fields=(), *, cooking_approved=False, backend_validated=False, current=None):
    """MOCK send gate: Cooking approval, Backend validation and a fresh plan/task binding are all required.
    Any rejection leaves the manual path untouched (nothing is changed in the plan)."""
    def reject(reason, **extra):
        return {'accepted': False, 'reason': reason, 'device_contacted': False, 'heating_started': False,
                'manual_path_available': True, **extra}
    if not command or not command.get('binding'):
        return reject('UNBOUND_COMMAND')
    if not cooking_approved:
        return reject('COOKING_APPROVAL_REQUIRED')
    if not backend_validated:
        return reject('BACKEND_VALIDATION_REQUIRED')
    binding = command['binding']
    if not current or current.get('plan_fingerprint') != binding.get('plan_fingerprint') or \
            current.get('task_fingerprint') != binding.get('task_fingerprint'):
        return reject('STALE_PLAN_BINDING')
    result = mock_send({k: v for k, v in command.items() if k != 'binding'}, confirmed_fields)
    if result.get('accepted'):
        result['binding'] = dict(binding)
    else:
        result['manual_path_available'] = True
    return result


# --- STEP 5 TASK 5: approval-gated Mock settings for registered appliances ---------------------------------
SETTING_RULE = 'SOURCE_TEMPERATURE_IS_A_MODEL_CONFIRMED_VALUE'


def registered_oven_settings(bundle, tasks, registered, data_mode='live'):
    """Executable settings (MOCK transfer after user approval, never a heating start) only where:
    - the task is an oven step whose own source text gives one temperature,
    - that temperature is a value the model manual shows (no value is picked from a range), and
    - Backend verified that the user owns this model (registered: catalog id -> registered appliance id).
    Everything else stays manual/reference guidance. Time and preheat are not confirmed for this model,
    so they are never part of the transferred setting; the user sets them."""
    from ..schemas import ApplianceSetting
    by_id = {t.task_id: t for t in tasks}
    guides, settings = load_guides(), []
    for task_id, guidance in (bundle or {}).get('tasks', {}).items():
        temperature = guidance.get('temperature') or {}
        task = by_id.get(task_id)
        if (task is None or guidance.get('kind') != 'OVEN' or guidance.get('status') == 'BLOCKED'
                or not guidance.get('mock_command') or temperature.get('status') != 'VALIDATED'):
            continue
        model = guidance.get('model_code')
        registered_id = registered.get('catalog:' + str(model))
        guide = guides.get(model)
        if not registered_id or guide is None:
            continue
        mode = guide['modes'][guidance['mode']]
        resource = f'appliance:{registered_id}:device'
        manual = [name for name in guidance['mock_command'].get('requires_user_confirmation', [])]
        settings.append(ApplianceSetting(
            setting_id=task_id + ':oven-setting', task_ids=[task_id], recipe_id=task.recipe_id,
            appliance_id=registered_id, model_code=model, cooking_mode=guidance['mode'],
            source_setting={'temperature_c': temperature['value_c'], 'source_text': (guidance.get('source_text') or '')[:300]},
            final_setting={'temperature_c': temperature['value_c']}, compatibility='DIRECT_MATCH',
            calculation_trace=[{'rule': SETTING_RULE, 'source_c': temperature['value_c'],
                                'model_confirmed_values_c': mode['confirmed_temperatures_c'],
                                'not_transferred': manual, 'evidence': [e['excerpt'] for e in temperature.get('basis', [])]}],
            source_refs=[f"{guide['guide_id']}@{guide['guide_version']}"] + [e['url'] for e in temperature.get('basis', [])][:3],
            validation_status='VERIFIED', execution_type='manual', requires_user_approval=True,
            display_text=f"오븐 {_degrees(temperature['value_c'])}℃",
            limitation=('승인하면 온도 설정값만 Mock으로 전달합니다. 가열 시작'
                        + (''.join('·조리 시간' if m == 'duration_sec' else '·예열' if m == 'preheat' else '' for m in manual))
                        + '은 사용자가 직접 정하고 기기에서 시작합니다.'),
            data_mode=data_mode, selection_origin='registered',
            required_resources={resource: 1}, resource_capacities={resource: 1}))
    return settings


def _degrees(value):
    return str(int(value)) if float(value) == int(value) else str(value)


INDUCTION_RULE = 'USER_SELECTED_LEVEL_WITHIN_OFFICIAL_USAGE_RANGE'


def induction_level_choices(bundle, registered):
    """STEP 5-B B12 (approved 12/15, option A): stovetop tasks where the user may pick a level inside the model's
    official usage range. Only one ranged usage category per task, never TURBO (not a level), only for a
    Backend-registered model, and never when the guide already downgraded the task to manual guidance
    (source heat change, conflicting heat word, concurrent turbo). The range is reference data of the manual:
    no value inside it is proposed as a recommendation."""
    guides, out = load_guides(), {}
    for task_id, guidance in (bundle or {}).get('tasks', {}).items():
        heat = guidance.get('heat') or {}
        model = guidance.get('model_code')
        guide = guides.get(model)
        ranged = [p for p in heat.get('phases', []) if 'level_min' in p]
        if (guidance.get('kind') != 'STOVETOP' or heat.get('status') != 'AI_SUGGESTED' or len(heat.get('phases', [])) != 1
                or len(ranged) != 1 or guide is None or not registered.get('catalog:' + str(model))):
            continue
        phase = ranged[0]
        low, high = max(phase['level_min'], guide['levels']['minimum']), min(phase['level_max'], guide['levels']['maximum'])
        decided = decided_heat(guidance, guide)
        if low > high or decided is None:
            continue
        out[task_id] = {'decided_level': decided['heat_level'],'model_code': model, 'category_id': phase['category_id'], 'official_label': phase['official_label'],
                        'level_min': low, 'level_max': high, 'allowed_levels': list(range(low, high + 1)),
                        'basis': heat.get('basis'), 'origin': phase.get('origin', 'OFFICIAL_USAGE_RANGE'),
                        **({'rule_id': phase['rule_id']} if phase.get('rule_id') else {}),
                        'note': '공식 매뉴얼의 요리 종류별 참고 범위입니다. 범위 안에서 직접 고른 단계는 사용자 선택값이며 제조사 권장값이 아닙니다.'}
    return out


def level_key(recipe_id, category_id):
    """Stable key of a level choice: the recipe and the official usage category, not a generated task id.
    STEP 5-C (PC live): a choice keyed by task id was lost when the user's re-plan got new task ids from the model,
    so no Mock setting was ever proposed in user mode."""
    return f'{recipe_id}#{category_id}'


def expand_level_keys(selected, choices, by_id):
    """{task_id: level}. A '<recipe_id>#<category_id>' key applies to every selectable task of that recipe and
    category in this plan (each still gets its own setting and approval); a task-id key is kept as it is."""
    out = {}
    for key, level in (selected or {}).items():
        if '#' not in key:
            out.setdefault(key, level)
            continue
        matched = [tid for tid, choice in choices.items() if tid in by_id
                   and level_key(by_id[tid].recipe_id, choice['category_id']) == key]
        for tid in matched:
            out.setdefault(tid, level)
        if not matched:
            out.setdefault(key, level)  # reported as not selectable below
    return out


def registered_induction_settings(bundle, tasks, registered, selected, data_mode='live'):
    """Approval-gated Mock settings for induction: the user's own level choice, validated by code against the
    official usage range of the task's category and the model's level range. Returns (settings, rejected).
    The setting id carries the level, so a changed choice is a new setting that needs a new approval.
    Only the level is transferred; heating is never started remotely."""
    from ..schemas import ApplianceSetting
    by_id = {t.task_id: t for t in tasks}
    choices, guides = induction_level_choices(bundle, registered), load_guides()
    settings, rejected = [], []
    picks = expand_level_keys(selected, choices, by_id)
    # Hotfix v4 T5: a task the user has not picked for gets the start of the official usage range as the default
    # proposal, labelled with that basis. It is not assumed to be the best level for the dish; the user can change
    # it (a new setting and a new approval) and nothing is sent before approval.
    # G03: the default is the task's decided level (decided_heat), the same value the user sees.
    defaults = {task_id: choice['decided_level'] for task_id, choice in choices.items() if task_id not in picks and task_id in by_id}
    for task_id, level in [*picks.items(), *defaults.items()]:
        default = task_id in defaults
        choice, task = choices.get(task_id), by_id.get(task_id)
        if choice is None or task is None:
            rejected.append({'task_id': task_id, 'level': level, 'code': 'INDUCTION_LEVEL_NOT_SELECTABLE'})
            continue
        if not isinstance(level, int) or level not in choice['allowed_levels']:
            rejected.append({'task_id': task_id, 'level': level, 'code': 'INDUCTION_LEVEL_OUT_OF_RANGE'})
            continue
        model = choice['model_code']
        guide = guides[model]
        registered_id = registered['catalog:' + model]
        resource = f'appliance:{registered_id}:device'
        settings.append(ApplianceSetting(
            setting_id=f'{task_id}:induction-level-{level}', task_ids=[task_id], recipe_id=task.recipe_id,
            appliance_id=registered_id, model_code=model, cooking_mode=choice['category_id'],
            source_setting={'official_label': choice['official_label'], 'level_min': choice['level_min'],
                            'level_max': choice['level_max'], 'origin': 'OFFICIAL_USAGE_RANGE'},
            candidate_setting={'heat_level': level, 'origin': 'OFFICIAL_RANGE_START' if default else 'USER_SELECTED'},
            final_setting={'heat_level': level}, compatibility='OFFICIAL_MAPPING',
            calculation_trace=[{'rule': INDUCTION_RULE, 'selected_level': level, 'allowed_levels': choice['allowed_levels'],
                                'default_from': 'OFFICIAL_RANGE_START' if default else None,
                                'model_levels': [guide['levels']['minimum'], guide['levels']['maximum']],
                                'evidence': [(choice.get('basis') or {}).get('excerpt')], 'manufacturer_recommendation': False}],
            source_refs=[f"{guide['guide_id']}@{guide['guide_version']}", (choice.get('basis') or {}).get('url') or ''][:2],
            validation_status='VERIFIED', execution_type='manual', requires_user_approval=True,
            # G03: one value for the user; the official range and its basis stay in source_setting/calculation_trace.
            display_text=f'인덕션 {level}단',
            limitation=f'인덕션 {level}단으로 설정합니다. 승인하면 이 설정값만 Mock으로 전달하고, 가열은 조작부에서 직접 시작합니다.',
            data_mode=data_mode, selection_origin='registered',
            required_resources={resource: 1}, resource_capacities={resource: 1}))
    return settings, rejected


def concurrent_level_conflicts(bundle, settings):
    """Selected induction levels that the final schedule makes invalid: three burners at once lower the maximum
    level (16 A power control, e.g. 8·7·7), so a level above 7 is not guaranteed there."""
    out = []
    for setting in settings:
        if not setting.setting_id.split(':')[-1].startswith('induction-level-'):
            continue
        heat = ((bundle or {}).get('tasks', {}).get(setting.task_ids[0]) or {}).get('heat') or {}
        if len(heat.get('concurrent_with', [])) >= 2 and setting.final_setting['heat_level'] > 7:
            out.append(setting.setting_id)
    return out
