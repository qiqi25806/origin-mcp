from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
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
    AdapterSmoothResult,
    AdapterTemplateSaveResult,
    CreatedGraph,
    ImportedSheet,
)
from origin_mcp.models import ObjectType, PlotType, SmoothMethod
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


@dataclass(frozen=True, slots=True)
class FakeSmoothCall:
    book_name: str
    sheet_name: str
    graph_name: str
    layer_name: str
    source_plot_name: str
    x: str | None
    y: str
    method: SmoothMethod
    window: int | None
    polynomial_order: int | None
    fraction: float | None


@dataclass(frozen=True, slots=True)
class FakeSmoothingArtifact:
    result: AdapterSmoothResult
    objects: tuple[AdapterObject, ...]


@dataclass(frozen=True, slots=True)
class FakeTemplateSaveCall:
    graph_name: str
    path: Path


@dataclass(frozen=True, slots=True)
class FakeTemplateCreateCall:
    path: Path
    book_name: str
    sheet_name: str
    x_column: str | None
    y_columns: list[str]


class FakeOriginAdapter:
    def __init__(
        self,
        *,
        dirty: bool = False,
        operation_delay: float = 0.0,
        version: str = "2026",
        style_failure_key: str | None = None,
        smoothing_report: bool = False,
        smoothing_warnings: tuple[str, ...] = (),
        smoothing_messages: tuple[str, ...] = (),
        template_failure: str | None = None,
    ) -> None:
        self.alive = False
        self.owns_instance = False
        self.dirty = dirty
        self.operation_delay = operation_delay
        self.version = version
        self.style_failure_key = style_failure_key
        self.smoothing_report = smoothing_report
        self.smoothing_warnings = smoothing_warnings
        self.smoothing_messages = smoothing_messages
        self.template_failure = template_failure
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
        self.smoothing_calls: list[FakeSmoothCall] = []
        self.smoothing_artifacts: list[FakeSmoothingArtifact] = []
        self.template_save_calls: list[FakeTemplateSaveCall] = []
        self.template_create_calls: list[FakeTemplateCreateCall] = []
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
        graph_names = set(self.graph_records) | {
            item.origin_name
            for item in self.objects
            if item.object_type is ObjectType.GRAPH
        }
        layer_names = {
            item.origin_name
            for item in self.objects
            if item.object_type is ObjectType.LAYER
        }
        existing_plot_names = {
            item.origin_name
            for item in self.objects
            if item.object_type is ObjectType.PLOT
        }
        graph_name = self._unique_numbered_name("Graph", graph_names)
        layer_name = self._unique_numbered_name("Layer", layer_names)
        plot_names: list[str] = []
        for _ in y:
            plot_name = self._unique_numbered_name("Plot", existing_plot_names)
            existing_plot_names.add(plot_name)
            plot_names.append(plot_name)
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
    ) -> AdapterSmoothResult:
        self._require_alive()
        try:
            graph = self.graph_records[graph_name]
            frame = self.sheet_frames_by_identity[(book_name, sheet_name)]
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                "Origin smoothing source was not found",
            ) from exc
        try:
            source_index = graph.plot_names.index(source_plot_name)
        except ValueError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin plot not found: {source_plot_name}",
            ) from exc
        if (
            graph.layer_name != layer_name
            or graph.sheet_name != sheet_name
            or graph.book_name != book_name
            or graph.y[source_index] != y
            or graph.x != x
            or y not in frame.columns
        ):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin smoothing source does not match its registered binding",
            )

        result_column_name = self._unique_numbered_name(
            "Smooth",
            set(self.sheet_columns_by_identity[(book_name, sheet_name)]),
        )
        result_plot_name = self._unique_numbered_name(
            "SmoothPlot",
            {
                item.origin_name
                for item in self.objects
                if item.object_type is ObjectType.PLOT
            }
            | set(graph.plot_names),
        )
        report_name = (
            self._unique_numbered_name(
                "SmoothReport",
                {
                    item.origin_name
                    for item in self.objects
                    if item.object_type is ObjectType.REPORT
                },
            )
            if self.smoothing_report
            else None
        )
        call = FakeSmoothCall(
            book_name,
            sheet_name,
            graph_name,
            layer_name,
            source_plot_name,
            x,
            y,
            method,
            window,
            polynomial_order,
            fraction,
        )
        result = AdapterSmoothResult(
            book_name=book_name,
            sheet_name=sheet_name,
            graph_name=graph_name,
            layer_name=layer_name,
            result_column_name=result_column_name,
            result_plot_name=result_plot_name,
            report_name=report_name,
            warnings=self.smoothing_warnings,
            origin_messages=self.smoothing_messages,
        )
        created_objects = tuple(
            [
                AdapterObject(ObjectType.COLUMN, result_column_name, sheet_name),
                AdapterObject(ObjectType.PLOT, result_plot_name, layer_name),
            ]
            + (
                [AdapterObject(ObjectType.REPORT, report_name)]
                if report_name is not None
                else []
            )
        )
        frame[result_column_name] = frame[y].copy()
        self.sheet_columns_by_identity[(book_name, sheet_name)].append(
            result_column_name
        )
        self.sheet_columns_by_name[sheet_name].append(result_column_name)
        self.sheet_frames_by_name[sheet_name][result_column_name] = frame[y].copy()
        updated = replace(
            graph,
            y=[*graph.y, result_column_name],
            plot_names=[*graph.plot_names, result_plot_name],
        )
        self.graph_records[graph_name] = updated
        self.created_plots[self.created_plots.index(graph)] = updated
        self.plot_styles[(graph_name, result_plot_name)] = {}
        self.objects.extend(created_objects)
        self._graph_objects[graph_name] = (
            *self._graph_objects[graph_name],
            *created_objects,
        )
        self.smoothing_calls.append(call)
        self.smoothing_artifacts.append(
            FakeSmoothingArtifact(result=result, objects=created_objects)
        )
        self.dirty = True
        return result

    def cleanup_smoothing(self, result: AdapterSmoothResult) -> None:
        self._require_alive()
        artifact = next(
            (
                item
                for item in self.smoothing_artifacts
                if item.result.result_column_name == result.result_column_name
                and item.result.book_name == result.book_name
                and item.result.sheet_name == result.sheet_name
            ),
            None,
        )
        if artifact is None:
            return
        actual = artifact.result
        frame = self.sheet_frames_by_identity[(actual.book_name, actual.sheet_name)]
        frame.drop(columns=[actual.result_column_name], inplace=True)
        self.sheet_frames_by_name[actual.sheet_name].drop(
            columns=[actual.result_column_name], inplace=True
        )
        self.sheet_columns_by_identity[(actual.book_name, actual.sheet_name)].remove(
            actual.result_column_name
        )
        self.sheet_columns_by_name[actual.sheet_name].remove(actual.result_column_name)
        graph = self.graph_records[actual.graph_name]
        updated = replace(
            graph,
            y=[item for item in graph.y if item != actual.result_column_name],
            plot_names=[
                item for item in graph.plot_names if item != actual.result_plot_name
            ],
        )
        self.graph_records[actual.graph_name] = updated
        self.created_plots[self.created_plots.index(graph)] = updated
        self.plot_styles.pop((actual.graph_name, actual.result_plot_name), None)
        identities = {id(item) for item in artifact.objects}
        self.objects = [item for item in self.objects if id(item) not in identities]
        self._graph_objects[actual.graph_name] = tuple(
            item
            for item in self._graph_objects[actual.graph_name]
            if id(item) not in identities
        )
        self.smoothing_artifacts.remove(artifact)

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

    def save_graph_template(
        self,
        graph_name: str,
        path: Path,
    ) -> AdapterTemplateSaveResult:
        self._require_alive()
        normalized = Path(path).resolve(strict=False)
        if (
            not normalized.is_absolute()
            or normalized.suffix.lower() != ".otpu"
            or not normalized.parent.is_dir()
        ):
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Template path must be an absolute .otpu path in an existing directory",
            )
        if graph_name not in self.graph_records:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin graph not found: {graph_name}",
            )
        if self.template_failure == "save_before":
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "fake template save failed")
        self._begin_operation()
        try:
            if self.operation_delay:
                time.sleep(self.operation_delay)
            normalized.write_bytes(
                b"OTPU\x00fake-origin-template\x00" + graph_name.encode("utf-8")
            )
            self.template_save_calls.append(FakeTemplateSaveCall(graph_name, normalized))
            if self.template_failure == "save_after_write":
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "fake template save failed after writing",
                )
            return AdapterTemplateSaveResult(graph_name, normalized)
        finally:
            self._end_operation()

    def create_graph_from_template(
        self,
        path: Path,
        book_name: str,
        sheet_name: str,
        x_column: str | None,
        y_columns: list[str],
    ) -> CreatedGraph:
        self._require_alive()
        normalized = Path(path).resolve(strict=False)
        if normalized.suffix.lower() != ".otpu":
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Template input path must have the .otpu suffix",
            )
        if not normalized.is_file() or normalized.stat().st_size == 0:
            raise OriginMCPError(
                ErrorCode.TEMPLATE_INCOMPATIBLE,
                "Origin template file is missing or empty",
            )
        columns = self.sheet_columns(book_name=book_name, sheet_name=sheet_name)
        requested = ([] if x_column is None else [x_column]) + list(y_columns)
        if any(column not in columns for column in requested):
            raise OriginMCPError(
                ErrorCode.TEMPLATE_INCOMPATIBLE,
                "Template bindings do not match the worksheet",
            )
        if self.template_failure == "create_before":
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "fake template create failed")
        self.template_create_calls.append(
            FakeTemplateCreateCall(
                normalized, book_name, sheet_name, x_column, list(y_columns)
            )
        )
        created = self.create_plot(
            sheet_name,
            PlotType.MULTI_CURVE,
            x_column,
            list(y_columns),
            None,
            book_name=book_name,
        )
        if self.template_failure == "create_after_graph":
            self.delete_graph(created.graph_name)
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "fake template create failed after graph creation",
            )
        return created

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
        self.smoothing_calls.clear()
        self.smoothing_artifacts.clear()
        self.template_save_calls.clear()
        self.template_create_calls.clear()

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

    def _begin_operation(self) -> None:
        with self._operation_lock:
            self._active_operations += 1
            self.max_concurrent_operations = max(
                self.max_concurrent_operations,
                self._active_operations,
            )

    def _end_operation(self) -> None:
        with self._operation_lock:
            self._active_operations -= 1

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

    @staticmethod
    def _unique_numbered_name(prefix: str, existing: set[str]) -> str:
        sequence = 1
        while f"{prefix}{sequence}" in existing:
            sequence += 1
        return f"{prefix}{sequence}"
