import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

from application.group_service import GroupService
from common.exceptions import ConflictError, PermissionError
from domain.file import Company


class Folder(SimpleNamespace):
    async def set(self, changes, session):
        vars(self).update(changes)


class FolderRepository:
    def __init__(self):
        self.folders = {}
        self.lock = asyncio.Lock()

    async def change_tree(self, company, operation):
        async with self.lock:
            return await operation(self)

    async def save(self, group, session):
        folder = Folder(**vars(group))
        self.folders[folder.id] = folder
        return folder

    async def find_by_id(self, id, session=None):
        return self.folders[id]

    async def find_one(self, filters, session):
        def matches(folder, key, value):
            field = getattr(folder, "id" if key == "_id" else key)
            if key == "auth_users":
                return value in field
            if isinstance(value, dict):
                return field != value["$ne"]
            return field == value

        return next(
            (folder for folder in self.folders.values()
             if all(matches(folder, key, value) for key, value in filters.items())),
            None,
        )


class GroupFoldersTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.repo = FolderRepository()
        self.service = GroupService(self.repo, None, None, None)

    async def create(self, name, parent_id=None, user="owner"):
        return await self.service.save(name, Company.BAEKSUNG, user, [], parent_id)

    async def change(self, folder, **changes):
        return await self.service.update(folder.id, "owner", [], changes)

    async def test_same_name_in_different_branches_and_move_preserves_descendants(self):
        accounting = await self.create(" Accounting ")
        hr = await self.create("HR")
        year = await self.create("2026", accounting.id)
        audit = await self.create("Audit", year.id)
        await self.create("2026", hr.id)
        with self.assertRaises(ConflictError):
            await self.change(year, parent_id=hr.id)
        with self.assertRaises(ConflictError):
            await self.change(accounting, parent_id=audit.id)
        await self.change(accounting, name=" Finance ", parent_id=hr.id)
        updated = await self.service.find_by_id(accounting.id, "owner", [])
        self.assertEqual((updated.name, updated.parent_id), ("Finance", hr.id))
        self.assertEqual(self.repo.folders[audit.id].parent_id, year.id)
        self.assertEqual(self.repo.folders[year.id].parent_id, accounting.id)

    async def test_hidden_parent_cannot_be_selected_or_deleted(self):
        parent = await self.create("Private", user="other")
        child = await self.create("Public")
        with self.assertRaises(PermissionError):
            await self.change(child, parent_id=parent.id)
        self.repo.folders[child.id].parent_id = parent.id
        visible = await self.service.find_by_id(child.id, "owner", [])
        self.assertIsNone(visible.parent_id)
        self.assertTrue(visible.has_parent)
        with self.assertRaises(ConflictError):
            await self.service.delete(parent.id, "other", [])

    async def test_opposite_moves_cannot_form_a_cycle(self):
        first = await self.create("First")
        second = await self.create("Second")
        results = await asyncio.gather(
            self.change(first, parent_id=second.id),
            self.change(second, parent_id=first.id),
            return_exceptions=True,
        )
        self.assertEqual(sum(isinstance(result, ConflictError) for result in results), 1)
        self.assertEqual(
            sum(folder.parent_id is not None for folder in self.repo.folders.values()), 1
        )
