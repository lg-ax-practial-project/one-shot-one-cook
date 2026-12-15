"""STEP 5-B B02·B09: evidence-based task dependencies and the user's plan order. Code only, no model call.

Before this, every generated task also waited for the task listed just before it in source order, so a
plan showed every earlier task as a prerequisite and nothing could run beside a hands-free wait unless a
special rule re-linked it. Here a task waits for an earlier source step only when the source shows a
reason to:

- SOURCE_REFERENCE: the step names an earlier step by number ("3에", "4, 5를").
- INGREDIENT: the step names a non-pantry ingredient an earlier step used (the prepared food is reused).
- CONTINUATION: the step continues an earlier result ("넣고", "여기에", "준비한 혼합물" ...).
- FINAL_STEP: the last source step joins every open branch.

Edges inside one source step keep the order the structuring step gave. When in doubt the previous step is
kept as a prerequisite, so a missed reason only costs overlap, never correctness. Safety edges (hygiene,
washes, the doneness gate) are added afterwards by the existing code and are never removed here; resource
order (one person, one board) is added by the scheduler. `reduce_edges` removes only edges that another path
already implies, so every "must happen before" relation stays exactly as it was.
"""
import re

PANTRY = {'소금', '후추', '후춧가루', '설탕', '물', '식용유', '기름', '올리브오일', '올리브유', '참기름', '들기름', '간장',
          '식초', '깨', '통깨', '참깨', '맛술', '미림', '청주', '버터', '밀가루', '전분', '녹말', '물엿', '올리고당', '꿀'}
STEP_REF = re.compile(r'(?<![\d.])([1-9])\s*(?=,|에|을|를|의|와|과|번|\s*단계|\s*,)')
# Explicit reference to the previous result only. Plain verbs ("넣는다") and "함께" are no evidence: every step uses them.
# A participle counts only before a noun ("준비한 대파", "채 썬 파프리카"), not as a verb ending ("채 썬다", "데친 뒤").
CONTINUE = re.compile(r'여기에|여기|이것|이를|거기|위의|앞의|앞서|이어서|계속|다시|'
                      r'(?:준비한|만든|손질한|볶은|익힌|섞은|삶은|데친|튀긴|구운|썬|자른|재운|담은|불린|끓인|식힌|버무린|절인|양념한|밑간한|'
                      r'재워\s*둔|섞어\s*둔|미리\s*만든)\s+(?!뒤|후|다음|때)[가-힣]|①|②|③|④|⑤|'
                      # "볶아 놓은 재료", "삶아 둔 면": a prepared result named by its participle (STEP 5-C PC, 카레라이스)
                      r'(?:볶아|익혀|삶아|구워|튀겨|데쳐|섞어|만들어|썰어|손질해|담아|풀어|재워|불려|식혀|끓여)\s*(?:놓은|둔)\s+[가-힣]|'
                      # seasoning or finishing the dish in progress ("함초가루로 간을 맞춘다") acts on the previous result
                      r'간을\s*(?:맞|하|한다|본|봐)|간한다|간해|맛을\s*(?:보|맞)|마무리')
CIRCLED_DIGITS = '①②③④⑤⑥⑦⑧⑨'
CIRCLED = re.compile('[' + CIRCLED_DIGITS + ']')
DISPLAY_KINDS = ('SOURCE_ORDER', 'SOURCE_REFERENCE', 'INGREDIENT', 'CONTINUATION', 'FINAL_STEP', 'SAFETY')


def clean_name(name):
    """'상추/로메인' -> '상추', '마늘다진것' -> '마늘', '소금 적당량' -> '소금' (matching only)."""
    name = re.sub(r'\[[^\]]*\]', ' ', name or '')
    name = name.split('/')[0]
    name = re.sub(r'\s*(?:\d.*|적당량|약간|조금|다진것|다진 것|간것|채썬것|썬것)$', '', name.strip())
    return name.strip()


def _match_keys(name, raw_terms):
    short = clean_name(name)
    keys = {short} if len(short) >= 2 and short not in PANTRY else set()
    # A raw meat/fish head noun stands for the prepared food ("닭다리살" -> "밑간한 닭에").
    keys |= {term for term in raw_terms if term in short}
    return keys


def task_links(text, step, carried, *, source_text=None, raw_terms=(), opens_step=False, no_ingredients=False, waits=False,
               own_names=()):
    """{earlier_step: reason} for one task. text: the task's own instruction; source_text: its source step (explicit
    step numbers count only when the task opens that step). carried: step -> ingredient names whose prepared food the
    step's result holds (its own and those of the steps it continued); a named ingredient links to the LATEST step
    that holds it, so food that was left to rest is taken after the rest. Shared seasonings and pantry items are no
    evidence. A wait, or a task naming no ingredient and no earlier result, continues the previous step."""
    found = {}
    if opens_step:
        for match in STEP_REF.finditer(source_text or ''):
            j = int(match[1])
            if 1 <= j < step:
                found.setdefault(j, 'SOURCE_REFERENCE')
        # Circled step numbers ("①의 냄비에", "②를 붓고") name an earlier step as plainly as "3에" does.
        for mark in CIRCLED.findall(source_text or ''):
            j = CIRCLED_DIGITS.index(mark) + 1
            if 1 <= j < step:
                found.setdefault(j, 'SOURCE_REFERENCE')
    for name in sorted({n for j in range(1, step) for n in carried.get(j, ())}):
        if any(key in text for key in _match_keys(name, raw_terms)) or (name in own_names and clean_name(name) not in PANTRY):
            latest = max(j for j in range(1, step) if name in carried.get(j, ()))
            found.setdefault(latest, 'INGREDIENT')
    if opens_step and step > 1 and step - 1 not in found:
        if CONTINUE.search(text):
            found[step - 1] = 'CONTINUATION'
        elif waits or (no_ingredients and not found):
            found[step - 1] = 'CONTINUATION'
    return found


def reduce_edges(tasks):
    """Transitive reduction: drop a parent that another parent already depends on. Reachability is unchanged."""
    by_id = {t.task_id: t for t in tasks}
    memo = {}

    def ancestors(tid):
        if tid in memo:
            return memo[tid]
        memo[tid] = set()
        result = set()
        for parent in by_id[tid].depends_on:
            if parent in by_id:
                result.add(parent)
                result |= ancestors(parent)
        memo[tid] = result
        return result

    removed = {}
    for task in tasks:
        parents = [p for p in task.depends_on if p in by_id]
        implied = set()
        for parent in parents:
            implied |= ancestors(parent)
        keep = [p for p in dict.fromkeys(task.depends_on) if p not in implied]
        if len(keep) != len(task.depends_on):
            removed[task.task_id] = sorted(set(task.depends_on) - set(keep))
            task.depends_on = keep
    return removed


def plan_order(tasks, recipe_order):
    """Topological order with source order as the tie-break: the user's plan numbering. Ids stay as they are."""
    from .scheduler import topology
    return topology(tasks, recipe_order, priority={t.task_id: 0 for t in tasks})
