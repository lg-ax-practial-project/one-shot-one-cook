"""F11: Vision token usage reaches the recognition statistics; a response without usage is "not counted",
never 0 tokens. No external call (httpx mock transport)."""
import httpx

from agent.entrypoints import run_ingredient_recognition
from agent.tests.test_recognition import image_store, observation, openai_client, openai_response  # noqa: F401


def with_usage(raw, usage):
    response = openai_response(raw)
    body = response.json()
    if usage is not None:
        body['usage'] = usage
    return httpx.Response(200, json=body)


def test_reported_usage_is_counted(image_store, monkeypatch):
    store, ref = image_store
    provider = openai_client(lambda r: with_usage(observation(), {'input_tokens': 812, 'output_tokens': 64,
                                                                   'total_tokens': 876}), monkeypatch)
    out = run_ingredient_recognition({'image_ref': ref}, resolver=store, provider=provider, detailed=True)
    stats = out['analysis']['statistics']
    assert (stats['input_tokens'], stats['output_tokens']) == (812, 64)
    assert stats['vision_usage_reported_calls'] == 1 and stats['token_usage_complete'] is True


def test_missing_usage_is_not_counted_as_zero(image_store, monkeypatch):
    store, ref = image_store
    provider = openai_client(lambda r: with_usage(observation(), None), monkeypatch)
    out = run_ingredient_recognition({'image_ref': ref}, resolver=store, provider=provider, detailed=True)
    stats = out['analysis']['statistics']
    assert stats['token_usage_complete'] is False and stats['usage_unknown_calls'] == 1
    assert stats['input_tokens'] == 0  # the total stays a known-part sum; completeness says it is partial


def test_retried_call_counts_both_attempts(image_store, monkeypatch):
    store, ref = image_store
    calls = []

    def handle(request):
        calls.append(1)
        raw = {'bad': 'output'} if len(calls) == 1 else observation()
        return with_usage(raw, {'input_tokens': 100, 'output_tokens': 10})
    out = run_ingredient_recognition({'image_ref': ref}, resolver=store, provider=openai_client(handle, monkeypatch),
                                     detailed=True)
    stats = out['analysis']['statistics']
    assert len(calls) == 2 and (stats['input_tokens'], stats['output_tokens']) == (200, 20)
