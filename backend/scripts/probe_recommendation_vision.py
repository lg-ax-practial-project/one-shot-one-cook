"""One synthetic image transport check, separate from food recognition accuracy."""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from typing import Literal

import httpx
from PIL import Image
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


class Color(BaseModel):
    dominant_color: Literal['red','blue','other']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',required=True)
    args=parser.parse_args()
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    from agent.openai_structured import generate_structured
    from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError
    buffer=BytesIO();Image.new('RGB',(64,64),(255,0,0)).save(buffer,format='PNG')
    image=SimpleNamespace(data=buffer.getvalue(),mime_type='image/png')
    report={'model':args.model,'probe_kind':'synthetic-image-transport-not-food-accuracy','calls':0,'usage':{}}
    started=time.perf_counter()
    with httpx.Client() as client:
        class Recorder:
            def post(self,*a,**kw):
                report['calls']+=1
                response=client.post(*a,**kw)
                report['http_status']=response.status_code
                if response.is_success:
                    report['usage']=response.json().get('usage',{})
                return response
        try:
            raw=generate_structured(args.model,'Identify only the dominant color of this image.',Color.model_json_schema(),
                                    image=image,timeout=30,client=Recorder())
            observation=Color.model_validate_json(raw)
            report['status']='VISION_STRUCTURED_OK' if observation.dominant_color=='red' else 'WRONG_COLOR'
        except (RecognitionPermanentError,RecognitionTemporaryError) as exc:
            report.update(status='FAILED',code=exc.code)
    report['elapsed_sec']=round(time.perf_counter()-started,3)
    (ROOT/'.local/recommendation-v4-vision-probe.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))


if __name__=='__main__':main()
