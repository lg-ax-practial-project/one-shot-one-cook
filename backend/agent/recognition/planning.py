from copy import deepcopy
from pydantic import Field, model_validator
from agent.planning.schemas import PlanningRequest
from agent.planning.repository import LiveRecipeRepository, CatalogUnavailable
from .schemas import Model
from .errors import RecognitionPermanentError,RecognitionTemporaryError


class SelectedRecipe(Model):
    recipe_id: str = Field(min_length=1,max_length=120)
    recipe_version: int = Field(ge=1,strict=True)


class SelectedMenuInput(PlanningRequest):
    selected_recipes: list[SelectedRecipe] = Field(min_length=1,max_length=2)

    @model_validator(mode='after')
    def consistent_selection(self):
        if self.recipe_ids != [x.recipe_id for x in self.selected_recipes]:
            raise ValueError('selected recipes and request IDs disagree')
        return self


class PinnedRepository:
    def __init__(self,repository,selected):
        self.data_mode=repository.data_mode
        self.originals={};self.curated={}
        for item in selected:
            original=repository.get_original(item.recipe_id)
            if not original or original.get('recipe_id')!=item.recipe_id or original.get('version',original.get('recipe_version'))!=item.recipe_version:
                raise RecognitionPermanentError('RECIPE_VERSION_CHANGED')
            curated=repository.get_curated(item.recipe_id)
            if curated is not None and (curated.get('recipe_id')!=item.recipe_id or curated.get('recipe_version')!=item.recipe_version):
                raise RecognitionPermanentError('RECIPE_VERSION_CHANGED')
            self.originals[item.recipe_id]=deepcopy(original)
            self.curated[item.recipe_id]=deepcopy(curated)

    def get_original(self,rid):return deepcopy(self.originals.get(rid))
    def get_curated(self,rid):return deepcopy(self.curated.get(rid))


def plan_selected_menu(data,*,repository=None,**planning_options):
    from agent.entrypoints import run_plan_detailed
    try:
        request=SelectedMenuInput.model_validate(data)
    except (ValueError,TypeError):
        raise RecognitionPermanentError('INVALID_INPUT') from None
    repository=repository or LiveRecipeRepository()
    try:
        pinned=PinnedRepository(repository,request.selected_recipes)
    except CatalogUnavailable:
        raise RecognitionTemporaryError('CATALOG_UNAVAILABLE') from None
    payload=request.model_dump(exclude={'selected_recipes'})
    return run_plan_detailed(payload,repository=pinned,**planning_options)
