from dataclasses import dataclass, field
from typing import Optional

from pydantic import BaseModel, Field, field_validator


@dataclass
class User:
    username: str
    role: str = "user"
    created_at: float = 0.0
    id: Optional[int] = None
    task_count: Optional[int] = None
    last_login_at: Optional[float] = None
    xianyu_storage_state: Optional[str] = None  # 用户自有闲鱼号的 storage-state.json 路径；NULL=未绑定
    scan_tier: str = "normal"  # 扫描档位：eco（经济）/ normal（标准）/ fast（极速）


@dataclass
class Task:
    keyword: str
    owner_id: int = 0
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    exclude_words: list[str] = field(default_factory=list)
    enabled: bool = True
    max_age_days: Optional[int] = None  # 只匹配最近 N 天上架的商品
    created_at: float = 0.0
    updated_at: float = 0.0
    owner_username: Optional[str] = None
    id: Optional[int] = None


@dataclass
class Item:
    id: str
    title: str
    price: int
    url: str
    image: Optional[str] = None
    published_at: Optional[float] = None  # 上架时间（秒级 timestamp）


@dataclass
class MatchedEvent:
    task_id: int
    item_id: str
    title: str
    price: int
    url: str
    owner_id: int = 0
    image: Optional[str] = None
    created_at: float = 0.0
    owner_username: Optional[str] = None
    event_id: Optional[int] = None
    id: Optional[int] = None


Match = MatchedEvent


@dataclass
class Health:
    state: str = "ok"
    detail: str = ""


_VALID_ROLES = {"admin", "user"}


def _validate_role(v: str) -> str:
    if not isinstance(v, str):
        raise ValueError("role must be string")
    v = v.strip().lower()
    if v not in _VALID_ROLES:
        raise ValueError(f"role must be one of {sorted(_VALID_ROLES)}, got: {v!r}")
    return v


class TaskCreate(BaseModel):
    keyword: str
    owner_id: int | None = None
    price_min: int | None = None
    price_max: int | None = None
    exclude_words: list[str] = Field(default_factory=list)
    enabled: bool = True
    max_age_days: int | None = None


class TaskUpdate(BaseModel):
    keyword: str | None = None
    owner_id: int | None = None
    price_min: int | None = None
    price_max: int | None = None
    exclude_words: list[str] | None = None
    enabled: bool | None = None
    max_age_days: int | None = None


class UserCreate(BaseModel):
    username: str
    role: str = "user"

    @field_validator("role")
    @classmethod
    def _check_role(cls, v: str) -> str:
        return _validate_role(v)


class UserUpdate(BaseModel):
    username: str | None = None
    role: str | None = None

    @field_validator("role")
    @classmethod
    def _check_role(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_role(v)
