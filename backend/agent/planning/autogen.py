"""Generate source-bound task plans; Python owns quantities, hygiene and validation."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .autogen_models import PROMPT, SUPPLEMENT_PROMPT, ProposalBatch, SupplementedProposalBatch, ExtraIngredient
from .dependencies import clean_name
from .cards import fixed_title, generated_card, rule_title, sentence_title, source_amount, title_fits_task, valid_title
from .llm.provider import ask
from .llm.recipe_parser import public_recipe
from .quantity import resolve_catalog_quantity, scale_ingredient
from .cards import step_names  # F13: split amounts quoted under a Korean or bilingual name
from .runtime import BudgetLimits, ExternalFailure, RequestRuntime
from .schemas import CuratedRecipe, CookingTask, Ingredient, Issue, PlanningFacts, Source, Tool
from .scheduler import merge_tasks, schedule, topology
from .utensils import prepare_tools

SAFETY = json.loads(Path(__file__).with_name('safety_rules.json').read_text(encoding='utf-8'))
DONENESS_CODE='DONENESS_CONFIRMED'  # D-002 user doneness confirmation (SAFETY_REQUIRED); Cooking must accept it
# '불' as fire, not the 불리다 (soak) forms or 불고기
FIRE_WORD = re.compile(r'불(?!리|린|려|고기)|오븐|레인지|밥솥|취사|팬|냄비|솥|화구|인덕션|가스')
COLD_WAIT = re.compile(r'냉장|냉동|해감|식히|식혀|불리|불린|불려|휴지|절이|절여|절인')
# Pan-frying verbs (지지다·부치다: 전, 지단, 부침개). Only verb endings, so 넘어지지·깨지지 않게 never match.
PANFRY_ACTION = r'지진다|지져|지지(?:고|세요|면|다가|며)|부친다|부쳐|부치(?:고|세요|면|듯|다가|며)|부친(?=\s)'
HEAT = re.compile(r'볶|끓|굽|구운|구워|튀|삶|가열|익히|데치|데친|데쳐|졸|찐다|찌는|찌고|쪄|녹이|녹여|녹인다|지지기|부치기|' + PANFRY_ACTION)
# Stricter: a step whose only heat word is a completed participle (볶은 양파, 구운 연어) may describe an earlier
# result, so source fallback does not add a new heating task for it. Grounding still uses HEAT.
HEAT_ACTION = re.compile(r'볶(?!은(?!\s*(?:뒤|후|다음)))|끓|굽|구운(?=\s*(?:뒤|후|다음))|구워|튀|삶|가열|익히|데치|데친|데쳐|졸|찐다|찌는|찌고|쪄|녹이|녹여|녹인다|' + PANFRY_ACTION)
CUT = re.compile(r'썰|다진|다져|다진다|자른|손질|깎')
# A source time directly followed by a hands-free rest verb ("약 30분 밑간해둡니다", "1시간 재운다").
REST_WORDS = r'재워|재우|재운|밑간|숙성|절여|절이|절인|휴지|불려|불리|담가|담궈|담근|발효'
REST_TIME = re.compile(r'(\d+(?:\.\d+)?)\s*(?:[~∼-]\s*(\d+(?:\.\d+)?))?\s*(분|시간)\s*(?:간|정도|이상|가량)?\s*(?:동안)?\s*(?:을|를)?\s*(?:'+REST_WORDS+')')
REST = re.compile(REST_WORDS)
# Phase 2 TASK-4: a plain "leave it" wait and the source time attached to it; never near a heat source.
HOLD_WORDS = REST_WORDS + r'|둬|두어|둔다|두세요|두고|놓아|놔'
HOLD = re.compile(HOLD_WORDS)
HOLD_TIME = re.compile(r'(\d+(?:\.\d+)?)\s*(?:[~∼-]\s*(\d+(?:\.\d+)?))?\s*(분|시간)\s*(?:간|정도|이상|가량)?\s*(?:동안)?\s*(?:을|를)?\s*(?:그대로\s*)?(?:'+HOLD_WORDS+')')
# F07: the wait time written after the wait in parentheses ("발효한다. (상온에서 약 1시간)").
HOLD_TIME_AFTER = re.compile(r'(?:'+HOLD_WORDS+r')[^()]{0,20}\(\s*[^()\d]{0,12}?(?:약\s*)?(\d+(?:\.\d+)?)\s*(?:[~∼-]\s*(\d+(?:\.\d+)?))?\s*(분|시간)\s*(?:간|정도|가량)?\s*\)')
FIRE = re.compile(r'불|오븐|레인지|밥솥|취사|팬|냄비|솥|화구|인덕션|가스')


def rest_time(source, instruction, action):
    """Hands-free rest stated in the source with its own time. Only for non-heating, non-wait tasks whose
    instruction carries the same rest verb, so the time cannot belong to another sub-step."""
    if action in {'COOK','WAIT'} or HEAT.search(source) or not REST.search(instruction):return None
    match=REST_TIME.search(source)
    if not match:return None
    factor={'분':60,'시간':3600}[match[3]]
    low,high=Decimal(match[1])*factor,Decimal(match[2] or match[1])*factor
    return {'min_sec':float(low),'max_sec':float(high),'origin':'SOURCE','quote':match[0]} if high==int(high) else None
TOOL_NAMES = {'칼':'knife','식칼':'knife','부엌칼':'knife','조리용 칼':'knife','조리용주걱':'spatula','조리용 주걱':'spatula','도마':'board','냄비':'pot','팬':'pan','프라이팬':'pan','프라이팬/팬':'pan',
              '볼':'bowl','그릇':'bowl','주걱':'spatula','숟가락':'spoon','체':'strainer','온도계':'thermometer'}


# v3 TASK 8: vessels the food is heated in (not utensils that handle it).
HEATED_VESSEL=re.compile(r'냄비|팬|웍|솥|튀김기|오븐|에어\s*프라이어|전자레인지|찜기|그릴|석쇠|불판|철판|뚝배기')


def automatic_runtime():
    from .llm.provider import OpenAIProvider
    # No service-time appliance web search. One semantic repair can use the
    # second recipe call, inside the same total 3-call/60-second request budget.
    # A two-menu request spends one proposal call per menu and has no repair left.
    return RequestRuntime(llm=OpenAIProvider(), limits=BudgetLimits(recipe_calls=2, evidence_calls=0,
        search_calls=0, extract_calls=0, documents=0))


def amount_reference(row):
    return row.get('display_text') or row.get('display') or None


def notice(code, location, message, kind='INFO'):
    return {'code':code,'location':location,'message':message,'kind':kind}


def josa(word,pair=('은','는')):
    last=(word or ' ')[-1]
    return pair[0] if '가'<=last<='힣' and (ord(last)-0xAC00)%28 else pair[1]


def bind_source_supplements(proposal,original):
    """Recover explicit commonly omitted ingredients from steps, never infer a dose."""
    proposal=proposal.model_copy(deep=True)
    existing={x.get('name','').replace(' ','') for x in original.get('ingredients',[])}
    for item in proposal.extra_ingredients:
        # v3 TASK 7: an amount the model cites must be the one the quote gives to this ingredient (물 2컵과 간장
        # 1큰술: 물 is 2컵, never 1큰술). Otherwise the amount written right after the name in the quote is used,
        # or none (qualitative), never the model's.
        if item.amount_text and item.quote:
            if re.search(re.escape(item.name)+r'\s*'+re.escape(item.amount_text),item.quote):continue
            at=re.search(re.escape(item.name)+r'\s*(\d+(?:\.\d+)?(?:\s*/\s*\d+)?\s*(?:큰술|작은술|mL|ml|kg|g|컵|개|L))',item.quote)
            item.amount_text=at[1].strip() if at else None
    for name in ['버터','물','식용유','밀가루','전분','간장','설탕','소금','달걀','식초','레몬','우유']:
        if name in existing:continue
        steps=original.get('steps',[])
        # Hotfix v4 T3: the model's own entry is kept when its quote is in the cited step. Re-deriving it from the
        # first match moved 물 onto '찬물 2컵' (a separate extra), so the plan showed 물 2컵 next to 찬물 2컵 and
        # 물 1컵 after halving: a quantity the source never gave to 물.
        mine=next((x for x in proposal.extra_ingredients if x.name==name),None)
        if mine and mine.quote and 1<=mine.step<=len(steps) and squash(mine.quote) in squash(steps[mine.step-1]['instruction']):
            index=proposal.extra_ingredients.index(mine)
            if not any(f'extra-{index+1}' in t.ingredient_keys for t in proposal.tasks):
                group=[t for t in proposal.tasks if t.source_step==mine.step]
                selected=next((t for t in group if t.action=='COOK'),group[0] if group else None)
                if selected:selected.ingredient_keys.append(f'extra-{index+1}')
            continue
        token='(?:찬물|물)' if name=='물' else re.escape(name)
        # '가' is a particle, but '가루' continues a listed compound (전분 -> 전분가루).
        pattern=r'(?<![가-힣])'+token+r'(?!가루)(?=\s|\d|에|을|를|은|는|이|가|과|와|로|$)'
        # A compound the model already lists as its own extra (찬물) is not this ingredient.
        taken={x.name for x in proposal.extra_ingredients if x.name!=name}
        found=next(((i,step['instruction'],m) for i,step in enumerate(steps,1)
                    for m in re.finditer(pattern,step['instruction']) if m.group(0)==name or m.group(0) not in taken),None)
        if not found:continue
        step,text,match=found
        amount=re.match(r'\s*(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*(큰술|작은술|mL|ml|kg|g|컵|개|L)',text[match.end():])
        amount_text=amount[0].strip() if amount else None
        fact=ExtraIngredient(name=name,step=step,quote=text[max(0,match.start()-10):min(len(text),match.end()+70)],amount_text=amount_text)
        index=next((i for i,x in enumerate(proposal.extra_ingredients) if x.name==name),len(proposal.extra_ingredients))
        if index==len(proposal.extra_ingredients):proposal.extra_ingredients.append(fact)
        else:proposal.extra_ingredients[index]=fact
        group=[t for t in proposal.tasks if t.source_step==step]
        selected=next((t for t in group if t.action=='COOK'),group[0] if group else None)
        if selected and f'extra-{index+1}' not in selected.ingredient_keys:selected.ingredient_keys.append(f'extra-{index+1}')
    for task in proposal.tasks:
        source=original['steps'][task.source_step-1]['instruction'] if 1<=task.source_step<=len(original.get('steps',[])) else ''
        # Neither the cited source step nor the task text heats anything (e.g. "익으면 건져
        # 찢어 양념한다"): it is post-heating handling, not a COOK task. Python relabels it
        # instead of asking the model to invent a heating operation.
        if task.action=='COOK' and not HEAT.search(source) and not HEAT.search(task.instruction):task.action='OTHER'
    raw_keys={x['key'] for x in original.get('ingredients',[]) if risk_rule({'ingredients':[x]})}
    # STEP 5-B B02: a repair answer may echo an earlier code split ("-veg" task with the old template). Only food that
    # is itself cut stays split; seasonings go back to the raw-food task, and the old template text is replaced.
    from .dependencies import PANTRY,clean_name
    names={x.get('key'):x.get('name','') for x in original.get('ingredients',[])}
    def cuttable(key):return clean_name(names.get(key,'')) not in PANTRY and not QUALITATIVE_ONLY.search(names.get(key,''))
    by_local={t.local_id:t for t in proposal.tasks}
    for veg in [t for t in proposal.tasks if t.local_id.endswith('-veg')]:
        partner=by_local.get(veg.local_id[:-4])
        if partner is None or any(cuttable(k) for k in veg.ingredient_keys):continue
        partner.ingredient_keys=list(dict.fromkeys(partner.ingredient_keys+veg.ingredient_keys))
        partner.depends_on=[d for d in partner.depends_on if d!=veg.local_id]
        for other in proposal.tasks:
            other.depends_on=[partner.local_id if d==veg.local_id else d for d in other.depends_on if d!=partner.local_id or other is not partner]
        proposal.tasks=[t for t in proposal.tasks if t is not veg]
    for task in proposal.tasks:
        if '원문에 지정된 형태' in task.instruction:
            listed=', '.join(clean_name(names[k]) or names[k] for k in task.ingredient_keys if k in names and cuttable(k)) or '재료'
            task.instruction=(f'{listed}{josa(listed,("을","를"))} 원문대로 손질해 다른 용기에 담아 두세요.'
                              if task.local_id.endswith('-veg') else
                              f'{listed}{josa(listed,("을","를"))} 원문대로 손질하고 전용 용기에 담으세요.')
    expanded=[]
    for task in proposal.tasks:
        # Numeric ingredient doses proposed in free text are discarded rather
        # than trusted. The only executable doses are appended from Python's
        # independently parsed/scaled ingredient rows in compose_recipe.
        if task.ingredient_keys:
            task.instruction=re.sub(r'\d+(?:\.\d+)?(?:\s*/\s*\d+)?\s*(?:큰술|작은술|mL|ml|kg|g|컵|개|공기)(?:씩)?',
                                    '(계량값 참고)',task.instruction)
        raw=[key for key in task.ingredient_keys if key in raw_keys]
        other=[key for key in task.ingredient_keys if key not in raw_keys]
        source=original['steps'][task.source_step-1]['instruction'] if 1<=task.source_step<=len(original.get('steps',[])) else ''
        # STEP 5-B B02: only food that is itself cut moves to the separate earlier task. Seasonings and pantry items
        # used on the raw food (salt, pepper) stay with it, so no template step "prepares" salt and pepper.
        cut_other=[key for key in other if cuttable(key)]
        if task.action=='PREP' and raw and cut_other and CUT.search(source):
            vegetable=task.model_copy(deep=True)
            vegetable.local_id=task.local_id[:35]+'-veg';vegetable.ingredient_keys=cut_other
            listed=', '.join(clean_name(names[k]) or names[k] for k in cut_other)
            raw_listed=', '.join(clean_name(names[k]) or names[k] for k in raw)
            vegetable.instruction=f'{listed}부터 원문대로 손질해 다른 용기에 담아 두세요.'  # TASK 2: order, not a hygiene line
            vegetable.tools=list(dict.fromkeys(vegetable.tools+['다른 식재료 전용 용기']))
            vegetable.estimated_min_sec=vegetable.estimated_max_sec=None
            # Hotfix v4 T2: the two halves are named by what each actually cuts. Keeping the model's title on both
            # ("쇠고기와 채소 썰기" after the vegetables moved out) read as the same step twice.
            def short(keys):
                items=[clean_name(names[k]) or names[k] for k in keys]
                return '·'.join(items[:3])+(' 등' if len(items)>3 else '')
            vegetable.title=f'{short(cut_other)} 손질하기'
            task.title=f'{short(raw)} 손질하기'
            task.ingredient_keys=[k for k in task.ingredient_keys if k not in cut_other]
            task.depends_on=list(dict.fromkeys(task.depends_on+[vegetable.local_id]))
            task.instruction=task.instruction.rstrip()+f' {listed}{josa(listed)} 앞 작업에서 손질했으니 {raw_listed}만 손질하세요.'
            task.tools=list(dict.fromkeys(task.tools+['생고기·생선 전용 용기']))
            task.estimated_min_sec=task.estimated_max_sec=None
            expanded.append(vegetable)
        expanded.append(task)
    proposal.tasks=expanded
    return proposal


ORDINAL=re.compile(r'(?<!\d)[1-5]\s*(?:차|번째)(?!\d)')
# Hotfix v4 T3: a temperature quoted verbatim from the cited step (170℃) is a source fact like a time span; masking
# it left "(원문 수치 참고)℃" in the user's instruction.
# v3 TASK 7: the sign is part of the value (-18℃ is not 18℃), also with a Unicode minus or a full-width tilde range.
SIGN=r'(?:(?<![\d.])[-−－–]\s*)?'
SPAN=re.compile(r'(?:약\s*)?'+SIGN+r'\d+(?:\.\d+)?(?:\s*[-~∼～〜]\s*(?:[-−－–]\s*)?\d+(?:\.\d+)?)?\s*(?:초|분|시간|cm|㎝|mm|㎜|센티|℃|°C|°F|℉)')
SPAN_SYMBOLS=str.maketrans({'−':'-','－':'-','–':'-','∼':'~','～':'~','〜':'~'})


def grounded_free_text(instruction,steps,source_step):
    """Digits allowed in free text: small ordinals (1차/2번째) and time/cut-length spans copied
    verbatim from the cited source step. Ingredient amounts stay code-owned."""
    # Only matched spans are NFKC-normalised (㎝ -> cm); never the whole text, which
    # would turn source markers such as ② into digits.
    def key(span):return re.sub(r'\s+','',unicodedata.normalize('NFKC',span)).removeprefix('약').translate(SPAN_SYMBOLS)
    text=ORDINAL.sub('',instruction)
    source=steps[source_step-1]['instruction'] if 1<=source_step<=len(steps) else ''
    source_spans={key(m[0]) for m in SPAN.finditer(source)}
    return SPAN.sub(lambda m:'' if key(m[0]) in source_spans else m[0],text)


def proposal_errors(proposal, original):
    errors=[];steps=original.get('steps',[])
    if proposal.recipe_id!=original['recipe_id'] or proposal.recipe_version!=original.get('version',1):
        errors.append('ID_VERSION_MISMATCH')
    ids=[t.local_id for t in proposal.tasks]
    if len(set(ids))!=len(ids):errors.append('DUPLICATE_TASK')
    if set(t.source_step for t in proposal.tasks)!=set(range(1,len(steps)+1)):errors.append('SOURCE_STEP_COVERAGE')
    keys={x.get('key') for x in original.get('ingredients',[])}
    extra_names=[x.name.replace(' ','') for x in proposal.extra_ingredients]
    if len(set(extra_names))!=len(extra_names):errors.append('EXTRA_INGREDIENT_DUPLICATE')
    for index,item in enumerate(proposal.extra_ingredients):
        if not 1<=item.step<=len(steps):errors.append('EXTRA_INGREDIENT_SOURCE');continue
        source=steps[item.step-1]['instruction']
        if item.quote not in source or item.name not in item.quote or (item.amount_text and item.amount_text not in item.quote):
            errors.append('EXTRA_INGREDIENT_SOURCE')
        if any(item.name.replace(' ','')==x.get('name','').replace(' ','') for x in original.get('ingredients',[])):
            errors.append('EXTRA_INGREDIENT_ALREADY_LISTED')
        keys.add(f'extra-{index+1}')
    used=set()
    for task in proposal.tasks:
        used.update(task.ingredient_keys)
        if any(k not in keys for k in task.ingredient_keys):errors.append('INGREDIENT_REFERENCE')
        if any(k not in ids or k==task.local_id for k in task.depends_on):errors.append('DEPENDENCY_REFERENCE')
        if not task.tools:errors.append('TOOL_MISSING')
        if re.search(r'\d|[{}]',grounded_free_text(task.instruction,steps,task.source_step)):errors.append('INSTRUCTION_QUANTITY_MUST_BE_CODE_OWNED')
        if re.search(r'https?://|powershell|curl\b|subprocess|락스|표백제|세제|휘발유',task.instruction,re.I):
            errors.append('UNSAFE_INSTRUCTION')
        if 1<=task.source_step<=len(steps):
            source=steps[task.source_step-1]['instruction']
            if task.action=='COOK' and not HEAT.search(source):errors.append('HEAT_OPERATION_UNGROUNDED')
            if task.action=='COOK' and not HEAT.search(task.instruction):errors.append('COOKING_INSTRUCTION_MISSING')
        if re.search(r'중심온도|살균|식품.?안전|완전히.?익|속까지.?익',task.completion_condition):
            errors.append('OBSERVATION_CANNOT_CERTIFY_SAFETY')
        if (task.estimated_min_sec is None)!=(task.estimated_max_sec is None) or (
            task.estimated_min_sec and task.estimated_min_sec>task.estimated_max_sec):errors.append('ESTIMATE_RANGE')
    if keys-used:errors.append('INGREDIENT_COVERAGE')
    for i,step in enumerate(steps,1):
        group=[t for t in proposal.tasks if t.source_step==i]
        if HEAT_ACTION.search(step['instruction']) and not any(t.action=='COOK' for t in group):errors.append('COOKING_OPERATION_MISSING')
        if CUT.search(step['instruction']) and not any(t.action=='PREP' for t in group):errors.append('PREPARATION_OPERATION_MISSING')
    try:
        topology([CookingTask(task_id=t.local_id,recipe_id=original['recipe_id'],seq=i,label=t.local_id,
                             instruction=t.instruction,depends_on=t.depends_on) for i,t in enumerate(proposal.tasks)],{original['recipe_id']:0})
    except (ValueError,KeyError):errors.append('INVALID_DAG')
    return sorted(set(errors))


def source_time(text):
    match=re.search(r'(\d+(?:\.\d+)?)\s*(?:[~∼~-]\s*(\d+(?:\.\d+)?))?\s*(초|분|시간)',text)
    if not match:return None
    factor={'초':1,'분':60,'시간':3600}[match[3]]
    return {'min_sec':float(Decimal(match[1])*factor),'max_sec':float(Decimal(match[2] or match[1])*factor),
            'origin':'SOURCE','quote':match[0]}


NOT_RAW_FOOD_WORDS=('소스','스톡','육수','가루','분말','액젓','젓갈')


CANNED_AMOUNT=re.compile(r'\d\s*캔|캔\s*\(|통조림')


def ready_to_eat(name, amount_text=''):
    """A product already cooked or processed to be eaten as it is (훈제연어, 참치캔, 훈제오리, 삶은 새우, "참치 1/2캔"):
    the name, or a can as the amount, says so. Such an ingredient is not raw meat/fish that needs heating.
    One rule for every recipe (safety_rules.json ready_to_eat)."""
    # "훈제용 연어" is raw salmon bought for smoking: a qualifier followed by 용 names a purpose, not the product.
    return (any(re.search(re.escape(word)+r'(?!\s*용)',name or '') for word in SAFETY['ready_to_eat']['qualifiers'])
            or bool(CANNED_AMOUNT.search(amount_text or '')))


def raw_risk_name(name, amount_text=''):
    """True for an ingredient that is raw meat or fish needing the heating rules (no seasoning, no ready-to-eat product)."""
    name=name or ''
    if any(word in name for word in NOT_RAW_FOOD_WORDS) or ready_to_eat(name,amount_text):return False
    return any(term in name for kind in ['meat','seafood'] for term in SAFETY[kind]['terms'])


def risk_rule(original, extra_names=()):
    # Step-only ingredients quoted from the source (e.g. a damaged ingredient list) count too.
    # A ready-to-eat product (훈제연어, 참치캔) is not raw fish: a cold dish with it needs no heating task (P0 12/18).
    items=[x.get('name','') for x in original.get('ingredients',[])
           if not ready_to_eat(x.get('name',''),x.get('amount_text',''))]+[n for n in extra_names if n and not ready_to_eat(n)]
    names=' '.join(name for name in items if not any(
        word in name for word in NOT_RAW_FOOD_WORDS))
    matches=[(kind,SAFETY[kind]) for kind in ['meat','seafood'] if any(term in names for term in SAFETY[kind]['terms'])]
    return max(matches,key=lambda item:item[1]['temperature_c']) if matches else None


def tool_identity(name):
    clean=' '.join(name.strip().split())
    key=TOOL_NAMES.get(clean,hashlib.sha256(clean.encode()).hexdigest()[:12])
    return 'ut-'+key,'tool:'+key,clean


def squash(text):
    return re.sub(r'\s+','',text or '')


PHOTO_ACTIONS={'PREP','COOK'}
QUALITATIVE_ONLY=re.compile(r'적당량|약간|조금|기호에|취향')
COOKED_BEFORE=re.compile(r'(?:익힌|구운|튀긴|삶은|볶은|찐|조린|익은)\s*$')
RAW_CUT_TOOL_POLICY='생고기·생선을 손질한 칼·도마는 세척 확인 전까지 오염된 것으로 봅니다. 다른 식재료 손질을 먼저 하거나 다른 칼·도마를 쓰세요.'
LATER_USE=re.compile(r'때\s*(?:쓸|사용)|쓸\s*수\s*있|사용할\s*수|위해\s*남|용으로\s*남')


def compose_recipe(original, proposal, request):
    rid=original['recipe_id']
    from .servings import resolve
    from .supplement import check as check_supplement
    serving=resolve(original,request)
    # F03/F04/F05: estimates from the same structuring call, used only where the source and the user gave nothing.
    supplement=check_supplement(getattr(proposal,'supplement',None),original,
                                [(f'extra-{i}',x.amount_text) for i,x in enumerate(proposal.extra_ingredients,1)],
                                base_verified=serving['mode']=='VERIFIED',user_base=serving['origin']=='user_input')
    if serving['mode']=='KEEP_ORIGINAL' and serving['origin']=='default' and supplement['base']:
        serving={**serving,'mode':'ESTIMATED','base':supplement['base']['value'],'origin':'estimated',
                 'evidence':{'kind':'AI_ESTIMATE','reason':supplement['base']['reason']}}
    base=serving['base']
    notes=[notice(code,rid,message) for code,message in serving['notes']];issues=[];ingredients=[];rows=[];traces=[]
    if serving['mode']=='ESTIMATED':
        notes.append(notice('SERVINGS_ESTIMATED',rid,f"원문에 기준 인분이 없어 재료 양을 보고 {base.normalize()}인분으로 추정했어요(AI 추정"
            +(f": {supplement['base']['reason']}" if supplement['base']['reason'] else '')+"). 환산 분량은 참고값이에요. 기준 인분을 알면 직접 입력해 주세요.",'CONDITIONAL'))
    if serving['mode']=='KEEP_ORIGINAL':
        candidate=serving['recorded_candidate']
        notes.append(notice('SERVINGS_KEPT_ORIGINAL',rid,('원문 분량 유지를 선택해 ' if serving['origin']=='user_input' else '기준 인분이 확인되지 않아 ')+'원문 분량을 그대로 안내합니다. 목표 인분으로 환산하지 않았습니다.'
            +(f' 레시피 DB에 기록된 {candidate}인분은 원문으로 확인되지 않았습니다. 맞다면 기준 인분으로 확인해 주세요.' if candidate else ' 기준 인분을 입력하면 환산합니다.'),'CONDITIONAL'))
    source_meta=original.get('source') if isinstance(original.get('source'),dict) else {}
    if source_meta.get('kind')=='external_web':
        notes.append(notice('EXTERNAL_SOURCE_UNREVIEWED',rid,'DB 미등록 외부 웹 레시피입니다. 원문 출처('+str(source_meta.get('url'))+')를 보존하며 사람이 검수하지 않았습니다.','CONDITIONAL'))
    elif source_meta.get('kind') in {'video_description','shared_video'}:
        # R04: the shared video's own recipe (description or the video itself); unreviewed like a web recipe.
        notes.append(notice('EXTERNAL_SOURCE_UNREVIEWED',rid,'영상 기준 레시피 · 분량은 영상에서 확인된 것만 표시. DB 미등록이며 사람이 검수하지 않았습니다. 출처 영상('+str(source_meta.get('url'))+').','CONDITIONAL'))
    raw_ingredients=deepcopy(original.get('ingredients',[]))
    # STEP 5-B B07: an "extra" that only appears as the start of a listed ingredient ("달걀" in "달걀 노른자" when
    # 달걀노른자 is listed) is not a separate ingredient: drop it and its task links.
    listed=[squash(clean_name(x.get('name','')) or x.get('name','')) for x in raw_ingredients]
    def part_of_listed(item):
        steps=original.get('steps',[])
        text=steps[item.step-1]['instruction'] if 1<=item.step<=len(steps) else ''
        spots=[m.start() for m in re.finditer(re.escape(item.name),text)]
        return bool(spots) and all(any(squash(text[i:i+len(item.name)+12]).startswith(n) and n!=squash(item.name)
                                       for n in listed if n) for i in spots)
    dropped={f'extra-{i}' for i,item in enumerate(proposal.extra_ingredients,1) if part_of_listed(item)}
    for task in proposal.tasks:task.ingredient_keys=[k for k in task.ingredient_keys if k not in dropped]
    for i,item in enumerate(proposal.extra_ingredients,1):
        if f'extra-{i}' in dropped:continue
        raw_ingredients.append({'key':f'extra-{i}','name':item.name,'amount_text':item.amount_text or '',
                                'group':'원문 단계에서 확인','source_step':item.step,'quote':item.quote})
    grouped={'QUANTITY_NOT_NUMERIC':[],'QUANTITY_KEPT_TEXT':[],'SEASON_TO_TASTE':[],'LIQUID_SCALING_REFERENCE':[]}
    for raw in raw_ingredients:
        estimate=supplement['amounts'].get(raw['key'])
        if estimate:
            # The source keeps its empty amount; the estimate is a separate, labelled value (never "source").
            raw={**raw,'amount_text':estimate['amount_text']}
            grouped.setdefault('QUANTITY_ESTIMATED',[]).append(f"{supplement['names'].get(raw['key']) or raw['name']}({estimate['amount_text']})")
        parsed=resolve_catalog_quantity(raw)
        scale='linear' if parsed['kind']=='numeric' else 'qualitative'
        item=Ingredient(key=raw['key'],name=raw['name'],amount_text=raw.get('amount_text',''),
                        quantity=parsed['quantity'],unit=parsed['unit'],scale=scale)
        ingredients.append(item);row,trace=scale_ingredient(item,base,request['servings'])
        origin=('estimated' if estimate else 'source' if (raw.get('amount_text') or '').strip() else 'missing')
        row={**row,'recipe_id':rid,'amount_origin':origin,'display_name':supplement['names'].get(raw['key']) or raw['name'],
             'source_name':raw['name'],**({'estimate_reason':estimate['reason'],'source_amount_text':''} if estimate else {})}
        rows.append(row);traces.append({**trace,'recipe_id':rid,'amount_origin':origin,
                                        'base_origin':{'VERIFIED':'source','USER_CONFIRMED':'user','ESTIMATED':'estimated'}.get(serving['mode'])})
        # v3: an amount the source does state ("1컵 120ml") but that is not one number is kept as written;
        # only an empty amount is "missing" in the source.
        if parsed['kind'] in {'unknown','ambiguous'}:
            text=(raw.get('amount_text') or '').strip()
            if text:grouped['QUANTITY_KEPT_TEXT'].append(f'{item.name}({text})')
            else:grouped['QUANTITY_NOT_NUMERIC'].append(item.name)
        if '양념' in (raw.get('group') or '') or item.name in {'소금','간장','후추','후춧가루'}:grouped['SEASON_TO_TASTE'].append(item.name)
        if item.name in {'물','육수','국물','다시마육수'}:grouped['LIQUID_SCALING_REFERENCE'].append(item.name)
    # STEP 5-B B08: one notice per kind and recipe, listing the ingredients (no repeated per-ingredient warnings).
    # A normal qualitative amount ("적당량", "한 꼬집") is not a missing quantity.
    def listed(names):return ', '.join(dict.fromkeys(names))
    if grouped['QUANTITY_NOT_NUMERIC']:
        notes.append(notice('QUANTITY_NOT_NUMERIC',rid,f"원문에 수량이 없는 재료: {listed(grouped['QUANTITY_NOT_NUMERIC'])}. 임의 수치화하지 않습니다. 상태를 보며 조절하세요.",'CONDITIONAL'))
    if grouped['QUANTITY_KEPT_TEXT']:
        notes.append(notice('QUANTITY_KEPT_TEXT',rid,f"원문 수량을 하나의 수치로 정하지 못해 원문 표기 그대로 안내하는 재료: {listed(grouped['QUANTITY_KEPT_TEXT'])}. 인분에 맞춰 환산하지 않았습니다.",'CONDITIONAL'))
    if grouped['SEASON_TO_TASTE']:
        notes.append(notice('SEASON_TO_TASTE',rid,f"{listed(grouped['SEASON_TO_TASTE'])}: 환산량은 참고값입니다. 소량씩 넣고 충분히 가열한 뒤 안전하게 간을 확인하세요."))
    if grouped.get('QUANTITY_ESTIMATED'):
        notes.append(notice('QUANTITY_ESTIMATED',rid,f"원문에 분량이 없어 AI가 추정한 재료: {listed(grouped['QUANTITY_ESTIMATED'])}. 참고값이니 상태를 보며 조절하세요.",'CONDITIONAL'))
    if supplement['rejected']:
        notes.append(notice('SUPPLEMENT_REJECTED',rid,'AI 보완값 중 검증을 통과하지 못한 값은 쓰지 않았습니다.'))
    if grouped['LIQUID_SCALING_REFERENCE']:
        notes.append(notice('LIQUID_SCALING_REFERENCE',rid,f"{listed(grouped['LIQUID_SCALING_REFERENCE'])}: 비례량은 참고값입니다. 원문 농도·증발 상태에 따라 조절하세요."))
    by_ingredient={x['key']:x for x in rows};tasks=[];details={};tool_records={}
    ordered=sorted(proposal.tasks,key=lambda t:t.source_step)
    already_measured=set()
    # G2: an ingredient the source divides with step amounts never shows its list total on an unquoted step.
    split_keys={k for k,x in by_ingredient.items() if any(source_amount(step_names(x),st.get('instruction',''))
                                                          for st in original.get('steps',[]))}
    from .dependencies import task_links
    carried={}
    raw_terms=[term for kind in ['meat','seafood'] for term in SAFETY[kind]['terms']]
    step_of={p.local_id:p.source_step for p in ordered};step_last={};has_child=set();edge_reasons={}
    from .ingredients import relink_split_keys
    # STEP 5-B B07: an ingredient a task does not name, but exactly one other task of the same source step names,
    # belongs to that task ("빵가루를 묻힌다"): move the link. Names are matched on the cleaned ingredient name.
    names_of={x['key']:(clean_name(x['name']) or x['name']) for x in raw_ingredients}
    for p in ordered:
        p.ingredient_keys=relink_split_keys(p.ingredient_keys,p.instruction,raw_ingredients,
                                            fallback_text=original['steps'][p.source_step-1]['instruction'])
    # F13: a split amount quoted in a step ("물(40ml)") belongs to that step's task that names the ingredient, even
    # when the model left the key off; otherwise the step's share is never shown and the list total looks complete.
    for p in ordered:
        source=original['steps'][p.source_step-1]['instruction']
        for k in sorted(split_keys):
            if k in p.ingredient_keys or not source_amount(step_names(by_ingredient[k]),source):continue
            if any(k in q.ingredient_keys for q in ordered if q.source_step==p.source_step):continue
            if any(n in p.instruction for n in step_names(by_ingredient[k])):p.ingredient_keys.append(k)
    for p in ordered:
        for key in list(p.ingredient_keys):
            name=names_of.get(key)
            if not name or name in p.instruction:continue
            others=[q for q in ordered if q is not p and q.source_step==p.source_step and name in q.instruction]
            if len(others)==1:
                p.ingredient_keys.remove(key)
                if key not in others[0].ingredient_keys:others[0].ingredient_keys.append(key)
    for index,p in enumerate(ordered):
        source=original['steps'][p.source_step-1]['instruction']
        tool_ids=[]
        for name in p.tools:
            tid,resource,canonical=tool_identity(name)
            tool_records.setdefault(tid,Tool(tool_id=tid,name=canonical,resource_id=resource))
            if tid not in tool_ids:tool_ids.append(tid)
        active_type='MONITORED' if p.action=='COOK' else 'ACTIVE'
        if p.action=='WAIT' and not HEAT.search(source) and re.search(r'냉장|냉동|식히|불리|휴지|대기',source):active_type='PASSIVE'
        # Phase 2 TASK-4: a source "N분간 둬요/재워요" wait away from any heat source is a safe hands-free wait too.
        if p.action=='WAIT' and active_type!='PASSIVE' and not HEAT.search(source) and not FIRE.search(source) and HOLD.search(source):
            active_type='PASSIVE'
        # STEP 5-B B06: a source step may chain a cold wait and a later heating ("30분 정도 불린 뒤 ... 밥을 짓는다").
        # Only the clause that holds the wait is judged: it and the task text must name a cold, hands-free wait
        # (soak, chill, rest, pickle) and no heat or fire. Boiling, oven and other heated waits never qualify.
        if p.action=='WAIT' and active_type!='PASSIVE' and not HEAT.search(p.instruction) and not FIRE_WORD.search(p.instruction):
            clauses=[c for c in re.split(r'(?:뒤|후|다음|고)\s+|[,.]\s*',source) if COLD_WAIT.search(c)]
            if COLD_WAIT.search(p.instruction) and clauses and not any(HEAT.search(c) or FIRE_WORD.search(c) for c in clauses):
                active_type='PASSIVE'
        # STEP 5-B B02: inside one source step the proposal's order stays; an earlier source step is a
        # prerequisite only when the source shows a reason (dependencies.step_links). The final step joins all.
        own_names={by_ingredient[k]['name'] for k in p.ingredient_keys if k in by_ingredient}
        same_step=[d for d in p.depends_on if d in step_of and step_of[d]==p.source_step]
        if tasks and tasks[-1].task_id in step_of and step_of[tasks[-1].task_id]==p.source_step:
            parents=list(dict.fromkeys(same_step+[tasks[-1].task_id]))
            # A later task of the same step may still use food prepared in an earlier step ("밑간한 닭에 ...").
            for earlier,why in sorted(task_links(p.instruction,p.source_step,carried,raw_terms=raw_terms,own_names=own_names).items()):
                if earlier in step_last and step_last[earlier] not in parents:
                    parents.append(step_last[earlier]);edge_reasons[(p.local_id,step_last[earlier])]=why
        else:
            parents=list(same_step)
            reasons=task_links(p.instruction,p.source_step,carried,source_text=source,raw_terms=raw_terms,opens_step=True,
                               no_ingredients=not p.ingredient_keys,waits=p.action=='WAIT',own_names=own_names)
            if p.source_step==len(original.get('steps',[])) and p.source_step>1:
                reasons={**{s:'FINAL_STEP' for s in step_last if s<p.source_step and step_last[s] not in has_child},**reasons}
            for earlier,why in sorted(reasons.items()):
                if earlier in step_last:
                    parents.append(step_last[earlier]);edge_reasons[(p.local_id,step_last[earlier])]=why
            parents=list(dict.fromkeys(parents))
        has_child.update(parents)
        held=carried.setdefault(p.source_step,set())
        held.update(by_ingredient[k]['name'] for k in p.ingredient_keys if k in by_ingredient)
        for parent in parents:
            if parent in step_of and step_of[parent]!=p.source_step:held.update(carried.get(step_of[parent],()))
        time=source_time(source) if p.action=='COOK' else None
        if p.action=='WAIT' and active_type=='PASSIVE':
            # The source's own wait time ("10분간 둬요") replaces an AI estimate; never scaled.
            wait=HOLD_TIME.search(source) or HOLD_TIME_AFTER.search(source)
            if wait:
                factor={'분':60,'시간':3600}[wait[3]]
                low,high=Decimal(wait[1])*factor,Decimal(wait[2] or wait[1])*factor
                if high==int(high):time={'min_sec':float(low),'max_sec':float(high),'origin':'SOURCE','quote':wait[0]}
        if time and sum(x.action=='COOK' and x.source_step==p.source_step for x in ordered)>1:
            notes.append(notice('SHARED_SOURCE_TIME',rid+':'+p.local_id,'원문 시간의 하위 작업별 배분은 미확인입니다.'));time=None
        # Final agent fixes TASK 3: only a time written in the source (or a source wait) is a step time and a
        # timer. The model's own estimate never becomes duration_sec or the user-facing 'time'; it is kept apart
        # (internal_time_estimate) for the internal ordering of parallel work only.
        estimate=None
        if time is None and p.estimated_min_sec is not None:
            estimate={'min_sec':p.estimated_min_sec,'max_sec':p.estimated_max_sec,'origin':'AI_ESTIMATED',
                      'use':'INTERNAL_ORDERING_ONLY'}
        duration=int(time['max_sec']) if time and float(time['max_sec']).is_integer() else None
        # G2 card (planning-step-card/v1): source step amount for split use, list amount on first use,
        # None for reuse or no source amount. The instruction's amount suffix lists the same amounts.
        card,card_basis=generated_card(p.ingredient_keys,by_ingredient,source,already_measured,base,request['servings'],split_keys)
        # STEP 5-B B08: ingredients without a source amount are listed once in the recipe notice, not on every step.
        quantity_text=', '.join(item.name+' '+item.amount_text
                                for item,why in zip(card,card_basis) if why['basis'] not in {'REUSED','SPLIT_IN_SOURCE'} and item.amount_text)
        already_measured.update(p.ingredient_keys)
        label={'KEEP_ORIGINAL':' 사용량(원문 분량, 인분 환산 안 함): ','ESTIMATED':' 사용량(추정 기준 인분으로 환산): '}.get(serving['mode'],' 사용량: ')
        instruction=p.instruction+(label+quantity_text if quantity_text else '')
        # STEP 5-B B01: the proposed title if grounded, else a code-built action title; never a cut instruction.
        accepted_title=valid_title(p.title,p.instruction,source)
        if accepted_title and not title_fits_task(accepted_title,p.instruction,
                                                  [by_ingredient[k]['name'] for k in p.ingredient_keys if k in by_ingredient],
                                                  [x['name'] for x in rows]):
            accepted_title=None  # F06: grounded in the shared source step but not this task's food
        title=accepted_title or rule_title(p.action,p.instruction,[by_ingredient[k]['name'] for k in p.ingredient_keys if k in by_ingredient],
                                           source=source,dish=original.get('title'),known=[x['name'] for x in rows])
        tasks.append(CookingTask(task_id=p.local_id,recipe_id=rid,seq=index+1,label=p.action,instruction=instruction,
                                 depends_on=parents,task_type=active_type,duration_sec=duration,tool_ids=tool_ids,
                                 parallel_safe=active_type=='PASSIVE',title=title,ingredients=card))
        step_last[p.source_step]=p.local_id
        # STEP 5 TASK 3: the quote is the evidence and must be exact text of this task's own source step
        # (spacing aside). The condition is the readable restatement the prompt asks for, so it is not also
        # required verbatim; requiring both rejected every real model citation and marked them all CONDITIONAL.
        grounded_completion=bool(p.completion_quote and len(squash(p.completion_quote))>=4 and squash(p.completion_quote) in squash(source))
        if p.completion_quote and not grounded_completion:
            notes.append(notice('COMPLETION_CITATION_REJECTED',rid+':'+p.local_id,'완료 조건 인용이 원문과 일치하지 않아 원문 사실로 쓰지 않고 AI 관찰 제안으로만 표시합니다.','CONDITIONAL'))
        details[rid+':'+p.local_id]={'source_step':p.source_step,'source_instruction':source,
            'ingredient_keys':p.ingredient_keys,
            'card':{'contract':'planning-step-card/v1','title_proposed':p.title,'title_accepted':accepted_title is not None,
                    'title_origin':'PROPOSED' if accepted_title else 'RULE',
                    'ingredient_basis':card_basis},
            # Phase 2 TASK-1: the same amounts the instruction suffix and the G2 card show (one calculation). A step
            # amount quoted by the source is the step's use, never the list total; the total stays a reference.
            'ingredient_amounts':[{'key':why['key'],'name':item.name,'text':item.amount_text or '원문량 미기재',
                                   'scaled':serving['mode']!='KEEP_ORIGINAL','basis':why['basis'],
                                   'reference_total':amount_reference(by_ingredient[why['key']])}
                                  for item,why in zip(card,card_basis) if why['basis'] not in {'REUSED','SPLIT_IN_SOURCE'}],'time':time,
            **({'internal_time_estimate':estimate} if estimate else {}),'completion_condition':p.completion_condition,
            'completion_origin':'SOURCE' if grounded_completion else 'AI_SUGGESTED',
            'completion_quote':p.completion_quote if grounded_completion else None,
            'action':p.action,'safety_requirements':[],
            'vision_observation':{'schema_version':'generated-observation/v1','status':'CANDIDATE',
                'source':{'kind':'AGENT_GENERATED','human_reviewed':False,'source_step':p.source_step},
                'target':('손질 중인 '+', '.join(by_ingredient[k]['name'] for k in p.ingredient_keys)+' 및 구분된 용기') if p.action=='PREP' else (original.get('title') or '조리 대상')+'의 현재 단계와 용기',
                'step_goal':p.completion_condition,'photo_cannot_verify':SAFETY['photo_limitation'],
                'items':[{'item_id':'visible_progress','label':'현재 단계의 관찰 가능한 상태','look_for':p.completion_condition,
                    'allowed_values':['EXPECTED','NOT_YET','UNCERTAIN'],'expected_values':['EXPECTED']}],
                'allowed_extension':None}}
        # The proposal may already hold its own wait for this source step ("양념한 닭고기를 재워두세요" next to
        # "밑간한 닭고기에 양념장을 버무려요"): splitting the rest out of the mixing too doubled the marinade time.
        own_wait=any(q is not p and q.action=='WAIT' and q.source_step==p.source_step for q in ordered)
        rest=None if own_wait else rest_time(source,p.instruction,p.action)
        if rest:
            # Split the hands-free rest out of the hands-on task: the mixing keeps no invented time and the
            # rest becomes PASSIVE with the source time, so other work (or another menu) can run meanwhile.
            rest_id=p.local_id+'-rest';tasks[-1].duration_sec=None
            details[rid+':'+p.local_id]['time']=None
            tasks.append(CookingTask(task_id=rest_id,recipe_id=rid,seq=index+1,label='WAIT',task_type='PASSIVE',
                depends_on=[p.local_id],duration_sec=int(rest['max_sec']),parallel_safe=True,
                instruction=f'원문대로 {rest["quote"]} 상태로 둡니다. 계속 손을 쓸 필요는 없습니다.'
                            +(' 날고기·생선은 덮어 두세요.' if any(risk_rule({'ingredients':[{'name':by_ingredient[k].get('name','')}]})
                                                              for k in p.ingredient_keys if k in by_ingredient) else '')))
            step_of[rest_id]=p.source_step;step_last[p.source_step]=rest_id
            details[rid+':'+rest_id]={'source_step':p.source_step,'source_instruction':source,'ingredient_keys':list(p.ingredient_keys),
                'time':rest,'completion_condition':'원문에 적힌 시간이 지남','completion_origin':'SOURCE','completion_quote':rest['quote'],
                'action':'WAIT','derived_from':rid+':'+p.local_id,'safety_requirements':[],'vision_observation':None}
            notes.append(notice('PASSIVE_REST_SPLIT',rid+':'+p.local_id,f'원문 "{rest["quote"]}"을 손이 필요 없는 대기 작업으로 분리했습니다.'))
    for (child,parent),why in edge_reasons.items():
        details.setdefault(rid+':'+child,{}).setdefault('dependency_reasons',{})[rid+':'+parent]=why
    risk=risk_rule(original,[x.name for x in proposal.extra_ingredients])
    if risk:
        _,rule=risk;cut_ids=[key for key in tool_records if key in {'ut-knife','ut-board'}]
        # Final hygiene simplification (12/18): no start-of-cooking hygiene check, no hand-wash and no tool-wash tasks.
        # The protection they stood for stays in the order: clean preparation that needs the knife/board goes before
        # the raw meat/fish handling, and only a task that must reuse a raw-used knife/board (no safe order exists)
        # carries the one needed action in its own instruction. The knife/board stays cleaning_required: nothing in
        # the plan marks it clean, and no hidden task is completed on the user's behalf.
        for tid in cut_ids:
            tool_records[tid].cleaning_required=True;tool_records[tid].cleaning_tasks=[]
            tool_records[tid].cleaning_instruction=RAW_CUT_TOOL_POLICY
        raw_keys={k for k,x in by_ingredient.items() if risk_rule({'ingredients':[{'name':x.get('name',''),'amount_text':x.get('amount_text','')}]})}
        # A task contaminates its knife/board when it handles raw meat/fish: a listed raw ingredient, or (before any
        # heating) a task that names it ("손질한 닭을 양념에 버무려요"). Preparing other food with a clean knife is safe.
        terms=[term for kind in ['meat','seafood'] for term in SAFETY[kind]['terms']]
        raw_word=re.compile(r'(?<![가-힣])(?:'+'|'.join(map(re.escape,sorted(terms,key=len,reverse=True)))+r')(?!소스|가루|액젓|젓|분말|스톡|육수|려|러|리)')
        def action(t):return details.get(rid+':'+t.task_id,{}).get('action')
        work=sorted((t for t in tasks if t.task_type!='CHECK'),key=lambda t:t.seq)
        def contaminates(t):
            return action(t) in {'PREP','OTHER'} and touches_raw(t)
        def touches_raw(t):
            keys=set(details.get(rid+':'+t.task_id,{}).get('ingredient_keys',[]))
            parts=re.split(r'(?<=[.!?])\s+|,\s*',t.instruction)
            # Raw food named in a sentence, unless that sentence only mentions it for later ("도미를 묻힐 때 쓸 수 있도록
            # 남긴다") or names it already fully cooked ("튀긴 닭"). Blanched or seared food ("살짝 데친 닭") stays raw:
            # the doneness check comes only after the last heating step.
            named=any(m and not LATER_USE.search(part) and not COOKED_BEFORE.search(part[:m.start()])
                      for part in parts for m in [raw_word.search(part)])
            return bool(raw_keys&keys) or named
        from .utensils import is_ancestor
        by_task={t.task_id:t for t in tasks}
        # Consecutive raw handling with nothing else in between is one stretch. Other hand work is kept out of a
        # stretch, and clean preparation that needs nothing from the raw food may move to an earlier gap where the
        # raw food rests hands-free (it overlaps the rest); everything else keeps its source position. (Formerly the
        # wash tasks were these anchors; the stretch ends are now the anchors themselves.)
        human=[t for t in work if t.task_type!='PASSIVE']
        passive=[t for t in work if t.task_type=='PASSIVE']
        def split(sequence):
            found=[];current=[]
            for t in sequence:
                if contaminates(t):current.append(t);continue
                if current:found.append(current);current=[]
            if current:found.append(current)
            return found
        def gap_has_rest(stretches,j):
            low=stretches[j-1][-1].seq if j>0 else -1;high=stretches[j][0].seq if j<len(stretches) else 10**6
            return any(low<=t.seq<high for t in passive)
        def placement(stretches,task):
            natural=sum(1 for st in stretches if st[-1].seq<task.seq)
            if action(task) in {'PREP','OTHER'} and task.task_type=='ACTIVE' and not gap_has_rest(stretches,natural):
                j=natural
                while j>0 and not any(is_ancestor(t.task_id,task.task_id,by_task) for t in stretches[j-1]):
                    j-=1
                    if gap_has_rest(stretches,j):return natural,j
            return natural,natural
        def link(child,parent):
            if child.task_id!=parent and not is_ancestor(parent,child.task_id,by_task) and not is_ancestor(child.task_id,parent,by_task):
                child.depends_on=list(dict.fromkeys(child.depends_on+[parent]))
        stretches=split(human)
        moved={t.task_id for t in human if not contaminates(t) and placement(stretches,t)[1]<placement(stretches,t)[0]}
        if moved:stretches=split([t for t in human if t.task_id not in moved])
        members={t.task_id for st in stretches for t in st}
        for task in human:
            if task.task_id in members:continue
            natural,gap=placement(stretches,task)
            for k,st in enumerate(stretches):
                if k<gap:link(task,st[-1].task_id)
                else:link(st[0],task.task_id)
        raw_cut=[t for t in work if t.task_type!='PASSIVE' and contaminates(t) and set(t.tool_ids)&set(cut_ids)]
        for t in raw_cut:
            details.setdefault(rid+':'+t.task_id,{}).setdefault('hygiene',{}).update(
                {'contaminates_tools':sorted(set(t.tool_ids)&set(cut_ids)),'reason':'RAW_HANDLING_CUT_TOOLS'})
        def swap_before(task,raw):
            # raw -> task (an order edge only: task prepares other food) becomes task -> raw; task's dependents keep
            # waiting for both, so nothing else moves.
            for later in tasks:
                if later is not task and task.task_id in later.depends_on:
                    later.depends_on=list(dict.fromkeys(raw.task_id if x==task.task_id else x for x in later.depends_on))
            task.depends_on=[x for x in raw.depends_on if x!=task.task_id]
            raw.depends_on=list(dict.fromkeys(raw.depends_on+[task.task_id]))
        for task in [t for t in work if t.task_type!='PASSIVE' and t not in raw_cut]:
            shared=set(task.tool_ids)&set(cut_ids)
            if not shared or action(task) not in {'PREP','OTHER'}:continue
            for _ in range(len(tasks)):
                parent=[by_task[x] for x in task.depends_on if x in by_task]
                if len(parent)==1 and parent[0] in raw_cut and set(parent[0].tool_ids)&shared:swap_before(task,parent[0])
                else:break
            before=[r for r in raw_cut if set(r.tool_ids)&shared and is_ancestor(r.task_id,task.task_id,by_task)]
            for r in raw_cut:
                # Clean preparation that does not wait for the raw handling goes first.
                if r not in before and set(r.tool_ids)&shared and not is_ancestor(task.task_id,r.task_id,by_task):
                    r.depends_on=list(dict.fromkeys(r.depends_on+[task.task_id]))
            if before:
                names=', '.join(dict.fromkeys(tool_records[x].name for x in sorted(shared) if x in tool_records))
                task.instruction=task.instruction.rstrip()+f' 앞에서 생고기·생선을 손질한 {names}는 세척·소독한 뒤 쓰거나 다른 {names}를 쓰세요.'
                details.setdefault(rid+':'+task.task_id,{}).setdefault('hygiene',{}).update(
                    {'reason':'RAW_CUT_TOOL_REUSE','after':[rid+':'+r.task_id for r in before],'tools':sorted(shared)})
                notes.append(notice('RAW_CUT_TOOL_REUSE',rid+':'+task.task_id,
                    f'생고기·생선 손질 뒤에만 할 수 있는 작업이라 {names}를 세척하거나 바꿔 쓰도록 이 단계에서 안내합니다.','INFO'))
        heating=[t.task_id for t in tasks if details.get(rid+':'+t.task_id,{}).get('action')=='COOK']
        if not heating:issues.append(Issue(code='RAW_FOOD_WITHOUT_HEAT',location=rid,reason='육류·어패류 가열 작업을 확인하지 못했습니다.',severity='error'))
        else:
            # D-001·D-002: the gate keeps its task ID but asks for an explicit user doneness confirmation;
            # no thermometer reading is required and thermometer availability never restricts the plan.
            gate='safety-core-temperature'
            from .safety_check import confirmation_plan,doneness_requirement
            gate_text,gate_extra,gate_issues,gate_notes=confirmation_plan(request,original,risk[0],rule,[x.name for x in proposal.extra_ingredients])
            # A plating step that an oven/pan step still depends on is intermediate assembly, not the final serve.
            # Gating it would create a cycle (gate -> heating -> plating -> gate), so it becomes OTHER, with a notice.
            serves=[t.task_id for t in tasks if details.get(rid+':'+t.task_id,{}).get('action')=='SERVE']
            by_task={t.task_id:t for t in tasks};before=set();stack=list(heating)+serves
            while stack:
                current=by_task.get(stack.pop())
                for dep in (current.depends_on if current else []):
                    if dep not in before:before.add(dep);stack.append(dep)
            for task in tasks:
                key=rid+':'+task.task_id
                if task.task_id in before and details.get(key,{}).get('action')=='SERVE':
                    details[key]['action']='OTHER'
                    notes.append(notice('INTERMEDIATE_PLATING',key,'뒤에 가열 단계가 남아 있는 담기 단계라 최종 제공 단계가 아닌 중간 담기로 안내합니다.','INFO'))
            issues+=gate_issues;notes+=[notice(code,rid+':'+gate,message,kind) for code,message,kind in gate_notes]
            # No duration: the former value was the measurement hold time; the safety minimum time is G3 (undecided).
            tasks.append(CookingTask(task_id=gate,recipe_id=rid,seq=90,label='SAFETY',task_type='CHECK',
                depends_on=heating,instruction=gate_text))
            for task in tasks:
                if details.get(rid+':'+task.task_id,{}).get('action')=='SERVE':task.depends_on=list(dict.fromkeys(task.depends_on+[gate]))
            # Hotfix v4: a tool that touched the raw food (handling it, or putting it into the pan/oil) and is used
            # again to plate the cooked food must be washed or swapped first (raw -> cooked cross-contamination).
            # v3 TASK 8: contamination follows contact with the raw food, not the tool name. A heating step only
            # contaminates the utensils that put/turn the raw food (tongs, chopsticks, spatula); the pot/pan/oven it is
            # heated in holds the food until it is cooked, so serving from it needs no wash note. A heating step with no
            # raw food (rice, sauce) contaminates nothing.
            def heated_vessel(x):return bool(HEATED_VESSEL.search(tool_records[x].name)) if x in tool_records else False
            raw_tools={x for t in tasks if t.task_type!='CHECK'
                       and (contaminates(t) or (action(t)=='COOK' and touches_raw(t)))
                       for x in t.tool_ids if x not in cut_ids and not (action(t)=='COOK' and heated_vessel(x))}
            for task in tasks:
                key=rid+':'+task.task_id
                reused=[x for x in task.tool_ids if x in raw_tools] if details.get(key,{}).get('action')=='SERVE' else []
                if reused:
                    names=', '.join(dict.fromkeys(tool_records[x].name for x in reused if x in tool_records))
                    task.instruction=(task.instruction.rstrip()+' 생고기·생선에 쓴 도구('+names+')는 세척한 뒤 쓰거나 깨끗한 것으로 바꿔 담으세요.')
                    details[key].setdefault('hygiene',{}).update({'raw_tools_reused':reused,'reason':'RAW_TOOL_REUSED_FOR_COOKED_FOOD'})
                    notes.append(notice('RAW_TOOL_REUSED_FOR_COOKED_FOOD',key,'익은 음식을 담을 때 생고기에 쓴 도구('+names+')를 세척하거나 바꿔 쓰도록 안내합니다.','INFO'))
            details[rid+':'+gate]={'action':'SAFETY','safety_requirements':[doneness_requirement(rule)],
                'completion_condition':'사용자가 익힘 상태를 직접 확인함(측정 기록 아님)','vision_observation':None,**gate_extra}
    for tool in tool_records.values():tool.used_by=[t.task_id for t in tasks if tool.tool_id in t.tool_ids]
    facts=PlanningFacts(base_servings=base,ingredients=ingredients,required_tools=list(tool_records.values()),tasks=tasks)
    fingerprint=hashlib.sha256(json.dumps(public_recipe(original),sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()
    recipe=CuratedRecipe(recipe_id=rid,recipe_version=original.get('version',1),source=Source(kind='llm_extracted',reference='autogen:'+fingerprint),
        verification={'verified':False,'status':'code_validated_generated','human_reviewed':False},planning=facts)
    from .servings import heat_review
    review=heat_review(serving['mode'],base,request['servings'],any(d.get('action')=='COOK' for d in details.values()),notes,
                       lambda code,location,message,kind: notice(code,rid,message,kind))
    if review and review['time_basis']!='SOURCE':
        for d in details.values():
            if d.get('time') and d.get('action')=='COOK':d['time']={**d['time'],'basis':review['time_basis']}
    return recipe,rows,traces,details,notes,issues,{'value':str(base) if base else None,
        'origin':{'VERIFIED':'SOURCE','USER_CONFIRMED':'USER_CONFIRMED','ESTIMATED':'ESTIMATED'}.get(serving['mode'],'UNKNOWN'),
        'supplement':{'base':({**supplement['base'],'value':str(supplement['base']['value'])} if supplement['base'] else None),
                      'amounts':supplement['amounts'],'korean_names':supplement['names'],'rejected':supplement['rejected']},
        'mode':serving['mode'],'basis_origin':serving['origin'],'recorded_candidate':serving['recorded_candidate'],
        'evidence':serving['evidence'],'target_servings':request['servings'],
        'amounts_scaled':serving['mode']!='KEEP_ORIGINAL','heat_review':review,
        **servings_case(serving,request['servings'],source_meta,rows)}


def servings_case(serving,target,source_meta,rows):
    """Phase 2 TASK-1: one explicit servings case per recipe, plus the ingredients that cannot be scaled.
    FIXED comes from the PR #153 catalog policy (scaling_mode '고정'); a mismatching target never reaches here
    because resolve_recipes stops it (FIXED_SERVINGS). Nothing here changes any amount."""
    policy={'고정':'FIXED','인분조절':'PER_SERVING'}.get(source_meta.get('scaling_mode'))
    mode,base=serving['mode'],serving['base']
    if mode=='KEEP_ORIGINAL':case='KEEP_ORIGINAL_BY_USER' if serving['origin']=='user_input' else 'BASE_UNVERIFIED_KEPT_ORIGINAL'
    elif policy=='FIXED':case='FIXED_SERVINGS_AS_SOURCE'
    elif mode=='USER_CONFIRMED':case='USER_CONFIRMED_SCALED' if Decimal(target)!=base else 'USER_CONFIRMED_SAME'
    elif mode=='ESTIMATED':case='ESTIMATED_SCALED' if Decimal(target)!=base else 'ESTIMATED_SAME'
    else:case='VERIFIED_SCALED' if Decimal(target)!=base else 'VERIFIED_SAME'
    unscalable=[{'key':r['key'],'name':r['name'],'amount_text':r.get('amount_text') or '','reason':'NOT_NUMERIC'}
                for r in rows if r.get('scale')!='linear' or r.get('adjusted_quantity') is None]
    return {'scaling_policy':policy,'servings_case':case,
            'non_scalable_ingredients':unscalable if case.endswith('_SCALED') else []}


def _prepare(proposal,raw):
    """Source supplements then deterministic code fixes; returns (proposal, fixes, errors)."""
    from .recovery import code_fix
    proposal,fixes=code_fix(bind_source_supplements(proposal,raw),raw)
    return proposal,fixes,proposal_errors(proposal,raw)


def supplement_requests(originals):
    """What each recipe lacks (base servings, amounts, Korean names). A pure function of the recipe, so the
    analysis cache key (recipe only) still decides reuse and a servings change never calls the model again."""
    from .servings import resolve
    from .supplement import request_for
    out=[]
    for raw in originals:
        asked=request_for(raw,resolve(raw,{'base_servings':{}})['mode']=='VERIFIED')
        if asked:out.append(asked)
    return out


def propose(runtime,originals,errors_out,recovery_out=None):
    """One proposal call (+ at most one repair) for the given recipes. Multi-menu requests call this once per
    recipe so each recipe keeps its own source validation, repair and cache identity.
    TASK-2 order: code fixes first, LLM repair only for what code cannot fix, keep the better of the
    original/repaired proposal, then source-verbatim fallback (CONDITIONAL) or RESTRICTED marks."""
    from .recovery import RECOVERABLE, fallback
    recovery_out=recovery_out if recovery_out is not None else {}
    data={'recipes':[public_recipe(x) for x in originals]}
    asked=supplement_requests(originals) if getattr(runtime.llm,'supplement_format',True) else []
    # F03/F04/F05: filled in this same call, never a separate one. A complete recipe keeps the unchanged request.
    system,batch_model=(SUPPLEMENT_PROMPT,SupplementedProposalBatch) if asked else (PROMPT,ProposalBatch)
    if asked:data['supplement_request']=asked
    batch=ask(runtime,'recipe',system,data,batch_model)
    source_map={x['recipe_id']:x for x in originals}
    if len(originals)==1 and len(batch.recipes)==1 and batch.recipes[0].recipe_id not in source_map:
        batch.recipes[0].recipe_id=originals[0]['recipe_id']  # echo slip; version is restored by code_fix
    if {p.recipe_id for p in batch.recipes}!=set(source_map) or len(batch.recipes)!=len(originals):raise ExternalFailure('AUTOGEN_RECIPE_SET')
    by_id={};errors={};log={}
    for p in batch.recipes:
        raw=source_map[p.recipe_id]
        by_id[p.recipe_id],fixes,errors[p.recipe_id]=_prepare(p,raw)
        log[p.recipe_id]={'initial_errors':proposal_errors(bind_source_supplements(p,raw),raw),'code_fixes':fixes,
                          'after_code_fix':list(errors[p.recipe_id]),'repair':'NOT_NEEDED','marks':{},'notes':[]}
    if any(errors.values()):
        # Repair only the errors code could not fix. Quantities remain Python-owned and no safety or
        # validation condition is relaxed. A failed repair call does not discard the proposal.
        previous={rid:p.model_copy(deep=True) for rid,p in by_id.items()}
        targets={rid:[{'task_id':t.local_id,'source_step':t.source_step,'field':'instruction',
                      'requirement':'원문 가열 동작을 생략하지 말고 명시적으로 조리하라고 안내하세요.'}
                     for t in p.tasks if t.action=='COOK' and not HEAT.search(t.instruction)] for rid,p in previous.items()}
        for raw in originals:
            rid=raw['recipe_id']
            recipe_errors=errors.get(rid,[])
            if 'INGREDIENT_COVERAGE' in recipe_errors:
                used={k for t in by_id[rid].tasks for k in t.ingredient_keys}
                missing=[x['key'] for x in raw.get('ingredients',[]) if x['key'] not in used]
                targets[rid].append({'field':'ingredient_keys','missing_ingredient_keys':missing,
                    'requirement':'누락된 재료 키를 원문에서 그 재료를 사용하는 작업에 배정하세요. 원문이 채소·야채·양념처럼 묶어 부르는 경우 해당 작업입니다.'})
            if {'DUPLICATE_TASK','DEPENDENCY_REFERENCE','INVALID_DAG'}.intersection(recipe_errors):
                targets[rid].append({'field':'local_id,depends_on',
                    'requirement':'중복 단계 ID를 고유하게 고치세요. 의존성은 앞 단계의 실제 ID만 사용하세요. 참조가 모호하면 원문 순서대로 연결하세요.'})
            if {'EXTRA_INGREDIENT_ALREADY_LISTED','EXTRA_INGREDIENT_SOURCE','EXTRA_INGREDIENT_DUPLICATE'}.intersection(recipe_errors):
                targets[rid].append({'field':'extra_ingredients,ingredient_keys',
                    'requirement':'목록에 있는 재료는 기존 키를 사용하세요. 원문 단계에서 정확히 인용할 수 없는 추가 재료는 제거하고 extra-N 참조를 갱신하세요.'})
            if 'OBSERVATION_CANNOT_CERTIFY_SAFETY' in recipe_errors:
                targets[rid].append({'field':'completion_condition',
                    'requirement':'겉색이나 질감 등 관찰한 상태만 적고 내부 익힘이나 안전을 확정하지 마세요. 별도 안전 단계는 Python이 추가합니다.'})
        try:
            repaired=ask(runtime,'recipe',system,{**data,'previous':batch_model(recipes=list(previous.values())).model_dump(mode='json'),
                                                   'repair_only':errors,'repair_targets':targets},batch_model)
        except ExternalFailure as exc:
            repaired=None
            for rid in log:
                if errors[rid]:log[rid]['repair']='FAILED:'+exc.code
        for proposed in (repaired.recipes if repaired else []):
            rid=proposed.recipe_id
            if rid not in source_map or not errors.get(rid):continue
            raw=source_map[rid]
            if errors[rid]==['COOKING_INSTRUCTION_MISSING']:
                # Keep every good task; take only the repaired instructions of the flagged tasks.
                old=previous[rid].model_copy(deep=True)
                edits={t.local_id:t for t in proposed.tasks}
                bad={t['task_id'] for t in targets[rid]}
                for task in old.tasks:
                    if task.local_id in bad and task.local_id in edits:task.instruction=edits[task.local_id].instruction
                candidate,fixes,candidate_errors=old,[],proposal_errors(old,raw)
            else:
                candidate,fixes,candidate_errors=_prepare(proposed,raw)
            if asked and getattr(candidate,'supplement',None) is None and getattr(previous[rid],'supplement',None) is not None:
                candidate.supplement=previous[rid].supplement  # a repair answers only the flagged fields
            if len(candidate_errors)<=len(errors[rid]):
                by_id[rid],errors[rid]=candidate,candidate_errors
                log[rid]['code_fixes']+=fixes;log[rid]['repair']='APPLIED'
            else:
                log[rid]['repair']='REJECTED_WORSE'
        for raw in originals:
            rid=raw['recipe_id']
            if errors[rid] and log[rid]['repair']=='NOT_NEEDED':log[rid]['repair']='NOT_RETURNED'
    for raw in originals:
        rid=raw['recipe_id']
        log[rid]['after_repair']=list(errors[rid])
        if errors[rid] and set(errors[rid])<=RECOVERABLE:
            proposal,marks,notes=fallback(by_id[rid],raw)
            remaining=proposal_errors(proposal,raw)
            restricted=any(m['status']=='RESTRICTED' for m in marks.values())
            if restricted:remaining=[e for e in remaining if e!='UNSAFE_INSTRUCTION']
            if not remaining:
                by_id[rid],errors[rid]=proposal,[]
                log[rid]['marks'],log[rid]['notes']=marks,notes
        log[rid]['final_errors']=list(errors[rid])
    errors_out.update(errors);recovery_out.update(log)
    return by_id,errors


def source_only(raw,exc,errors,recovery):
    """Source-only preview proposal for one recipe after a provider failure (see recovery.source_only_proposal)."""
    from .recovery import fallback,retry_advice,source_only_proposal
    rid=raw['recipe_id']
    proposal,fixes,remaining=_prepare(source_only_proposal(raw),raw)
    proposal,marks,notes=fallback(proposal,raw)
    remaining=proposal_errors(proposal,raw)
    for task in proposal.tasks:
        entry=marks.setdefault(task.local_id,{'status':'CONDITIONAL','codes':[]})
        if 'SOURCE_ONLY_NO_MODEL' not in entry['codes']:entry['codes'].insert(0,'SOURCE_ONLY_NO_MODEL')
    errors[rid]=remaining
    recovery[rid]={'initial_errors':[],'code_fixes':fixes,'after_code_fix':[],'repair':'NOT_ATTEMPTED',
        'marks':marks,'notes':notes,'after_repair':[],'final_errors':list(remaining),'source_only':True,
        'retry':retry_advice(exc.code,exc.transient)}
    return proposal


RECOVERY_VERSION='planning-recovery/1'


def analysis_key(runtime,raw):
    """Reuse key: recipe fingerprint, prompt, model and recovery code version. None if not reusable."""
    from .llm.provider import PROMPT_VERSION
    if not getattr(runtime.llm,'reusable_analysis',False) or not getattr(runtime.llm,'model',None):return None
    payload=json.dumps([PROMPT_VERSION,runtime.llm.model,PROMPT,RECOVERY_VERSION,public_recipe(raw)],sort_keys=True,ensure_ascii=False,default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def generate(state,runtime):
    issues=[x for x in state['validation_issues'] if x.code!='CURATED_MISSING']
    originals=state.get('original_recipes',[])
    if runtime is None or runtime.llm is None or not originals:
        return {'cooking_tasks':[],'validation_issues':issues+[Issue(code='AUTOGEN_UNAVAILABLE',location='generation',reason='자동 생성 Provider와 원본을 확인하세요.')]}
    from .context import recipe_ref_issues
    ref_issues=recipe_ref_issues(state['request'],originals)
    if ref_issues:
        # Never spend a model call on a recipe version the user did not select.
        return {'cooking_tasks':[],'stages':[],'ingredients':[],'calculation_trace':[],'validation_issues':issues+ref_issues}
    # STEP 5-B B07: catalog ingredient rows are normalized at load (group headers, glued amounts); the DB is unchanged.
    from .ingredients import normalize_recipe
    normalized=[normalize_recipe(x) for x in originals]
    originals=[x for x,_ in normalized]
    ingredient_changes={x['recipe_id']:changes for x,changes in normalized if changes}
    errors={};by_id={};recovery={};analysis_keys=[]
    from .servings import ANALYSIS_CACHE
    try:
        for raw in originals:
            rid=raw['recipe_id'];key=analysis_key(runtime,raw)
            if key:analysis_keys.append(key)
            hit=ANALYSIS_CACHE.get(key) if key else None
            if hit:
                # Servings, appliance or preference changes reuse the validated analysis: only Python
                # recomputes quantities, schedule and guidance. No model call is spent.
                by_id[rid]=hit['proposal'];errors[rid]=[];recovery[rid]={**hit['recovery'],'reused_analysis':True}
                runtime.events.append({'operation':'analysis_reuse','status':'hit','recipe_id':rid})
                continue
            try:
                part,_=propose(runtime,[raw],errors,recovery)
            except ExternalFailure as exc:
                from .recovery import PROVIDER_FAILURES
                if exc.code not in PROVIDER_FAILURES:raise
                # Phase 2 TASK-2: no usable model answer. Build a source-only preview with code (no model output),
                # so the user still sees the verified source as tasks; it is never startable (G16 preview).
                part={rid:source_only(raw,exc,errors,recovery)}
                if errors[rid]:raise
            by_id.update(part)
            if key and not errors.get(rid) and not recovery.get(rid,{}).get('source_only'):
                ANALYSIS_CACHE.put(key,{'proposal':part[rid],'recovery':recovery.get(rid,{})})
        if any(errors.values()):raise ExternalFailure('AUTOGEN_SOURCE_VALIDATION')
    except ExternalFailure as exc:
        return {'cooking_tasks':[],'recipe_analysis':[{'kind':'autogenerated-plan/v1','errors':errors,'generation_recovery':recovery}],
            'validation_issues':issues+[Issue(code=exc.code,location='generation',reason='자동 생성 근거 검증을 통과하지 못했습니다.')],
            'stages':[],'ingredients':[],'calculation_trace':[]}
    recipes=[];rows=[];traces=[];details={};notes=[];bases={};preference_blocks={}
    for raw in originals:
        recipe,new_rows,new_traces,new_details,new_notes,new_issues,base=compose_recipe(raw,by_id[raw['recipe_id']],state['request'])
        recipes.append(recipe);rows+=new_rows;traces+=new_traces;details.update(new_details);notes+=new_notes;issues+=new_issues;bases[raw['recipe_id']]=base
        log=recovery.get(raw['recipe_id'],{})
        notes+=log.get('notes',[])
        # Phase 2 TASK-6: spicy/salt preferences on the recipe's own seasonings and the tasks that use them.
        from .preferences import adjust
        block,pref_notes=adjust(raw['recipe_id'],state['request'].get('preferences',{}).get(raw['recipe_id'],{}),new_rows,details,raw)
        notes+=pref_notes
        if block:preference_blocks[raw['recipe_id']]=block
        for local_id,mark in log.get('marks',{}).items():
            key=raw['recipe_id']+':'+local_id
            if key in details:details[key]['recovery']=mark
            notes.append(notice('TASK_'+mark['status'],key,('원문 문장으로 대체한 작업입니다. 원문을 확인하며 진행하세요: ' if mark['status']=='CONDITIONAL' else '안전하게 안내할 수 없어 제한한 작업입니다: ')+', '.join(mark['codes']),'CONDITIONAL'))
    preview=[rid for rid,log in recovery.items() if log.get('source_only')]
    for rid in preview:
        failure=recovery[rid]['retry']
        issues.append(Issue(code=failure['failure_code'],location='generation',reason=failure['message']))
        issues.append(Issue(code='SOURCE_ONLY_PREVIEW',location=rid,
            reason='모델 분석 없이 원문 단계만으로 만든 미리보기입니다. 조리 시작은 다시 계획한 뒤에 할 수 있습니다.'))
    tasks=merge_tasks(recipes)
    tools,tasks,tool_issues=prepare_tools(recipes,tasks);issues+=tool_issues
    prepare_id=recipes[0].recipe_id+':prepare-tools'
    tasks.insert(0,CookingTask(task_id=prepare_id,recipe_id=recipes[0].recipe_id,seq=0,label='PREPARATION',task_type='CHECK',
        instruction='조리 전 필요한 도구를 확인하고 준비하세요: '+', '.join(t.name for t in tools)+'. 표시한 자원 수량은 실제 보유 확인을 대신하지 않습니다.'))
    for task in tasks[1:]:task.depends_on=list(dict.fromkeys(task.depends_on+[prepare_id]))
    order={r.recipe_id:i for i,r in enumerate(recipes)}
    parallel=None;in_recipe=None
    aux_notes=[]
    settings=[];caps=dict(state.get('capacities',{}));induction_choices={}
    registered=((state['request'].get('context') or {}).get('registered_appliances') or {})
    if registered and state['request'].get('appliance_ids'):
        # STEP 5 TASK 5: approval-gated Mock settings only for Backend-verified registered appliances and only
        # where the source temperature is a model-confirmed value. Bound before scheduling so the device is a resource.
        from .appliance.guidance import (induction_level_choices,plan_appliance_guidance,registered_induction_settings,
                                         registered_oven_settings)
        try:
            bundle=plan_appliance_guidance(tasks,details,originals,state['request']['appliance_ids'])
            settings=registered_oven_settings(bundle,tasks,registered,state.get('data_mode','live'))
            # STEP 5-B B12: induction ranges the user may choose in, and settings only for the levels they chose.
            induction_choices=induction_level_choices(bundle,registered)
            chosen=((state['request'].get('context') or {}).get('induction_levels') or {})
            induction,induction_rejected=registered_induction_settings(bundle,tasks,registered,chosen,state.get('data_mode','live'))
            settings+=induction
            for row in induction_rejected:
                aux_notes.append(notice(row['code'],row['task_id'],'고른 인덕션 단계를 이 작업에 쓸 수 없어(공식 범위 밖이거나 선택 대상이 아님) 수동 안내로 진행합니다.','CONDITIONAL'))
        except Exception as exc:  # auxiliary: manual guidance stays available
            settings=[]
            aux_notes.append(notice('AUXILIARY_FAILED','appliance_settings','가전 설정안을 만들지 못했습니다. 수동 안내로 진행합니다('+type(exc).__name__+').','INFO'))
        by_id={t.task_id:t for t in tasks}
        for setting in settings:
            task=by_id[setting.task_ids[0]]
            task.appliance_setting_ref=setting.setting_id
            task.required_resources.update(setting.required_resources)
            for key,count in setting.resource_capacities.items():caps[key]=min(caps.get(key,count),count)
            notes.append(notice('APPLIANCE_SETTING_PROPOSED',task.task_id,setting.limitation,'INFO'))
    # STEP 5-B B02: what each task really waits for (source, ingredient and safety edges), before the scheduler adds
    # one-person/one-tool order. Redundant edges implied by another path are dropped for the user's view.
    from .dependencies import reduce_edges
    logical=[t.model_copy(deep=True) for t in tasks];reduce_edges(logical)
    direct_view={t.task_id:list(t.depends_on) for t in logical}
    if len(recipes)>1:
        from .parallel import plan_parallel
        try:
            tasks,stages,schedule_issues,parallel=plan_parallel(tasks,tools,details,order,caps,
                                                                 state['request'].get('appliance_ids',[]))
        except Exception as exc:  # auxiliary: fall back to the conservative serial schedule
            parallel=None
            aux_notes.append(notice('AUXILIARY_FAILED','parallel_cooking','병렬 조리 최적화에 실패해 순차 일정으로 안내합니다('+type(exc).__name__+').','INFO'))
            tasks,stages,schedule_issues=schedule(tasks,order,caps)
    else:
        from .inrecipe_parallel import branch_waits,summarize
        in_recipe=None
        try:
            branched,branch_log,hygiene_merges=branch_waits([t.model_copy(deep=True) for t in tasks],details,tools,caps)
            # Reuse the lane of a container the task already waits for, so a confirmed extra container does not
            # add an artificial edge back to the resting food.
            tasks,stages,schedule_issues=schedule(branched,order,caps,prefer_own_lane=True)
            if schedule_issues:raise ValueError('branch schedule failed')
            in_recipe=summarize(tasks,details,branch_log,caps)
            in_recipe['hygiene_merges']=hygiene_merges
            for merge in hygiene_merges:  # none since hand-wash tasks are not made (#292); no user notice either
                details.pop(merge['removed'],None)
            if in_recipe['resource_questions']:
                asked=', '.join(f"{q['name']} {q['needed']}개" for q in in_recipe['resource_questions'])
                notes.append(notice('PARALLEL_RESOURCE_QUESTION','in_recipe_parallel',f'{asked}가 있으면 기다리는 동안 다른 준비를 함께 할 수 있어요. 보유 개수를 알려 주시면 반영합니다. 확인 전에는 순서대로 안내합니다.','INFO'))
        except Exception as exc:  # auxiliary: keep the source-order serial schedule
            aux_notes.append(notice('AUXILIARY_FAILED','in_recipe_parallel','레시피 안 병행 순서를 만들지 못해 원문 순서대로 안내합니다('+type(exc).__name__+').','INFO'))
            tasks,stages,schedule_issues=schedule(tasks,order,caps)
    restricted=[rid+':'+lid for rid,log in recovery.items() for lid,m in log.get('marks',{}).items() if m['status']=='RESTRICTED']
    if restricted:
        from .recovery import restricted_closure
        closed=restricted_closure(tasks,restricted)
        for tid in sorted(closed):
            details.setdefault(tid,{})['restriction']={'status':'RESTRICTED','root':tid in restricted}
        issues.append(Issue(code='TASK_RESTRICTED',location=','.join(sorted(closed)),
            reason='안전하게 안내할 수 없는 작업과 그 뒤 작업을 제한했습니다. 앞선 작업은 그대로 유지합니다.'))
    issues+=schedule_issues
    if not schedule_issues:
        # Execution keeps every ordering relation (resource order included); only edges another path implies go.
        from .dependencies import plan_order
        redundant=reduce_edges(tasks)
        tasks=plan_order(tasks,order)
    else:
        redundant={}
    for task in tasks:
        # Code-added tasks (tools, hygiene, wash, rest, safety gate) carry code-owned titles and no new ingredient.
        if 'title' not in task.model_fields_set or not task.title:
            task.title=fixed_title(task.task_id.split(':',1)[-1]) or sentence_title(task.instruction)
        if 'ingredients' not in task.model_fields_set:task.ingredients=[]
    policies={};photo_points=[]
    for task in tasks:
        safety=details.get(task.task_id,{}).get('safety_requirements',[])
        detail=details.get(task.task_id,{})
        # STEP 5 TASK 6: offer the optional photo check only where the photo shows the step's own result:
        # hands-on preparation (cut, mixed, coated) and heating progress with an observable completion state.
        # Not for tool/hygiene/safety checks, resting, serving or other steps; never mandatory.
        photo=(task.label!='SAFETY' and task.task_type!='CHECK' and detail.get('action') in PHOTO_ACTIONS
               and bool(detail.get('vision_observation')) and bool(detail.get('completion_condition')))
        if photo:photo_points.append({'task_id':task.task_id,'action':detail['action'],
            'look_for':detail['completion_condition'],'completion_origin':detail.get('completion_origin'),
            'raw_animal_heating':detail['action']=='COOK' and bool(details.get(task.recipe_id+':safety-core-temperature'))})
        policies[task.task_id]={'min_elapsed_sec':0,'confirmation':'SAFETY_REQUIRED' if task.label=='SAFETY' else 'USER_CONFIRMATION',
            'confirmation_code':DONENESS_CODE if safety else 'HYGIENE_CONFIRMED' if task.label=='SAFETY' else 'STEP_OBSERVED',
            'confirmation_instruction':task.instruction,'optional_vision':photo,
            'safety_requirements':safety,'vision_observation':details.get(task.task_id,{}).get('vision_observation'),
            'doneness_guidance':details.get(task.task_id,{}).get('doneness_guidance')}
    if any(i.severity in {'error','system'} for i in issues):
        # A reused analysis that ends in a blocked plan would block every later request for the same recipe
        # until the process restarts: drop it so the next request analyses the recipe again.
        for key in analysis_keys:ANALYSIS_CACHE.discard(key)
    analysis={'kind':'autogenerated-plan/v1','statically_validated':not any(i.severity in {'error','system'} for i in issues),
        'human_reviewed':False,'base_servings':bases,'ingredient_normalization':ingredient_changes,'tasks':details,'notices':notes,
        'cooking_handoff':{'contract_version':'generated-cooking-policy/v1','status':'ADAPTER_REQUIRED',
            'task_policies':policies,'safety_rules_version':SAFETY['version'],'photo_safety_limitation':SAFETY['photo_limitation'],
            'backward_compatible_with_reviewed_policy':False}}
    analysis['photo_checkpoints']={'schema_version':'planning-photo-points/v1','task_ids':[p['task_id'] for p in photo_points],
        'points':photo_points,'optional':True,'photo_cannot_verify':SAFETY['photo_limitation'],
        'rule':'PREP/COOK steps with an observable completion state; checks, rests and serving excluded'}
    if state['request'].get('appliance_ids'):
        # Manual/AI-suggested guidance from pre-captured official guides only. It never
        # changes tasks, quantities or safety gates, and never starts a device.
        from .appliance.guidance import plan_appliance_guidance
        try:
            guidance=plan_appliance_guidance(tasks,details,originals,state['request']['appliance_ids'],stages=stages if parallel else None)
        except Exception as exc:  # auxiliary: manual cooking path stays available
            guidance=None
            aux_notes.append(notice('AUXILIARY_FAILED','appliance_guidance','가전 설정 안내를 만들지 못했습니다. 수동 조리 안내는 그대로 사용할 수 있습니다('+type(exc).__name__+').','INFO'))
        if guidance:
            from .appliance.guidance import bind_guidance
            try:guidance=bind_guidance(guidance,tasks,details)
            except Exception as exc:aux_notes.append(notice('AUXILIARY_FAILED','appliance_binding','가전 설정 연결 정보를 만들지 못했습니다('+type(exc).__name__+').','INFO'))
            analysis['appliance_guidance']=guidance
            from .appliance.guidance import concurrent_level_conflicts
            for setting_id in concurrent_level_conflicts(guidance,settings):
                # Three burners at once lower the maximum level: the chosen level is not guaranteed, so no setting.
                settings=[x for x in settings if x.setting_id!=setting_id]
                for task in tasks:
                    if task.appliance_setting_ref==setting_id:task.appliance_setting_ref=None
                aux_notes.append(notice('INDUCTION_LEVEL_CONCURRENT_LIMIT',setting_id,'세 화구를 함께 쓰는 동안에는 최대 단계가 낮아져 고른 단계를 보장할 수 없습니다. 수동으로 조절하세요.','CONDITIONAL'))
            for tid,item in guidance['tasks'].items():details.setdefault(tid,{})['appliance_guidance']=item
    # STEP 5-B B12: where the user may pick an induction level (official range only; no recommended value).
    analysis['induction_level_choices']=induction_choices
    analysis['dependency_view']={'schema_version':'planning-dependency-view/v1',
        'direct':{t.task_id:[d for d in direct_view.get(t.task_id,t.depends_on)] for t in tasks},
        'execution_redundant_removed':redundant,
        'order':[t.task_id for t in tasks],
        'rule':'direct = prerequisites from source references, shared ingredients, continuation and safety; '
               'one-person/tool order is in execution depends_on only'}
    if parallel:analysis['parallel_cooking']=parallel
    if len(recipes)==1 and in_recipe:analysis['in_recipe_parallel']=in_recipe
    if preference_blocks:analysis['preference_adjustment']=preference_blocks
    analysis['tool_inventory']={'required':[{ 'resource_id':t.resource_id,'quantity':t.quantity,'name':t.name} for t in tools],
        'confirmed_capacities':state.get('capacities',{}),'confirmation_task_id':prepare_id,'default_capacity_is_not_ownership':True}
    from .context import ingredient_availability,provenance,tool_availability
    try:
        analysis['input_context']=provenance(state['request'],originals)
        analysis['ingredient_availability']=ingredient_availability(state['request'],rows)
        analysis['tool_availability']=tool_availability(state['request'],tools)
    except Exception as exc:  # auxiliary annotation only
        analysis.setdefault('ingredient_availability',{'status':'UNKNOWN','items':[]})
        analysis.setdefault('tool_availability',{'status':'UNKNOWN','items':[]})
        aux_notes.append(notice('AUXILIARY_FAILED','input_context','입력 확인 정보를 만들지 못했습니다('+type(exc).__name__+').','INFO'))
    if analysis['ingredient_availability'].get('not_recognized'):
        notes.append(notice('INGREDIENT_NOT_RECOGNIZED','ingredients','사진·입력에서 확인되지 않은 재료가 있습니다: '+', '.join(analysis['ingredient_availability']['not_recognized'][:12])+'. 준비 여부를 확인하세요.','CONDITIONAL'))
    if analysis['tool_availability'].get('not_declared'):
        notes.append(notice('TOOL_NOT_DECLARED','tools','보유 도구 목록에 없는 도구가 있습니다: '+', '.join(analysis['tool_availability']['not_declared'])+'. 준비 여부를 확인하세요.','CONDITIONAL'))
    notes+=aux_notes
    analysis['generation_recovery']=recovery
    if preview:
        analysis['source_only_preview']={'schema_version':'planning-source-preview/v1','recipe_ids':preview,
            'startable':False,'reason':'FIRST_PROPOSAL_FAILED','retry':{rid:recovery[rid]['retry'] for rid in preview},
            'policy':'G16: 미검수·모델 미분석 계획은 미리보기로만 제공(실행 범위 확대 없음)'}
    return {'normalized_recipes':recipes,'customized_recipes':recipes,'ingredients':rows,'calculation_trace':traces,
        'cooking_tasks':tasks,'required_tools':tools,'stages':stages,'validation_issues':issues,
        'recipe_analysis':[analysis],'appliance_settings':settings,'appliance_specs':[],
        **({'capacities':parallel['capacities']} if parallel else {})}


def validate_generated(state):
    """Independent final checks; generated metadata never proves actual cooking safety."""
    from .utensils import is_ancestor
    tasks={t.task_id:t for t in state.get('cooking_tasks',[])}
    if not tasks:return []
    analysis=next((x for x in state.get('recipe_analysis',[]) if x.get('kind')=='autogenerated-plan/v1'),None)
    errors=[]
    def fail(code,rid):errors.append(Issue(code=code,location=rid,reason='자동 생성 계획의 최종 독립 검증을 통과하지 못했습니다.',severity='error'))
    if not analysis:
        fail('GENERATION_PROOF_MISSING','recipes');return errors
    details=analysis.get('tasks',{})
    for raw in state.get('original_recipes',[]):
        rid=raw['recipe_id'];prefix=rid+':'
        covered={d.get('source_step') for tid,d in details.items() if tid.startswith(prefix) and tid in tasks and 'source_step' in d}
        if covered!=set(range(1,len(raw.get('steps',[]))+1)):fail('GENERATED_STEP_COVERAGE',rid)
        generated={x.key:x for r in state.get('normalized_recipes',[]) if r.recipe_id==rid for x in r.planning.ingredients}
        # STEP 5-B B07: compare with the load-time normalization of the original rows, and check that every original
        # row is still present (same key) and keeps its original text when normalization changed it.
        from .ingredients import normalize_recipe
        loaded,_=normalize_recipe(raw)
        by_key={x['key']:x for x in loaded.get('ingredients',[])}
        for item in raw.get('ingredients',[]):
            kept=by_key.get(item.get('key'))
            if kept is None or (kept.get('source_name',kept['name'])!=item.get('name') and kept['name']!=item.get('name')):
                fail('ORIGINAL_INGREDIENT_MISMATCH',rid)
        # F26: an accepted estimate replaces only an empty source amount, and only with the recorded estimate.
        estimated=((analysis.get('base_servings') or {}).get(rid) or {}).get('supplement',{}).get('amounts',{})
        for item in loaded.get('ingredients',[]):
            found=generated.get(item.get('key'))
            if item.get('key') in estimated and found and not (item.get('amount_text') or '').strip():
                item={**item,'amount_text':estimated[item['key']]['amount_text']}
            if not found or found.name!=item.get('name') or found.amount_text!=item.get('amount_text',''):
                fail('ORIGINAL_INGREDIENT_MISMATCH',rid)
            else:
                expected = resolve_catalog_quantity(item)
                if (found.quantity, found.unit) != (expected['quantity'], expected['unit']):
                    fail('ORIGINAL_QUANTITY_MISMATCH', rid)
        risk=risk_rule(raw,[x.name for k,x in generated.items() if str(k).startswith('extra-')])
        if not risk:continue
        gate=prefix+'safety-core-temperature'
        checks=details.get(gate,{}).get('safety_requirements',[])
        rule=risk[1]
        # D-001·D-002: an explicit user doneness confirmation after heating and before serving, never a measurement.
        if gate not in tasks or tasks[gate].label!='SAFETY' or not any(c.get('kind')=='DONENESS_CONFIRMATION'
            and c.get('user_confirmation_required') is True and c.get('measurement_required') is False
            and c.get('reference_standard',{}).get('minimum_c',0)>=rule['temperature_c']
            and c.get('satisfied_during_planning') is False for c in checks):fail('SAFETY_CONFIRMATION_MISSING',rid)
        else:
            for tid,d in details.items():
                if not tid.startswith(prefix) or tid not in tasks:continue
                if d.get('action')=='COOK' and not is_ancestor(tid,gate,tasks):fail('SAFETY_AFTER_HEATING',rid)
                if d.get('action')=='SERVE' and not is_ancestor(gate,tid,tasks):fail('SERVE_BEFORE_SAFETY',rid)
        # A knife/board that cut raw meat/fish is not used for other food afterwards, unless that task itself tells the
        # user to wash or swap it (the only case where no safe order exists). No wash task is required any more.
        raw_keys={k for k,x in generated.items() if risk_rule({'ingredients':[{'name':x.name,'amount_text':x.amount_text}]})}
        def is_raw_prep(tid):
            d=details.get(tid,{})
            return d.get('action') in {'PREP','OTHER'} and bool(raw_keys&set(d.get('ingredient_keys',[])))
        for tid,d in details.items():
            if not tid.startswith(prefix) or tid not in tasks or not is_raw_prep(tid):continue
            cut={key for key in tasks[tid].tool_ids if key.endswith(('ut-knife','ut-board'))}
            if not cut:continue
            later=[t.task_id for t in tasks.values() if t.recipe_id==rid and t.task_id!=tid and t.label!='SAFETY'
                   and set(t.tool_ids)&cut and not is_raw_prep(t.task_id) and is_ancestor(tid,t.task_id,tasks)]
            if any((details.get(x,{}).get('hygiene') or {}).get('reason') not in {'RAW_CUT_TOOL_REUSE','RAW_HANDLING_CUT_TOOLS'} for x in later):
                fail('CROSS_CONTAMINATION_ORDER',rid)
    return errors
