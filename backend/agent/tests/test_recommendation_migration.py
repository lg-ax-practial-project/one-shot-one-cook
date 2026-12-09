"""Opt-in tests against a disposable local PostgreSQL; never uses backend/.env."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest


@pytest.mark.skipif(not os.getenv('RECOMMENDATION_TEST_DATABASE_URL'), reason='dedicated local PostgreSQL not configured')
def test_upgrade_downgrade_preserves_originals_and_enforces_data_contract(monkeypatch):
    import psycopg
    from alembic import command
    from alembic.config import Config
    dsn = os.environ['RECOMMENDATION_TEST_DATABASE_URL']
    target = urlsplit(dsn.replace('postgresql+psycopg://','postgresql://'))
    assert target.hostname in {'localhost','127.0.0.1'} and target.path.startswith('/recommendation_v4_test')
    root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv('DATABASE_URL', dsn)
    cfg = Config(str(root / 'alembic.ini'))
    cfg.set_main_option('script_location', str(root / 'migrations'))
    command.upgrade(cfg, '0002_d4_catalog')
    native = dsn.replace('postgresql+psycopg://','postgresql://')
    with psycopg.connect(native) as c:
        c.execute("INSERT INTO oneshot.dishes(dish_id,name,normalized_name,embedding_text) VALUES('v4-test-dish','감자','감자','감자') ON CONFLICT DO NOTHING")
        c.execute("""INSERT INTO oneshot.recipes(recipe_id,dish_id,family_key,version,title,ingredients,steps,verification,source)
                     VALUES('v4-test-recipe','v4-test-dish','v4-test-family',1,'감자요리',
                            '[{"key":"potato","name":"감자"}]','[{"instruction":"익힌다"}]','imported','{}') ON CONFLICT DO NOTHING""")
        before = c.execute("SELECT row_to_json(r) FROM oneshot.recipes r WHERE recipe_id='v4-test-recipe'").fetchone()[0]
    command.upgrade(cfg, 'head')
    with psycopg.connect(native) as c:
        c.execute("""INSERT INTO oneshot.recipe_ingredient_roles(recipe_id,recipe_version,ingredient_key,role,is_required,role_source,label_version,recipe_content_hash)
                     VALUES('v4-test-recipe',1,'potato','MAIN',true,'LLM','test',%s)""", ('0'*64,))
        role_sql = """INSERT INTO oneshot.recipe_ingredient_roles(recipe_id,recipe_version,ingredient_key,role,role_source,role_verified,label_version,recipe_content_hash)
                      VALUES('v4-test-recipe',%s,%s,%s,%s,%s,'test',%s)"""
        invalid = [(2,'potato','MAIN','LLM',False,'0'*64), (1,'invented','MAIN','LLM',False,'0'*64),
                   (1,'potato','BAD','LLM',False,'0'*64), (1,'potato','MAIN','LLM',True,'0'*64),
                   (1,'potato','MAIN',None,True,'0'*64), (1,'potato','MAIN','LLM',False,'invalid')]
        for index, values in enumerate(invalid):
            with pytest.raises(psycopg.errors.ForeignKeyViolation if index < 2 else psycopg.errors.CheckViolation):
                with c.transaction():c.execute(role_sql, values)
        with pytest.raises(psycopg.errors.UniqueViolation):
            with c.transaction():c.execute(role_sql,(1,'potato','MAIN','LLM',False,'0'*64))
        pop_sql = """INSERT INTO oneshot.menu_popularity(id,menu_id,source,search_terms,region,period_start,period_end,
                        raw_ratio,anchor_keyword,raw_data,score,status,normalization_version,collected_at)
                     VALUES(%s,'v4-test-dish','NAVER_DATALAB','["감자요리"]','KR','2026-11-01','2026-11-30',
                            %s,%s,%s::jsonb,%s,%s,'test',now())"""
        for values in [('bad-1',1,'감자','{}',50,'MEASURED'),('bad-2',None,None,'{}',50,'UNMEASURED'),
                       ('bad-3',1,None,'{"ratio":1}',50,'MEASURED'),('bad-4',1,'감자','{"ratio":1}',101,'MEASURED')]:
            with pytest.raises(psycopg.IntegrityError):
                with c.transaction():c.execute(pop_sql, values)
        c.execute(pop_sql,('v4-test-pop',1,'감자','{"ratio":1}',50,'MEASURED'))
        with pytest.raises(psycopg.errors.UniqueViolation):
            with c.transaction():c.execute(pop_sql,('duplicate-pop',1,'감자','{"ratio":1}',50,'MEASURED'))
        assert c.execute("SELECT row_to_json(r) FROM oneshot.recipes r WHERE recipe_id='v4-test-recipe'").fetchone()[0] == before
    command.downgrade(cfg, '0002_d4_catalog')
    with psycopg.connect(native) as c:
        assert c.execute("SELECT to_regclass('oneshot.recipe_ingredient_roles'),to_regclass('oneshot.menu_popularity')").fetchone() == (None,None)
        assert c.execute("SELECT row_to_json(r) FROM oneshot.recipes r WHERE recipe_id='v4-test-recipe'").fetchone()[0] == before
    command.upgrade(cfg, 'head')
