"""R04: the recipe of the shared video itself, as an unregistered external Planning source.

Source order for a shared video (never a web search on its own, never the DB in its place):
1. the video description, when it holds a recipe: the existing external-recipe structuring and verbatim
   verification run on the description text (no extra YouTube or Gemini call);
2. otherwise the recipe Gemini extracted from the video in the same single identity call
   (``identify_shared_video(..., extract_recipe=True)``): every amount, time and temperature is kept only with
   a ``NumericEvidence`` quote heard (AUDIO) or read on screen (ON_SCREEN_TEXT); anything else is dropped;
3. otherwise nothing: the caller shows choices (DB recipe of the same name marked as a different recipe, web
   search when allowed, menu name input). A partial recipe is never presented as complete.

The result has the external Planning source shape (external-recipe/v1) with ``source.kind`` =
``video_description`` or ``shared_video``, ``db_registered=false``, ``human_reviewed=false``. Nothing is
written to the DB.
"""
from datetime import datetime, timezone
import hashlib
import json
import re

from pydantic import Field

from agent.planning.schemas import Model

from .analysis import NumericEvidence, SceneTiming

VIDEO_KINDS = ('video_description', 'shared_video')
MIN_VIDEO_INGREDIENTS = 2
MIN_VIDEO_STEPS = 2
NUMBER = re.compile(r'\d')
# A number with a cooking unit inside an instruction ("5분", "180도", "2큰술"): kept only with evidence.
NUMERIC_PHRASE = re.compile(r'약?\s*\d+(?:[.,/~\-]\d+)*\s*(?:분|초|시간|도|℃|°C|kg|mg|g|ml|mL|L|mm|cm|큰술|작은술|숟가락|스푼|컵|개|장|쪽|줌|꼬집|방울|T|t|인분)?')
HEAT_WORD = re.compile(r'(?:아주\s*)?(?:센|강한|약한|중간|중간\s*정도의)\s*불|중강불|중약불|강불|중불|약불')


class VideoIngredient(Model):
    name: str = Field(min_length=1, max_length=60)
    amount_text: str | None = Field(max_length=60)
    note: str | None = Field(max_length=120)


class VideoRecipeStep(SceneTiming):
    heat_text: str | None = Field(max_length=40)
    time_text: str | None = Field(max_length=40)
    temperature_text: str | None = Field(max_length=40)


class VideoRecipe(Model):
    recipe_found: bool
    servings: str | None = Field(max_length=10)
    ingredients: list[VideoIngredient] = Field(max_length=50)
    steps: list[VideoRecipeStep] = Field(max_length=40)
    numeric_evidence: list[NumericEvidence] = Field(max_length=60)
    unconfirmed: list[str] = Field(max_length=30)


RECIPE_PROMPT = (
    " 같은 응답의 recipe에는 이 영상에서 실제로 보이고 들리는 조리법만 적는다(DB나 다른 레시피로 채우지 않는다). "
    "ingredients: 영상에 나온 재료 이름, amount_text는 영상에서 말하거나 화면 글자로 보인 분량 원문 그대로(없으면 null), note는 손질 메모. "
    "steps: 조리 순서대로 video_step_id, 플레이어 기준 MM:SS 시작·끝 시각, action은 한 단계의 조리 행동(숫자 없이), "
    "visual_evidence와 audio_evidence, heat_text는 말하거나 화면에 쓴 불 세기 원문(중불 등, 없으면 null), "
    "time_text와 temperature_text는 말하거나 화면에 쓴 시간·온도 원문(없으면 null). "
    "servings는 영상이 'N인분'이라고 말하거나 쓴 경우의 숫자만, 아니면 null. "
    "모든 분량·시간·온도는 numeric_evidence에 value_text(그대로의 값), quote(들린 말이나 화면 글자 원문), at_sec, modality(AUDIO 또는 "
    "ON_SCREEN_TEXT)로 근거를 남긴다. 화면을 보고 짐작한 양·시간·온도는 쓰지 않는다. 확인하지 못한 것은 unconfirmed에 적는다. "
    "조리법이 거의 없으면 recipe_found=false.")


def evidence_values(recipe, duration_sec):
    """value_text of evidence that quotes its value verbatim and lies inside the video."""
    values = []
    for item in recipe.numeric_evidence:
        quoted = re.search(r'(?<![0-9.])' + re.escape(item.value_text) + r'(?![0-9.])', item.quote) or item.value_text in item.quote
        if quoted and 0 <= item.at_sec <= duration_sec:
            values.append(item.value_text.strip())
    return values


def backed(text, values):
    """A value (amount, time, temperature) survives only when an evidence value names it."""
    text = (text or '').strip()
    if not text:
        return None
    compact = re.sub(r'\s+', '', text)
    return text if any(v and (re.sub(r'\s+', '', v) in compact or compact in re.sub(r'\s+', '', v)) for v in values) else None


def strip_unbacked_numbers(text, values):
    """Remove number phrases the evidence does not back from a model-written action sentence."""
    def keep(match):
        return match.group(0) if backed(match.group(0), values) else ''
    return re.sub(r'\s{2,}', ' ', NUMERIC_PHRASE.sub(lambda m: keep(m) if NUMBER.search(m.group(0)) else m.group(0), text)).strip()


def video_recipe_source(recipe, video, menu_name, *, retrieved_at=None):
    """(planning_source or None, report). The report lists every dropped value; nothing is invented."""
    report = {'kind': 'shared_video', 'dropped_amounts': [], 'dropped_step_values': [], 'unconfirmed': [],
              'numeric_total': 0, 'numeric_backed': 0}
    if recipe is None:
        return None, {**report, 'issues': ['VIDEO_RECIPE_MISSING']}
    if isinstance(recipe, dict):
        recipe = VideoRecipe.model_validate(recipe)
    report['unconfirmed'] = list(recipe.unconfirmed)
    duration = getattr(video, 'duration_sec', 0)
    values = evidence_values(recipe, duration)
    ingredients = []
    for i, item in enumerate(recipe.ingredients, 1):
        amount = item.amount_text
        if amount:
            report['numeric_total'] += 1
            kept = backed(amount, values)
            report['numeric_backed'] += bool(kept)
            if not kept:
                report['dropped_amounts'].append(item.name)
            amount = kept
        from agent.recognition.external_recipe import ingredient_row
        ingredients.append(ingredient_row(i, item.name, amount or '', '영상 재료' + (' · ' + item.note if item.note else '')))
    steps, times, previous = [], [], -1
    for seq, step in enumerate(recipe.steps, 1):
        if not 0 <= step.start_sec < step.end_sec <= duration or step.start_sec < previous:
            report['dropped_step_values'].append(f'{seq}:timestamp')
            start = end = None
        else:
            start, end, previous = step.start_sec, step.end_sec, step.start_sec
        action = strip_unbacked_numbers(step.action, values)
        extras = []
        heat = step.heat_text if step.heat_text and HEAT_WORD.fullmatch(step.heat_text.strip()) else None
        if heat and (heat in (step.audio_evidence or '') or heat in step.visual_evidence or any(heat in e.quote for e in recipe.numeric_evidence)):
            extras.append(heat)
        elif step.heat_text:
            report['dropped_step_values'].append(f'{seq}:heat')
        for field in ('time_text', 'temperature_text'):
            value = getattr(step, field)
            if value:
                report['numeric_total'] += 1
                kept = backed(value, values)
                report['numeric_backed'] += bool(kept)
                (extras.append(kept) if kept else report['dropped_step_values'].append(f'{seq}:{field}'))
        instruction = action + (f" (영상: {' · '.join(extras)})" if extras else '')
        if len(instruction) >= 2:
            steps.append({'seq': len(steps) + 1, 'instruction': instruction})
            times.append({'seq': len(steps), 'video_start_sec': start, 'video_end_sec': end})
    servings = None
    if recipe.servings and backed(recipe.servings + '인분', values):
        try:
            servings = int(recipe.servings) if int(recipe.servings) > 0 else None
        except ValueError:
            servings = None
    issues = []
    if not recipe.recipe_found:
        issues.append('VIDEO_RECIPE_NOT_FOUND')
    if len(ingredients) < MIN_VIDEO_INGREDIENTS:
        issues.append('INGREDIENTS_INSUFFICIENT')
    if len(steps) < MIN_VIDEO_STEPS:
        issues.append('STEPS_INSUFFICIENT')
    report['issues'] = issues
    if issues:
        return None, report
    payload = json.dumps({'video': video.video_id, 'ingredients': ingredients, 'steps': steps}, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    source = {
        'recipe_id': 'ext-' + hashlib.sha256((video.url + '|' + digest).encode()).hexdigest()[:16],
        'version': 1, 'title': menu_name, 'base_servings': servings, 'ingredients': ingredients, 'steps': steps,
        'source': {'kind': 'shared_video', 'schema_version': 'external-recipe/v1', 'url': video.url,
                   'page_title': video.title, 'retrieved_at': retrieved_at or now(), 'content_sha256': digest,
                   'db_registered': False, 'human_reviewed': False,
                   'revision_semantics': 'external_snapshot_not_db_version',
                   'servings_origin': 'SOURCE' if servings is not None else 'UNKNOWN',
                   'step_times': times, 'video_duration_sec': duration},
        'verification': 'external_unreviewed',
    }
    return source, report


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def description_has_recipe(description):
    """Free check before any model call: the description lists at least the measured lines the existing
    web-recipe verification needs."""
    from agent.recognition.external_recipe import likely_recipe_body
    return bool(description) and likely_recipe_body(description)


def description_recipe_source(video, menu_name, *, runtime=None, retrieved_at=None):
    """(planning_source or None, report). The video description goes through the existing external recipe
    structuring and verbatim verification as the page body. One structuring LLM call; no web search."""
    from agent.planning.runtime import ExternalFailure, RequestRuntime
    from agent.planning.llm.provider import ask
    from agent.recognition.external_recipe import (ExternalExtraction, ExternalRecipeLimits, PROMPT,
                                                   planning_source_from_external, verify_extraction)
    report = {'kind': 'video_description', 'issues': []}
    if not description_has_recipe(video.description):
        return None, {**report, 'issues': ['DESCRIPTION_HAS_NO_RECIPE']}
    if runtime is None:
        from agent.planning.llm.provider import OpenAIProvider
        runtime = RequestRuntime(llm=OpenAIProvider(), limits=ExternalRecipeLimits(
            search_calls=0, extract_calls=0, documents=0, llm_calls=1, recipe_calls=1))
    body = video.description
    try:
        extraction = ask(runtime, 'recipe', PROMPT, {'requested_menu': menu_name, 'page_url': video.url,
                                                     'page_title': video.title, 'page_body': body}, ExternalExtraction)
    except ExternalFailure as exc:
        return None, {**report, 'issues': [exc.code]}
    parts, issues = verify_extraction(extraction, body, menu_name, page_title=video.title)
    if parts is None and set(issues) <= {'MENU_MISMATCH', 'EXTRACTION_UNUSABLE'}:
        # The description belongs to the video whose media was identified as this menu: the menu is the
        # video's own, so the title check is satisfied by that identity, not by the description wording.
        parts, issues = verify_extraction(extraction, body, menu_name, page_title=menu_name)
    report.update(issues=issues, llm_calls=runtime.counts.get('llm_calls'))
    if parts is None:
        return None, report
    parts = {**parts, 'title': parts['title'] or menu_name}
    source = planning_source_from_external(parts, url=video.url, page_title=video.title, body=body,
                                           retrieved_at=retrieved_at or now(), requested_menu=menu_name)
    source['source']['kind'] = 'video_description'
    return source, report


def identity_with_recipe_model():
    from .analysis import SharedVideoIdentity

    class SharedVideoIdentityRecipe(SharedVideoIdentity):
        recipe: VideoRecipe | None = None
    return SharedVideoIdentityRecipe
