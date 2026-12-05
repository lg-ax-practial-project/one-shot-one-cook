"""Read-only catalog access using the existing connection, embedding and threshold."""
import json
import math
from psycopg import sql
from agent.planning.repository import LiveRecipeRepository, curated_projection
from .errors import RecognitionPermanentError
from .runtime import safe_external_call, cache_key
from .schemas import MenuCandidate, normalize_name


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
        condition = sql.SQL("lower(r.title)=lower(%s) OR lower(d.name)=lower(%s)") if exact else sql.SQL(
            "strpos(lower(r.title),lower(%s))>0 OR strpos(lower(d.name),lower(%s))>0")
        return self._rows(condition, (text, text))

    def metadata(self):
        with self.connection_factory() as conn:
            extension = conn.execute("SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector'").fetchone()
            if not extension:
                raise RecognitionPermanentError("EMBEDDING_INCOMPATIBLE")
            rows = conn.execute(sql.SQL("SELECT model,{schema}.vector_dims(embedding) AS dimensions,count(*) AS n FROM oneshot.catalog_embedding_pilot WHERE entity_type='dish' GROUP BY 1,2").format(schema=sql.Identifier(extension['nspname']))).fetchall()
        if not rows or any(x['model'] != self.embedding_model or x['dimensions'] != self.dimensions for x in rows):
            raise RecognitionPermanentError("EMBEDDING_INCOMPATIBLE")
        return extension['nspname']

    def vector_search(self, query, runtime):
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
                ORDER BY cosine_distance,r.recipe_id LIMIT 3""").format(schema=sql.Identifier(schema)),
                {'vector':vector,'model':self.embedding_model,'threshold':self.max_distance}).fetchall()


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
    have = {normalize_name(x).casefold() for x in ingredients}
    result, seen = [], set()
    for row in rows:
        rid = row.get('recipe_id')
        if not rid or rid in seen:
            continue
        original = repository.get_original(rid)
        if not original or original.get('recipe_id') != rid or original.get('version') != row.get('version') or original.get('dish_id') != row.get('dish_id'):
            continue
        distance = row.get('cosine_distance')
        if method == 'vector' and (distance is None or not math.isfinite(float(distance)) or not 0 <= float(distance) <= repository.max_distance):
            continue
        names = list(dict.fromkeys(normalize_name(x['name']) for x in original.get('ingredients',[]) if isinstance(x,dict) and isinstance(x.get('name'),str) and x['name'].strip()))
        matched = [n for n in names if n.casefold() in have]
        if have and not matched:
            continue
        seen.add(rid)
        result.append(MenuCandidate(dish_id=row['dish_id'],recipe_id=rid,recipe_version=row['version'],
            menu_name=original.get('title') or row['title'], matched_ingredients=matched,
            additional_ingredients=[n for n in names if n.casefold() not in have],
            retrieval_method=method,cosine_distance=float(distance) if method=='vector' else None,
            review_status=review_status(repository,original)))
    result.sort(key=lambda x: (-len(x.matched_ingredients), x.cosine_distance if x.cosine_distance is not None else 0,
                               x.review_status != 'REVIEWED',x.recipe_id))
    return result[:3]
