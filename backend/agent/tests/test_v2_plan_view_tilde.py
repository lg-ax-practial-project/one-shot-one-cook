"""Handover v2 live E04: the khachapuri plan showed "시간 12분15분 (원문 · "1215분")" because Streamlit markdown read
the two '~' of "12분~15분 … 12~15분" as strikethrough. Plan view text now keeps '~'. No API call here."""
from playground.plan_view import md, time_text


def test_time_range_keeps_its_tildes_in_markdown():
    text = time_text({'time': {'min_sec': 720, 'max_sec': 900, 'origin': 'SOURCE', 'quote': '12~15분'}}, {})
    rendered = md('시간 ' + text)
    assert '\\~' in rendered and '~' not in rendered.replace('\\~', '')
    assert md('그냥 문장') == '그냥 문장'
