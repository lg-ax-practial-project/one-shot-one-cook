"""Partial recovery of a generated proposal (TASK-2).

Order: deterministic code fixes -> (one LLM repair only for what code cannot fix) -> code fixes again ->
source-verbatim fallback for what is still invalid. Good tasks are kept as they are. A fallback task
quotes the cited source step (amounts masked, Python appends measured amounts) and is CONDITIONAL;
a task that cannot be made safe is RESTRICTED together with every task that depends on it.
No fix invents a fact: it only drops unverifiable model output or copies the source.
"""
import re

from .autogen_models import TaskProposal

AMOUNT = re.compile(r'\d+(?:\.\d+)?(?:\s*/\s*\d+)?\s*(?:큰술|작은술|스푼|mL|ml|㎖|kg|g|컵|개|공기|T|t)(?:씩)?')
FALLBACK_TOOL = '원문에 적힌 도구'
UNSAFE = re.compile(r'https?://|powershell|curl\b|subprocess|락스|표백제|세제|휘발유', re.I)

# Recipe-level codes the fallback stage can absorb; anything else fails the recipe as before.
RECOVERABLE = {'DUPLICATE_TASK', 'DEPENDENCY_REFERENCE', 'INVALID_DAG', 'INGREDIENT_REFERENCE', 'TOOL_MISSING',
               'INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED', 'UNSAFE_INSTRUCTION', 'HEAT_OPERATION_UNGROUNDED',
               'COOKING_INSTRUCTION_MISSING', 'OBSERVATION_CANNOT_CERTIFY_SAFETY', 'ESTIMATE_RANGE',
               'INGREDIENT_COVERAGE', 'SOURCE_STEP_COVERAGE', 'COOKING_OPERATION_MISSING',
               'PREPARATION_OPERATION_MISSING', 'EXTRA_INGREDIENT_ALREADY_LISTED', 'EXTRA_INGREDIENT_SOURCE',
               'EXTRA_INGREDIENT_DUPLICATE', 'ID_VERSION_MISMATCH'}


def _name(text):
    return re.sub(r'\(.*?\)|\s', '', str(text or ''))


def _source(original, step):
    steps = original.get('steps', [])
    return steps[step - 1]['instruction'] if 1 <= step <= len(steps) else ''


def source_text(original, step):
    """Executable text copied from the source: listed amounts become code-owned references and any
    remaining ungrounded number is masked so the free-text quantity rule still holds."""
    text = _mask(_source(original, step))
    return text[:500] or '원문 단계를 확인하며 진행하세요.'


def task_codes(task, original, ids, keys):
    """Errors attributable to one task (subset of autogen.proposal_errors)."""
    from .autogen import HEAT, grounded_free_text
    steps = original.get('steps', [])
    codes = set()
    if any(k not in keys for k in task.ingredient_keys): codes.add('INGREDIENT_REFERENCE')
    if any(k not in ids or k == task.local_id for k in task.depends_on): codes.add('DEPENDENCY_REFERENCE')
    if not task.tools: codes.add('TOOL_MISSING')
    if re.search(r'\d|[{}]', grounded_free_text(task.instruction, steps, task.source_step)):
        codes.add('INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED')
    if UNSAFE.search(task.instruction): codes.add('UNSAFE_INSTRUCTION')
    if 1 <= task.source_step <= len(steps):
        source = steps[task.source_step - 1]['instruction']
        if task.action == 'COOK' and not HEAT.search(source): codes.add('HEAT_OPERATION_UNGROUNDED')
        if task.action == 'COOK' and not HEAT.search(task.instruction): codes.add('COOKING_INSTRUCTION_MISSING')
    if re.search(r'중심온도|살균|식품.?안전|완전히.?익|속까지.?익', task.completion_condition):
        codes.add('OBSERVATION_CANNOT_CERTIFY_SAFETY')
    if (task.estimated_min_sec is None) != (task.estimated_max_sec is None) or (
            task.estimated_min_sec and task.estimated_min_sec > task.estimated_max_sec):
        codes.add('ESTIMATE_RANGE')
    return codes


# F07: source details the model tends to drop when it rewrites a step: a cut length (3cm) and washing.
CUT_LENGTH = re.compile(r'\d+(?:\.\d+)?\s*(?:cm|㎝|mm|㎜|센티)')
# F07: an oven or oil temperature written in the source (220°C). Copied only, never estimated.
TEMPERATURE = re.compile(r'\d+(?:\.\d+)?\s*(?:℃|°C|°F|℉)')
WASH = re.compile(r'씻|헹구|헹궈|헹군')
CLAUSE = re.compile(r'[^.。;\n]+')


def _mask(text):
    """Same masking as source_text: listed amounts become references, other numbers stay only as time/length spans."""
    from .autogen import ORDINAL, SPAN
    text = re.sub(r'[{}]', '', AMOUNT.sub('(계량값 참고)', text)).strip()
    kept = []
    def hold(m):
        kept.append(m[0]); return chr(0xE000 + len(kept) - 1)
    text = ORDINAL.sub(hold, SPAN.sub(hold, text))
    text = re.sub(r'\d+(?:\.\d+)?', '(원문 수치 참고)', text)
    return re.sub('[\ue000-\uf8ff]', lambda m: kept[ord(m[0]) - 0xE000], text)


STOP = re.compile(r'(?:에서|으로|로|에)$')


def _fragment(clause, start, end, before=0, after=2):
    """The words around a detail: `before` words ahead of it, its own word, and the following words up to the
    first one ending in a place/means particle (at most two). Only this short span is quoted, so a restored detail
    never brings other ingredient names into the task text."""
    head = clause[:start].split()
    tail = clause[end:]
    words = [w for w in re.split(r'(\s+)', tail, maxsplit=1)[0:1] if w]  # rest of the detail's own word
    rest = tail[len(words[0]) if words else 0:].split()
    taken = []
    for word in rest[:after]:
        taken.append(word)
        if STOP.search(word):
            break
    text = ' '.join(head[len(head) - before:] if before and head else []) + (' ' if before and head else '')
    return (text + clause[start:end] + (words[0] if words else '') + (' ' + ' '.join(taken) if taken else '')).strip()


def source_details(text):
    """(kind, detail, clause, fragment) for each cut length, temperature and washing phrase in a source step."""
    found = []
    for clause in (c.strip() for c in CLAUSE.findall(text)):
        for m in CUT_LENGTH.finditer(clause):
            found.append(('CUT_LENGTH', re.sub(r'\s+', '', m[0]), clause, _fragment(clause, m.start(), m.end())))
        for m in TEMPERATURE.finditer(clause):
            found.append(('TEMPERATURE', re.sub(r'\s+', '', m[0]), clause, _fragment(clause, m.start(), m.end(), before=1)))
        for m in WASH.finditer(clause):
            found.append(('WASH', 'WASH', clause, _fragment(clause, m.start(), m.end(), before=1, after=1)))
            break
    return found


def restore_source_details(p, original):
    """Re-attach a dropped cut length or washing step by quoting the source clause on the task that cites it.
    Nothing is invented: the clause is copied from the source with amounts masked."""
    fixes = []
    for i, step in enumerate(original.get('steps', []), 1):
        group = [t for t in p.tasks if t.source_step == i]
        if not group:
            continue
        for kind, detail, clause, fragment in source_details(step.get('instruction') or ''):
            text = ' '.join(t.instruction for t in group)
            if (kind == 'WASH' and WASH.search(text)) or (kind != 'WASH' and detail in re.sub(r'\s+', '', text)):
                continue
            words = set(re.findall(r'[가-힣]{2,}', clause))
            # A temperature belongs to the heating task; lengths and washing to the preparation.
            prep = [t for t in group if t.action == ('COOK' if kind == 'TEMPERATURE' else 'PREP')] or group
            target = max(prep, key=lambda t: len(words & set(re.findall(r'[가-힣]{2,}', t.instruction))))
            quote = _mask(fragment)[:120]
            addition = f' (원문 확인: {quote})'
            if quote in target.instruction or len(target.instruction) + len(addition) > 500:
                continue
            target.instruction = target.instruction.rstrip() + addition
            fixes.append({'code': 'SOURCE_DETAIL_DROPPED', 'fix': 'SOURCE_CLAUSE_QUOTED', 'task': target.local_id,
                          'detail': kind})
    return fixes


def code_fix(proposal, original):
    """Deterministic fixes that only drop or re-link unverifiable model output. Returns (proposal, fixes)."""
    from .autogen import grounded_free_text
    p = proposal.model_copy(deep=True)
    fixes = []
    steps = original.get('steps', [])
    if p.recipe_id != original['recipe_id'] or p.recipe_version != original.get('version', 1):
        p.recipe_id, p.recipe_version = original['recipe_id'], original.get('version', 1)
        fixes.append({'code': 'ID_VERSION_MISMATCH', 'fix': 'ECHO_RESTORED'})
    # Extra ingredients: map already-listed names to the listed key, drop unquotable or duplicate ones.
    listed = {_name(x.get('name')): x['key'] for x in original.get('ingredients', [])}
    remap, kept, seen = {}, [], set()
    for i, item in enumerate(p.extra_ingredients, 1):
        old = f'extra-{i}'
        source = _source(original, item.step)
        if _name(item.name) in listed:
            remap[old] = listed[_name(item.name)]; fixes.append({'code': 'EXTRA_INGREDIENT_ALREADY_LISTED', 'fix': 'MAPPED_TO_LISTED', 'name': item.name})
        elif _name(item.name) in seen or not source or item.quote not in source or item.name not in item.quote or (
                item.amount_text and item.amount_text not in item.quote):
            remap[old] = None; fixes.append({'code': 'EXTRA_INGREDIENT_SOURCE', 'fix': 'DROPPED_UNQUOTED', 'name': item.name})
        else:
            seen.add(_name(item.name)); kept.append(item); remap[old] = f'extra-{len(kept)}'
    if len(kept) != len(p.extra_ingredients):
        p.extra_ingredients = kept
        for t in p.tasks:
            t.ingredient_keys = list(dict.fromkeys(remap.get(k, k) for k in t.ingredient_keys if remap.get(k, k)))
    outside = [t.local_id for t in p.tasks if not 1 <= t.source_step <= len(steps)]
    if outside and len(outside) < len(p.tasks):
        p.tasks = [t for t in p.tasks if t.local_id not in outside]
        for t in p.tasks: t.depends_on = [d for d in t.depends_on if d not in outside]
        fixes.append({'code': 'SOURCE_STEP_COVERAGE', 'fix': 'DROPPED_UNCITED_TASK', 'tasks': outside})
    keys = {x.get('key') for x in original.get('ingredients', [])} | {f'extra-{i}' for i in range(1, len(p.extra_ingredients) + 1)}
    # Unique ids; later duplicates get a suffix, references keep pointing at the first.
    seen_ids = set()
    for t in p.tasks:
        if t.local_id in seen_ids:
            n = 2
            while f'{t.local_id[:36]}-{n}' in seen_ids: n += 1
            t.local_id = f'{t.local_id[:36]}-{n}'; fixes.append({'code': 'DUPLICATE_TASK', 'fix': 'RENAMED', 'task': t.local_id})
        seen_ids.add(t.local_id)
    order = {t.local_id: i for i, t in enumerate(p.tasks)}
    for t in p.tasks:
        bad_keys = [k for k in t.ingredient_keys if k not in keys]
        if bad_keys:
            t.ingredient_keys = [k for k in t.ingredient_keys if k in keys]
            fixes.append({'code': 'INGREDIENT_REFERENCE', 'fix': 'DROPPED_UNKNOWN_KEY', 'task': t.local_id})
        # Only earlier existing tasks may be parents: removes unknown, self and forward (cycle) references.
        deps = [d for d in dict.fromkeys(t.depends_on) if d in order and order[d] < order[t.local_id]]
        if deps != t.depends_on:
            t.depends_on = deps; fixes.append({'code': 'DEPENDENCY_REFERENCE', 'fix': 'DROPPED_INVALID_PARENT', 'task': t.local_id})
        if (t.estimated_min_sec is None) != (t.estimated_max_sec is None) or (
                t.estimated_min_sec and t.estimated_min_sec > t.estimated_max_sec):
            t.estimated_min_sec = t.estimated_max_sec = None
            fixes.append({'code': 'ESTIMATE_RANGE', 'fix': 'DROPPED_AI_ESTIMATE', 'task': t.local_id})
        if re.search(r'중심온도|살균|식품.?안전|완전히.?익|속까지.?익', t.completion_condition):
            # The core-temperature gate is added by Python; an observation never certifies safety.
            t.completion_condition = '원문에 적힌 상태가 되었는지 눈으로 확인하세요(안전 판정 아님).'
            t.completion_quote = None
            fixes.append({'code': 'OBSERVATION_CANNOT_CERTIFY_SAFETY', 'fix': 'SAFETY_CLAIM_REMOVED', 'task': t.local_id})
        if re.search(r'\d|[{}]', grounded_free_text(t.instruction, steps, t.source_step)):
            masked = AMOUNT.sub('(계량값 참고)', t.instruction)
            if masked != t.instruction and not re.search(r'\d|[{}]', grounded_free_text(masked, steps, t.source_step)):
                t.instruction = masked
                fixes.append({'code': 'INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED', 'fix': 'AMOUNT_MASKED', 'task': t.local_id})
    # Missing ingredient keys: assign to a task of the source step that names the ingredient.
    used = {k for t in p.tasks for k in t.ingredient_keys}
    for item in original.get('ingredients', []):
        if item['key'] in used or not _name(item.get('name')): continue
        step = next((i for i, s in enumerate(steps, 1) if _name(item['name']) in _name(s['instruction'])), None)
        group = [t for t in p.tasks if t.source_step == step] if step else []
        target = next((t for t in group if t.action in {'PREP', 'COOK'}), group[0] if group else None)
        if target:
            target.ingredient_keys.append(item['key']); used.add(item['key'])
            fixes.append({'code': 'INGREDIENT_COVERAGE', 'fix': 'ASSIGNED_BY_SOURCE_MENTION', 'task': target.local_id, 'key': item['key']})
    fixes += restore_source_details(p, original)
    return p, fixes


def _fallback_task(original, step, action, local_id, depends_on):
    return TaskProposal(local_id=local_id, source_step=step, action=action, instruction=source_text(original, step),
                        ingredient_keys=[], tools=[FALLBACK_TOOL], depends_on=depends_on, estimated_min_sec=None,
                        estimated_max_sec=None, completion_condition='원문 단계의 동작을 마쳤는지 확인하세요.',
                        completion_quote=None)


def fallback(proposal, original):
    """Absorb the errors code_fix left. Returns (proposal, {local_id: {status, codes}}, notes)."""
    from .autogen import CUT, HEAT, HEAT_ACTION
    p = proposal.model_copy(deep=True)
    steps = original.get('steps', [])
    marks, notes = {}, []

    def mark(tid, status, code):
        entry = marks.setdefault(tid, {'status': status, 'codes': []})
        if status == 'RESTRICTED': entry['status'] = 'RESTRICTED'
        if code not in entry['codes']: entry['codes'].append(code)

    ids = {t.local_id for t in p.tasks}
    keys = {x.get('key') for x in original.get('ingredients', [])} | {f'extra-{i}' for i in range(1, len(p.extra_ingredients) + 1)}
    for t in p.tasks:
        codes = task_codes(t, original, ids, keys)
        source = _source(original, t.source_step)
        if 'UNSAFE_INSTRUCTION' in codes and UNSAFE.search(source):
            t.instruction = '안전하지 않은 내용이 포함되어 이 단계는 자동으로 안내하지 않습니다. 원문을 직접 확인하세요.'
            mark(t.local_id, 'RESTRICTED', 'UNSAFE_SOURCE_INSTRUCTION'); continue
        if codes & {'UNSAFE_INSTRUCTION', 'INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED', 'COOKING_INSTRUCTION_MISSING',
                    'HEAT_OPERATION_UNGROUNDED'}:
            t.instruction = source_text(original, t.source_step)
            if 'HEAT_OPERATION_UNGROUNDED' in codes: t.action = 'OTHER'
            for code in sorted(codes & {'UNSAFE_INSTRUCTION', 'INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED',
                                        'COOKING_INSTRUCTION_MISSING', 'HEAT_OPERATION_UNGROUNDED'}):
                mark(t.local_id, 'CONDITIONAL', code)
        if 'TOOL_MISSING' in codes:
            t.tools = [FALLBACK_TOOL]; mark(t.local_id, 'CONDITIONAL', 'TOOL_MISSING')
    # Source steps with no task, or a heating/cutting step without its operation: add a verbatim task.
    for i, step in enumerate(steps, 1):
        group = [t for t in p.tasks if t.source_step == i]
        need = None
        if not group:
            need = ('COOK' if HEAT_ACTION.search(step['instruction']) else 'PREP' if CUT.search(step['instruction']) else 'OTHER', 'SOURCE_STEP_COVERAGE')
        elif HEAT_ACTION.search(step['instruction']) and not any(t.action == 'COOK' for t in group):
            need = ('COOK', 'COOKING_OPERATION_MISSING')
        elif CUT.search(step['instruction']) and not any(t.action == 'PREP' for t in group):
            need = ('PREP', 'PREPARATION_OPERATION_MISSING')
        if not need: continue
        local_id = f'src-{i}-{need[0].lower()}'
        before = [t for t in p.tasks if t.source_step < i] + ([g for g in group] if need[0] == 'COOK' else [])
        task = _fallback_task(original, i, need[0], local_id, [before[-1].local_id] if before else [])
        if need[0] == 'PREP' and HEAT_ACTION.search(step['instruction']):
            # Hotfix v4 T2: the cut half of a cut-and-heat step. The same verbatim text as the heating task read as a
            # duplicate step ("튀기기" twice); say which part this is without rewriting the source.
            task.instruction = ('가열은 다음 작업에서 해요. 이 작업에서는 아래 원문 중 가열 전 손질·밑준비까지만 하세요. '
                                + task.instruction)[:500]
            task.title = '가열 전 손질하기'
        index = max((p.tasks.index(t) for t in before), default=-1) + 1
        p.tasks.insert(index, task)
        if need[0] == 'PREP':
            for g in group: g.depends_on = list(dict.fromkeys(g.depends_on + [local_id]))
        mark(local_id, 'CONDITIONAL', need[1])
    # Ingredients still unused: measured at the first task, flagged for the user.
    used = {k for t in p.tasks for k in t.ingredient_keys}
    missing = [x for x in original.get('ingredients', []) if x['key'] not in used]
    missing_extra = [f'extra-{i}' for i in range(1, len(p.extra_ingredients) + 1) if f'extra-{i}' not in used]
    if (missing or missing_extra) and p.tasks:
        first = p.tasks[0]
        first.ingredient_keys += [x['key'] for x in missing] + missing_extra
        mark(first.local_id, 'CONDITIONAL', 'INGREDIENT_USE_UNPLACED')
        notes.append({'code': 'INGREDIENT_USE_UNPLACED', 'location': original['recipe_id'],
                      'message': '원문 단계에서 사용 시점을 찾지 못한 재료가 있어 첫 작업에서 계량만 안내합니다: '
                                 + ', '.join(x.get('name', '') for x in missing) + '. 원문을 확인하세요.', 'kind': 'CONDITIONAL'})
    return p, marks, notes


def restricted_closure(tasks, restricted_ids):
    """Restricted tasks plus every task that (transitively) depends on them."""
    blocked = set(restricted_ids)
    changed = True
    while changed:
        changed = False
        for t in tasks:
            if t.task_id not in blocked and blocked.intersection(t.depends_on):
                blocked.add(t.task_id); changed = True
    return blocked


# --- Phase 2 TASK-2: first-call failure -> source-only preview ----------------------------------------------
# Provider-side failures of the first proposal call. Validation failures of a returned proposal keep the
# existing repair/fallback path; these only cover "no usable model answer at all".
PROVIDER_FAILURES = {'LLM_TIMEOUT_OR_CONNECTION', 'LLM_PROVIDER_TIMEOUT', 'LLM_SERVER_ERROR', 'LLM_RATE_LIMIT', 'LLM_REQUEST_REJECTED',
                     'LLM_STRUCTURED_RESPONSE_INVALID', 'LLM_INCOMPLETE_OR_REFUSED', 'LLM_SCHEMA_INVALID',
                     'LLM_AUTHENTICATION', 'LLM_MODEL_NOT_CONFIGURED', 'LLM_KEY_MISSING', 'LLM_MODEL_ID_INVALID',
                     'AUTOGEN_RECIPE_SET', 'EXTERNAL_DEADLINE', 'API_BUDGET_EXHAUSTED', 'LLM_PURPOSE_BUDGET',
                     'REPLAY_MISS', 'LLM_DISABLED'}
# Retry advice by failure kind. A transient provider failure may be retried as is; a configuration failure
# needs the operator; a structurally invalid answer may be retried once; budget/deadline needs a new request.
RETRY_ADVICE = {
    'TRANSIENT': ('RETRY_LATER', '모델 서버가 일시적으로 응답하지 않았습니다. 잠시 뒤 다시 계획을 만들어 주세요.'),
    'CONFIGURATION': ('OPERATOR_ACTION', '모델 설정 문제로 호출하지 못했습니다. 운영 설정(모델 ID·키)을 확인해야 합니다.'),
    'INVALID_ANSWER': ('RETRY_ONCE', '모델 응답 형식이 맞지 않았습니다. 한 번 더 시도할 수 있습니다.'),
    'BUDGET': ('NEW_REQUEST', '요청 시간 또는 호출 한도를 다 써서 멈췄습니다. 새 요청으로 다시 시도해 주세요.'),
}
FAILURE_KIND = {'LLM_TIMEOUT_OR_CONNECTION': 'TRANSIENT', 'LLM_PROVIDER_TIMEOUT': 'TRANSIENT', 'LLM_SERVER_ERROR': 'TRANSIENT', 'LLM_RATE_LIMIT': 'TRANSIENT',
                'LLM_AUTHENTICATION': 'CONFIGURATION', 'LLM_MODEL_NOT_CONFIGURED': 'CONFIGURATION',
                'LLM_KEY_MISSING': 'CONFIGURATION', 'LLM_MODEL_ID_INVALID': 'CONFIGURATION',
                'LLM_REQUEST_REJECTED': 'CONFIGURATION', 'LLM_DISABLED': 'CONFIGURATION',
                'LLM_STRUCTURED_RESPONSE_INVALID': 'INVALID_ANSWER', 'LLM_INCOMPLETE_OR_REFUSED': 'INVALID_ANSWER',
                'LLM_SCHEMA_INVALID': 'INVALID_ANSWER', 'AUTOGEN_RECIPE_SET': 'INVALID_ANSWER',
                'EXTERNAL_DEADLINE': 'BUDGET', 'API_BUDGET_EXHAUSTED': 'BUDGET', 'LLM_PURPOSE_BUDGET': 'BUDGET',
                'REPLAY_MISS': 'INVALID_ANSWER'}


def retry_advice(code, transient=False):
    kind = 'TRANSIENT' if transient else FAILURE_KIND.get(code, 'INVALID_ANSWER')
    action, message = RETRY_ADVICE[kind]
    return {'failure_code': code, 'failure_kind': kind, 'action': action, 'message': message,
            'retryable': action in {'RETRY_LATER', 'RETRY_ONCE', 'NEW_REQUEST'}}


def _risk_terms_from_steps(original, tasks):
    """Phase 2 TASK-7: raw meat/seafood named only in a source step (damaged ingredient list) still counts
    for the D-001/D-002 doneness gate in a source-only preview. Verbatim quote, no amount."""
    from .autogen import SAFETY
    from .autogen_models import ExtraIngredient
    listed = ' '.join(x.get('name', '') for x in original.get('ingredients', []))
    qualifiers = SAFETY['ready_to_eat']['qualifiers']
    found = []
    for kind in ['meat', 'seafood']:
        for term in SAFETY[kind]['terms']:
            if term in listed or any(term in x.name for x in found):
                continue
            for i, step in enumerate(original.get('steps', []), 1):
                text = step.get('instruction', '')
                # A whole word, not a seasoning or another word (새우젓, 굴소스, 굴려).
                match = re.search(r'(?<![가-힣])' + re.escape(term) + r'(?!소스|가루|액젓|젓|분말|스톡|육수|려|러|리)', text)
                if not match:
                    continue
                at = match.start()
                # "훈제 연어", "통조림 참치": a ready-to-eat product named in the step is not raw food.
                if any(text[:at].rstrip().endswith(q) for q in qualifiers):
                    continue
                found.append(ExtraIngredient(name=term, step=i, quote=text[max(0, at - 10):at + len(term) + 40],
                                             amount_text=None))
                task = next((t for t in tasks if t.source_step == i), None)
                if task is not None:
                    task.ingredient_keys.append(f'extra-{len(found)}')
                break
    return found


def source_only_proposal(original):
    """A minimal plan built by code from the source steps alone: one verbatim task per step, the operation
    inferred from the step's own verb, ingredients assigned only where the step names them. No model output,
    no invented time, amount, temperature or completion fact. Every task is CONDITIONAL."""
    from .autogen import CUT, HEAT_ACTION
    from .autogen_models import RecipeProposal
    steps = original.get('steps', [])
    tasks = []
    for i, step in enumerate(steps, 1):
        text = step.get('instruction', '')
        if HEAT_ACTION.search(text):
            action, tools = 'COOK', ['원문에 적힌 조리 도구']
        elif CUT.search(text):
            action, tools = 'PREP', ['칼', '도마']
        elif i == len(steps) and re.search(r'담|내요|낸다|곁들', text):
            action, tools = 'SERVE', ['그릇']
        else:
            action, tools = 'OTHER', [FALLBACK_TOOL]
        tasks.append(TaskProposal(local_id=f'src-{i}', source_step=i, action=action, instruction=source_text(original, i),
                                  ingredient_keys=[], tools=tools, depends_on=[f'src-{i - 1}'] if i > 1 else [],
                                  estimated_min_sec=None, estimated_max_sec=None,
                                  completion_condition='원문 단계의 동작을 마쳤는지 직접 확인하세요(안전 판정 아님).',
                                  completion_quote=None, title=None))
    return RecipeProposal(recipe_id=original['recipe_id'], recipe_version=original.get('version', 1),
                          extra_ingredients=_risk_terms_from_steps(original, tasks), tasks=tasks or [TaskProposal(
                              local_id='src-1', source_step=1, action='OTHER', instruction='원문을 확인하세요.',
                              ingredient_keys=[], tools=[FALLBACK_TOOL], depends_on=[], estimated_min_sec=None,
                              estimated_max_sec=None, completion_condition='원문 확인', completion_quote=None)])
