from datetime import datetime
from typing import Optional
from beanie import Document
from pydantic import Field
from pymongo import IndexModel

from domain.file import Company


class Group(Document):
    id: str = Field(alias="_id")
    name: str
    company: Company
    auth_users: list[str] = Field(default_factory=list)
    parent_id: str | None = None
    last_file_changed_at: Optional[datetime] = None

    class Settings:
        indexes = [IndexModel([("parent_id", 1), ("company", 1), ("name", 1)])]
