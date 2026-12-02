from dependency_injector.wiring import inject

from application.base_service import BaseService
from common.auth import Role
from domain.folder_read_state import FolderReadState
from domain.group import Group
from domain.file import Company
from domain.repository.folder_read_state_repo import IFolderReadStateRepository
from domain.repository.file_repo import IFileRepository
from domain.repository.group_repo import IGroupRepository
from domain.repository.user_repo import IUserRepository
from domain.responses.group_response import GroupResponse
from ulid import ULID
from infra.db_models.group import Group as GroupDocument
from beanie.operators import And, In
from common.exceptions import ConflictError, PermissionError, ValidationError
from utils.time import get_utc_now_naive


class GroupService(BaseService[Group]):
    @inject
    def __init__(
        self,
        group_repo: IGroupRepository,
        file_repo: IFileRepository,
        folder_read_state_repo: IFolderReadStateRepository,
        user_repo: IUserRepository,
    ):
        super().__init__(user_repo)
        self.group_repo = group_repo
        self.file_repo = file_repo
        self.folder_read_state_repo = folder_read_state_repo
        self.ulid = ULID()

    async def save(
        self, name: str, company: Company, user_id: str, roles: list[Role],
        parent_id: str | None = None,
    ):
        name = self._clean_name(name)

        async def create(session):
            if parent_id is not None:
                await self._validate_destination(company, parent_id, user_id, roles, session)
            await self._check_name(company, parent_id, name, session)
            group = Group(
                id=self.ulid.generate(),
                name=name,
                company=company,
                parent_id=parent_id,
                auth_users=[user_id] if Role.ADMIN not in roles else [],
            )
            saved = await self.group_repo.save(group, session=session)
            return GroupResponse.from_document(saved, parent_id=parent_id, can_manage=True)

        return await self.group_repo.change_tree(company, create)

    async def find_by_id(self, id: str, user_id: str, roles: list[Role]):
        group = await self.group_repo.find_by_id(id)
        await self._validate_group_permission(group, user_id, roles)
        return await self._folder_response(group, user_id, roles)

    async def _folder_response(self, group, user_id, roles, session=None):
        parent_id = group.parent_id
        if parent_id is not None and Role.ADMIN not in roles:
            parent = await self.group_repo.find_one(
                {"_id": parent_id, "company": group.company, "auth_users": user_id}, session
            )
            if parent is None:
                parent_id = None
        return GroupResponse.from_document(group, parent_id=parent_id, can_manage=True)

    async def find(self, company: Company, id: str, roles: list[Role]):
        filters = []
        if Role.ADMIN not in roles:
            filters.append(In(GroupDocument.auth_users, [id]))

        filters.append(GroupDocument.company == company)

        group_docs = await self.group_repo.find(And(*filters))
        read_states = await self.folder_read_state_repo.find_by_user_and_group_ids(
            id,
            [group.id for group in group_docs],
        )
        last_seen_by_group_id = {
            state.group_id: state.last_seen_at for state in read_states
        }

        visible_ids = {group.id for group in group_docs}
        return [
            GroupResponse.from_document(
                group,
                parent_id=group.parent_id if group.parent_id in visible_ids else None,
                can_manage=True,
                has_unread_changes=self._has_unread_changes(
                    group.last_file_changed_at,
                    last_seen_by_group_id.get(group.id),
                ),
            )
            for group in group_docs
        ]

    async def find_accessible_companies(self, user_id: str, roles: list[Role]) -> list[Company]:
        if Role.ADMIN in roles:
            return list(Company)

        group_docs = await self.group_repo.find(In(GroupDocument.auth_users, [user_id]))
        return list(dict.fromkeys(group.company for group in group_docs))

    async def mark_as_read(self, id: str, current_user_id: str, roles: list[Role]):
        group_doc = await self.group_repo.find_by_id(id)
        await self._validate_group_permission(group_doc, current_user_id, roles)

        await self.folder_read_state_repo.upsert(
            FolderReadState(
                id=self.ulid.generate(),
                user_id=current_user_id,
                group_id=id,
                last_seen_at=get_utc_now_naive(),
            )
        )

    async def delete(self, id: str, current_user_id: str, roles: list[Role]):
        group = await self.group_repo.find_by_id(id)
        await self._validate_group_permission(group, current_user_id, roles)

        async def delete(session):
            current = await self.group_repo.find_by_id(id, session=session)
            await self._validate_group_permission(current, current_user_id, roles)
            if await self.group_repo.find_one({"parent_id": id}, session):
                raise ConflictError("하위 폴더가 있는 폴더는 삭제할 수 없습니다.")
            await self.file_repo.delete_by_group_id(id, session=session)
            await self.folder_read_state_repo.delete_by_group_id(id, session=session)
            await self.group_repo.delete(id, session=session)

        await self.group_repo.change_tree(group.company, delete)

    async def update(self, id: str, user_id: str, roles: list[Role], changes: dict):
        group = await self.group_repo.find_by_id(id)
        await self._validate_group_permission(group, user_id, roles)
        if "name" in changes:
            changes = {**changes, "name": self._clean_name(changes["name"])}

        async def update(session):
            current = await self.group_repo.find_by_id(id, session=session)
            await self._validate_group_permission(current, user_id, roles)
            name = changes.get("name", current.name)
            parent_id = changes.get("parent_id", current.parent_id)
            if parent_id != current.parent_id and parent_id is not None:
                await self._validate_destination(
                    current.company, parent_id, user_id, roles, session, source_id=id
                )
            if name != current.name or parent_id != current.parent_id:
                await self._check_name(current.company, parent_id, name, session, exclude_id=id)
                await current.set(changes, session=session)
            return await self._folder_response(current, user_id, roles, session)

        return await self.group_repo.change_tree(group.company, update)

    @staticmethod
    def _clean_name(name):
        name = (name or "").strip()
        if not name:
            raise ValidationError("폴더 이름을 입력하세요.")
        return name

    async def _check_name(self, company, parent_id, name, session, exclude_id=None):
        filters = {"company": company, "parent_id": parent_id, "name": name}
        if exclude_id is not None:
            filters["_id"] = {"$ne": exclude_id}
        if await self.group_repo.find_one(filters, session):
            raise ConflictError("같은 위치에 동일한 이름의 폴더가 있습니다.")

    async def _validate_destination(self, company, parent_id, user_id, roles, session, source_id=None):
        parent = await self.group_repo.find_by_id(parent_id, session=session)
        if parent.company != company:
            raise ValidationError("같은 회사의 폴더만 선택할 수 있습니다.")
        await self._validate_group_permission(parent, user_id, roles)
        if source_id is None:
            return
        visited = {source_id}
        while True:
            if parent.id in visited:
                raise ConflictError("자기 자신이나 하위 폴더로 이동할 수 없습니다.")
            visited.add(parent.id)
            if parent.parent_id is None:
                return
            parent = await self.group_repo.find_by_id(parent.parent_id, session=session)

    async def _validate_group_permission(self, group_doc, user_id: str, roles: list[Role]):
        """Validate that user has permission to access the group."""
        if user_id not in group_doc.auth_users and Role.ADMIN not in roles:
            raise PermissionError("You do not have permission to access this group")

    @staticmethod
    def _has_unread_changes(last_file_changed_at, last_seen_at) -> bool:
        return bool(
            last_file_changed_at
            and (last_seen_at is None or last_file_changed_at > last_seen_at)
        )
    
    async def grant_with_permission_check(
        self, id: str, auth_users: list[str], current_user_id: str, current_user_roles: list[Role]
    ):
        group = await self.group_repo.find_by_id(id)
        await self._validate_group_permission(group, current_user_id, current_user_roles)

        async def grant(session):
            current = await self.group_repo.find_by_id(id, session=session)
            await self._validate_group_permission(current, current_user_id, current_user_roles)
            await current.set({"auth_users": auth_users}, session=session)
            return GroupResponse.from_document(current)

        return await self.group_repo.change_tree(group.company, grant)
