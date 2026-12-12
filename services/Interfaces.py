from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any,List,Optional
from collections import defaultdict

class SigletonMeta(type):

    _instances = {}

    def __call__(cls, *args, **kwargs):
        """
        Possible changes to the value of the `__init__` argument do not affect
        the returned instance.
        """
        if cls not in cls._instances:
            instance = super().__call__(*args, **kwargs)
            cls._instances[cls] = instance
        return cls._instances[cls]

class Publisher(ABC):
    def __init__(self)->None:
        self.subscribers=defaultdict(list)

    def subscribe(self,subscriber:Subscriber,subscriber_type:str)->None:
        pass

    def unsubscribe(self,subscriber:Subscriber,subscriber_type:str)->None:
        pass
              
    def notify(self,event_type:str,event_data:dict)->None:
        pass


class Subscriber(ABC):
    def update(self,event:str,event_data:dict)->None:
        pass

class CrystalText():
    def __init__(self,hint_text,hint_id):
        self.text=hint_text
        self.id=hint_id

    def get_id(self):
        return self.id

    def get_text(self):
        return self.text