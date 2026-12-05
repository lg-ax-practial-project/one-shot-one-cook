import os
from pydantic import ValidationError
from .clock import server_now
from .schemas import StartInput,EventInput
from .validator import CookingContractError,TEST_ENVS


def invoke(data,*,event=False,clock=None,allow_test_fixture=False,trusted_appliance_event=False,
           image_resolver=None,vision_provider=None,trusted_check_result=False):
    engine=os.getenv('COOKING_ENGINE','graph').strip().lower()
    if engine not in {'mock','graph'}:raise CookingContractError('COOKING_ENGINE_NOT_IMPLEMENTED')
    if engine=='mock' and os.getenv('APP_ENV','local') not in TEST_ENVS:raise CookingContractError('COOKING_MOCK_NOT_ALLOWED')
    try:
        request=(EventInput if event else StartInput).model_validate(data)
        now=server_now(clock)
    except (ValidationError,ValueError,TypeError):raise CookingContractError('INVALID_COOKING_INPUT') from None
    if engine=='graph':
        from .graph import execute
    else:
        from .mock import execute
    try:
        from .check_flow import CheckServices
        services=CheckServices(resolver=image_resolver,provider=vision_provider,trusted_check_result=trusted_check_result)
        return execute(request,now,allow_test_fixture=allow_test_fixture,trusted_appliance_event=trusted_appliance_event,
                       services=services).model_dump(mode='json')
    except CookingContractError:raise
    except Exception:raise CookingContractError('COOKING_ENGINE_ERROR') from None
