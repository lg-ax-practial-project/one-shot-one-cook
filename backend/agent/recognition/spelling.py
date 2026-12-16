"""DEV-R02 (handover v2 U-06): spelling check for a menu name with no identical DB menu.

"김치찌게", "카래라이스", "치킨 가라아개" are compared letter by letter (Hangul jamo) with the active catalog's menu
titles. A title one jamo edit away (two for long names) is offered as a question ("혹시 김치찌개를 말씀하신 건가요?").
Nothing is switched without the user: the request keeps its own menu and no web search runs until the user
answers. No model or network call: the titles come from the catalog repository already in use.
"""
import re

PARENS = re.compile(r'\(.*?\)|\[.*?\]')


def compact(text):
    return re.sub(r'\s+', '', PARENS.sub('', str(text or ''))).casefold()


INITIAL = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
VOWEL = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
FINAL = ' ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ'


def jamo(text):
    """Letters of the name; a final consonant is the same letter as an initial one (마리 ~ 말이 is one edit)."""
    out = []
    for ch in compact(text):
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            out += [INITIAL[code // 588], VOWEL[(code % 588) // 28]]
            if code % 28:
                out.append(FINAL[code % 28])
        else:
            out.append(ch)
    return out


def distance(a, b):
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def allowed_edits(length):
    return 1 if length < 20 else 2


def suggestions(menu, titles, limit=3):
    """[{'title', 'distance'}] nearest first; empty when the name is short, identical to a title, or nothing is close."""
    target = jamo(menu)
    if len(target) < 4:
        return []
    limit_edits = allowed_edits(len(target))
    best = {}
    for title in titles:
        key = compact(title)
        letters = jamo(key)
        if not key or abs(len(letters) - len(target)) > limit_edits:
            continue
        d = distance(target, letters)
        if d == 0:
            return []  # the name is a menu title: no spelling question
        if d <= limit_edits and (key not in best or d < best[key]['distance']):
            best[key] = {'title': PARENS.sub('', title).strip(), 'distance': d}
    return sorted(best.values(), key=lambda x: (x['distance'], len(x['title']), x['title']))[:limit]
