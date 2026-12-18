"""Write the step guide drawings (agent/step_images/assets/fallback/*.svg) used when a step has no example picture yet.

They show the kind of step only (an outline drawing of the tools and a short label), never food, a doneness or a
safety verdict, so they cannot be mistaken for the user's own food. Run again after changing GROUPS:

  python scripts/make_fallback_step_images.py
"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from agent.step_images.fallback import GROUPS  # noqa: E402

OUT = BACKEND / 'agent' / 'step_images' / 'assets' / 'fallback'
INK, SOFT, ACCENT = '#5b4636', '#f6efe6', '#e0884a'

BOARD = f'<rect x="250" y="250" width="270" height="120" rx="18" fill="#e9cfa7" stroke="{INK}" stroke-width="6"/>'
KNIFE = (f'<path d="M300 225 L470 175 L480 195 L315 245 Z" fill="#d9dde0" stroke="{INK}" stroke-width="6"/>'
         f'<rect x="470" y="168" width="70" height="26" rx="10" transform="rotate(-17 470 168)" fill="{INK}"/>')
POT = (f'<rect x="270" y="200" width="230" height="150" rx="26" fill="#c9d3d8" stroke="{INK}" stroke-width="6"/>'
       f'<rect x="250" y="190" width="270" height="22" rx="10" fill="{INK}"/>'
       f'<rect x="225" y="225" width="45" height="16" rx="8" fill="{INK}"/><rect x="500" y="225" width="45" height="16" rx="8" fill="{INK}"/>')
STEAM = ''.join(f'<path d="M{x} 175 q-14 -22 0 -44 q14 -22 0 -44" fill="none" stroke="{ACCENT}" stroke-width="6" stroke-linecap="round"/>'
                for x in (330, 385, 440))
PAN = (f'<ellipse cx="370" cy="290" rx="135" ry="55" fill="#3f3f46" stroke="{INK}" stroke-width="6"/>'
       f'<rect x="495" y="278" width="120" height="22" rx="10" fill="{INK}"/>')
BOWL = (f'<path d="M240 240 h260 a130 110 0 0 1 -260 0 z" fill="#f3d9b1" stroke="{INK}" stroke-width="6"/>'
        f'<path d="M420 150 L350 280" stroke="{INK}" stroke-width="10" stroke-linecap="round"/>')
PLATE = (f'<ellipse cx="370" cy="290" rx="170" ry="60" fill="#ffffff" stroke="{INK}" stroke-width="6"/>'
         f'<ellipse cx="370" cy="285" rx="110" ry="35" fill="none" stroke="#d8cfc4" stroke-width="5"/>')
OVEN = (f'<rect x="250" y="160" width="240" height="200" rx="18" fill="#d9dde0" stroke="{INK}" stroke-width="6"/>'
        f'<rect x="280" y="210" width="180" height="120" rx="10" fill="#fbe3c7" stroke="{INK}" stroke-width="5"/>'
        f'<circle cx="290" cy="185" r="8" fill="{INK}"/><circle cx="320" cy="185" r="8" fill="{INK}"/>')
DROPS = ''.join(f'<path d="M{x} {y} q-18 26 0 40 q18 -14 0 -40 z" fill="#7cc0e8" stroke="{INK}" stroke-width="4"/>'
                for x, y in ((330, 150), (380, 130), (430, 155)))
SHAKER = (f'<rect x="330" y="180" width="80" height="140" rx="20" fill="#ffffff" stroke="{INK}" stroke-width="6"/>'
          f'<rect x="330" y="165" width="80" height="35" rx="10" fill="#c9d3d8" stroke="{INK}" stroke-width="6"/>'
          + ''.join(f'<circle cx="{x}" cy="{y}" r="5" fill="{INK}"/>' for x, y in ((350, 140), (370, 125), (390, 140))))
CHECK = (f'<circle cx="370" cy="260" r="110" fill="#ffffff" stroke="{INK}" stroke-width="6"/>'
         f'<path d="M315 262 l40 40 l75 -85" fill="none" stroke="{ACCENT}" stroke-width="16" stroke-linecap="round" stroke-linejoin="round"/>')
TIMER = (f'<circle cx="370" cy="270" r="105" fill="#ffffff" stroke="{INK}" stroke-width="6"/>'
         f'<rect x="355" y="140" width="30" height="25" rx="6" fill="{INK}"/>'
         f'<path d="M370 270 L370 200 M370 270 L420 300" stroke="{ACCENT}" stroke-width="10" stroke-linecap="round"/>')
TOOLS = (f'<rect x="230" y="270" width="200" height="90" rx="16" fill="#e9cfa7" stroke="{INK}" stroke-width="6"/>'
         f'<path d="M470 170 v170" stroke="{INK}" stroke-width="12" stroke-linecap="round"/>'
         f'<ellipse cx="470" cy="165" rx="24" ry="34" fill="#c9d3d8" stroke="{INK}" stroke-width="6"/>'
         f'<rect x="250" y="180" width="140" height="70" rx="14" fill="#c9d3d8" stroke="{INK}" stroke-width="6"/>')
HAT = (f'<path d="M290 260 a50 50 0 0 1 30 -90 a60 60 0 0 1 100 0 a50 50 0 0 1 30 90 z" fill="#ffffff" stroke="{INK}" stroke-width="6"/>'
       f'<rect x="300" y="255" width="140" height="70" rx="10" fill="#ffffff" stroke="{INK}" stroke-width="6"/>')
FLAME = f'<path d="M370 400 q-40 -30 -10 -70 q5 30 20 30 q-5 -40 30 -60 q-10 40 20 60 q20 30 -60 40 z" fill="{ACCENT}"/>'

ICONS = {
    'cut': BOARD + KNIFE, 'grate': BOARD + '<rect x="340" y="140" width="80" height="170" rx="12" fill="#d9dde0" stroke="#5b4636" stroke-width="6"/>',
    'wash': BOWL + DROPS, 'peel': BOARD + KNIFE, 'knead': BOWL, 'coat': BOWL, 'marinate': BOWL, 'mix': BOWL,
    'deep_fry': POT + STEAM + FLAME, 'pan_fry': PAN + FLAME, 'stir_fry': PAN + FLAME, 'boil': POT + STEAM + FLAME,
    'bake': OVEN, 'season': SHAKER, 'plate': PLATE, 'check': CHECK, 'prepare': TOOLS, 'wait': TIMER, 'general': HAT,
}


def svg(group, label):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 768 512" width="768" height="512" role="img" '
            f'aria-label="{label} 안내 그림">'
            f'<rect width="768" height="512" fill="{SOFT}"/>'
            f'<g transform="translate(14 -10)">{ICONS[group]}</g>'
            f'<text x="384" y="455" text-anchor="middle" font-family="Pretendard, \'Noto Sans KR\', \'Apple SD Gothic Neo\', '
            f'\'Malgun Gothic\', sans-serif" font-size="40" font-weight="700" fill="{INK}">{label}</text>'
            f'<text x="384" y="493" text-anchor="middle" font-family="sans-serif" font-size="22" fill="#8a7564">'
            f'단계 안내 그림 · 실제 음식 사진이 아니에요</text></svg>\n')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for group, (label, _) in GROUPS.items():
        (OUT / f'{group}.svg').write_text(svg(group, label), encoding='utf-8')
        print('wrote', group)


if __name__ == '__main__':
    main()
