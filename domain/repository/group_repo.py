from abc import ABCMeta, abstractmethod
from datetime import datetime
from typing import List, Any

from domain.file import Company
from domain.group import Group as GroupVo
from infra.db_models.group import Group


class IGroupRepository(metaclass=ABCMeta):
    @abstractmethod
    async def save(self, group: GroupVo, session=None):
        raise NotImplementedError

    @abstractmethod
    async def find_by_id(self, id: str, session=None) -> Group:
        raise NotImplementedError

    @abstractmethod
    async def find(self, *filters: Any, session=None) -> List[Group]:
        raise NotImplementedError

    @abstractmethod
    async def change_tree(self, company: Company, operation):
        raise NotImplementedError

    @abstractmethod
    async def find_one(self, filters: dict, session):
        raise NotImplementedError

    @abstractmethod
    async def delete(self, id: str, session=None):
        raise NotImplementedError

    @abstractmethod
    async def update(self, group: GroupVo) -> Group:
        raise NotImplementedError

    @abstractmethod
    async def touch_file_activity(self, group_id: str, changed_at: datetime) -> None:
        raise NotImplementedError
