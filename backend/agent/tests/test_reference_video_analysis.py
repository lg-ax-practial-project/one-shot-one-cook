import json
from copy import deepcopy

import httpx
import pytest
from pydantic import ValidationError

from agent.recognition.errors import RecognitionPermanentError
from agent.reference_video.analysis import (GeminiVideoProvider, RecipeReference, VideoObservation, analyze_candidates,
    analysis_key, validate_mapping, identify_shared_video)
from agent.reference_video.cache import LocalVideoCache
from agent.reference_video.search import VideoCandidate, VideoError


def video():
    return VideoCandidate(video_id="abcdefghijk", url="https://www.youtube.com/watch?v=abcdefghijk",title="밥",channel="test",description="",
                          view_count=1,duration_sec=300,embeddable=True,menu_match=True,selection_reason="test",fetched_at="now",rank=1)


def recipe():
    return RecipeReference(recipe_id="DB-ID",recipe_version=1,menu="밥",steps=[{"step_id":"s1","instruction":"밥을 볶는다"},{"step_id":"s2","instruction":"담는다"}])


def observation():
    return {"media_observed":True,"observed_menu":"밥","menu_matched":True,"menu_evidence":"팬의 볶음밥",
            "ingredients":["밥"],"video_steps":[{"video_step_id":"v1","start_timestamp":"00:10","end_timestamp":"00:20","action":"볶기","visual_evidence":"팬에서 주걱으로 볶음","audio_evidence":None,"ingredients":["밥"],"actions":["stir_fry"],"confidence":"HIGH"}],
            "step_map":[{"recipe_step_id":"s1","video_step_id":"v1","confidence":"HIGH","evidence":"같은 행동"}],"numeric_evidence":[],"unconfirmed":[]}


def test_actual_file_data_and_schema_not_url_text_only():
    sent=[]
    def handler(request):
        body=json.loads(request.content);sent.append(body)
        assert body['contents'][0]['parts'][1] == {'fileData':{'fileUri':video().url}}
        assert body['generationConfig']['responseJsonSchema']['additionalProperties'] is False
        return httpx.Response(200,json={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(observation())}]}}]})
    provider=GeminiVideoProvider(model='test-model',client=httpx.Client(transport=httpx.MockTransport(handler)))
    result=analyze_candidates([video().model_dump()],recipe(),provider)
    assert result['input_type']=='YOUTUBE_FILE_DATA_STATIC' and len(sent)==1
    assert result['step_map'][1]['video_start_sec'] is None


@pytest.mark.parametrize('field,value',[('start_timestamp','-1:00'),('start_timestamp','00:20'),('end_timestamp','05:01')])
def test_invalid_timestamps(field,value):
    raw=observation();raw['video_steps'][0][field]=value
    with pytest.raises((VideoError,ValidationError)):validate_mapping(raw,recipe(),video())


def test_unknown_step_and_uncertain_mapping():
    raw=observation();raw['step_map'][0]['recipe_step_id']='invented'
    with pytest.raises(VideoError,match='VIDEO_RECIPE_STEP_INVALID'):validate_mapping(raw,recipe(),video())
    raw=observation();raw['step_map'][0]['confidence']='UNCERTAIN'
    assert validate_mapping(raw,recipe(),video())[0]['video_start_sec'] is None
    raw['menu_matched']=False;raw['step_map'][0]['confidence']='HIGH'
    assert validate_mapping(raw,recipe(),video())[0]['video_start_sec'] is None


class FakeProvider:
    model='test-model'
    def __init__(self,responses):self.responses=iter(responses);self.calls=0
    def ready(self):pass
    def observe(self,*args,**kwargs):
        self.calls+=1;value=next(self.responses)
        if isinstance(value,Exception):raise value
        return VideoObservation.model_validate(value)


def test_schema_recovery_and_candidates_share_total_two_call_budget():
    broken=observation();broken['step_map'][0]['recipe_step_id']='invalid'
    p=FakeProvider([broken,broken,observation()])
    with pytest.raises(VideoError) as error:analyze_candidates([video().model_dump()]*2,recipe(),p)
    assert p.calls==2 and error.value.api_counts=={'gemini_calls':2,'schema_recoveries':1}
    p=FakeProvider([broken,observation()])
    assert analyze_candidates([video().model_dump()],recipe(),p)['api_counts']['gemini_calls']==2


def test_second_candidate_and_quota_no_retry():
    wrong=observation();wrong['menu_matched']=False
    p=FakeProvider([wrong,observation()])
    assert analyze_candidates([video().model_dump()]*2,recipe(),p)['api_counts']['gemini_calls']==2
    p=FakeProvider([RecognitionPermanentError('PROVIDER_QUOTA_EXHAUSTED'),observation()])
    with pytest.raises(VideoError,match='PROVIDER_QUOTA_EXHAUSTED'):analyze_candidates([video().model_dump()]*2,recipe(),p)
    assert p.calls==1


def test_cache_versions_ttl_and_corrupt_file(tmp_path):
    now=[100];cache=LocalVideoCache(tmp_path,ttl_seconds=20,clock=lambda:now[0])
    p=FakeProvider([observation()]);r=recipe()
    first=analyze_candidates([video().model_dump()],r,p,cache=cache)
    assert analyze_candidates([video().model_dump()],r,p,cache=cache)['cache_hit'] and p.calls==1
    changed=r.model_copy(update={'recipe_version':2})
    assert analysis_key(video(),r,p.model)!=analysis_key(video(),changed,p.model)
    now[0]+=21;assert cache.get(first['cache_key']) is None
    cache.path(first['cache_key']).write_text('broken',encoding='utf-8');assert cache.get(first['cache_key']) is None
    with pytest.raises(ValueError):cache.path('../bad')


def test_mismatched_or_external_url_rejected():
    raw=video().model_dump();raw['url']='https://evil.example/video'
    with pytest.raises(ValidationError):VideoCandidate.model_validate(raw)


def test_mmss_conversion_and_missing_recipe_ingredients_remove_mapping():
    raw=observation();raw['video_steps'][0].update(start_timestamp='03:43',end_timestamp='04:00')
    assert validate_mapping(raw,recipe(),video())[0]['video_start_sec']==223
    r=recipe();r.ingredients=['감자'];r.steps[0].instruction='감자와 밥을 볶는다'
    assert validate_mapping(raw,r,video())[0]['video_start_sec'] is None
    raw['step_map'][0]['evidence']='감자 대신 다른 재료를 사용'
    assert validate_mapping(raw,r,video())[0]['video_start_sec'] is None


def test_shared_video_identity_requires_later_db_approval():
    class Shared(GeminiVideoProvider):
        def _generate(self,body,timeout):
            assert body['contents'][0]['parts'][1]['fileData']['fileUri']==video().url
            return json.dumps({'media_observed':True,'cooking_observed':True,'menu_name':'밥','visual_evidence':'팬','audio_evidence':None,'uncertain':False})
    p=Shared(model='test-model',client=object())
    out=identify_shared_video(video(),p)
    assert out['requires_db_recipe_approval'] and 'plan' not in out


def test_numeric_evidence_must_quote_exact_bounded_value():
    raw=observation();raw['numeric_evidence']=[{'value_text':'5개','quote':'계란 15개','at_sec':10,'modality':'AUDIO'}]
    with pytest.raises(VideoError,match='VIDEO_NUMERIC_EVIDENCE_INVALID'):validate_mapping(raw,recipe(),video())


@pytest.mark.parametrize('flag', ['cooking_observed', 'media_observed'])
def test_a_non_cooking_video_with_an_empty_menu_name_is_unconfirmed_not_a_schema_error(flag):
    # STEP 5-C PC live: a music video came back cooking_observed=false with an empty menu_name; the strict schema
    # turned that into VIDEO_SCHEMA_INVALID after a second paid call.
    calls = []
    class Shared(GeminiVideoProvider):
        def _generate(self, body, timeout):
            calls.append(1)
            return json.dumps({'media_observed': True, 'cooking_observed': True, flag: False, 'menu_name': '',
                               'visual_evidence': '무대에서 노래하는 사람', 'audio_evidence': None, 'uncertain': True})
    with pytest.raises(VideoError) as err:
        identify_shared_video(video(), Shared(model='test-model', client=object()))
    # R02: a video with no cooking gets its own "요리 영상이 아니에요" code; unreadable media stays unconfirmed.
    expected = 'VIDEO_NOT_COOKING' if flag == 'cooking_observed' else 'VIDEO_IDENTITY_UNCONFIRMED'
    assert err.value.code == expected and err.value.api_counts['gemini_calls'] == 1 and len(calls) == 1
