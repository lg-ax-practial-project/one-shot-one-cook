"""Read-only catalog access using the existing connection, embedding and threshold."""
import json
import math
from psycopg import sql
from agent.planning.repository import LiveRecipeRepository, curated_projection
from .errors import RecognitionPermanentError
from .runtime import safe_external_call, cache_key
from .schemas import MenuCandidate, normalize_name
from .quality import compact, ingredient_key, ingredient_order, ingredient_score, title_order, title_targets


class CatalogRepository(LiveRecipeRepository):
    def __init__(self, *args, embedding_function=None, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            from app.services import catalog_embedding
            from app.repositories.catalog import PILOT_MAX_COSINE_DISTANCE
        except RuntimeError:
            raise RecognitionPermanentError('CONFIGURATION_ERROR') from None
        self.embedding_function = embedding_function or catalog_embedding.query_vector
        self.embedding_model = catalog_embedding.MODEL
        self.dimensions = catalog_embedding.DIMENSIONS
        self.max_distance = PILOT_MAX_COSINE_DISTANCE

    def _rows(self, condition, values):
        with self.connection_factory() as conn:
            return conn.execute(sql.SQL("""SELECT r.recipe_id,r.dish_id,r.version,r.title,r.verification,r.ingredients
                FROM oneshot.recipes r JOIN oneshot.dishes d ON d.dish_id=r.dish_id
                WHERE r.verification IN ('imported','verified') AND ({}) ORDER BY r.recipe_id LIMIT 20""").format(condition), values).fetchall()

    def by_id(self, identifier):
        return self._rows(sql.SQL("r.recipe_id=%s OR d.dish_id=%s"), (identifier, identifier))

    def by_title(self, text, *, exact=True):
        # Rank before limiting: ID order used to cut MF-8 off the curry results.
        query = compact(text)
        with self.connection_factory() as conn:
            rows = conn.execute("""SELECT r.recipe_id,r.dish_id,r.version,r.title,r.verification,r.ingredients
                FROM oneshot.recipes r JOIN oneshot.dishes d ON d.dish_id=r.dish_id
                WHERE r.verification IN ('imported','verified') AND
                ((%(exact)s AND (regexp_replace(lower(r.title),'[[:space:]]','','g')=%(q)s
                                  OR regexp_replace(lower(d.name),'[[:space:]]','','g')=%(q)s))
                 OR (NOT %(exact)s AND (strpos(regexp_replace(lower(r.title),'[[:space:]]','','g'),%(q)s)>0
                                       OR strpos(regexp_replace(lower(d.name),'[[:space:]]','','g'),%(q)s)>0)))
                ORDER BY CASE WHEN regexp_replace(lower(r.title),'[[:space:]]','','g')=%(q)s THEN 0
                              WHEN starts_with(regexp_replace(lower(r.title),'[[:space:]]','','g'),%(q)s) THEN 1 ELSE 2 END,
                         length(r.title),r.recipe_id LIMIT 80""", {'q': query, 'exact': exact}).fetchall()
        return rows

    def search_titles(self, text):
        rows = self.by_title(text, exact=False)
        for target in title_targets(text):
            rows += self.by_title(target, exact=True)
        unique = {row['recipe_id']: row for row in rows}
        for row in unique.values():
            row['_retrieval_method'] = 'exact_title' if compact(row['title']) == compact(text) else 'title'
            row['_title_order'] = title_order(row, text)
        return sorted(unique.values(), key=lambda row: row['_title_order'])

    def menu_titles(self):
        """Titles and dish names of every searchable recipe, read once per repository (U-06 spelling check)."""
        if getattr(self, '_menu_titles', None) is None:
            with self.connection_factory() as conn:
                rows = conn.execute("""SELECT DISTINCT r.title AS name FROM oneshot.recipes r
                    WHERE r.verification IN ('imported','verified')
                    UNION SELECT DISTINCT d.name FROM oneshot.recipes r JOIN oneshot.dishes d ON d.dish_id=r.dish_id
                    WHERE r.verification IN ('imported','verified')""").fetchall()
            self._menu_titles = sorted({row['name'] for row in rows if isinstance(row.get('name'), str) and row['name'].strip()})
        return self._menu_titles

    def ingredient_keys(self):
        """Ingredient keys of every searchable recipe (same normalization as recommendation), read once per
        repository. Tells a bare ingredient word from a menu name; nothing is inferred or stored."""
        if getattr(self, '_ingredient_keys', None) is None:
            with self.connection_factory() as conn:
                rows = conn.execute("""SELECT DISTINCT i->>'name' AS name FROM oneshot.recipes r,
                    jsonb_array_elements(CASE WHEN jsonb_typeof(r.ingredients)='array' THEN r.ingredients ELSE '[]'::jsonb END) i
                    WHERE r.verification IN ('imported','verified')""").fetchall()
            self._ingredient_keys = {ingredient_key(row['name']) for row in rows if isinstance(row.get('name'), str) and row['name'].strip()}
        return self._ingredient_keys

    def ingredient_search(self, ingredients):
        # Existing catalog is small (1,675 rows); compare aliases in Python so
        # both sides use exactly one policy without changing the DB schema.
        with self.connection_factory() as conn:
            rows = conn.execute("""SELECT r.recipe_id,r.dish_id,r.version,r.title,r.verification,r.ingredients
                FROM oneshot.recipes r JOIN oneshot.dishes d ON d.dish_id=r.dish_id
                WHERE r.verification IN ('imported','verified') ORDER BY r.recipe_id""").fetchall()
        return sorted([row for row in rows if ingredient_score(row, ingredients)[1]],
                      key=lambda row: ingredient_order(row, ingredients))

    def recommendation_data(self, request, runtime):
        """Read-only source acquisition; ranking belongs exclusively to the Graph's pure engine."""
        with self.connection_factory() as conn:
            rows=conn.execute("""SELECT r.recipe_id,r.dish_id,r.version,r.base_servings,r.title,r.verification,r.ingredients,
                                 r.steps,r.source FROM oneshot.recipes r JOIN oneshot.dishes d USING(dish_id)
                                 WHERE r.verification IN ('imported','verified') AND jsonb_array_length(r.steps)>0
                                 ORDER BY r.recipe_id""").fetchall()
            tables=conn.execute("SELECT to_regclass('oneshot.recipe_ingredient_roles') AS roles,to_regclass('oneshot.menu_popularity') AS popularity").fetchone()
            labels=conn.execute('SELECT * FROM oneshot.recipe_ingredient_roles').fetchall() if tables['roles'] else []
            popularity=conn.execute('SELECT * FROM oneshot.menu_popularity').fetchall() if tables['popularity'] and request.get('popularity_enabled') else []
        if request.get('semantic_query'):
            # Reuse the bounded, model/dimension-validated existing vector lookup.
            from agent.recommendation.engine import POLICY as RECOMMENDATION_POLICY
            semantic=self.vector_search(request['semantic_query'],runtime,limit=RECOMMENDATION_POLICY['semantic_candidate_limit'])
            distances={r['recipe_id']:r['cosine_distance'] for r in semantic}
            # Unretrieved recipes stay as source rows without a distance; the engine admits them
            # only on explicit taste-keyword evidence.
            rows=[{**r,'cosine_distance':distances[r['recipe_id']]} if r['recipe_id'] in distances else r for r in rows]
        return {'recipes':rows,'labels':labels,'popularity':popularity,
                'data_status':{'candidate_recipe_count':len(rows),'roles':'AVAILABLE' if tables['roles'] else 'TABLE_NOT_APPLIED',
                               'popularity':'AVAILABLE' if tables['popularity'] else 'TABLE_NOT_APPLIED'}}

    def metadata(self):
        with self.connection_factory() as conn:
            extension = conn.execute("SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector'").fetchone()
            if not extension:
                raise RecognitionPermanentError("EMBEDDING_INCOMPATIBLE")
            rows = conn.execute(sql.SQL("SELECT model,{schema}.vector_dims(embedding) AS dimensions,count(*) AS n FROM oneshot.catalog_embedding_pilot WHERE entity_type='dish' GROUP BY 1,2").format(schema=sql.Identifier(extension['nspname']))).fetchall()
        if not rows or any(x['model'] != self.embedding_model or x['dimensions'] != self.dimensions for x in rows):
            raise RecognitionPermanentError("EMBEDDING_INCOMPATIBLE")
        return extension['nspname']

    def vector_search(self, query, runtime, limit=3):
        schema = self.metadata()
        def embed(timeout):
            # Existing service: 8-second HTTP timeout, no automatic retry.
            try:
                encoded = self.embedding_function(query)
                vector = json.loads(encoded)
                if len(vector) != self.dimensions or not all(isinstance(x, (int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in vector):
                    raise ValueError("invalid vector")
                return encoded
            except RecognitionPermanentError:
                raise
            except Exception:
                raise RecognitionPermanentError("EMBEDDING_UNAVAILABLE") from None
        vector = safe_external_call(runtime, 'embedding', cache_key(query, self.embedding_model, self.dimensions), embed)
        # Backend endpoint lacks version/distance. Extend the same SQL operator
        # and threshold rather than calling our own API over HTTP.
        with self.connection_factory() as conn:
            return conn.execute(sql.SQL("""SELECT r.recipe_id,r.dish_id,r.version,r.title,r.verification,r.ingredients,
                e.embedding OPERATOR({schema}.<=>) %(vector)s::{schema}.vector AS cosine_distance
                FROM oneshot.catalog_embedding_pilot e JOIN oneshot.dishes d ON d.dish_id=e.entity_id
                JOIN oneshot.recipes r ON r.dish_id=d.dish_id
                WHERE e.entity_type='dish' AND e.model=%(model)s AND r.verification IN ('imported','verified')
                AND e.embedding OPERATOR({schema}.<=>) %(vector)s::{schema}.vector <= %(threshold)s
                ORDER BY cosine_distance,r.recipe_id LIMIT %(limit)s""").format(schema=sql.Identifier(schema)),
                {'vector':vector,'model':self.embedding_model,'threshold':self.max_distance,'limit':int(limit)}).fetchall()


def review_status(repository, original):
    curated = repository.get_curated(original['recipe_id'])
    if not curated:
        return 'UNREVIEWED' if original.get('verification') in {'imported','verified','fixture','retired'} else 'UNKNOWN'
    try:
        parsed = curated_projection(curated)
        source = parsed.source
        if parsed.recipe_id != original['recipe_id'] or parsed.recipe_version != original.get('version'):
            return 'UNREVIEWED'
        if source.kind == 'fixture' or not parsed.verification.get('verified') or not all([source.reference,source.checked_on,source.checked_by]):
            return 'UNREVIEWED'
        if source.kind == 'db' and (original.get('verification') != 'verified' or source.version != parsed.recipe_version or source.recipe_id != parsed.recipe_id):
            return 'UNREVIEWED'
        return 'REVIEWED' if source.kind in {'db','team_curated','manufacturer'} else 'UNREVIEWED'
    except (ValueError,TypeError,KeyError):
        return 'UNKNOWN'


def validate_candidates(repository, rows, method, ingredients):
    have = {ingredient_key(x) for x in ingredients}
    result, seen = [], set()
    if ingredients:
        rows = sorted(rows, key=lambda row: ingredient_order(row, ingredients))
    elif any('_title_order' in row for row in rows):
        rows = sorted(rows, key=lambda row: row.get('_title_order', (9,)))
    for row in rows:
        rid = row.get('recipe_id')
        if not rid or rid in seen:
            continue
        original = repository.get_original(rid)
        if not original or original.get('recipe_id') != rid or original.get('version') != row.get('version') or original.get('dish_id') != row.get('dish_id'):
            continue
        distance = row.get('cosine_distance')
        row_method = row.get('_retrieval_method', method)
        if row_method == 'vector' and (distance is None or not math.isfinite(float(distance)) or not 0 <= float(distance) <= repository.max_distance):
            continue
        _, matched, missing, _ = ingredient_score(original, ingredients)
        if have and not matched:
            continue
        seen.add(rid)
        result.append(MenuCandidate(dish_id=row['dish_id'],recipe_id=rid,recipe_version=row['version'],
            menu_name=original.get('title') or row['title'], matched_ingredients=matched,
            additional_ingredients=missing,
            retrieval_method=row_method,cosine_distance=float(distance) if row_method=='vector' else None,
            review_status=review_status(repository,original)))
        if len(result) == 3:
            break
    return result[:3]
