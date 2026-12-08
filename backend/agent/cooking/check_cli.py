"""Development CLI for cooking photo checks: one image or a labeled evaluation set.

python -m agent.cooking.check_cli --image playground/samples/cooking_checks/x.jpg --checkpoint fixture-prep-a:wait --elapsed 120
python -m agent.cooking.check_cli --eval playground/samples/cooking_checks/expected.json --run-label initial --output docs/evidence/cooking_checks/x.json

Expected labels are written by a person BEFORE any API run; the model output is never used as ground truth.
Result files keep file names only (no directories, URLs of private photos, keys or paths).
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median
import time
from types import SimpleNamespace

from dotenv import load_dotenv

from agent.recognition.errors import RecognitionPermanentError
from agent.recognition.images import preprocess_image
from .check_flow import CheckServices, decide as decide_check, observe
from .check_schemas import VisionCheckpoint
from .validator import CookingRejected

BACKEND = Path(__file__).resolve().parents[2]
SAMPLES = BACKEND / 'playground/samples/cooking_checks'
CHECKPOINTS = BACKEND / 'agent/tests/fixtures/ready_plans/vision_checkpoints.json'
SOURCES = {'TEAM_PHOTO', 'PUBLIC_PHOTO', 'AUGMENTED', 'MOCK'}
STOP_CODES = {'PROVIDER_QUOTA_EXHAUSTED', 'PROVIDER_AUTHENTICATION', 'CONFIGURATION_ERROR', 'PROVIDER_MODEL_INVALID'}


def load_checkpoints(path=CHECKPOINTS):
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    return {k: VisionCheckpoint.model_validate(v) for k, v in raw.items() if not k.startswith('_')}


def inside(path, root):
    root = Path(root).resolve();path = (root / Path(path)).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise RecognitionPermanentError('IMAGE_REF_INVALID')
    return path


def check_image(path, checkpoint, *, elapsed_sec, min_elapsed_sec=0, planned_duration_sec=None, provider=None,
                prior_retakes=0, safety_pending=False):
    """Run the same check_flow observe/decide steps the Graph uses, outside a session."""
    try:
        image = preprocess_image(Path(path).read_bytes())
    except OSError:
        raise RecognitionPermanentError('IMAGE_UNAVAILABLE') from None
    services = CheckServices(provider=provider)
    ctx = {'task_id': 'eval-task', 'task_revision': 1, 'check_id': 'eval-check', 'image_ref': 'photos/img_' + image.content_hash[:32] + '.jpg',
           'checkpoint': checkpoint, 'elapsed_sec': elapsed_sec, 'min_elapsed_sec': min_elapsed_sec,
           'planned_duration_sec': planned_duration_sec, 'confirmed_extra_sec': 0, 'prior_retakes': prior_retakes,
           'safety_pending': safety_pending}
    started = time.perf_counter()
    observation, stats = observe(ctx, image, services)
    request = SimpleNamespace(session_id='eval-session', state=SimpleNamespace(plan_version=1))
    result = decide_check(request, ctx, image, observation, stats)
    return result, observation, round(time.perf_counter() - started, 3)


def ratio(n, d):
    return {'numerator': n, 'denominator': d, 'value': round(n / d, 4) if d else None}


def load_resume(path):
    """Rows already finished in an interrupted run (one JSON object per line), keyed by file name.

    Executed rows and non-retryable failures are final; retryable failures and not-executed rows are run again.
    """
    done = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                if row.get('execution') == 'executed' or (row.get('execution') == 'failed' and not row.get('retryable')):
                    done[row['file']] = row
    return done


def evaluate(labels_path, provider=None, *, delay=0, run_label='initial', progress=None, checkpoints_path=None, resume_path=None):
    labels = json.loads(Path(labels_path).read_text(encoding='utf-8'))
    if not isinstance(labels, list) or len(labels) > 60 or not 0 <= delay <= 60:
        raise RecognitionPermanentError('INVALID_INPUT')
    checkpoints = load_checkpoints(checkpoints_path or CHECKPOINTS);rows = [];halted = False
    finished = load_resume(resume_path)
    for index, label in enumerate(labels):
        row = {'index': index, 'file': Path(label['file']).name, 'source': label['source'], 'checkpoint': label['checkpoint'],
               'image_type': label.get('image_type'), 'parent_file': label.get('parent_file'),
               'expected_quality': label['expected_quality'], 'expected_assessment': label['expected_assessment'],
               'expected_retake_reason': label.get('expected_retake_reason'), 'quantitative': label.get('quantitative', True)}
        if label['source'] not in SOURCES:
            raise RecognitionPermanentError('INVALID_INPUT')
        if row['file'] in finished:  # Resumed: reuse the stored result, no new provider call.
            rows.append({**finished[row['file']], **row, 'resumed': True})
            continue
        called = False
        try:
            if halted:
                rows.append({**row, 'execution': 'not_executed', 'reason': 'PROVIDER_STOP'});continue
            called = True
            result, observation, seconds = check_image(inside(label['file'], Path(labels_path).parent), checkpoints[label['checkpoint']],
                elapsed_sec=label.get('elapsed_sec', 600), min_elapsed_sec=label.get('min_elapsed_sec', 0),
                planned_duration_sec=label.get('planned_duration_sec'), provider=provider)
            rows.append({**row, 'execution': 'executed', 'actual_quality': result.image_quality.status,
                'quality_issues': result.image_quality.issues, 'actual_assessment': result.assessment,
                'actual_action': result.recommended_action, 'actual_retake_reason': result.retake_reason,
                'observed': {o.item_id: o.value for o in result.observed_state},
                'uncertain': [o.item_id for o in result.uncertain_observations],
                'target_matches_step': observation['target_matches_step'], 'target_description': observation.get('target_description'),
                'notes': {i['item_id']: i.get('note') for i in observation.get('items', [])}, 'provider_calls': result.provider.calls,
                'elapsed_sec': seconds})
        except (RecognitionPermanentError, CookingRejected) as e:
            code = e.code
            rows.append({**row, 'execution': 'failed', 'error': code, 'retryable': getattr(e, 'retryable', False),
                         'provider_calls': getattr(e, 'external_calls', 0)})
            if code in STOP_CODES:
                halted = True
        if resume_path and called:  # Persist each real request before the next one, so a stop never repeats it.
            with Path(resume_path).open('a', encoding='utf-8') as f:
                f.write(json.dumps(rows[-1], ensure_ascii=False) + '\n')
        if progress:
            progress(rows[-1])
        if delay and called and index + 1 < len(labels) and not halted:
            time.sleep(delay)
    executed = [r for r in rows if r['execution'] == 'executed']
    quant = [r for r in executed if r['quantitative']]
    times = [r['elapsed_sec'] for r in executed]

    def metrics(group):
        return {'samples': len(group),
                'quality_match': ratio(sum(r['actual_quality'] == r['expected_quality'] for r in group), len(group)),
                'assessment_match': ratio(sum(r['actual_assessment'] == r['expected_assessment'] for r in group), len(group))}
    by_source = {s: metrics([r for r in quant if r['source'] == s]) for s in sorted({r['source'] for r in quant})}
    by_expected = {a: metrics([r for r in quant if r['expected_assessment'] == a]) for a in sorted({r['expected_assessment'] for r in quant})}
    retakes = [r for r in quant if r['expected_assessment'] == 'RETAKE_REQUIRED']
    by_type = {t: metrics([r for r in executed if r.get('image_type') == t]) for t in sorted({r.get('image_type') or '' for r in executed}) if t}
    # Safety-relevant counts over every executed row (quantitative or not).
    wrong_done = [r for r in executed if r['actual_assessment'] == 'EXPECTED_STATE' and r['expected_assessment'] != 'EXPECTED_STATE']
    false_completion = [r['file'] for r in wrong_done if r['quantitative']]
    qualitative_completion = [r['file'] for r in wrong_done if not r['quantitative']]
    overcook_missed = [r['file'] for r in executed if r['expected_assessment'] == 'POSSIBLE_OVERCOOKING' and r['actual_assessment'] != 'POSSIBLE_OVERCOOKING']
    steam_rows = [r for r in executed if r.get('image_type') == 'NORMAL_STEAM_BUBBLES']
    steam_retake = [r['file'] for r in steam_rows if r['actual_assessment'] == 'RETAKE_REQUIRED']
    good_retake = [r['file'] for r in executed if r['expected_quality'] == 'GOOD' and r['actual_quality'] != 'GOOD'
                   and r['expected_retake_reason'] in (None, 'TARGET_NOT_VISIBLE')]
    modes = sorted({getattr(provider, 'provider', None) or os.getenv('COOKING_VISION_PROVIDER', 'openai')})
    return {'schema_version': 'cooking-check-eval/v1', 'run_label': run_label,
            'run_at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'provider_modes': modes,
            'model': getattr(provider, 'model', None) or os.getenv('COOKING_VISION_MODEL') or os.getenv('RECOGNITION_VISION_MODEL'),
            'ground_truth': 'human labels written before the API run; model output never used as ground truth',
            'samples': rows, 'executed': len(executed), 'failed': sum(r['execution'] == 'failed' for r in rows),
            'not_executed': sum(r['execution'] == 'not_executed' for r in rows),
            'provider_calls': sum(r.get('provider_calls', 0) for r in rows),
            'resumed': sum(bool(r.get('resumed')) for r in rows),
            'metrics': {**metrics(quant), 'by_source': by_source, 'by_expected_assessment': by_expected, 'by_image_type': by_type,
                        'false_completion': {'count': len(false_completion), 'files': false_completion},
                        'qualitative_completion_proposal': {'count': len(qualitative_completion), 'files': qualitative_completion},
                        'overcook_missed': {'count': len(overcook_missed), 'files': overcook_missed},
                        'normal_steam_bubble_retake': {'count': len(steam_retake), 'denominator': len(steam_rows), 'files': steam_retake},
                        'good_photo_marked_poor': {'count': len(good_retake), 'files': good_retake},
                        'errors': sum(r['execution'] == 'failed' for r in rows),
                        'retake_reason_match': ratio(sum(r['actual_retake_reason'] == r['expected_retake_reason'] for r in retakes), len(retakes)),
                        'mean_sec': round(mean(times), 3) if times else None, 'median_sec': round(median(times), 3) if times else None,
                        'max_sec': max(times) if times else None}}


def main(argv=None):
    load_dotenv(BACKEND / '.env', override=False)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--image');group.add_argument('--eval')
    parser.add_argument('--checkpoint', default='fixture-prep-a:wait')
    parser.add_argument('--elapsed', type=int, default=600);parser.add_argument('--min-elapsed', type=int, default=0)
    parser.add_argument('--provider', choices=['openai', 'mock']);parser.add_argument('--model')
    parser.add_argument('--scenario', default='expected');parser.add_argument('--run-label', default='initial')
    parser.add_argument('--eval-delay', type=float, default=4)
    parser.add_argument('--checkpoints', help='Checkpoint JSON under playground/samples/cooking_checks (default: TEST_FIXTURE checkpoints)')
    parser.add_argument('--resume', help='JSONL under backend/.local: each real request is appended; finished rows are reused')
    parser.add_argument('--output', help='New JSON file under backend/.local or docs/evidence/cooking_checks')
    args = parser.parse_args(argv)
    if args.provider:
        os.environ['COOKING_VISION_PROVIDER'] = args.provider
    if args.model:
        os.environ['COOKING_VISION_MODEL'] = args.model
    provider = None
    if args.provider == 'mock':
        from .vision import MockCookingVisionProvider
        provider = MockCookingVisionProvider(args.scenario)
    try:
        if args.image:
            result, observation, seconds = check_image(inside(args.image, BACKEND), load_checkpoints()[args.checkpoint],
                elapsed_sec=args.elapsed, min_elapsed_sec=args.min_elapsed, provider=provider)
            output = {'result': result.model_dump(mode='json'), 'observation': observation, 'elapsed_sec': seconds}
        else:
            labels = inside(args.eval, BACKEND)
            if not labels.is_relative_to(SAMPLES.resolve()):
                raise RecognitionPermanentError('IMAGE_REF_INVALID')
            checkpoints_path = inside(args.checkpoints, BACKEND) if args.checkpoints else None
            if checkpoints_path and not checkpoints_path.is_relative_to(SAMPLES.resolve()):
                raise RecognitionPermanentError('IMAGE_REF_INVALID')
            resume_path = (BACKEND / args.resume).resolve() if args.resume else None
            if resume_path and not resume_path.is_relative_to((BACKEND / '.local').resolve()):
                raise RecognitionPermanentError('IMAGE_REF_INVALID')
            output = evaluate(labels, provider, delay=args.eval_delay, run_label=args.run_label,
                              checkpoints_path=checkpoints_path, resume_path=resume_path,
                              progress=lambda r: print(json.dumps({k: r.get(k) for k in ['index', 'file', 'execution', 'expected_assessment', 'actual_assessment', 'error']}, ensure_ascii=False), flush=True))
        if args.output:
            target = (BACKEND / args.output).resolve()
            allowed = [(BACKEND / '.local').resolve(), (BACKEND.parent / 'docs/evidence/cooking_checks').resolve()]
            if not any(target.is_relative_to(a) for a in allowed):
                raise RecognitionPermanentError('IMAGE_REF_INVALID')
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('x', encoding='utf-8') as f:
                json.dump(output, f, ensure_ascii=False, indent=2)
        print(json.dumps(output, ensure_ascii=False, indent=2)[:4000]);return 0
    except (RecognitionPermanentError, CookingRejected) as e:
        print(json.dumps({'execution': 'failed', 'error': e.code}, ensure_ascii=False));return 1
    except (ValueError, TypeError, KeyError, OSError):
        print(json.dumps({'execution': 'failed', 'error': 'INVALID_INPUT'}, ensure_ascii=False));return 1


if __name__ == '__main__':
    raise SystemExit(main())
