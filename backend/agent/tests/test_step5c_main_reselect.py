"""STEP 5-C TASK 3: changing "꼭 사용하고 싶은 재료" after a recommendation searches again without another press."""
from agent.tests.test_recommendation_graph import Repository
from agent.entrypoints import run_menu_recognition_detailed
from playground import recommendation_adapter


class FakeSt:
    def __init__(self):
        self.session_state, self.pressed, self.captions = {}, False, []
        self.mode, self.mains = 'MAIN_SELECTED', ['감자']

    def selectbox(self, label, options, format_func=None, key=None):
        self.session_state[key] = self.mode
        return self.mode

    def multiselect(self, label, options, default=None, key=None):
        self.session_state[key] = self.mains
        return self.mains

    def button(self, label, key=None, disabled=False):
        return self.pressed and key == 'recognition_recommend' and not disabled

    def caption(self, text):
        self.captions.append(text)

    info = warning = error = caption


def run(st, repo):
    calls = []
    def runner(request):
        calls.append(request['recommendation'])
        return run_menu_recognition_detailed(request, repository=repo)
    recommendation_adapter.controls(st, ['감자', '양파', '당근'], runner=runner)
    return calls


def test_changed_main_ingredient_reruns_once_and_unchanged_does_not(monkeypatch):
    monkeypatch.delenv('RECOGNITION_LLM_REVIEW_MODE', raising=False)
    st, repo = FakeSt(), Repository()
    assert run(st, repo) == []                       # nothing before the first press
    st.pressed = True
    assert [c['main_ingredients'] for c in run(st, repo)] == [['감자']]
    st.pressed = False
    assert run(st, repo) == []                       # same conditions: no new search
    st.mains = ['양파']
    assert [c['main_ingredients'] for c in run(st, repo)] == [['양파']]
    assert any('다시 추천' in c for c in st.captions)
    assert run(st, repo) == []


def test_no_automatic_rerun_when_the_run_could_call_a_model(monkeypatch):
    monkeypatch.setenv('RECOGNITION_LLM_REVIEW_MODE', 'ON')
    st, repo = FakeSt(), Repository()
    st.pressed = True
    run(st, repo)
    st.pressed, st.mains = False, ['양파']
    assert run(st, repo) == []


def test_no_rerun_before_any_recommendation_or_with_empty_selection(monkeypatch):
    monkeypatch.delenv('RECOGNITION_LLM_REVIEW_MODE', raising=False)
    st, repo = FakeSt(), Repository()
    st.mains = ['양파']
    assert run(st, repo) == []
    st.pressed = True
    run(st, repo)
    st.pressed, st.mains = False, []
    assert run(st, repo) == []
