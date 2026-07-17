from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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
    COLUMN = "column"
    REPORT = "report"


class SmoothMethod(str, Enum):
    MOVING_AVERAGE = "moving_average"
    SAVITZKY_GOLAY = "savitzky_golay"
    LOWESS = "lowess"


class SmoothRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plot_id: str
    method: SmoothMethod
    window: int | None = None
    polynomial_order: int | None = None
    fraction: int | float | None = Field(default=None, allow_inf_nan=False)

    @field_validator("plot_id", mode="before")
    @classmethod
    def _require_strict_non_empty_plot_id(cls, value: object) -> object:
        if type(value) is not str or not value.strip():
            raise ValueError("plot_id must be a non-empty string")
        return value

    @field_validator("window", "polynomial_order", mode="before")
    @classmethod
    def _require_strict_integers(cls, value: object) -> object:
        if value is not None and type(value) is not int:
            raise ValueError("must be a strict integer")
        return value

    @field_validator("fraction", mode="before")
    @classmethod
    def _require_strict_number(cls, value: object) -> object:
        if value is not None and type(value) not in (int, float):
            raise ValueError("must be a strict integer or float")
        return value

    @model_validator(mode="after")
    def _validate_method_parameters(self) -> SmoothRequest:
        if self.method is SmoothMethod.MOVING_AVERAGE:
            if self.window is None or self.window <= 0:
                raise ValueError("moving_average requires a positive window")
            if self.polynomial_order is not None or self.fraction is not None:
                raise ValueError("moving_average accepts only window")
        elif self.method is SmoothMethod.SAVITZKY_GOLAY:
            if self.window is None or self.window <= 0 or self.window % 2 == 0:
                raise ValueError("savitzky_golay requires a positive odd window")
            if (
                self.polynomial_order is None
                or self.polynomial_order < 0
                or self.polynomial_order >= self.window
            ):
                raise ValueError(
                    "savitzky_golay requires 0 <= polynomial_order < window"
                )
            if self.fraction is not None:
                raise ValueError("savitzky_golay does not accept fraction")
        else:
            if self.fraction is None or not 0 < self.fraction <= 1:
                raise ValueError("lowess requires 0 < fraction <= 1")
            if self.window is not None or self.polynomial_order is not None:
                raise ValueError("lowess accepts only fraction")
        return self


class SmoothResult(BaseModel):
    source_plot_id: str
    result_column_id: str
    result_plot_id: str
    method: SmoothMethod
    report_id: str | None = None
    warnings: list[str] = Field(default_factory=list, exclude=True)
    origin_messages: list[str] = Field(default_factory=list, exclude=True)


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


class AxisInspection(BaseModel):
    start: float = Field(allow_inf_nan=False)
    end: float = Field(allow_inf_nan=False)
    increment: float = Field(allow_inf_nan=False)
    scale: int = Field(strict=True)


class PlotStyleInspection(BaseModel):
    color: tuple[int, int, int]
    symbol_kind: int = Field(strict=True)
    symbol_size: float = Field(allow_inf_nan=False)
    transparency: float = Field(allow_inf_nan=False)


class DescriptiveStatistics(BaseModel):
    point_count: int
    missing_count: int
    minimum: float | None = Field(allow_inf_nan=False)
    maximum: float | None = Field(allow_inf_nan=False)
    mean: float | None = Field(allow_inf_nan=False)
    standard_deviation: float | None = Field(allow_inf_nan=False)


class PlotInspection(BaseModel):
    plot_id: str
    origin_name: str
    binding: PlotBinding
    style: PlotStyleInspection
    statistics: DescriptiveStatistics


class LayerInspection(BaseModel):
    layer_id: str
    origin_name: str
    x_axis: AxisInspection
    y_axis: AxisInspection
    plots: list[PlotInspection]


class GraphInspection(BaseModel):
    graph_id: str
    origin_name: str
    layers: list[LayerInspection]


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
