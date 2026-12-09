from typing import Literal

from pydantic import Field, JsonValue, model_validator
from app.schemas.ingredient_recognition import Model


class RecommendationRequest(Model):
    intent: Literal['RECOMMEND','DISH','OUT_OF_SCOPE','GENERAL'] = 'RECOMMEND'
    confirmed_ingredients: list[str] = Field(default_factory=list,max_length=60)
    selection_mode: Literal['MAIN_SELECTED','ALL_AVAILABLE'] | None = None
    main_ingredients: list[str] = Field(default_factory=list,max_length=60)
    hard_constraints: dict[str,JsonValue] = Field(default_factory=dict)
    preferences: dict[str,JsonValue] = Field(default_factory=dict)
    inferred_conditions: dict[str,JsonValue] = Field(default_factory=dict)
    semantic_query: str | None = Field(default=None,max_length=500)
    dish_name: str | None = Field(default=None,max_length=100)
    page_size: Literal[5] = 5

    @model_validator(mode='after')
    def valid_conditions(self):
        from agent.recommendation.normalization import ingredient_key
        for name in self.confirmed_ingredients+self.main_ingredients:
            if not name.strip() or len(name)>60:
                raise ValueError('Invalid ingredient name')
        if not {ingredient_key(n) for n in self.main_ingredients}.issubset({ingredient_key(n) for n in self.confirmed_ingredients}):
            raise ValueError('Main ingredients must be confirmed')
        if self.selection_mode=='MAIN_SELECTED' and not self.main_ingredients:
            raise ValueError('Main selection required')
        if self.selection_mode=='ALL_AVAILABLE' and self.main_ingredients:
            raise ValueError('All-available mode cannot carry selected mains')
        for key in ['excluded_ingredients','required_ingredients','allergens']:
            value=self.hard_constraints.get(key,[])
            if not isinstance(value,list) or len(value)>60 or any(not isinstance(n,str) or not n.strip() or len(n)>60 for n in value):
                raise ValueError('Ingredient constraints must be a bounded name list')
        # A preference the deterministic rules recognise (no-spicy restriction, known taste terms) is applied by
        # them; any other preference needs semantic retrieval, because silently dropping it would be a false success.
        from agent.recommendation.constraints import spicy_restricted
        from agent.recommendation.engine import preference_terms
        unexplained={k:v for k,v in self.preferences.items()
                     if not (k=='spicy' and spicy_restricted({'preferences':{k:v}})) and not preference_terms({'preferences':{k:v}})}
        if unexplained and not self.semantic_query:
            self.semantic_query='; '.join(f'{k}: {v}' for k,v in unexplained.items())[:500]
        return self
