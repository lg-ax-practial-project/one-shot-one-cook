"""Cooking action of a planned task, read from its own text by fixed rules (no model call).

Used only to pick an example picture for the step card. It never changes a plan, a check or readiness.
"""
import re

# Words that describe an ingredient's earlier state ("다진 마늘", "썰어 둔 채소", "튀긴 닭") are not this step's action.
DONE_STATE = re.compile(
    # "둔다" is this step's own action ("양념장에 버무려 둔다"), only "둔" before a noun is a past state (12/18).
    # 12/19: "깍둑썰어 준비한다" is this step's own cut ("준비한다"); only "준비한 + noun" is a past state.
    r'다진(?=\s)|다져\s*(?:둔(?!다)|놓은|준비한(?!다))|버무리지\s*않|버무리는\s*방법|(?:썰어|썬|깍[둑뚝]썰어|채\s*썰어)\s*(?:둔(?!다)|놓은|준비한(?!다))|'
    r'(?:섞어|풀어|볶아|버무려|데쳐|삶아|익혀|불려|갈아|씻어|손질해|재워|잘라)\s*(?:둔(?!다)|놓은|준비한(?!다))|'
    r'(?:튀긴|볶은|삶은|데친|구운|찐|버무린|섞은|푼|손질한|밑간한|입힌|부친|익힌|불린|간|썬)(?=\s)|튀김용|볶음용|부침용')

# (action, pattern). Earliest match in the cleaned text wins; equal positions follow this order.
ACTIONS = [
    ('beat_egg', r'(?:달걀|계란|난황|노른자|흰자)[^.。]{0,12}?(?:풀어|풀고|푼다|풀어요|풀기|휘저)'),
    ('dissolve', r'(?:풀어\s*(?:놓|준|주|넣)|풀어놓|풀어요|풀어\s*준다|녹여\s*풀|개어)'
                 r'|(?:루|카레|된장|고추장)[^.。]{0,12}?녹(?:이세요|이고|이기|인다|여요|여\s*주)'),  # 12/18: "카레 루를 넣고 저어 녹이세요"
    ('dice', r'깍두기\s*모양|[깍깎][둑뚝]\s*썰|[깍깎][둑뚝](?:하게)?\s*썬|큼직하게\s*깍둑|(?:작은\s*네모|정육면체)\s*(?:모양)?(?:으로)?\s*썰'),
    ('julienne', r'채\s*(?:를\s*)?(?:썰|썬)'),
    ('mince', r'다지(?:기|세요|고|다|며|면|요)|다져(?!\s*(?:둔|놓은|준비한))|다진다'),
    # Cuts compare exactly (TASK 1.2): each named shape is its own action; a cut with no named shape is 'cut'.
    ('bias_slice', r'어슷\s*(?:하게\s*)?(?:썰|썬)'),
    ('round_slice', r'송송|동그랗게\s*(?:썰|썬)|둥글게\s*(?:썰|썬)|통\s*(?:으로\s*)?(?:썰|썬)'),
    ('half_moon', r'반달\s*(?:모양)?(?:으로)?\s*(?:썰|썬)'),
    ('slice', r'편\s*(?:으로\s*)?(?:썰|썬)|얇게\s*(?:저며|저민|썰|썬)|저며|저민다|납작하게\s*(?:썰|썬)'),
    # 12/18: "써세요/써요" is 썰다 without its ㄹ ("한 입 크기로 써세요"); a tool object ("칼을 써요") is not a cut.
    ('cut', r'썰(?:어|고|기|다|며|면|세요|어요)|썬다|썰어요|잘라|자른다|자르(?:고|세요|기)'
            r'|(?:크기로|모양으로|두께로|길이로|좋게|(?<!칼)(?<!도마)(?<!집게)(?<!주걱)(?<!용기)(?<!그릇)(?<!장갑)[을를])\s*써(?:세요|요|\s*주세요)'),
    # 12/18: grating a food (no picture existed for "생강을 가세요", "사과를 강판에 가세요").
    ('grate', r'강판|(?:생강|사과|양파|당근|감자|마늘)[을를]?\s*(?:갈아(?!\s*(?:둔|놓은|준비한))|갈고|갈기|가세요|간다|갈아요)'),
    ('cut_meat', r'(?:닭|고기|쇠고기|소고기|돼지|살)[^.。]{0,15}?(?:손질|자르|자른|잘라|토막)'),
    ('wash', r'씻(?:어|고|는다|기|어요|으세요)|헹구|헹궈'),
    ('peel', r'껍질[^.。]{0,6}?(?:벗기|벗겨|깎|까)'),
    ('knead', r'반죽(?:하|해|한|을\s*치|을\s*만들)|치대|치댄'),
    ('coat', r'(?:옷|가루|밀가루|전분|빵가루|튀김옷|달걀물|계란물)[^.。]{0,15}?(?:입히|입혀|입힌다|묻히|묻혀|묻힌다)'),
    ('marinate', r'재우|재워|재운다|밑간|(?:양념|소스)[^.。]{0,15}?버무|버무리|버무려'),
    ('mix', r'섞(?:어|고|는다|기|어요|으세요)|무치|무쳐|저어\s*섞'),
    ('deep_fry', r'튀기|튀겨|튀긴다'),
    # 12/18: plain grilling in a pan ("양념한 고기를 굽는다", "팬에 고기를 구우세요") had no action, so 제육불고기's main
    # step could never be shown. Grilling with an oven named nearby stays 'bake'.
    ('pan_fry', r'지진다|지져|지지(?:고|세요|면|다가|며|기)|부친다|부쳐|부치(?:고|세요|면|기|다가|며)'
                r'|(?<!오븐에\s)(?<!오븐에)(?:굽(?:는다|고|기|세요|다가|으며|습니다)|구워(?!\s*(?:둔|놓은|준비한))|구우(?:세요|면|며|시))'
                r'(?![^.。]{0,10}?오븐)'),
    ('stir_fry', r'볶(?:는다|아|고|기|으세요|아요|다가|으며)'),
    ('boil', r'끓(?:인다|여|이|는|으면|어|고)|(?:끓|졸)인\s*(?:뒤|후|다음)|삶(?:는다|아|고|기)|데치|데쳐|졸이|졸인다|조린다|조려'),
    ('bake', r'오븐[^.。]{0,50}?(?:굽|구워|구운다)|(?:굽|구워)[^.。]{0,10}?오븐'),
    ('season', r'간을\s*(?:맞|하|한다|해|봐|본)|간한다|간해|(?:소금|후추|후춧가루)[^.。]{0,12}?(?:뿌리(?:세요|고|기|며|면)|뿌린다|뿌려(?:요|\s*주))'),
    ('plate', r'(?:접시|그릇|공기|대접)에[^.。]{0,12}?(?:담|얹|올려)|담아\s*(?:낸|내)|얹어\s*(?:낸|내)|얹는다|얹어|곁들여\s*낸'),
]
COMPILED = [(name, re.compile(p)) for name, p in ACTIONS]
# Cutting actions: the step works on its own listed ingredients (match.targets).
CUTS = frozenset({'dice', 'julienne', 'mince', 'bias_slice', 'round_slice', 'half_moon', 'slice', 'cut', 'cut_meat'})
MEAT = re.compile(r'닭|고기|돼지|쇠고기|소고기|생선|오징어|새우|갈비|삼겹|목살|안심|등심')
REST = re.compile(r'둔다|둬요|두세요|둔\s*뒤|재워\s*둔다|그대로\s*두')


def clean(text):
    return DONE_STATE.sub(' ', text or '')


def classify(text):
    """The step's main action, or None. Earlier words win; an ingredient's past state is ignored."""
    body = clean(text)
    hits = []
    for order, (name, pattern) in enumerate(COMPILED):
        m = pattern.search(body)
        if m:
            hits.append((m.start(), order, name))
    if not hits:
        return None
    found = {name for _, _, name in hits}
    action = min(hits)[2]
    meat = MEAT.search(body)
    if action == 'plate' and 'dissolve' in found:
        return 'dissolve'  # G04: "그릇에 카레를 담고 찬물로 풀어 놓는다" - the bowl only holds the roux being dissolved
    if action == 'mix' and 'marinate' in found and meat:
        return 'marinate'  # seasoning made and the meat tossed in it: the meat in its seasoning is what to show
    if action == 'cut' and re.search(r'베이컨|햄|소시지', body):
        return None  # a cured meat cut has no picture of its own
    if action == 'cut' and meat:
        return 'cut_meat'  # "고기를 먹기 좋게 썬다": the raw meat cut, shown only for the same meat
    if action == 'marinate' and not meat and not re.search(r'재우|재워|재운|밑간', body):
        return 'mix'  # tossing a salad or vegetables, not marinating meat
    return action


DONENESS = re.compile(r'속까지[^.。]{0,20}?익었는지|익었는지[^.。]{0,20}?확인')
PREP_ONLY = re.compile(r'가열\s*전\s*손질·밑준비까지만')


def check_action(task):
    """Final G04 (12/18): the two check tasks every plan has get a picture of what to do, not of a verdict.
    prepare-tools -> the tools laid out; the doneness check -> the thickest piece cut open (method, never a "safe" sign).
    Any other check stays text only."""
    task_id = task.get('task_id') or ''
    if task_id.endswith(':prepare-tools'):
        return 'prepare_tools'
    if re.search(r':safety-core-temperature$', task_id) or (task.get('task_type') == 'CHECK'
                                                            and DONENESS.search(task.get('instruction') or '')):
        return 'check_doneness'
    return None


def task_action(task, source_instruction=None):
    """Action of a planned task. A resting task shows marinating only when it rests in seasoning."""
    text = task.get('instruction') or ''
    if task.get('task_type') == 'CHECK':
        return check_action(task)
    if task.get('task_type') == 'PASSIVE':
        return 'marinate' if REST.search(text) and re.search(r'양념|재우|재워|밑간|버무', text) else None
    if PREP_ONLY.search(text):
        # 12/18: Planning's "가열 전 손질하기" split task quotes the whole source step ("...닭고기를 넣고 볶기"); its own
        # action is getting the prepared food ready, never the heating that the next task does.
        return 'prep_ready'
    action = classify(text)
    own = clean(text)  # 12/18: "손질한 닭다리살에 소금과 후추를" is the meat's past state, not this step's trimming
    if action is None and DONENESS.search(text):
        return 'check_doneness'  # 12/18: an ACTIVE "닭고기가 완전히 익었는지 확인해요" is the same doneness check
    if action is None and re.search(r'불을\s*(?:끄|꺼|끈)', own):
        return 'turn_off_heat'  # only when the step does nothing else ("불을 끄세요")
    if action is None and re.search(r'손질', own) and source_instruction:
        # "원문대로 손질" points at the source step; only a cutting word there is taken from it.
        source_action = classify(source_instruction)
        if source_action in CUTS | {'peel', 'wash'}:
            action = source_action
    if action is None and re.search(r'손질', own):
        action = 'cut_meat' if re.search(r'닭|고기|돼지|쇠고기|소고기|생선', own) else None
    return action
