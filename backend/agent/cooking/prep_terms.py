"""Shared preparation-term detection (pure Python: no DB, web framework, worker or UI imports).

One place for the cutting-technique words that the Backend help endpoint and the Cooking question
answer both use. IDs are the existing `oneshot.preparation_help` IDs. Detecting a term (`detect`,
`help_ids`) is kept apart from reading what the user asks for (`ask_kind`).

`agent.step_images.actions` keeps its own action rules: they pick an example picture, not help.
"""
import re
import unicodedata

# Specific forms are matched before generic slicing; no substring matches inside a technique.
# The first seven patterns keep the Backend's original wording; the added alternatives cover
# spacing, the noun form ("~기"), common misspellings (깎둑, 깍뚝) and "채를 썰다".
PATTERNS = [
    ("dice", r"[깍깎][둑뚝]\s*(?:썰|썬|썰기|모양)|[깍깎][둑뚝](?=으로|하게)"),
    ("julienne", r"(?<![가-힣])채\s*(?:를\s*)?(?:썰|썬)"),
    ("round", r"송송\s*(?:썰|썬)"),
    ("mince", r"다지|다져|다진다|다진\s*(?:후|뒤)|다질"),
    ("diagonal", r"어슷\s*(?:썰|썬)|어슷하게\s*(?:썰|썬)"),
    ("thin_slice", r"(?<![가-힣])편\s*(?:썰|썬)|편으로\s*(?:썰|썬)"),
    ("flat_square", r"나박\s*(?:썰|썬)|나박하게\s*(?:썰|썬)"),
    ("half_moon", r"반달\s*(?:썰|썬|모양)"),
    ("rotary_peel", r"돌려\s*[깎깍]"),
]
COMMON = ("hand_safety", "knife_parts", "thin_cut_tips", "knife_cautions")
# Common knife knowledge, asked for in a question (never matched in a recipe step).
COMMON_PATTERNS = [
    ("hand_safety", r"(?:칼|칼질|썰|손질)[^?.!]{0,12}손(?:은|을|는|가|모양|가락|끝)?\s*(?:어떻게|어디|모양|잡|두|놓|안\s*다치|다치지|안전)"
                    r"|손\s*(?:안\s*다치|다치지\s*않)[^?.!]{0,8}(?:칼|썰)|고양이\s*손"),
    ("knife_parts", r"칼\s*(?:의\s*)?(?:부위|부분|칼날|날\s*끝|칼끝|끝|뒤꿈치|칼등|등|배)\s*(?:은|는|을|를|별|마다)?[^?.!]{0,10}(?:쓰|써|활용|용도|어디|언제|뭐)"
                    r"|칼\s*(?:을\s*)?200%|칼\s*(?:활용|부위)"),
    ("thin_cut_tips", r"얇게\s*(?:써|썰|썬|자르|잘라)[^?.!]{0,10}(?:팁|요령|방법|법|어떻게)|채칼\s*없이"),
    ("knife_cautions", r"칼\s*(?:을\s*)?(?:사용|쓸|쓰는|다룰)[^?.!]{0,10}(?:주의|조심)|칼[^?.!]{0,6}주의\s*사항"),
]
_NEGATED = re.compile(r"지\s*(?:말|마|않)|하지\s*마")
_GENERIC = re.compile(r"썰|썬")
# An ingredient's earlier state ("다져 둔", "썰어 놓은", "깍둑썬 감자") is not a cutting action.
_DONE_TAIL = re.compile(r"^\S{0,3}\s*(?:둔|놓은|준비한|둔다)")


def normalize(text):
    return unicodedata.normalize("NFC", text or "")


def detect(text):
    """Techniques named in a step or question, in order of appearance (Backend contract)."""
    text = normalize(text)
    hits = []
    for help_id, pattern in PATTERNS:
        for match in re.finditer(pattern, text):
            # Do not recommend an explicitly forbidden operation in the same clause.
            tail = re.split(r"[,.;\n]|대신", text[match.end():], maxsplit=1)[0]
            if _NEGATED.search(tail):
                continue
            hits.append({"help_id": help_id, "matched_text": match.group(),
                         "start": match.start(), "end": match.end()})
    hits.sort(key=lambda hit: (hit["start"], hit["end"]))
    # A generic '썰기' must never override or accompany a more specific technique.
    if not hits:
        match = _GENERIC.search(text)
        if match and not _NEGATED.search(text):
            hits.append({"help_id": "slice", "matched_text": match.group(),
                         "start": match.start(), "end": match.end()})
    return hits


def detect_common(text):
    """Common knife-knowledge help a question asks about (hand safety, knife parts, ...)."""
    text = normalize(text)
    found = []
    for help_id, pattern in COMMON_PATTERNS:
        match = re.search(pattern, text)
        if match:
            found.append((match.start(), help_id))
    return [help_id for _, help_id in sorted(found)]


def help_ids(text):
    """Every help ID a question touches, most specific first, without repeats."""
    techniques = [hit["help_id"] for hit in detect(text)
                  if not _DONE_TAIL.match(normalize(text)[hit["end"]:])]
    return list(dict.fromkeys(techniques + detect_common(text)))


# --- What the user asks for (separate from which term they named) ---------------------------
# A plain definition or how-to request.
_DEFINITION = re.compile(
    r"뭐(?:야|예요|에요|지|니|냐|임|가요)?|무엇|뭔(?:가|데|지)|무슨\s*(?:뜻|말)|뜻|의미|"
    r"알려|가르쳐|설명|어떻게\s*(?:해|하|썰|잡|써|쥐|두|놓|다루)|방법|하는\s*(?:법|거)|요령|팁|어떤\s*거|어떻게\s*생|"
    r"보여\s*(?:줘|주|줄)")
# Judgement about this situation: substitution, correction, comparison, negation or a reason.
_SITUATION = re.compile(
    r"대신|말고|차이|비교|다른\s*점|보다|중에|vs|VS|왜|이유|너무|더\s*(?:크|작|얇|굵|두껍)|"
    r"크게|작게|굵게|두껍게|썰렸|잘렸|됐는데|했는데|는데|은데|ㄴ데|"
    r"괜찮|해도\s*(?:돼|되|될)|되나|돼\?|될까|안\s*(?:돼|되|하|해)|못|안\s*썰|실수|망쳤|망했|"
    r"맞아|맞나|맞지|맞는|어때|어떨|꼭|굳이|생략|빼도|"
    r"지금|이\s*단계|여기서|레시피")


def ask_kind(text):
    """'definition' for a clear what-is / how-to request, 'situational' for a question about this situation,
    'mention' when a term is only named in a command ("채썰기 다 했어"), None if no term.

    Only an unambiguous definition is answered from the reviewed help without a model call;
    anything else (comparison, substitution, correction, reasons, several techniques) is
    'situational' and goes to the model with the help as reference.
    """
    ids = help_ids(text)
    if not ids:
        return None
    text = normalize(text)
    techniques = [i for i in ids if i not in COMMON]
    definition = _DEFINITION.search(text)
    if len(techniques) > 1 or _SITUATION.search(text):
        return "situational"
    if definition:
        return "definition"
    return "situational" if re.search(r"[?？]|까$|나요?$|니$|어때", text.strip()) else "mention"
