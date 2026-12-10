"""Local-only real API/worker/web proxy for integration checks; no deployment changes."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def prepare(vision_model=None):
    from playground.bootstrap import prepare_playground
    prepare_playground(ROOT)
    if os.getenv('APP_ENV','local') not in {'local','development','dev','test'}:
        raise RuntimeError('DEVELOPMENT_ONLY')
    # Process-local development settings, never edits backend/.env or shared DB.
    os.environ.update(APP_ENV='local',DATA_DIR=str(ROOT/'.local/recommendation-v4-dev'),
                      CELERY_BROKER_URL='redis://127.0.0.1:56379/0',GUEST_DAILY_LIMIT='100',
                      RECOGNITION_VISION_PROVIDER='openai',
                      AGENT_MODULE='agent.entrypoints',RECOMMEND_ROLE_MODE='HEURISTIC',
                      RECOGNITION_POPULARITY_ENABLED='false',RECOGNITION_LLM_REVIEW_MODE='OFF',
                      AGENT_MENU_PLANNING='1')
    if vision_model:os.environ['RECOGNITION_VISION_MODEL']=vision_model
    # .env may hold the display name ("GPT-6.1 Terra"); the API needs the model id. Process-local only.
    for key in ('PLANNING_LLM_MODEL','RECOGNITION_LLM_MODEL'):
        value=os.getenv(key,'').strip()
        if ' ' in value:os.environ[key]=value.lower().replace(' ','-')
    if not os.getenv('DATABASE_URL'):
        from psycopg.conninfo import make_conninfo
        required=['DB_HOST','DB_NAME','DB_USER','DB_PASSWORD']
        if not all(os.getenv(k) for k in required):
            raise RuntimeError('READ_ONLY_CATALOG_CONFIGURATION_REQUIRED')
        os.environ['DATABASE_URL']=make_conninfo(host=os.environ['DB_HOST'],port=os.getenv('DB_PORT','5432'),
            dbname=os.environ['DB_NAME'],user=os.environ['DB_USER'],password=os.environ['DB_PASSWORD'])


_lock=threading.Lock()


def record(operation,details):
    path=ROOT/'.local'/f'recommendation-v4-{operation}-ledger.json'
    with _lock:
        rows=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        rows.append(details)
        temp=path.with_suffix('.tmp');temp.write_text(json.dumps(rows,indent=2),encoding='utf-8');os.replace(temp,path)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['api','worker','web'])
    parser.add_argument('--port',type=int)
    parser.add_argument('--vision-model',help='Explicit account-validated model; never edits .env')
    args=parser.parse_args()
    if args.mode=='web':
        import httpx
        directory=ROOT.parent/'frontend/build/web'
        if not (directory/'index.html').exists():raise RuntimeError('BUILD_FLUTTER_WEB_FIRST')
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self,*a,**kw):super().__init__(*a,directory=str(directory),**kw)
            def log_message(self,*a):pass  # do not log tokens, request bodies or private paths
            def proxy(self):
                length=int(self.headers.get('Content-Length','0'))
                if not 0<=length<=10*1024*1024:self.send_error(413);return
                body=self.rfile.read(length) if length else None
                headers={k:v for k,v in self.headers.items() if k.lower() in {'authorization','content-type','accept','idempotency-key'}}
                try:
                    response=httpx.request(self.command,'http://127.0.0.1:18660'+self.path,
                                           headers=headers,content=body,timeout=65)
                    self.send_response(response.status_code)
                    self.send_header('Content-Type',response.headers.get('content-type','application/json'))
                    self.send_header('Content-Length',str(len(response.content)));self.end_headers();self.wfile.write(response.content)
                except httpx.HTTPError:self.send_error(502,'Local API unavailable')
            def do_GET(self):
                if self.path.startswith('/v1/'):self.proxy()
                else:super().do_GET()
            def do_POST(self):
                if self.path.startswith('/v1/'):self.proxy()
                else:self.send_error(404)
        ThreadingHTTPServer(('127.0.0.1',args.port or 18661),Handler).serve_forever()
        return
    prepare(args.vision_model)
    if args.mode=='worker':
        import httpx
        original=httpx.Client.post
        def tracked(client,url,*a,**kw):
            started=time.perf_counter();response=original(client,url,*a,**kw)
            if str(url)=='https://api.openai.com/v1/responses':
                record('vision',{'http_status':response.status_code,'elapsed_sec':time.perf_counter()-started,
                                 'usage':response.json().get('usage',{}) if response.is_success else {}})
            return response
        httpx.Client.post=tracked
        from app.workers.broker import queue
        queue.worker_main(['worker','--pool=solo','--loglevel=WARNING','--hostname=recognition-v4-local@%h'])
    else:
        from agent import entrypoints
        original=entrypoints.run_menu_recognition_detailed
        def tracked(data,**kwargs):
            started=time.perf_counter();result=original(data,**kwargs)
            record('graph',{'kind':data.get('kind'),'elapsed_sec':time.perf_counter()-started,
                            'status':result['status'],'statistics':result.get('statistics',{}),
                            'ranked_count':len(result.get('ranked_candidates',[])),
                            'data_status':result.get('data_status',{})})
            return result
        entrypoints.run_menu_recognition_detailed=tracked
        from app.api.main import app
        import uvicorn
        uvicorn.run(app,host='127.0.0.1',port=args.port or 18660,access_log=False,log_level='warning')


if __name__=='__main__':main()
