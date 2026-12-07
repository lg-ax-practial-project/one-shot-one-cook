from pathlib import Path
from types import SimpleNamespace
import os
import sys

import psycopg
import pytest

from agent.planning.repository import read_planning_catalog, CatalogUnavailable
from agent.recognition.errors import RecognitionPermanentError
from playground.bootstrap import child_environment, prepare_playground


def test_launcher_removes_only_legacy_overlay_and_preserves_explicit_settings(tmp_path):
    legacy=tmp_path/'.local/planning-deps'
    other=tmp_path/'other-deps'
    source={'APP_ENV':'local','PYTHONPATH':os.pathsep.join([str(legacy),str(other)]),
            'RECOGNITION_VISION_MODEL':'existing-model','DEMO_TOKEN_01':'existing-token-1','DEMO_TOKEN_02':'existing-token-2'}
    env=child_environment(tmp_path,source,load_file=False)
    assert env['PYTHONPATH']==str(other)
    assert env['RECOGNITION_VISION_MODEL']=='existing-model'
    assert env['DEMO_TOKEN_01']==source['DEMO_TOKEN_01'] and source['PYTHONPATH'].startswith(str(legacy))
    assert 'COOKING_VISION_MODEL' not in env and 'REFERENCE_VIDEO_MODEL' not in env


def test_development_setup_never_changes_production_or_persistent_env(tmp_path):
    env=child_environment(tmp_path,{'APP_ENV':'test'},load_file=False)
    assert env['DEMO_TOKEN_01']!=env['DEMO_TOKEN_02']
    assert not (tmp_path/'.env').exists()
    with pytest.raises(ValueError,match='DEVELOPMENT_ONLY'):
        child_environment(tmp_path,{'APP_ENV':'production'},load_file=False)


def test_loaded_overlay_requires_restart_instead_of_unloading_native_modules(monkeypatch,tmp_path):
    legacy=tmp_path/'.local/planning-deps'
    driver=SimpleNamespace(__file__=str(legacy/'psycopg/__init__.py'))
    monkeypatch.setitem(sys.modules,'psycopg',driver)
    monkeypatch.setattr(sys,'path',sys.path+[str(legacy)])
    monkeypatch.setenv('APP_ENV','test')
    result=prepare_playground(tmp_path)
    assert result=={'removed_legacy_path':True,'restart_required':True}
    assert sys.modules['psycopg'] is driver and str(legacy) not in sys.path


def configure(monkeypatch):
    monkeypatch.delenv('DATABASE_URL',raising=False)
    for key in ['DB_HOST','DB_NAME','DB_USER','DB_PASSWORD']:monkeypatch.setenv(key,'sensitive-placeholder')


def test_connection_timeout_diagnostic_is_staged_and_contains_no_secret(monkeypatch,caplog):
    configure(monkeypatch)
    def fail(**kwargs):raise psycopg.errors.ConnectionTimeout('password=sensitive-placeholder DSN-DO-NOT-LOG')
    monkeypatch.setattr(psycopg,'connect',fail)
    with pytest.raises(CatalogUnavailable,match='Read-only catalog query failed'):
        with read_planning_catalog():pass
    assert 'stage=connect' in caplog.text and 'exception=ConnectionTimeout' in caplog.text
    assert 'exception_module=psycopg.errors' in caplog.text
    assert 'sensitive-placeholder' not in caplog.text and 'DSN-DO-NOT-LOG' not in caplog.text


class Connection:
    def __enter__(self):return self
    def __exit__(self,*args):return False


def test_sql_failure_is_catalog_error_but_semantic_metadata_failure_is_preserved(monkeypatch,caplog):
    configure(monkeypatch);monkeypatch.setattr(psycopg,'connect',lambda **kwargs:Connection())
    with pytest.raises(CatalogUnavailable):
        with read_planning_catalog():raise psycopg.errors.UndefinedColumn('SECRET SQL PARAMETER')
    assert 'stage=query' in caplog.text and 'sqlstate=42703' in caplog.text
    assert 'SECRET SQL PARAMETER' not in caplog.text
    with pytest.raises(RecognitionPermanentError,match='EMBEDDING_INCOMPATIBLE'):
        with read_planning_catalog():raise RecognitionPermanentError('EMBEDDING_INCOMPATIBLE')
