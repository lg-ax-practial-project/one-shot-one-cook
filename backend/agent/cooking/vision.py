"""Cooking photo observation providers. Reuses Recognition's image boundary, errors and runtime budget.

COOKING_VISION_PROVIDER=mock|gemini selects the provider (server setting, never request body).
The provider only returns a CookingVisionObservation dict; decisions live in check_rules.py.
"""
import os

from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError
from agent.recognition.vision import ensure_mock_allowed

MOCK_SCENARIOS = {'expected', 'not_yet', 'overcooked', 'blur', 'steam', 'dark', 'glare', 'occluded', 'out_of_frame',
                  'wrong_target', 'not_visible', 'uncertain', 'unsure_target', 'temporary_error', 'permanent_error',
                  'invalid_response'}


class MockCookingVisionProvider:
    """Deterministic development double. Derives values from the checkpoint data, never from the photo."""
    provider = 'mock'
    model = 'cooking-mock-v1'

    def __init__(self, scenario='expected'):
        ensure_mock_allowed()
        if scenario not in MOCK_SCENARIOS:
            raise RecognitionPermanentError('CONFIGURATION_ERROR')
        self.scenario = scenario
        self.calls = 0

    def observe(self, image, checkpoint, *, timeout=30):
        ensure_mock_allowed()
        self.calls += 1
        s = self.scenario
        if s == 'temporary_error':
            raise RecognitionTemporaryError('PROVIDER_TEMPORARY')
        if s == 'permanent_error':
            raise RecognitionPermanentError('PROVIDER_AUTHENTICATION')
        issue = {'blur': 'BLUR', 'steam': 'STEAM', 'dark': 'DARK', 'glare': 'GLARE', 'occluded': 'OCCLUDED',
                 'out_of_frame': 'OUT_OF_FRAME'}.get(s)

        def value(spec):
            if s == 'overcooked' and spec.overcook_values:
                return spec.overcook_values[0]
            if s in {'not_yet', 'overcooked'}:
                return next((v for v in spec.allowed_values if v not in spec.expected_values and v not in spec.overcook_values),
                            spec.expected_values[0])
            return spec.expected_values[0]
        items = [{'item_id': spec.item_id, 'value': None if s == 'uncertain' else value(spec), 'uncertain': s == 'uncertain',
                  'note': 'mock'} for spec in checkpoint.items]
        if s == 'invalid_response':
            items.append({'item_id': 'unknown_item', 'value': 'x', 'uncertain': False, 'note': ''})
        return {'quality_issues': [issue] if issue else [], 'quality_usable': issue is None,
                'target_visible': s != 'not_visible',
                'target_matches_step': {'wrong_target': 'NO', 'unsure_target': 'UNSURE'}.get(s, 'YES'),
                'target_description': '다른 음식' if s == 'wrong_target' else checkpoint.target,
                'items': [] if s in {'not_visible'} else items}


def configured_cooking_provider():
    name = os.getenv('COOKING_VISION_PROVIDER', 'gemini').strip().lower()
    if name == 'mock':
        return MockCookingVisionProvider(os.getenv('COOKING_VISION_MOCK_SCENARIO', 'expected'))
    if name == 'gemini':
        try:
            from .gemini_vision import GeminiCookingVisionProvider
        except ImportError:  # Real provider lands in PR 3b; never silently fall back to Mock.
            raise RecognitionPermanentError('PROVIDER_NOT_IMPLEMENTED') from None
        return GeminiCookingVisionProvider()
    raise RecognitionPermanentError('PROVIDER_NOT_IMPLEMENTED' if name else 'CONFIGURATION_ERROR')
