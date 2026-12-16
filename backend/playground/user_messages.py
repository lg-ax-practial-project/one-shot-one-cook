"""User words for Recognition results (v3 TASK 1.3).

The user area shows the real reason and the next action; internal codes stay in the developer
diagnostics expander. An unknown code is never shown raw in the user area.
"""

ISSUE_TEXT = {
    'NON_SEASONING_INGREDIENT_REQUIRED': ('양념·향신 재료만으로는 메뉴를 고를 수 없어요.',
                                          '닭고기·두부·감자 같은 주재료를 하나 이상 추가해 주세요. 입력한 재료는 그대로 이어서 씁니다. '
                                          '간장 같은 양념 자체를 만드는 법을 찾는다면 "간장 만드는 법"처럼 입력해 주세요.'),
    'UNRELATED_OR_UNCLEAR_INPUT': ('요리와 관련된 입력인지 확인하지 못했어요.',
                                   '메뉴 이름(예: 카레라이스), 가진 재료(예: 감자, 양파), 원하는 요리 느낌을 입력해 주세요.'),
    'UNRELATED_INPUT': ('요리와 관련 없는 입력이에요.', '메뉴 이름이나 가진 재료를 입력해 주세요.'),
    'FOOD_REQUEST_REQUIRED': ('요리 요청으로 보기 어려워요.', '메뉴 이름이나 가진 재료를 입력해 주세요.'),
    'DISH_OR_RECOMMENDATION_DETAILS_REQUIRED': ('어떤 요리를 원하는지 조금 더 알려 주세요.',
                                                '메뉴 이름이나 가진 재료, 원하는 맛(예: 맵지 않게)을 함께 입력해 주세요.'),
    'RECOMMENDATION_DETAILS_REQUIRED': ('추천에 필요한 정보가 부족해요.', '가진 재료나 원하는 맛을 함께 입력해 주세요.'),
    'INGREDIENTS_OR_PREFERENCES_REQUIRED': ('추천 기준이 될 재료나 취향이 없어요.', '가진 재료를 하나 이상 입력해 주세요.'),
    'INGREDIENT_ROLES_REQUIRE_REVIEW': ('입력한 재료가 주재료로 쓰이는 메뉴를 확인하지 못했어요.',
                                        '주재료를 추가하거나 다른 재료로 다시 시도해 주세요.'),
    'ALLERGY_CHECK_REQUIRED': ('알레르기 재료가 들어 있을 수 있는 메뉴가 있어요.', '아래 확인 필요 메뉴의 재료를 직접 확인해 주세요.'),
    'NO_MATCH': ('조건에 맞는 메뉴를 찾지 못했어요.', '재료를 더 추가하거나 조건을 줄여 다시 시도해 주세요.'),
    'TEXT_INTENT_UNAVAILABLE': ('문장 뜻을 분석하지 못했어요.', '메뉴 이름이나 재료를 쉼표로 나눠 입력해 주세요.'),
    'TEXT_INTENT_UNGROUNDED': ('문장에서 메뉴나 재료를 확인하지 못했어요.', '메뉴 이름이나 재료를 쉼표로 나눠 입력해 주세요.'),
    'CATALOG_UNAVAILABLE': ('레시피 DB에 연결하지 못했어요.', 'DB 연결(터널)을 확인한 뒤 다시 시도해 주세요.'),
}
STATUS_TEXT = {
    'CANDIDATES': '추천 메뉴를 찾았어요.',
    'INGREDIENT_RESULT': '재료를 확인했어요.',
    'LIMITED': '추가 정보가 필요해요.',
    'NO_MATCH': '조건에 맞는 메뉴를 찾지 못했어요.',
}
GENERIC = ('요청을 처리하지 못했어요.', '입력을 바꿔 다시 시도해 주세요. 자세한 사유는 개발자 진단에 있습니다.')
ERROR_TEXT = {
    'INVALID_INPUT': ('입력 형식을 확인하지 못했어요.', '입력을 확인한 뒤 다시 시도해 주세요.'),
    'LLM_TIMEOUT_OR_CONNECTION': ('분석 서버에 연결하지 못했어요.', '잠시 뒤 다시 시도해 주세요.'),
    'LLM_PROVIDER_TIMEOUT': ('분석 서버 응답이 너무 늦어요.', '잠시 뒤 다시 시도해 주세요.'),
}


def show_failure(st, exc):
    """An Agent error in user words; the code and message stay in the developer expander (v3 TASK E)."""
    code = getattr(exc, 'code', None)
    reason, action = ISSUE_TEXT.get(code) or ERROR_TEXT.get(code) or GENERIC
    st.error(f'{reason} {action}')
    with st.expander('실패 코드 (개발자)'):
        message = getattr(exc, 'message', '')
        st.code((code if isinstance(code, str) else type(exc).__name__) + (f' · {message}' if isinstance(message, str) and message else ''))


def explain(status, issues):
    """[(reason, next action)] for the user area: one line per known issue, or the status line."""
    lines = [ISSUE_TEXT[code] for code in dict.fromkeys(issues or []) if code in ISSUE_TEXT]
    if not lines and status == 'NO_MATCH':
        lines = [ISSUE_TEXT['NO_MATCH']]
    if not lines and issues:
        lines = [GENERIC]
    # UNRELATED_INPUT always comes with UNRELATED_OR_UNCLEAR_INPUT: one explanation is enough.
    if len(lines) > 1 and ISSUE_TEXT['UNRELATED_INPUT'] in lines:
        lines = [ISSUE_TEXT['UNRELATED_INPUT']] + [x for x in lines if x not in (ISSUE_TEXT['UNRELATED_INPUT'],
                                                                                  ISSUE_TEXT['UNRELATED_OR_UNCLEAR_INPUT'])]
    return lines


def status_text(status):
    return STATUS_TEXT.get(status, '확인 중이에요.')


def has_final(word):
    """True when the last Hangul syllable has a final consonant (을/를 choice)."""
    last = (word or ' ')[-1]
    return '가' <= last <= '힣' and (ord(last) - 0xAC00) % 28 != 0


def seasoning_only(result):
    return 'NON_SEASONING_INGREDIENT_REQUIRED' in ((result or {}).get('issues') or [])


def carried_ingredients(result):
    """Ingredients the Agent read from the last input (kept for the next 'add a main ingredient' input)."""
    return list(((result or {}).get('statistics') or {}).get('confirmed_ingredients') or [])


CONDITION_LABELS = (('required_ingredients', '꼭 넣을 재료'), ('excluded_ingredients', '뺄 재료'), ('allergens', '알레르기'))


def condition_text(conditions):
    """The conditions read from a sentence in user words, or '' when there is none to show (v3 E2E 6e88684:
    the raw dict was shown in the user area). Recipe-level check results stay in the developer diagnostics."""
    conditions = conditions or {}
    parts = [f"{label} {', '.join(map(str, conditions[key]))}" for key, label in CONDITION_LABELS
             if isinstance(conditions.get(key), list) and conditions[key]]
    if conditions.get('spicy') == 'none':
        parts.append('맵지 않게')
    for key, label in (('excluded', '조건 때문에 뺀 메뉴'), ('allergy_check', '알레르기 확인이 필요한 메뉴')):
        if conditions.get(key):
            parts.append(f'{label} {len(conditions[key])}개')
    return ' · '.join(parts)
