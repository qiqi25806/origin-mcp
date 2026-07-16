from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field


T = TypeVar("T")


class CloseAction(str, Enum):
    SAVE = "save"
    DISCARD = "discard"
    CANCEL = "cancel"


class ObjectType(str, Enum):
    BOOK = "book"
    SHEET = "sheet"
    GRAPH = "graph"
    LAYER = "layer"
    PLOT = "plot"
    REPORT = "report"


class PlotType(str, Enum):
    LINE = "line"
    SCATTER = "scatter"
    LINE_SYMBOL = "line_symbol"
    COLUMN = "column"
    AREA = "area"
    HISTOGRAM = "histogram"
    BOX = "box"
    MULTI_CURVE = "multi_curve"


class PlotBinding(BaseModel):
    plot_id: str
    sheet_id: str
    x: str | None
    y: str


class GraphResult(BaseModel):
    graph_id: str
    layer_id: str
    plot_ids: list[str]
    plot_type: PlotType
    theme: str
    bindings: list[PlotBinding]


class SessionInfo(BaseModel):
    session_id: str
    origin_version: str
    visible: bool


class ObjectInfo(BaseModel):
    object_id: str
    object_type: ObjectType
    session_id: str
    origin_name: str
    parent_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ToolEnvelope(BaseModel, Generic[T]):
    ok: bool
    data: T | None = None
    warnings: list[str] = Field(default_factory=list)
    origin_messages: list[str] = Field(default_factory=list)
    error: dict[str, Any] | None = None

    @classmethod
    def success(
        cls,
        data: T,
        *,
        warnings: list[str] | None = None,
        origin_messages: list[str] | None = None,
    ) -> ToolEnvelope[T]:
        return cls(
            ok=True,
            data=data,
            warnings=warnings or [],
            origin_messages=origin_messages or [],
            error=None,
        )

    @classmethod
    def failure(
        cls,
        code: str | Enum,
        message: str,
        *,
        warnings: list[str] | None = None,
        origin_messages: list[str] | None = None,
    ) -> ToolEnvelope[Any]:
        stable_code = code.value if isinstance(code, Enum) else code
        return cls(
            ok=False,
            data=None,
            warnings=warnings or [],
            origin_messages=origin_messages or [],
            error={"code": stable_code, "message": message},
        )
