from __future__ import annotations

import re
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.json_schema import WithJsonSchema

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType
from origin_mcp.sessions import SessionManager
from origin_mcp.themes import THEMES


class FontFamily(str, Enum):
    ARIAL = "Arial"
    TIMES_NEW_ROMAN = "Times New Roman"
    CALIBRI = "Calibri"


class AxisScale(str, Enum):
    LINEAR = "linear"
    LOG10 = "log10"
    LN = "ln"
    LOG2 = "log2"
    PROBABILITY = "probability"
    PROBIT = "probit"
    RECIPROCAL = "reciprocal"
    OFFSET_RECIPROCAL = "offset_reciprocal"
    LOGIT = "logit"


class LineStyle(str, Enum):
    SOLID = "solid"
    DASH = "dash"
    DOT = "dot"
    DASH_DOT = "dash_dot"


class SymbolKind(str, Enum):
    NONE = "none"
    SQUARE = "square"
    CIRCLE = "circle"
    TRIANGLE_UP = "triangle_up"
    TRIANGLE_DOWN = "triangle_down"
    DIAMOND = "diamond"


class ThemeName(str, Enum):
    PUBLICATION = "publication"
    PRESENTATION = "presentation"
    MINIMAL = "minimal"
    ORIGIN_DEFAULT = "origin_default"


_NAMED_COLORS = {
    "black",
    "white",
    "red",
    "green",
    "blue",
    "cyan",
    "magenta",
    "yellow",
    "orange",
    "gray",
}
_HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}\Z")


class GraphStylePatch(BaseModel):
    """Partial graph appearance patch; omitted values are never sent to Origin.

    Colors accept ``#RRGGBB`` or one of: black, white, red, green, blue,
    cyan, magenta, yellow, orange, and gray.
    """

    model_config = ConfigDict(extra="forbid")

    canvas_width_inches: float | None = Field(default=None, gt=0, le=100)
    canvas_height_inches: float | None = Field(default=None, gt=0, le=100)
    x_min: float | None = Field(default=None, allow_inf_nan=False)
    x_max: float | None = Field(default=None, allow_inf_nan=False)
    y_min: float | None = Field(default=None, allow_inf_nan=False)
    y_max: float | None = Field(default=None, allow_inf_nan=False)
    x_scale: AxisScale | None = None
    y_scale: AxisScale | None = None
    font_family: FontFamily | None = None
    font_size: float | None = Field(default=None, gt=0, le=200)
    title: str | None = None
    x_title: str | None = None
    y_title: str | None = None
    legend_visible: bool | None = Field(default=None, strict=True)
    x_grid_visible: bool | None = Field(default=None, strict=True)
    y_grid_visible: bool | None = Field(default=None, strict=True)
    line_color: str | None = None
    line_style: LineStyle | None = None
    line_width: float | None = Field(default=None, ge=0, le=100)
    symbol_kind: SymbolKind | None = None
    symbol_size: float | None = Field(default=None, ge=0, le=500)
    symbol_color: str | None = None

    @field_validator(
        "canvas_width_inches",
        "canvas_height_inches",
        "x_min",
        "x_max",
        "y_min",
        "y_max",
        "font_size",
        "line_width",
        "symbol_size",
        mode="before",
    )
    @classmethod
    def _require_builtin_number(cls, value: object) -> object:
        if value is not None and type(value) not in (int, float):
            raise ValueError("must be a built-in integer or float")
        return value

    @field_validator("line_color", "symbol_color")
    @classmethod
    def _validate_color(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _HEX_COLOR.fullmatch(value):
            return value.upper()
        normalized = value.lower()
        if normalized in _NAMED_COLORS:
            return normalized
        raise ValueError("must be #RRGGBB or a supported named color")

    @model_validator(mode="after")
    def _validate_axis_ranges(self) -> GraphStylePatch:
        for axis in ("x", "y"):
            start = getattr(self, f"{axis}_min")
            end = getattr(self, f"{axis}_max")
            if start is not None and end is not None and start >= end:
                raise ValueError(f"{axis}_min must be less than {axis}_max")
        return self


class EditGraphRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_id: str
    theme: ThemeName | None = None
    patch: GraphStylePatch = Field(default_factory=GraphStylePatch)


def _expanded_patch_json_schema() -> dict[str, Any]:
    raw = GraphStylePatch.model_json_schema()
    definitions = raw.pop("$defs", {})

    def expand(value: Any) -> Any:
        if isinstance(value, dict):
            reference = value.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                return expand(definitions[reference.rsplit("/", 1)[-1]])
            return {key: expand(item) for key, item in value.items()}
        if isinstance(value, list):
            return [expand(item) for item in value]
        return value

    return expand(raw)


# MCP advertises the precise patch shape while leaving runtime validation to
# edit_request_from_tool(), so invalid fields still receive a domain envelope.
GraphStylePatchPayload = Annotated[
    dict[str, Any],
    WithJsonSchema(_expanded_patch_json_schema()),
]


class GraphEditResult(BaseModel):
    graph_id: str
    theme: ThemeName | None
    applied_style: dict[str, Any]


def edit_request_from_tool(
    graph_id: str,
    theme: str | None,
    patch: dict[str, Any] | None,
) -> EditGraphRequest:
    try:
        return EditGraphRequest(
            graph_id=graph_id,
            theme=theme,
            patch={} if patch is None else patch,
        )
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Invalid graph style request: {details}",
        ) from exc


class StylingService:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    async def edit_graph(self, request: EditGraphRequest) -> GraphEditResult:
        if not request.graph_id.strip():
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Graph ID must not be empty",
            )
        merged: dict[str, Any] = {}
        if request.theme is not None:
            merged.update(THEMES[request.theme.value])
        merged.update(request.patch.model_dump(exclude_none=True, mode="json"))

        def edit_for_session(session_id: str) -> GraphEditResult:
            graph = self._manager.registry.get(request.graph_id, ObjectType.GRAPH)
            if graph.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {request.graph_id}",
                )
            registered = self._manager.registry.list(session_id)
            layers = [
                item
                for item in registered
                if item.object_type is ObjectType.LAYER
                and item.parent_id == graph.object_id
            ]
            layer_ids = {item.object_id for item in layers}
            plots = [
                item
                for item in registered
                if item.object_type is ObjectType.PLOT
                and item.parent_id in layer_ids
            ]
            if not layers:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Registered graph has no layers",
                )
            self._manager.adapter.edit_graph(
                graph.origin_name,
                [item.origin_name for item in layers],
                [item.origin_name for item in plots],
                dict(merged),
            )
            return GraphEditResult(
                graph_id=graph.object_id,
                theme=request.theme,
                applied_style=dict(merged),
            )

        return await self._manager.run_for_session(edit_for_session)
