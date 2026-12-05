"""Development CLI. Images always use store -> image_ref -> shared entrypoint."""
import argparse
import json
import os
from pathlib import Path
from statistics import mean,median
from uuid import uuid4
import time

from dotenv import load_dotenv
from .errors import RecognitionPermanentError
from .images import DevelopmentImageStore

BACKEND=Path(__file__).resolve().parents[2]
SAMPLES=BACKEND/'playground/samples/recognition'


def sample_path(value,root=SAMPLES):
    root=Path(root).resolve();path=(root/Path(value)).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise RecognitionPermanentError('IMAGE_REF_INVALID')
    return path


def analyze_file(path,store,provider=None):
    from agent.entrypoints import run_ingredient_recognition
    try:
        with path.open('rb') as f:raw=f.read(store.limits.max_bytes+1)
    except OSError:
        raise RecognitionPermanentError('IMAGE_UNAVAILABLE') from None
    ref=store.save(raw)
    return run_ingredient_recognition({'image_ref':ref},resolver=store,provider=provider,detailed=True)


def evaluate(path,store,provider=None,*,delay=0,progress=None):
    from .schemas import IngredientRecognitionOutput
    labels=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(labels,list) or len(labels)>50:
        raise RecognitionPermanentError('INVALID_INPUT')
    if not 0<=delay<=60:raise RecognitionPermanentError('INVALID_INPUT')
    rows=[];correct=tp=fp=fn=retake_tp=retake_fp=retake_fn=eligible=retake_eligible=0
    halted=False
    for index,label in enumerate(labels):
        # Result files contain sample indices, never original names or paths.
        try:
            if halted:
                rows.append({'index':index,'execution':'not_executed','reason':'FREE_TIER_QUOTA_STOP'});continue
            image=sample_path(label['file'],path.parent)
            detail=analyze_file(image,store,provider)
            actual=IngredientRecognitionOutput.model_validate(detail['result'])
            aliases=label.get('aliases',{})
            expected={aliases.get(x,x) for x in label.get('expected_ingredients',[])}
            found={aliases.get(x.name,x.name) for x in actual.ingredients}
            quantitative=label.get('quantitative',True)
            correct+=quantitative and actual.status==label['expected_status']
            if quantitative and 'expected_ingredients' in label:
                eligible+=1;tp+=len(expected&found);fp+=len(found-expected);fn+=len(expected-found)
            retake_eligible+=quantitative
            er=label['expected_status']=='RETAKE_REQUIRED';ar=actual.status=='RETAKE_REQUIRED'
            retake_tp+=quantitative and er and ar;retake_fp+=quantitative and not er and ar;retake_fn+=quantitative and er and not ar
            rows.append({'index':index,'execution':'executed','expected_status':label['expected_status'],
                'actual_status':actual.status,'expected_ingredients':sorted(expected),'actual_ingredients':sorted(found),
                'quantitative':quantitative,'image_type':label.get('image_type','unspecified'),'transformed':label.get('transformed',False),
                'uncertain_ingredients':[x.name for x in actual.uncertain_ingredients],
                'extra':sorted(found-expected),'missing':sorted(expected-found),
                'expected_reason_code':label.get('expected_reason_code'),
                'actual_reason_code':actual.retake.reason_code if actual.retake else None,'analysis':detail['analysis']})
        except RecognitionPermanentError as e:
            rows.append({'index':index,'execution':'failed','error':e.as_dict(),'statistics':getattr(e,'statistics',{})})
            if e.code in {'PROVIDER_QUOTA_EXHAUSTED','PROVIDER_RATE_LIMIT','PROVIDER_AUTHENTICATION','CONFIGURATION_ERROR','PROVIDER_MODEL_INVALID'}:halted=True
        if progress:progress(rows[-1])
        if delay and index+1<len(labels) and not halted:time.sleep(delay)
    executed=[r for r in rows if r['execution']=='executed']
    times=[r['analysis']['elapsed_sec'] for r in executed]
    def ratio(n,d):return {'numerator':n,'denominator':d,'value':n/d if d else None}
    quantitative=[r for r in executed if r['quantitative']]
    normal=[r for r in quantitative if r['image_type']=='normal']
    nonfood=[r for r in quantitative if r['image_type']=='nonfood']
    quality=[r for r in quantitative if r['expected_status']=='RETAKE_REQUIRED']
    modes=list(dict.fromkeys(r['analysis']['provider'] for r in executed))
    return {'case_kind':'mock' if modes==['mock'] else 'human_labeled_public_images','provider_modes':modes,
        'samples':rows,'executed':len(executed),'failed':sum(r['execution']=='failed' for r in rows),
        'not_executed':sum(r['execution']=='not_executed' for r in rows),
        'metrics':{'status_accuracy':ratio(correct,len(quantitative)),'ingredient_precision':ratio(tp,tp+fp),
        'ingredient_recall':ratio(tp,tp+fn),'ingredient_labeled_samples':eligible,
        'retake_precision':ratio(retake_tp,retake_tp+retake_fp),'retake_recall':ratio(retake_tp,retake_tp+retake_fn),
        'normal_status_accuracy':ratio(sum(r['actual_status']==r['expected_status'] for r in normal),len(normal)),
        'nonfood_accuracy':ratio(sum(r['actual_status']=='NOT_INGREDIENT' for r in nonfood),len(nonfood)),
        'quality_retake_accuracy':ratio(sum(r['actual_status']=='RETAKE_REQUIRED' for r in quality),len(quality)),
        'retake_reason_accuracy':ratio(sum(r['actual_reason_code']==r['expected_reason_code'] for r in quality),len(quality)),
        'mean_sec':mean(times) if times else None,'median_sec':median(times) if times else None}}


def main(argv=None):
    load_dotenv(BACKEND/'.env',override=False)
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--image');group.add_argument('--text');group.add_argument('--menu-id');group.add_argument('--eval')
    parser.add_argument('--provider',choices=['gemini','mock'])
    parser.add_argument('--model');parser.add_argument('--scenario',default='success')
    parser.add_argument('--eval-delay',type=float,default=5,help='Seconds between evaluation samples (0..60)')
    parser.add_argument('--output',help='New JSON file under backend/.local only')
    args=parser.parse_args(argv)
    if args.provider:os.environ['RECOGNITION_VISION_PROVIDER']=args.provider
    if args.model:os.environ['RECOGNITION_VISION_MODEL']=args.model
    provider=None
    if args.provider=='mock':
        from .vision import MockVisionProvider
        provider=MockVisionProvider(args.scenario)
    store=DevelopmentImageStore(BACKEND/'.local/recognition-images/cli')
    store.cleanup()
    try:
        if args.image:result=analyze_file(sample_path(args.image,BACKEND),store,provider)
        elif args.eval:
            labels=sample_path(args.eval,BACKEND)
            if not labels.is_relative_to(SAMPLES.resolve()):raise RecognitionPermanentError('IMAGE_REF_INVALID')
            result=evaluate(labels,store,provider,delay=args.eval_delay)
        else:
            from agent.entrypoints import run_menu_recognition_detailed
            result=run_menu_recognition_detailed({'kind':'MENU_ID','menu_id':args.menu_id} if args.menu_id else {'kind':'TEXT','text':args.text})
        if args.output:
            target=(BACKEND/args.output).resolve()
            if not target.is_relative_to((BACKEND/'.local').resolve()):raise RecognitionPermanentError('IMAGE_REF_INVALID')
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except RecognitionPermanentError as e:
        print(json.dumps({'execution':'failed','error':e.as_dict()},ensure_ascii=False));return 1
    except (ValueError,TypeError,KeyError,OSError):
        print(json.dumps({'execution':'failed','error':{'code':'INVALID_INPUT','message':'입력 파일과 출력 경로를 확인해 주세요.'}},ensure_ascii=False));return 1


if __name__=='__main__':raise SystemExit(main())
