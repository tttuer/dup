from pydantic import BaseModel
from domain.file import Company


class GroupResponse(BaseModel):
    id: str
    name: str
    company: Company
    auth_users: list[str] = []
    parent_id: str | None = None
    has_parent: bool = False
    can_manage: bool = False
    can_create_child: bool = False
    can_move_to_root: bool = False
    has_unread_changes: bool = False
    
    @classmethod
    def from_document(
        cls, doc, *, parent_id=None, can_manage=False, has_unread_changes=False
    ) -> "GroupResponse":
        return cls(
            id=doc.id,
            name=doc.name,
            company=doc.company,
            auth_users=doc.auth_users,
            parent_id=parent_id,
            has_parent=doc.parent_id is not None,
            can_manage=can_manage,
            can_create_child=can_manage,
            can_move_to_root=can_manage,
            has_unread_changes=has_unread_changes,
        )
