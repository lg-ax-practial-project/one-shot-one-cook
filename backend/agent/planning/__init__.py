"""Lazy graph entrypoint so quantity and validation modules stay independently importable."""


def run_planning(request, *, data_mode="live", repository=None, capacities=None, appliance_provider=None, runtime=None):
    from .graph import run_planning as execute
    return execute(request, data_mode=data_mode, repository=repository,
                   capacities=capacities, appliance_provider=appliance_provider, runtime=runtime)

__all__ = ["run_planning"]
