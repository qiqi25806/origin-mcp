from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from uuid import uuid4

import pandas as pd
import originpro as op
import pywintypes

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
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import PlotType


_COM_EXCEPTIONS = (OSError, RuntimeError, pywintypes.com_error)
_INSPECTION_EXCEPTIONS = _COM_EXCEPTIONS + (
    AttributeError,
    OverflowError,
    TypeError,
    ValueError,
)


@dataclass(frozen=True, slots=True)
class _PlotBinding:
    plot_name: str
    book_name: str | None
    sheet_name: str
    x: str | None
    y: str


@dataclass(frozen=True, slots=True)
class _GraphBinding:
    layer_name: str
    plots: list[_PlotBinding]


class OriginProAdapter:
    # OriginPro 1.1.15 accepts numeric plot IDs in GLayer.add_plot(). These
    # template/ID pairs follow Origin's Plot Type IDs reference table.
    PLOT_SPECS = {
        PlotType.LINE: ("line", 200),
        PlotType.SCATTER: ("scatter", 201),
        PlotType.LINE_SYMBOL: ("linesymb", 202),
        PlotType.COLUMN: ("column", 203),
        PlotType.AREA: ("area", 204),
        PlotType.HISTOGRAM: ("hist", 219),
        PlotType.BOX: ("box", 206),
        PlotType.MULTI_CURVE: ("line", 200),
    }

    def __init__(self) -> None:
        self._owns_instance = False
        self._responsive = False
        self._version: str | None = None
        self._visible = False
        self._project_path: Path | None = None
        self._dirty = False
        self._graph_bindings: dict[str, _GraphBinding] = {}

    def start(self, visible: bool) -> AdapterSession:
        if self._owns_instance:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "An independent Origin session is already running",
            )

        self._owns_instance = True
        try:
            op.set_show(visible)
            version = str(op.get_lt_str("$(@V)"))
            if not version:
                version = str(op.org_ver())
        except _COM_EXCEPTIONS as exc:
            try:
                op.exit()
            except _COM_EXCEPTIONS as cleanup_exc:
                self._responsive = False
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin failed to start and its independent instance "
                    f"could not be closed: {cleanup_exc}",
                ) from exc
            self._release_ownership()
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to start: {exc}",
            ) from exc

        self._responsive = True
        self._version = version
        self._visible = visible
        return AdapterSession(
            session_id=f"origin-{uuid4()}",
            version=version,
            visible=visible,
        )

    def status(self) -> AdapterStatus:
        if self._owns_instance:
            try:
                op.get_lt_str("%H")
                self._refresh_dirty()
            except _COM_EXCEPTIONS:
                self._responsive = False
            else:
                self._responsive = True

        return AdapterStatus(
            alive=self._responsive,
            version=self._version if self._responsive else None,
            visible=self._visible,
            project_path=self._project_path,
            dirty=self._dirty,
            owned=self._owns_instance,
        )

    def list_objects(self) -> list[AdapterObject]:
        self._require_responsive()
        return []

    def import_table(
        self,
        frame: pd.DataFrame,
        book_name: str,
        sheet_name: str,
    ) -> ImportedSheet:
        self._require_responsive()
        worksheet = None
        book = None
        try:
            worksheet = op.new_sheet("w", lname=book_name)
            if worksheet is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin did not create a worksheet for the import",
                )
            book = worksheet.get_book()
            worksheet.name = sheet_name
            worksheet.from_df(frame, addindex=False)
            roles = frame.attrs.get("origin_roles", {})
            x = roles.get("x")
            y = set(roles.get("y", []))
            if x is not None or y:
                designations = "".join(
                    "X" if column == x else "Y" if column in y else "N"
                    for column in frame.columns
                )
                worksheet.cols_axis(designations)
        except OriginMCPError:
            self._destroy_failed_import(book, worksheet)
            raise
        except _COM_EXCEPTIONS as exc:
            cleanup_error = self._destroy_failed_import(book, worksheet)
            message = f"Origin failed to import the data table: {exc}"
            if cleanup_error is not None:
                message += f"; cleanup also failed: {cleanup_error}"
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from exc

        self._mark_dirty()
        return ImportedSheet(
            book_name=book.name,
            sheet_name=worksheet.name,
        )

    def sheet_columns(
        self,
        sheet_name: str,
        book_name: str | None = None,
    ) -> list[str]:
        self._require_responsive()
        worksheet = self._find_worksheet(sheet_name, book_name)
        try:
            return [str(column) for column in worksheet.get_labels("L")]
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to read worksheet columns from {sheet_name}: {exc}",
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
        self._require_responsive()
        worksheet = self._find_worksheet(sheet_name, book_name)
        template, plot_code = self.PLOT_SPECS[plot_type]
        graph = None
        try:
            graph = op.new_graph(template=template)
            if graph is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin did not create a graph from template {template}",
                )
            layer = graph[0]
            plots = []
            for column in y:
                if x is None:
                    plot = layer.add_plot(
                        worksheet,
                        coly=column,
                        type=plot_code,
                    )
                else:
                    plot = layer.add_plot(
                        worksheet,
                        coly=column,
                        colx=x,
                        type=plot_code,
                    )
                if plot is None:
                    raise OriginMCPError(
                        ErrorCode.ORIGIN_ERROR,
                        f"Origin did not create a plot for column {column}",
                    )
                plots.append(plot)
            layer.rescale()
            if title is not None:
                graph.lname = title
            created = CreatedGraph(
                graph_name=graph.name,
                layer_name=layer.name,
                plot_names=[plot.name for plot in plots],
            )
        except OriginMCPError as exc:
            cleanup_error = self._destroy_failed_graph(graph)
            if cleanup_error is None:
                raise
            raise OriginMCPError(
                exc.code,
                f"{exc.message}; cleanup also failed: {cleanup_error}",
            ) from exc
        except _COM_EXCEPTIONS as exc:
            cleanup_error = self._destroy_failed_graph(graph)
            message = f"Origin failed to create the plot: {exc}"
            if cleanup_error is not None:
                message += f"; cleanup also failed: {cleanup_error}"
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from exc

        self._mark_dirty()
        self._graph_bindings[created.graph_name] = _GraphBinding(
            layer_name=created.layer_name,
            plots=[
                _PlotBinding(
                    plot_name=plot_name,
                    book_name=book_name,
                    sheet_name=sheet_name,
                    x=x,
                    y=column,
                )
                for plot_name, column in zip(
                    created.plot_names,
                    y,
                    strict=True,
                )
            ],
        )
        return created

    def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
        self._require_responsive()
        try:
            graph = op.find_graph(graph_name)
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to resolve graph {graph_name}: {exc}",
            ) from exc
        if graph is None:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin graph not found: {graph_name}",
            )
        try:
            recorded = self._graph_bindings[graph_name]
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin graph has no recorded binding: {graph_name}",
            ) from exc

        try:
            layers = []
            for layer in graph:
                actual_plots = layer.plot_list()
                plots = []
                for actual_plot in actual_plots:
                    binding = next(
                        (
                            item
                            for item in recorded.plots
                            if item.plot_name == actual_plot.name
                            and recorded.layer_name == layer.name
                        ),
                        None,
                    )
                    if binding is None:
                        raise OriginMCPError(
                            ErrorCode.ORIGIN_ERROR,
                            "Origin graph structure does not match its recorded bindings",
                        )
                    worksheet = self._find_worksheet(
                        binding.sheet_name,
                        binding.book_name,
                    )
                    columns = [str(item) for item in worksheet.get_labels("L")]
                    if binding.y not in columns or (
                        binding.x is not None and binding.x not in columns
                    ):
                        raise OriginMCPError(
                            ErrorCode.OBJECT_NOT_FOUND,
                            f"Origin source binding not found for plot {binding.plot_name}",
                        )
                    plots.append(
                        AdapterPlotInspection(
                            plot_name=actual_plot.name,
                            book_name=binding.book_name,
                            sheet_name=binding.sheet_name,
                            x=binding.x,
                            y=binding.y,
                            y_values=list(worksheet.to_list(binding.y)),
                            style=AdapterPlotStyle(
                                color=self._inspection_color(actual_plot.color),
                                symbol_kind=self._inspection_integer(
                                    actual_plot.symbol_kind,
                                    "symbol kind",
                                ),
                                symbol_size=float(actual_plot.symbol_size),
                                transparency=float(actual_plot.transparency),
                            ),
                        )
                    )
                x_axis = layer.axis("x")
                y_axis = layer.axis("y")
                layers.append(
                    AdapterLayerInspection(
                        layer_name=layer.name,
                        x_axis=AdapterAxisInspection(
                            limits=tuple(float(value) for value in x_axis.limits),
                            scale=self._inspection_integer(
                                x_axis.scale,
                                "X axis scale",
                            ),
                        ),
                        y_axis=AdapterAxisInspection(
                            limits=tuple(float(value) for value in y_axis.limits),
                            scale=self._inspection_integer(
                                y_axis.scale,
                                "Y axis scale",
                            ),
                        ),
                        plots=plots,
                    )
                )
            return AdapterGraphInspection(graph_name=graph.name, layers=layers)
        except OriginMCPError:
            raise
        except _INSPECTION_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to inspect graph {graph_name}: {exc}",
            ) from exc

    @staticmethod
    def _inspection_integer(value: object, field: str) -> int:
        if isinstance(value, bool):
            raise ValueError(f"Origin returned an invalid {field}")
        numeric = float(value)
        if not math.isfinite(numeric) or not numeric.is_integer():
            raise ValueError(f"Origin returned an invalid {field}")
        return int(numeric)

    @staticmethod
    def _inspection_color(value: object) -> tuple[int, int, int]:
        color = tuple(value)
        if (
            len(color) != 3
            or any(
                isinstance(channel, bool)
                or not isinstance(channel, int)
                or not 0 <= channel <= 255
                for channel in color
            )
        ):
            raise ValueError("Origin returned an invalid plot color")
        return color

    def save(self, path: Path) -> None:
        self._require_responsive()
        try:
            saved = op.save(str(path))
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to save the project to {path}: {exc}",
            ) from exc
        if not saved:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to save the project to {path}",
            )
        self._project_path = Path(path).resolve(strict=False)
        self._dirty = False

    def close(self, discard: bool) -> None:
        self._require_owned_instance()
        if not discard:
            if self._dirty:
                raise OriginMCPError(
                    ErrorCode.SESSION_DIRTY,
                    "Origin session contains unsaved changes",
                )
            if not self._responsive:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin project state cannot be verified before close",
                )
            try:
                self._refresh_dirty()
            except _COM_EXCEPTIONS as exc:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin project state could not be checked before close: {exc}",
                ) from exc
            if self._dirty:
                raise OriginMCPError(
                    ErrorCode.SESSION_DIRTY,
                    "Origin session contains unsaved changes",
                )
        try:
            op.exit()
        except _COM_EXCEPTIONS as exc:
            self._responsive = False
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to close its independent instance: {exc}",
            ) from exc
        self._release_ownership()

    def _require_owned_instance(self) -> None:
        if not self._owns_instance:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )

    def _require_responsive(self) -> None:
        self._require_owned_instance()
        if not self._responsive:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unresponsive",
            )

    def _mark_dirty(self) -> None:
        self._require_responsive()
        self._dirty = True

    def _refresh_dirty(self) -> None:
        self._dirty = self._dirty or bool(op.po.GetIsModified())

    def _release_ownership(self) -> None:
        self._owns_instance = False
        self._responsive = False
        self._version = None
        self._visible = False
        self._project_path = None
        self._dirty = False
        self._graph_bindings.clear()

    @staticmethod
    def _find_worksheet(sheet_name: str, book_name: str | None = None):
        source_range = (
            sheet_name if book_name is None else f"[{book_name}]{sheet_name}"
        )
        try:
            worksheet = op.find_sheet("w", source_range)
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to resolve worksheet {source_range}: {exc}",
            ) from exc
        if worksheet is None:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin worksheet not found: {source_range}",
            )
        return worksheet

    @staticmethod
    def _destroy_failed_graph(graph: object | None) -> BaseException | None:
        if graph is None:
            return None
        try:
            graph.destroy()
        except _COM_EXCEPTIONS as exc:
            return exc
        return None

    @staticmethod
    def _destroy_failed_import(
        book: object | None,
        worksheet: object | None,
    ) -> BaseException | None:
        target = book if book is not None else worksheet
        if target is None:
            return None
        try:
            target.destroy()
        except _COM_EXCEPTIONS as exc:
            return exc
        return None
