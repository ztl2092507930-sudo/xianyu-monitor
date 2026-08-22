from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Task:
    keyword: str
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    exclude_words: list[str] = field(default_factory=list)
    enabled: bool = True
    id: Optional[int] = None


@dataclass
class Item:
    id: str
    title: str
    price: int
    url: str
    image: Optional[str] = None


@dataclass
class Match:
    task_id: int
    item_id: str
    title: str
    price: int
    url: str
    image: Optional[str] = None
    created_at: float = 0.0
    id: Optional[int] = None


@dataclass
class Health:
    state: str = "ok"      # ok | rate_limited | captcha | down
    detail: str = ""


from pydantic import BaseModel, Field


class TaskCreate(BaseModel):
    keyword: str
    price_min: int | None = None
    price_max: int | None = None
    exclude_words: list[str] = Field(default_factory=list)
    enabled: bool = True


class TaskUpdate(BaseModel):
    """PATCH 部分更新；未提供的字段保留原值，显式 null 表示清空。"""
    keyword: str | None = None
    price_min: int | None = None
    price_max: int | None = None
    exclude_words: list[str] | None = None
    enabled: bool | None = None
