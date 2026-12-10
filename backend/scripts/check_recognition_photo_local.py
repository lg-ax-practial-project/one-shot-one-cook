"""One existing public photo -> real local Celery/OpenAI -> Recognition recommendation."""
import json
from pathlib import Path
import time
from uuid import uuid4

import httpx

ROOT=Path(__file__).resolve().parents[1]


def main():
    report={'kind':'public-original-photo-real-local-celery-openai','sample':'normal_01.jpg',
            'public_database_writes':0,'labeling_calls':0}
    started=time.perf_counter()
    with httpx.Client(base_url='http://127.0.0.1:18660',timeout=40) as client:
        token=client.post('/v1/guest-tokens').json()['access_token']
        headers={'Authorization':'Bearer '+token,'Idempotency-Key':str(uuid4())}
        consent={'version':'v1','items':{'privacy':True,'history_storage':False,'test_photo_storage':False}}
        client.post('/v1/me/consents',json=consent,headers=headers).raise_for_status()
        response=client.post('/v1/menu-recognitions',data={'kind':'ingredients_photo'},
            files={'photo':('normal_01.jpg',(ROOT/'playground/samples/recognition/normal_01.jpg').read_bytes(),'image/jpeg')},
            headers={**headers,'Idempotency-Key':str(uuid4())})
        response.raise_for_status();job_id=response.json()['job_id'];deadline=time.monotonic()+75
        while time.monotonic()<deadline:
            job=client.get('/v1/jobs/'+job_id,headers=headers).json()
            if job['status'] in {'completed','failed'}:break
            time.sleep(.5)
        else:
            report['status']='JOB_TIMEOUT';job={}
        if job.get('status')=='completed':
            result=job['result'];report.update(status='COMPLETED',vision_status=result.get('status'),
                recognized_ingredients=[i['name'] for i in result.get('ingredients',[])])
            names=report['recognized_ingredients']
            if result.get('status')=='SUCCESS' and names:
                page=client.post('/v1/recommendations',headers={**headers,'Idempotency-Key':str(uuid4())},json={
                    'request_context_id':'photo-'+uuid4().hex,'request_revision':1,'confirmed_ingredients':names,
                    'selection_mode':'MAIN_SELECTED' if len(names)==1 else 'ALL_AVAILABLE',
                    'main_ingredients':names if len(names)==1 else []})
                report['recommendation_http_status']=page.status_code
                if page.status_code==200:
                    report['recommendation_status']=page.json()['status']
                    report['recommendation_ids']=[r['recipe_id'] for r in page.json()['items']]
        elif job:
            report.update(status='FAILED',error_code=job.get('error',{}).get('code'))
    report['elapsed_sec']=round(time.perf_counter()-started,3)
    ledger=ROOT/'.local/recommendation-v4-vision-ledger.json'
    if ledger.exists():report['vision_transport_ledger']=json.loads(ledger.read_text(encoding='utf-8'))
    (ROOT/'.local/recommendation-v4-photo-integration.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
