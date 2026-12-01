from dataclasses import asdict
from datetime import datetime
from typing import Any

from pymongo.errors import DuplicateKeyError

from domain.group import Group as GroupVo
from common.exceptions import NotFoundError
from domain.repository.group_repo import IGroupRepository
from infra.db_models.group import Group
from infra.repository.base_repo import BaseRepository


class GroupRepository(BaseRepository[Group], IGroupRepository):
    def __init__(self):
        super().__init__(Group)
    async def save(self, group: GroupVo, session=None):
        new_group = Group(
            id=group.id,
            name=group.name,
            company=group.company,
            parent_id=group.parent_id,
            auth_users=group.auth_users or [],
        )

        saved_group = await new_group.insert(session=session)

        return saved_group

    async def find_by_id(self, id: str, session=None) -> Group:
        group = await Group.get(id, session=session)
        if not group:
            raise NotFoundError("Group not found")
        return group

    async def find(self, *filters: Any, session=None) -> list[Group]:
        groups = await Group.find(*filters, session=session).to_list()

        if not groups:
            return []

        return groups

    async def change_tree(self, company, operation):
        locks = Group.get_motor_collection().database.group_tree_locks
        key = {"_id": company.value}
        try:
            await locks.update_one(key, {"$setOnInsert": {"version": 0}}, upsert=True)
        except DuplicateKeyError:
            pass  # Another request created the company lock.

        async def change(session):
            # A shared write makes competing transactions retry with fresh data.
            await locks.update_one(key, {"$inc": {"version": 1}}, session=session)
            return await operation(session)

        async with await locks.database.client.start_session() as session:
            return await session.with_transaction(change)

    async def find_one(self, filters: dict, session):
        return await Group.find_one(filters, session=session)

    async def delete(self, id: str, session=None):
        group = await Group.get(id, session=session)
        if not group:
            raise NotFoundError("Group not found")
        await group.delete(session=session)

    async def update(self, update_group: GroupVo):
        db_group = await Group.get(update_group.id)
        if not db_group:
            raise NotFoundError("Group not found")

        update_data = asdict(update_group)
        update_data.pop("id", None)

        changes = {field: value for field, value in update_data.items() if value is not None}
        if changes:
            await db_group.set(changes)
        return db_group

    async def touch_file_activity(self, group_id: str, changed_at: datetime) -> None:
        await Group.find_one({"_id": group_id}).update(
            {"$max": {"last_file_changed_at": changed_at}}
        )
