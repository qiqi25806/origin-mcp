from __future__ import annotations

from collections import defaultdict

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectInfo, ObjectType


class ObjectRegistry:
    def __init__(self) -> None:
        self._counters: defaultdict[ObjectType, int] = defaultdict(int)
        self._objects: dict[str, ObjectInfo] = {}

    def register(
        self,
        session_id: str,
        object_type: ObjectType,
        origin_name: str,
        parent_id: str | None = None,
    ) -> ObjectInfo:
        if parent_id is not None:
            parent = self.get(parent_id)
            if parent.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {parent_id}",
                )
        self._counters[object_type] += 1
        object_id = f"{object_type.value}-{self._counters[object_type]:03d}"
        info = ObjectInfo(
            object_id=object_id,
            object_type=object_type,
            session_id=session_id,
            origin_name=origin_name,
            parent_id=parent_id,
        )
        self._objects[object_id] = info
        return info

    def get(
        self,
        object_id: str,
        expected_type: ObjectType | None = None,
    ) -> ObjectInfo:
        try:
            info = self._objects[object_id]
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin object not found: {object_id}",
            ) from exc
        if expected_type is not None and info.object_type is not expected_type:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin object not found: {object_id}",
            )
        return info

    def invalidate_session(self, session_id: str) -> None:
        stale_ids = [
            object_id
            for object_id, info in self._objects.items()
            if info.session_id == session_id
        ]
        for object_id in stale_ids:
            del self._objects[object_id]

    def list(
        self,
        session_id: str,
        object_type: ObjectType | None = None,
    ) -> list[ObjectInfo]:
        return [
            info
            for info in self._objects.values()
            if info.session_id == session_id
            and (object_type is None or info.object_type is object_type)
        ]
