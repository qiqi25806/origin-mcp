from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

import pandas as pd

from origin_mcp.models import ObjectType, PlotType, SmoothMethod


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


@dataclass(frozen=True, slots=True)
class ImportedSheet:
    book_name: str
    sheet_name: str


@dataclass(frozen=True, slots=True)
class CreatedGraph:
    graph_name: str
    layer_name: str
    plot_names: list[str]


@dataclass(frozen=True, slots=True)
class AdapterTemplateSaveResult:
    graph_name: str
    path: Path


@dataclass(frozen=True, slots=True)
class AdapterSmoothResult:
    book_name: str
    sheet_name: str
    graph_name: str
    layer_name: str
    result_column_name: str
    result_plot_name: str
    report_name: str | None = None
    warnings: tuple[str, ...] = ()
    origin_messages: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AdapterAxisInspection:
    limits: tuple[float, float, float]
    scale: int


@dataclass(frozen=True, slots=True)
class AdapterPlotStyle:
    color: tuple[int, int, int]
    symbol_kind: int
    symbol_size: float
    transparency: float


@dataclass(frozen=True, slots=True)
class AdapterPlotInspection:
    plot_name: str
    book_name: str | None
    sheet_name: str
    x: str | None
    y: str
    y_values: list[object]
    style: AdapterPlotStyle


@dataclass(frozen=True, slots=True)
class AdapterLayerInspection:
    layer_name: str
    x_axis: AdapterAxisInspection
    y_axis: AdapterAxisInspection
    plots: list[AdapterPlotInspection]


@dataclass(frozen=True, slots=True)
class AdapterGraphInspection:
    graph_name: str
    layers: list[AdapterLayerInspection]


@runtime_checkable
class OriginAdapter(Protocol):
    def start(self, visible: bool) -> AdapterSession: ...

    def status(self) -> AdapterStatus: ...

    def list_objects(self) -> list[AdapterObject]: ...

    def import_table(
        self,
        frame: pd.DataFrame,
        book_name: str,
        sheet_name: str,
    ) -> ImportedSheet: ...

    def sheet_columns(
        self,
        sheet_name: str,
        book_name: str | None = None,
    ) -> list[str]: ...

    def create_plot(
        self,
        sheet_name: str,
        plot_type: PlotType,
        x: str | None,
        y: list[str],
        title: str | None,
        book_name: str | None = None,
    ) -> CreatedGraph: ...

    def inspect_graph(self, graph_name: str) -> AdapterGraphInspection: ...

    def edit_graph(
        self,
        graph_name: str,
        layer_names: list[str],
        plot_names: list[str],
        style: dict[str, object],
    ) -> None: ...

    def smooth_plot(
        self,
        *,
        book_name: str,
        sheet_name: str,
        graph_name: str,
        layer_name: str,
        source_plot_name: str,
        x: str | None,
        y: str,
        method: SmoothMethod,
        window: int | None,
        polynomial_order: int | None,
        fraction: float | None,
    ) -> AdapterSmoothResult: ...

    def cleanup_smoothing(self, result: AdapterSmoothResult) -> None: ...

    def delete_graph(self, graph_name: str) -> None: ...

    def save_graph_template(
        self,
        graph_name: str,
        path: Path,
    ) -> AdapterTemplateSaveResult: ...

    def create_graph_from_template(
        self,
        path: Path,
        book_name: str,
        sheet_name: str,
        x_column: str | None,
        y_columns: list[str],
    ) -> CreatedGraph: ...

    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None: ...

    def save(self, path: Path) -> None: ...

    def mark_project_save_rolled_back(self, path: Path) -> None: ...

    def close(self, discard: bool) -> None: ...
