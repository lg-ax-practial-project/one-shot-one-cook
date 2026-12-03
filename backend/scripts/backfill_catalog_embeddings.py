import json
import math
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg
from psycopg import sql

MODEL = "text-embedding-3-large"
DIMENSIONS = 1536
key = os.getenv("OPENAI_API_KEY")
dsn = os.getenv("DATABASE_URL")
target = os.getenv("CATALOG_TARGET_DB")
if not key or not dsn or not target:
    sys.exit("Set OPENAI_API_KEY, DATABASE_URL and CATALOG_TARGET_DB.")
dsn = dsn.removeprefix("postgresql+psycopg://") if dsn.startswith("postgresql+psycopg://") else dsn
if "://" not in dsn:
    dsn = "postgresql://" + dsn


def connect():
    return psycopg.connect(dsn, connect_timeout=5, options="-c statement_timeout=10000")

def embed(texts):
    payload = json.dumps(dict(model=MODEL, dimensions=DIMENSIONS, input=texts)).encode()
    request = Request("https://api.openai.com/v1/embeddings", data=payload,
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=30) as response:
            data = json.load(response)
    except HTTPError as exc:
        sys.exit(f"OpenAI returned HTTP {exc.code}. No vectors from this call were saved.")
    except (URLError, TimeoutError):
        sys.exit("OpenAI connection failed. No vectors from this call were saved.")
    rows = sorted(data["data"], key=lambda item: item["index"])
    assert [r["index"] for r in rows] == list(range(len(texts)))
    vectors = [r["embedding"] for r in rows]
    assert all(len(v) == DIMENSIONS and all(math.isfinite(x) for x in v) for v in vectors)
    print("OpenAI input tokens:", data["usage"]["prompt_tokens"])
    return [json.dumps(v, separators=(",", ":")) for v in vectors]

try:
    with connect() as conn:
        if conn.execute("SELECT current_database()").fetchone()[0] != target:
            sys.exit("Connected database is different from CATALOG_TARGET_DB.")
        schema = conn.execute("SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE extname='vector'").fetchone()[0]
        recipes = conn.execute("""SELECT DISTINCT ON (dish_id) dish_id,title,ingredients
               FROM oneshot.recipes WHERE verification IN ('imported','verified')
               ORDER BY dish_id, (verification = 'verified') DESC, version DESC, recipe_id""").fetchall()
        appliances = conn.execute("SELECT model_code,display_name,appliance_type,capabilities FROM oneshot.appliance_specs ORDER BY model_code").fetchall()
        saved = {(kind, key): text for kind,key,text in conn.execute(
            "SELECT entity_type,entity_id,embedding_text FROM oneshot.catalog_embedding_pilot WHERE model=%s",(MODEL,))}
    documents = [("dish", dish, title, f"요리: {title}. 재료: " + ", ".join(
        i["name"] for i in ing if isinstance(i.get("name"), str))[:700])
        for dish, title, ing in recipes]
    documents += [("appliance", code, name, f"LG 가전: {name}. 모델명: {code}. 종류: {kind}. 사양: " + json.dumps(
        {k:caps[k] for k in ("capacity_l","modes_supported","mw_power_levels_w","oven_temp_c","burner_count") if k in caps},
        ensure_ascii=False)) for code,name,kind,caps in appliances]
    pending = [doc for doc in documents if saved.get(doc[:2]) != doc[3]]
    print(f"Pending: {len(pending)} / {len(documents)}", flush=True)
    put = sql.SQL("""INSERT INTO oneshot.catalog_embedding_pilot
        (entity_type,entity_id,label,embedding_text,model,embedding)
        VALUES (%s,%s,%s,%s,%s,%s::{})
        ON CONFLICT (entity_type,entity_id,model) DO UPDATE SET label=EXCLUDED.label,
        embedding_text=EXCLUDED.embedding_text,embedding=EXCLUDED.embedding,embedded_at=now()""").format(sql.Identifier(schema,"vector"))
    for offset in range(0,len(pending),64):
        batch=pending[offset:offset+64]
        vectors=embed([doc[3] for doc in batch])
        with connect() as conn, conn.cursor() as cur:
            cur.executemany(put,[(*doc,MODEL,v) for doc,v in zip(batch,vectors,strict=True)])
        print(f"Saved {offset+len(batch)}/{len(pending)}",flush=True)
    with connect() as conn:
        print(conn.execute("""SELECT entity_type,count(*)
             FROM oneshot.catalog_embedding_pilot WHERE model=%s GROUP BY entity_type ORDER BY entity_type""",(MODEL,)).fetchall())
except psycopg.Error as exc:
    sys.exit(f"Database operation failed ({type(exc).__name__}, SQLSTATE {exc.sqlstate}).")
