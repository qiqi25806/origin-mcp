from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
import time

import pandas as pd

from origin_mcp.adapters.base import (
    AdapterAxisInspection,
    AdapterGraphInspection,
    AdapterLayerInspection,
    AdapterObject,
    AdapterPlotInspection,
    AdapterPlotStyle,
    AdapterSession,
    AdapterStatus,
    CreatedGraph,
    ImportedSheet,
)
from origin_mcp.models import ObjectType, PlotType
from origin_mcp.errors import ErrorCode, OriginMCPError


@dataclass(frozen=True, slots=True)
class FakeCreatedPlot:
    book_name: str | None
    sheet_name: str
    plot_type: PlotType
    x: str | None
    y: list[str]
    title: str | None
    graph_name: str
    layer_name: str
    plot_names: list[str]


@dataclass(frozen=True, slots=True)
class FakeStyleApplication:
    graph_name: str
    layer_names: list[str]
    plot_names: list[str]
    style: dict[str, object]


@dataclass(frozen=True, slots=True)
class FakeExportCall:
    graph_name: str
    path: Path
    format: str
    width: int | None


class FakeOriginAdapter:
    def __init__(
        self,
        *,
        dirty: bool = False,
        operation_delay: float = 0.0,
        version: str = "2026",
        style_failure_key: str | None = None,
    ) -> None:
        self.alive = False
        self.owns_instance = False
        self.dirty = dirty
        self.operation_delay = operation_delay
        self.version = version
        self.style_failure_key = style_failure_key
        self.visible = False
        self.project_path: Path | None = None
        self.objects: list[AdapterObject] = []
        self.saved_paths: list[Path] = []
        self.close_calls: list[bool] = []
        self.imported_frames: list[pd.DataFrame] = []
        self.imported_names: list[tuple[str, str]] = []
        self.sheet_columns_by_name: dict[str, list[str]] = {}
        self.sheet_frames_by_name: dict[str, pd.DataFrame] = {}
        self.sheet_columns_by_identity: dict[tuple[str, str], list[str]] = {}
        self.sheet_frames_by_identity: dict[tuple[str, str], pd.DataFrame] = {}
        self.created_plots: list[FakeCreatedPlot] = []
        self.graph_records: dict[str, FakeCreatedPlot] = {}
        self._graph_objects: dict[str, tuple[AdapterObject, ...]] = {}
        self.graph_styles: dict[str, dict[str, object]] = {}
        self.plot_styles: dict[tuple[str, str], dict[str, object]] = {}
        self.style_applications: list[FakeStyleApplication] = []
        self.export_calls: list[FakeExportCall] = []
        self.max_concurrent_operations = 0
        self._active_operations = 0
        self._operation_lock = threading.Lock()
        self._session_number = 0

    def start(self, visible: bool) -> AdapterSession:
        if self.owns_instance:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin session is already running",
            )
        self._session_number += 1
        self.owns_instance = True
        self.alive = True
        self.visible = visible
        return AdapterSession(
            session_id=f"session-{self._session_number:03d}",
            version=self.version,
            visible=visible,
        )

    def status(self) -> AdapterStatus:
        return AdapterStatus(
            alive=self.alive,
            version=self.version if self.alive else None,
            visible=self.visible,
            project_path=self.project_path,
            dirty=self.dirty,
            owned=self.owns_instance,
        )

    def list_objects(self) -> list[AdapterObject]:
        self._require_alive()
        return list(self.objects)

    def import_table(
        self,
        frame: pd.DataFrame,
        book_name: str,
        sheet_name: str,
    ) -> ImportedSheet:
        self._require_alive()
        sequence = len(self.imported_frames) + 1
        origin_book_name = f"Book{sequence}"
        origin_sheet_name = sheet_name or "Sheet1"
        self.imported_frames.append(frame)
        self.imported_names.append((book_name, sheet_name))
        self.sheet_columns_by_name[origin_sheet_name] = [
            str(column) for column in frame.columns
        ]
        self.sheet_frames_by_name[origin_sheet_name] = frame.copy(deep=True)
        identity = (origin_book_name, origin_sheet_name)
        self.sheet_columns_by_identity[identity] = [
            str(column) for column in frame.columns
        ]
        self.sheet_frames_by_identity[identity] = frame.copy(deep=True)
        self.objects.extend(
            (
                AdapterObject(ObjectType.BOOK, origin_book_name),
                AdapterObject(
                    ObjectType.SHEET,
                    origin_sheet_name,
                    origin_book_name,
                ),
            )
        )
        self.dirty = True
        return ImportedSheet(origin_book_name, origin_sheet_name)

    def sheet_columns(
        self,
        sheet_name: str,
        book_name: str | None = None,
    ) -> list[str]:
        self._require_alive()
        try:
            if book_name is None:
                return list(self.sheet_columns_by_name[sheet_name])
            return list(self.sheet_columns_by_identity[(book_name, sheet_name)])
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin worksheet not found: {sheet_name}",
            ) from exc

    def create_plot(
        self,
        sheet_name: str,
        plot_type: PlotType,
        x: str | None,
        y: list[str],
        title: str | None,
        book_name: str | None = None,
    ) -> CreatedGraph:
        self._require_alive()
        source_exists = (
            sheet_name in self.sheet_columns_by_name
            if book_name is None
            else (book_name, sheet_name) in self.sheet_columns_by_identity
        )
        if not source_exists:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin worksheet not found: {sheet_name}",
            )
        graph_number = len(self.created_plots) + 1
        graph_name = f"Graph{graph_number}"
        layer_name = f"Layer{graph_number}"
        first_plot = sum(len(item.plot_names) for item in self.created_plots) + 1
        plot_names = [
            f"Plot{index}" for index in range(first_plot, first_plot + len(y))
        ]
        created = FakeCreatedPlot(
            book_name=book_name,
            sheet_name=sheet_name,
            plot_type=plot_type,
            x=x,
            y=list(y),
            title=title,
            graph_name=graph_name,
            layer_name=layer_name,
            plot_names=plot_names,
        )
        self.created_plots.append(created)
        self.graph_records[graph_name] = created
        self.graph_styles[graph_name] = {}
        for plot_name in plot_names:
            self.plot_styles[(graph_name, plot_name)] = {}
        graph_objects = tuple(
            [
                AdapterObject(ObjectType.GRAPH, graph_name),
                AdapterObject(ObjectType.LAYER, layer_name, graph_name),
            ]
            + [
                AdapterObject(ObjectType.PLOT, plot_name, layer_name)
                for plot_name in plot_names
            ]
        )
        self._graph_objects[graph_name] = graph_objects
        self.objects.extend(graph_objects)
        self.dirty = True
        return CreatedGraph(graph_name, layer_name, plot_names)

    def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
        self._require_alive()
        with self._operation_lock:
            self._active_operations += 1
            self.max_concurrent_operations = max(
                self.max_concurrent_operations,
                self._active_operations,
            )
        try:
            if self.operation_delay:
                time.sleep(self.operation_delay)
            try:
                created = self.graph_records[graph_name]
            except KeyError as exc:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin graph not found: {graph_name}",
                ) from exc
            frame = (
                self.sheet_frames_by_name[created.sheet_name]
                if created.book_name is None
                else self.sheet_frames_by_identity[
                    (created.book_name, created.sheet_name)
                ]
            )
            x_values = (
                list(range(len(frame.index)))
                if created.x is None
                else frame[created.x].tolist()
            )
            y_values = [frame[column].tolist() for column in created.y]
            return AdapterGraphInspection(
                graph_name=created.graph_name,
                layers=[
                    AdapterLayerInspection(
                        layer_name=created.layer_name,
                        x_axis=AdapterAxisInspection(
                            self._axis_limits(x_values),
                            1,
                        ),
                        y_axis=AdapterAxisInspection(
                            self._axis_limits(
                                [value for values in y_values for value in values]
                            ),
                            1,
                        ),
                        plots=[
                            AdapterPlotInspection(
                                plot_name=plot_name,
                                book_name=created.book_name,
                                sheet_name=created.sheet_name,
                                x=created.x,
                                y=column,
                                y_values=list(values),
                                style=AdapterPlotStyle(
                                    color=(31, 119, 180),
                                    symbol_kind=3,
                                    symbol_size=8.0,
                                    transparency=0.0,
                                ),
                            )
                            for plot_name, column, values in zip(
                                created.plot_names,
                                created.y,
                                y_values,
                                strict=True,
                            )
                        ],
                    )
                ],
            )
        finally:
            with self._operation_lock:
                self._active_operations -= 1

    def edit_graph(
        self,
        graph_name: str,
        layer_names: list[str],
        plot_names: list[str],
        style: dict[str, object],
    ) -> None:
        self._require_alive()
        try:
            record = self.graph_records[graph_name]
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin graph not found: {graph_name}",
            ) from exc
        if layer_names != [record.layer_name] or plot_names != record.plot_names:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin graph structure does not match registered objects",
            )

        plot_fields = {
            "line_color",
            "line_style",
            "line_width",
            "symbol_kind",
            "symbol_size",
            "symbol_color",
        }
        applied: list[str] = []
        if style:
            self.dirty = True
        for key, value in style.items():
            if key == self.style_failure_key:
                context = ", ".join(applied) if applied else "none"
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin graph style update failed; applied: {context}; failed: {key}",
                )
            self.graph_styles[graph_name][key] = value
            if key in plot_fields:
                for plot_name in plot_names:
                    self.plot_styles[(graph_name, plot_name)][key] = value
            applied.append(key)
        self.style_applications.append(
            FakeStyleApplication(
                graph_name=graph_name,
                layer_names=list(layer_names),
                plot_names=list(plot_names),
                style=dict(style),
            )
        )

    def delete_graph(self, graph_name: str) -> None:
        self._require_alive()
        try:
            record = self.graph_records.pop(graph_name)
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin graph not found: {graph_name}",
            ) from exc
        self.created_plots.remove(record)
        self.graph_styles.pop(graph_name, None)
        for plot_name in record.plot_names:
            self.plot_styles.pop((graph_name, plot_name), None)
        created_objects = self._graph_objects.pop(graph_name, ())
        created_identities = {id(item) for item in created_objects}
        self.objects = [
            item for item in self.objects if id(item) not in created_identities
        ]

    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        self._require_alive()
        with self._operation_lock:
            self._active_operations += 1
            self.max_concurrent_operations = max(
                self.max_concurrent_operations,
                self._active_operations,
            )
        try:
            if self.operation_delay:
                time.sleep(self.operation_delay)
            if graph_name not in self.graph_records:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin graph not found: {graph_name}",
                )
            if format not in {"png", "tiff", "pdf", "svg"}:
                raise OriginMCPError(
                    ErrorCode.INVALID_PARAMETER,
                    f"Unsupported export format: {format}",
                )
            normalized = Path(path).resolve(strict=False)
            self.export_calls.append(
                FakeExportCall(graph_name, normalized, format, width)
            )
            normalized.write_bytes(f"fake Origin {format} export".encode("ascii"))
        finally:
            with self._operation_lock:
                self._active_operations -= 1

    def save(self, path: Path) -> None:
        self._require_alive()
        normalized = Path(path).resolve(strict=False)
        normalized.write_bytes(b"fake Origin project")
        self.project_path = normalized
        self.saved_paths.append(normalized)
        self.dirty = False

    def mark_project_save_rolled_back(self, path: Path) -> None:
        self._require_alive()
        self.project_path = Path(path).resolve(strict=False)
        self.dirty = True

    def close(self, discard: bool) -> None:
        self._require_owned_instance()
        if self.dirty and not discard:
            raise OriginMCPError(
                ErrorCode.SESSION_DIRTY,
                "Origin session contains unsaved changes",
            )
        self.close_calls.append(discard)
        self.owns_instance = False
        self.alive = False
        self.dirty = False
        self.project_path = None
        self.objects.clear()
        self.imported_frames.clear()
        self.imported_names.clear()
        self.sheet_columns_by_name.clear()
        self.sheet_frames_by_name.clear()
        self.sheet_columns_by_identity.clear()
        self.sheet_frames_by_identity.clear()
        self.created_plots.clear()
        self.graph_records.clear()
        self._graph_objects.clear()
        self.graph_styles.clear()
        self.plot_styles.clear()
        self.style_applications.clear()
        self.export_calls.clear()

    def probe(self) -> bool:
        self._require_alive()
        with self._operation_lock:
            self._active_operations += 1
            self.max_concurrent_operations = max(
                self.max_concurrent_operations,
                self._active_operations,
            )
        try:
            if self.operation_delay:
                time.sleep(self.operation_delay)
            return True
        finally:
            with self._operation_lock:
                self._active_operations -= 1

    def _require_alive(self) -> None:
        if not self.alive:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )

    def _require_owned_instance(self) -> None:
        if not self.owns_instance:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )

    @staticmethod
    def _axis_limits(values: list[object]) -> tuple[float, float, float]:
        finite = []
        for value in values:
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if pd.notna(numeric) and numeric not in (float("inf"), float("-inf")):
                finite.append(numeric)
        if not finite:
            return 0.0, 1.0, 1.0
        start = min(finite)
        end = max(finite)
        increment = (end - start) / 2 if end != start else 1.0
        return float(start), float(end), float(increment)
