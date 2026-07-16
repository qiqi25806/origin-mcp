from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from origin_mcp.models import ObjectType


@dataclass(frozen=True, slots=True)
class AdapterSession:
    session_id: str
    version: str
    visible: bool


@dataclass(frozen=True, slots=True)
class AdapterStatus:
    alive: bool
    version: str | None
    visible: bool
    project_path: Path | None
    dirty: bool
    owned: bool = False


@dataclass(frozen=True, slots=True)
class AdapterObject:
    object_type: ObjectType
    origin_name: str
    parent_origin_name: str | None = None


@runtime_checkable
class OriginAdapter(Protocol):
    def start(self, visible: bool) -> AdapterSession: ...

    def status(self) -> AdapterStatus: ...

    def list_objects(self) -> list[AdapterObject]: ...

    def save(self, path: Path) -> None: ...

    def close(self, discard: bool) -> None: ...
