"""One comparison policy; no Graph or provider imports. Original names stay intact."""
import json
from pathlib import Path
import re
import unicodedata

POLICY = json.loads(Path(__file__).with_name('name_policy.json').read_text(encoding='utf-8'))


def compact(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value)).casefold()


def ingredient_key(value):
    key = compact(value)
    key = POLICY['ingredient_aliases'].get(key, key)
    for prefix in POLICY.get('prep_prefixes', []):
        if key.startswith(prefix) and len(key) > len(prefix):
            stripped = key[len(prefix):]
            key = POLICY['ingredient_aliases'].get(stripped, stripped)
            break
    return compact(key)


def title_targets(query):
    key = compact(query)
    return POLICY['menu_aliases'].get(key, []) + POLICY['query_defaults'].get(key, [])
