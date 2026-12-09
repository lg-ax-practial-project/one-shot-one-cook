from agent.recognition.app_planning import menu_plan_preview, summarize
import agent.recognition.menu_plan as menu_plan


def planning(status='READY', issues=()):
    return {'plan_status': status, 'plan': {
        'cooking_tasks': [{'task_id': 'r:t1', 'recipe_id': 'r', 'label': 'PREP', 'instruction': '썬다', 'task_type': 'PREP',
                           'depends_on': [], 'duration_sec': None, 'resource_assignments': {'human': [0]}}],
        'required_tools': [{'name': '도마'}], 'ingredients': [{'name': '닭', 'display_text': '500g', 'calculable': True}],
        'validation_issues': list(issues), 'api_usage': {'llm_calls': 1}}}


def test_external_preview_is_never_executable_and_keeps_source_unreviewed():
    out = {'menu_source': {'origin': 'external', 'status': 'FOUND', 'recipe_id': 'ext-1', 'title': '가라아게'},
           'planning_source': {'source': {'url': 'https://x.test/r', 'page_title': 'p', 'human_reviewed': True}},
           'planning': planning()}
    preview = summarize('가라아게', 2, out)
    assert preview['executable'] is False and preview['plan_status'] == 'READY'
    assert preview['external_source'] == {'url': 'https://x.test/r', 'page_title': 'p', 'retrieved_at': None, 'human_reviewed': False}
    assert preview['tasks'] == [{'task_id': 'r:t1', 'recipe_id': 'r', 'label': 'PREP', 'instruction': '썬다',
                                 'task_type': 'PREP', 'depends_on': [], 'duration_sec': None}]


def test_not_found_without_external_returns_no_plan(monkeypatch):
    seen = {}
    def fake(menu, servings, **kw):
        seen.update(kw)
        return {'menu_source': {'origin': None, 'status': 'NOT_FOUND', 'issues': ['DB_NOT_REGISTERED'],
                                'db_partial_titles': [{'recipe_id': 'a', 'title': '닭튀김'}]}, 'planning': None}
    monkeypatch.setattr(menu_plan, 'plan_menu', fake)
    preview = menu_plan_preview({'menu': '없는요리', 'allow_external': False})
    assert seen['allow_external'] is False and preview['plan_status'] is None and preview['tasks'] == []
    assert preview['source_issues'] == ['DB_NOT_REGISTERED'] and preview['external_source'] is None
