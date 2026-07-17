from __future__ import annotations

from collections import defaultdict

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectInfo, ObjectType, PlotBinding


class ObjectRegistry:
    def __init__(self) -> None:
        self._counters: defaultdict[ObjectType, int] = defaultdict(int)
        self._objects: dict[str, ObjectInfo] = {}
        self._plot_bindings: dict[str, PlotBinding] = {}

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

    def unregister(
        self,
        object_id: str,
        expected_type: ObjectType | None = None,
    ) -> None:
        self.get(object_id, expected_type)
        if any(info.parent_id == object_id for info in self._objects.values()):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Cannot unregister Origin object with registered children: {object_id}",
            )
        if any(
            binding.plot_id == object_id or binding.sheet_id == object_id
            for binding in self._plot_bindings.values()
        ):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Cannot unregister Origin object referenced by plot binding: {object_id}",
            )
        del self._objects[object_id]
        self._plot_bindings.pop(object_id, None)

    def invalidate_session(self, session_id: str) -> None:
        stale_ids = [
            object_id
            for object_id, info in self._objects.items()
            if info.session_id == session_id
        ]
        for object_id in stale_ids:
            del self._objects[object_id]
            self._plot_bindings.pop(object_id, None)

    def bind_plot(self, binding: PlotBinding) -> None:
        plot = self.get(binding.plot_id, ObjectType.PLOT)
        sheet = self.get(binding.sheet_id, ObjectType.SHEET)
        if plot.session_id != sheet.session_id:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin object not found: {binding.sheet_id}",
            )
        self._plot_bindings[binding.plot_id] = binding.model_copy(deep=True)

    def unbind_plot(self, plot_id: str) -> None:
        self.get(plot_id, ObjectType.PLOT)
        self._plot_bindings.pop(plot_id, None)

    def plot_binding(self, plot_id: str) -> PlotBinding:
        self.get(plot_id, ObjectType.PLOT)
        try:
            return self._plot_bindings[plot_id].model_copy(deep=True)
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Registered plot has no source binding: {plot_id}",
            ) from exc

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
