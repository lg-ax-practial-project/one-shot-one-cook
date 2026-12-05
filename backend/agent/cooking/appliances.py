"""Future Backend adapter boundaries. The Agent never calls these transports."""
from typing import Protocol
from .schemas import Command


class SettingsTransport(Protocol):
    def send(self,command:Command)->dict: ...


class ApplianceStatusReader(Protocol):
    def get_status(self,appliance_id:str)->dict: ...
