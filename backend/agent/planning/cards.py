"""G2 step card fields (planning-step-card/v1): title and per-step ingredients. Code only.

The LLM only proposes a short title inside the existing structuring call; code validates it against the
task text and the source step and drops it (None) on any doubt. Amounts never come from the LLM: they are
the source step amount (split use) or the ingredient list amount on first use, scaled and formatted by
quantity.py. Reused ingredients and amounts without a source basis stay None. Display fields never change
plan readiness.
"""
import re

from .quantity import parse_quantity, scale_ingredient, TEMPLATE
from .schemas import Ingredient, StepIngredient

TITLE_MAX = 30
# Numbers, temperatures and safety verdicts belong to the instruction and the safety gate, never to a title.
TITLE_BANNED = re.compile(r'\d|℃|°|안전|익었|익음|완전히|속까지|살균|멸균')
SUFFIXES = sorted(['하기', '하며', '하고', '해서', '기', '를', '을', '은', '는', '과', '와', '에', '에서', '로', '으로', '의', '도',
                   '하게', '히', '게'], key=len, reverse=True)
NO_AMOUNT = re.compile(r'없음|미기재|명시\s*없|분량\s*없|미상|모름')
QUALITATIVE = r'약간|적당량|적당히|조금|한\s*꼬집|두\s*꼬집|한\s*줌|취향껏|기호에\s*맞게'
UNIT = (r'큰술|작은술|숟가락|스푼|티스푼|컵|kg|g|mL|ml|L|l|cc|개|쪽|장|줌|모|마리|대|알|봉지|봉|캔|공기|포기|뿌리|송이|'
        r'T|t|Ts|ts|tsp|tbsp|cup')
AMOUNT = re.compile(r'\s*(?:은|는|을|를|과|와|도|만)?\s*\(?\s*(?:(?P<num>(?:약\s*)?\d+(?:\.\d+)?(?:\s*/\s*\d+)?\s*(?:' + UNIT + r'))'
                    r'|(?P<qual>' + QUALITATIVE + r'))')

FIXED_TITLES = {  # code-added tasks get code-owned titles
    'prepare-tools': '조리 도구 준비',
    'hygiene-initial': '손 씻고 칼·도마 소독',
    'safety-core-temperature': '속까지 익었는지 확인',
}


def _stem(token):
    for suffix in SUFFIXES:
        if token.endswith(suffix) and len(token) > len(suffix):
            return token[:-len(suffix)]
    return token


def valid_title(title, *texts):
    """The proposed title if every word is grounded in the task texts; otherwise None."""
    if not isinstance(title, str):
        return None
    clean = ' '.join(title.split())
    if not clean or len(clean) > TITLE_MAX or TITLE_BANNED.search(clean):
        return None
    hay = re.sub(r'\s+', '', ''.join(t for t in texts if t))
    tokens = re.findall(r'[가-힣A-Za-z]+', clean)
    if not tokens:
        return None
    for token in tokens:
        stem = _stem(token)
        if stem in hay or (len(stem) >= 2 and stem[:-1] in hay):
            continue
        # F06: an action verb conjugated in the text ("썬다" for 썰기, "포를 뜬" for 포 뜨기) is still grounded.
        if any(token in verb.split() for _, _, verb in _verbs(hay)):
            continue
        return None  # an action or ingredient the task does not mention
    return clean


def title_fits_task(title, instruction, task_names=(), recipe_names=()):
    """F06: a grounded title must also name this task's food. Every recipe ingredient it names must be one the
    task uses or its own instruction names (not only the shared source step), and it never names a part of an
    ingredient ("가운데 자르기") as if it were the food."""
    if not title:
        return False
    first = title.split(' ')[0].split('·')[0]
    if _stem(first) in PART_WORDS or first in PART_WORDS:
        return False
    own = {n for n in (_short(x) for x in task_names) if n}
    for name in {n for n in (_short(x) for x in recipe_names) if n and n not in PANTRY_NAMES}:
        if name in title and name not in (instruction or '') and not any(name in o or o in name for o in own):
            return False
    return True


VERBS = [  # (pattern in the step text, title verb). Conjugated forms are listed because Korean stems change.
    (r'포를?\s*(?:뜨|뜬|떠)', '포 뜨기'), (r'튀기|튀겨|튀긴', '튀기기'), (r'볶', '볶기'), (r'끓', '끓이기'), (r'굽|구워|구운', '굽기'), (r'삶', '삶기'),
    (r'데치|데쳐|데친', '데치기'), (r'졸이|졸여|졸인|조려|조린다', '졸이기'), (r'찐다|쪄|찌고|찌는', '찌기'),
    (r'녹이|녹여|녹인', '녹이기'), (r'익히|익혀|익힌', '익히기'), (r'식히|식혀|식힌', '식히기'), (r'밥을\s*짓|지은다|짓는다', '밥 짓기'),
    (r'묻히|묻혀|묻힌|입히|입혀|입힌', '옷 입히기'), (r'버무', '버무리기'), (r'재우|재워|재운|밑간', '밑간하기'),
    (r'절이|절여|절인', '절이기'), (r'불리|불려|불린', '불리기'), (r'으깨|으깬|페이스트를\s*만', '으깨기'),
    (r'풀어|푼다|풀고|푼\s', '풀기'), (r'섞|젓', '섞기'), (r'다지|다져|다진다', '다지기'), (r'썰|썬다|썬\s|썰어', '썰기'),
    (r'자르|잘라|자른|토막', '자르기'), (r'찢', '찢기'), (r'깎|벗기|벗겨|떼어|떼고|손질|도려|제거', '손질하기'), (r'헹구|헹궈|씻', '씻기'),
    (r'물기를?\s*(?:제거|빼|뺀|짜|짠|털)', '물기 빼기'), (r'간다|갈아|갈고', '갈기'), (r'거르|걸러|거른', '거르기'), (r'(?<!밑)간을\s*(?:맞|하|한다)', '간 맞추기'),
    (r'담그|담가|담근', '담그기'), (r'말아|만다|말고', '말기'), (r'묶', '묶기'), (r'건지|건져|건진', '건지기'),
    (r'깔고|깐다|깔아', '깔기'), (r'얹|올린다|올려', '얹기'), (r'붓|부어', '붓기'), (r'뿌리|뿌려|뿌린', '뿌리기'),
    (r'냉장|냉동|보관', '보관하기'), (r'기다리|기다린|그대로\s*두', '그대로 두기'), (r'넣는다|넣어요|넣어\s*준다', '넣기'),
    (r'담아|담는|담고|담는다', '담기'), (r'준비', '준비하기'),
]
WEAK_VERBS = {'건지기', '준비하기', '넣기', '담기'}  # "데친 뒤 건진다": the step is the 데치기
CUT_VERBS = {'썰기', '자르기', '다지기', '손질하기', '씻기', '물기 빼기'}
FALLBACK = {'COOK': '익히기', 'PREP': '준비하기', 'WAIT': '그대로 두기', 'SERVE': '담아 내기', 'OTHER': '진행하기'}
# "쇠고기와 감자, 양파, 당근을": the object phrase, items joined by 와/과/comma, ending in 을/를
OBJECT = re.compile(r'((?:(?:[가-힣]+\s)?[가-힣]+(?:와|과|,)\s*)*[가-힣]+)(?:을|를)(?=\s|$)')
TARGET_VERBS = {'버무리기', '옷 입히기', '풀기'}  # "찢은 쇠고기에 양념을 넣고 버무린다": the food the step works on
BARE_VERBS = {'간 맞추기', '밥 짓기'}
NOT_FOOD = {'물기', '불', '간', '옷', '농도', '거품', '기름', '물', '접시', '그릇', '냄비', '팬', '칼', '도마', '손', '뚜껑', '김'}
# F06: a part or position of an ingredient ("양파는 가운데를 잘라", "밑동을 자른다") is never the step's ingredient;
# the ingredient it belongs to is ("양파 자르기").
PART_WORDS = {'가운데', '모서리', '밑동', '끝', '양끝', '양 끝', '꼭지', '심지', '심', '씨', '껍질', '겉껍질', '속', '겉', '겉잎',
              '가장자리', '테두리', '중앙', '윗부분', '아랫부분', '윗동', '아랫동', '머리', '꼬리', '내장', '뿌리', '줄기', '잎',
              '반', '절반', '한쪽', '양쪽', '표면', '단면', '힘줄', '기름기', '비계', '뼈', '물기', '섬유질', '섬유'}
PARTICIPLE = re.compile(r'[ㄱ-ㅎ가-힣]*(?:은|는|ㄴ|던|둔|놓은|한)$')


def _short(name):
    name = re.sub(r'\[[^\]]*\]', ' ', name or '').split('/')[0]
    name = re.sub(r'\s*(?:\d.*|적당량|약간|조금|다진\s*것|간\s*것|채썬\s*것)$', '', name.strip()).strip()
    return name if 1 <= len(name) <= 8 else None


PANTRY_NAMES = {'소금', '후추', '후춧가루', '설탕', '물', '식용유', '기름', '튀김용 기름', '올리브오일', '참기름', '간장', '식초', '깨'}


def _verbs(text):
    """Every (start, end, title verb) in the text, by the table above."""
    found = []
    for pattern, verb in VERBS:
        found += [(m.start(), m.end(), verb) for m in re.finditer(pattern, text)]
    return sorted(found)


def _final_n(ch):
    return '가' <= ch <= '힣' and (ord(ch) - 0xAC00) % 28 == 4  # syllable ending in ㄴ (불린, 썬, 끓는)


def _modifier(sentence, verb):
    """True when the verb only describes a noun ("불린 쌀", "끓는 국물에", "썰어 둔 곤약"), not the step's action."""
    rest = sentence[verb[1]:]
    if re.match(r'\S*\s+(?:뒤|후|다음|때)', rest):
        return False
    if re.match(r'[어아여]?\s*(?:둔|놓은|두었던|놓았던|둔다)\s|\s*(?:낸|된|한)\s+[가-힣]', rest):
        return True
    word = re.match(r'\S*', rest).group(0)
    ending = (sentence[verb[1] - 1] + word)[-1]
    return _final_n(ending) and bool(re.match(r'\S*\s+[가-힣]', rest))


def _main_verb(sentence, verbs):
    """The step's main verb: one in the sentence's last word, else the latest one that is not a noun modifier."""
    last_word = sentence.rstrip(' .!?').rfind(' ') + 1
    final = [v for v in verbs if v[0] >= last_word and v[2] not in WEAK_VERBS]
    if final:
        return final[-1]
    strong = [v for v in verbs if v[2] not in WEAK_VERBS]
    acting = [v for v in strong if not _modifier(sentence, v)]
    return (acting or [v for v in verbs if v[0] >= last_word] or strong or verbs)[-1]


def _food_items(phrase, shorts):
    items = []
    for raw in re.split(r'\s*(?:와|과|,)\s*', phrase.strip()):
        raw = raw.strip().split(' ')[-1]
        if not raw or raw in NOT_FOOD or raw in PART_WORDS or raw in PANTRY_NAMES or (len(raw) < 2 and raw not in shorts) or (_verbs(raw) and _verbs(raw)[0][0] == 0 and raw not in shorts):
            continue
        match = next((n for n in sorted(shorts, key=len, reverse=True) if raw.endswith(n) or n.endswith(raw)), None)
        word = match or raw
        if len(word) <= 6 and word not in items:
            items.append(word)
    return items


def rule_title(action, instruction, names=(), *, source='', dish=None, known=()):
    """STEP 5-B B01: a short action title from code when the proposed title is missing or rejected: the main
    ingredient(s) plus the step's main verb ("상추 손질하기", "도미살 튀기기"). Never cut from the instruction.
    known: the recipe's ingredient names, used to recognise ingredients named in the sentence."""
    kind = action if action in FALLBACK else 'OTHER'
    sentence = sentence_title(instruction)
    verbs = _verbs(sentence)
    if verbs:
        at, _, verb = _main_verb(sentence, verbs)
        # F06/F13: "물을 붓고 카레와 고춧가루를 넣는다": the step ends by adding foods, so it is their 넣기.
        last = [v for v in verbs if v[2] == '넣기' and v[0] >= sentence.rstrip(' .!?').rfind(' ') + 1]
        if last and verb != '넣기':
            obj = [m for m in OBJECT.finditer(sentence) if m.end() <= last[-1][0] and not sentence[m.end():last[-1][0]].strip()]
            if obj and _food_items(obj[-1][1], {n for n in (_short(x) for x in list(names) + list(known)) if n}):
                at, _, verb = last[-1]
        # Several cutting/cleaning verbs in one step ("떼어 물기를 제거하고 자른다") read as one 손질 step.
        if verb in CUT_VERBS and len({v[2] for v in verbs if v[2] in CUT_VERBS and not _modifier(sentence, v)}) >= 2:
            verb = '손질하기'
    else:
        source_verbs = _verbs(sentence_title(source or ''))
        verb = _main_verb(sentence_title(source), source_verbs)[2] if source_verbs else FALLBACK[kind]
        at = len(sentence)
    if kind == 'SERVE':
        title = (dish + ' ' if dish else '') + FALLBACK['SERVE']
        return title if len(title) <= TITLE_MAX and not TITLE_BANNED.search(title) else FALLBACK['SERVE']
    shorts = {n for n in (_short(x) for x in list(names) + list(known)) if n and n not in PANTRY_NAMES}
    picked = []
    if verb in BARE_VERBS:
        return verb
    if verb in TARGET_VERBS:
        targets = [m[1] for m in re.finditer(r'([가-힣]+)에\s', sentence[:at])]
        foods = [x for x in (_food_items(t, shorts) for t in targets) if x and x[0] in shorts]
        picked = foods[-1][:1] if foods else []
    # 1) the verb's own object phrase ("무를 납작하게 썬다", "쇠고기와 감자, 양파를 썬다"), no other verb in between
    before = [m for m in OBJECT.finditer(sentence) if m.end() <= at + 1]
    if before and not picked:
        last = before[-1]
        if not [v for v in verbs if last.end() <= v[0] < at and v[2] not in WEAK_VERBS]:
            picked = _food_items(last[1], shorts)[:2]
    # 2) the task's own ingredients, 3) recipe ingredients named before the verb, in sentence order
    if not picked:
        picked = [n for n in (_short(x) for x in names if x not in PANTRY_NAMES) if n][:2]
    if not picked:
        named = sorted((sentence.find(n), n) for n in shorts if n in sentence[:max(at, 1)])
        picked = list(dict.fromkeys(n for _, n in named))[:2]
    if not picked and before:  # only pantry items are named ("올리브오일을 넣어 섞는다")
        picked = [x for x in re.split(r'\s*(?:와|과|,)\s*', before[-1][1]) if x.split(' ')[-1] in PANTRY_NAMES][:1]
        picked = [p.split(' ')[-1] for p in picked]
    if verb == '물기 빼기':
        picked = picked[:1]
    title = ('·'.join(picked) + ' ' + verb) if picked else verb
    return title if len(title) <= TITLE_MAX and not TITLE_BANNED.search(title) else verb


def sentence_title(instruction):
    """Last resort: the first complete sentence (never a fixed-length cut), without the amount suffix."""
    text = re.split(r'\s*사용량(?:\(|:)', instruction or '')[0].strip()
    first = re.split(r'(?<=[.!?])\s', text)[0].strip()
    return first or text


def fixed_title(local_id):
    if local_id in FIXED_TITLES:
        return FIXED_TITLES[local_id]
    if local_id.startswith('wash-'):
        return '칼·도마 세척'
    if local_id.startswith('handwash-'):
        return '손 씻기'
    if local_id.endswith('-rest'):
        return '그대로 두기'
    return None


def amount_text(row, rendered=False):
    """Display text of a scaled/kept ingredient row, or None when the source gives no amount.
    rendered=True uses the exact value a reviewed instruction template renders (row['display'])."""
    text = ((row.get('display') if rendered else row.get('display_text') or row.get('display')) or '').strip()
    if not text or NO_AMOUNT.search(text):
        return None
    return text[:40]


def step_names(row):
    """Names a source step may use for this ingredient: the Korean display name (F05), the listed name, and the
    Korean head of a bilingual name ("강력분 Flour(Strong)" -> "강력분"). Longest first."""
    names = [row.get('display_name'), row.get('name'), re.split(r'\s*[A-Za-z(]', row.get('name') or '')[0]]
    return sorted({n.strip() for n in names if n and n.strip()}, key=len, reverse=True)


def source_amount(name, source):
    """The amount quoted right after the ingredient name in the source step (split use), or None.
    name: one name or the candidates of step_names(row); "물(80ml)" counts as quoted (F13)."""
    if not source:
        return None
    for candidate in ([name] if isinstance(name, str) else name or []):
        if not candidate:
            continue
        for match in re.finditer(re.escape(candidate), source):
            found = AMOUNT.match(source, match.end())
            if found:
                return ' '.join((found['num'] or found['qual']).split())
    return None


def scaled_text(name, quoted, base, target):
    """Scale a quoted step amount with the same code as the ingredient list (quantity.py)."""
    parsed = parse_quantity(quoted)
    if parsed['kind'] != 'numeric':
        return quoted[:40]
    item = Ingredient(key='step', name=name, amount_text=quoted, quantity=parsed['quantity'], unit=parsed['unit'],
                      scale='linear')
    row, _ = scale_ingredient(item, base, target)
    return amount_text(row)


def generated_card(keys, rows, source, measured, base, target, split=frozenset()):
    """Per-step ingredients of a generated task. measured: keys whose full amount was already shown.
    split: keys the source divides with a step amount somewhere; a step without its own quote then shows no
    amount, because the list total would overlap the later split amounts."""
    items, basis = [], []
    for key in dict.fromkeys(keys):
        row = rows.get(key)
        if row is None:
            continue
        quoted = source_amount(step_names(row), source)
        if quoted is not None:
            text, why = scaled_text(row['name'], quoted, base, target), 'SOURCE_STEP'
        elif key in split:
            text, why = None, 'SPLIT_IN_SOURCE'
        elif key not in measured:
            text, why = amount_text(row), 'INGREDIENT_LIST'
            why = why if text is not None else 'NO_SOURCE_AMOUNT'
        else:
            text, why = None, 'REUSED'
        if text and row.get('amount_origin') == 'estimated' and why == 'INGREDIENT_LIST':
            text = (text + ' (추정)')[:40]  # F26: an AI estimate never reads like the source amount
            why = 'ESTIMATED'
        items.append(StepIngredient(name=(row.get('display_name') or row['name'])[:80], amount_text=text))
        basis.append({'key': key, 'basis': why})
    return items[:30], basis


def curated_card(instruction, ingredients, rows):
    """Per-step ingredients of a reviewed task: the ingredient templates its instruction references."""
    names = {i.key: i.name for i in ingredients}
    items = []
    for key in dict.fromkeys(TEMPLATE.findall(instruction)):
        if key in names:
            items.append(StepIngredient(name=names[key][:80], amount_text=amount_text(rows.get(key) or {}, rendered=True)))
    return items[:30]
