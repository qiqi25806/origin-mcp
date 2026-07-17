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
    AdapterSmoothResult,
    AdapterTemplateSaveResult,
    CreatedGraph,
    ImportedSheet,
)
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import PlotType, SmoothMethod


_COM_EXCEPTIONS = (OSError, RuntimeError, pywintypes.com_error)
_INSPECTION_EXCEPTIONS = _COM_EXCEPTIONS + (
    AttributeError,
    OverflowError,
    TypeError,
    ValueError,
)
_STYLE_EXCEPTIONS = _INSPECTION_EXCEPTIONS + (KeyError,)

_FONT_EXPRESSIONS = {
    "Arial": "font(Arial)",
    "Times New Roman": "font(Times New Roman)",
    "Calibri": "font(Calibri)",
}
_LINE_STYLE_IDS = {"solid": 0, "dash": 1, "dot": 2, "dash_dot": 3}
_SYMBOL_KIND_IDS = {
    "none": 0,
    "square": 1,
    "circle": 2,
    "triangle_up": 3,
    "triangle_down": 4,
    "diamond": 5,
}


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


@dataclass(frozen=True, slots=True)
class _GraphPageSnapshot:
    short_name: str
    handle: object
    long_name: str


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
    _EXPORT_PATH_VARIABLE = "__MCP_EXPORT_PATH"
    _EXPORT_FILENAME_VARIABLE = "__MCP_EXPORT_FILENAME"
    _VECTOR_EXPORT_COMMANDS = {
        "pdf": (
            "expGraph -sw type:=pdf export:=page "
            "path:=__MCP_EXPORT_PATH$ filename:=__MCP_EXPORT_FILENAME$ "
            "overwrite:=replace;"
        ),
        "svg": (
            "expGraph -sw type:=svg export:=page "
            "path:=__MCP_EXPORT_PATH$ filename:=__MCP_EXPORT_FILENAME$ "
            "overwrite:=replace;"
        ),
    }
    _SMOOTH_SOURCE_VARIABLE = "__MCP_SMOOTH_SOURCE_COL"
    _SMOOTH_DEST_VARIABLE = "__MCP_SMOOTH_DEST_COL"
    _SMOOTH_WINDOW_VARIABLE = "__MCP_SMOOTH_WINDOW"
    _SMOOTH_ORDER_VARIABLE = "__MCP_SMOOTH_ORDER"
    _SMOOTH_FRACTION_VARIABLE = "__MCP_SMOOTH_FRACTION"
    _SMOOTH_VARIABLES = (
        _SMOOTH_SOURCE_VARIABLE,
        _SMOOTH_DEST_VARIABLE,
        _SMOOTH_WINDOW_VARIABLE,
        _SMOOTH_ORDER_VARIABLE,
        _SMOOTH_FRACTION_VARIABLE,
    )
    _SMOOTH_COMMANDS = {
        SmoothMethod.MOVING_AVERAGE: (
            "smooth iy:=col(__MCP_SMOOTH_SOURCE_COL) method:=aav "
            "npts:=__MCP_SMOOTH_WINDOW oy:=col(__MCP_SMOOTH_DEST_COL);"
        ),
        SmoothMethod.SAVITZKY_GOLAY: (
            "smooth iy:=col(__MCP_SMOOTH_SOURCE_COL) method:=sg "
            "npts:=__MCP_SMOOTH_WINDOW polyorder:=__MCP_SMOOTH_ORDER "
            "oy:=col(__MCP_SMOOTH_DEST_COL);"
        ),
        SmoothMethod.LOWESS: (
            "smooth iy:=col(__MCP_SMOOTH_SOURCE_COL) method:=lw prop:=prop "
            "span:=__MCP_SMOOTH_FRACTION oy:=col(__MCP_SMOOTH_DEST_COL);"
        ),
    }
    _TEMPLATE_DIR_VARIABLE = "__MCP_TEMPLATE_DIR"
    _TEMPLATE_STEM_VARIABLE = "__MCP_TEMPLATE_STEM"
    _TEMPLATE_SAVE_COMMAND = (
        "template_saveas filepath:=__MCP_TEMPLATE_DIR$ "
        "template:=__MCP_TEMPLATE_STEM$ ftype:=0 emf:=0 bmp:=0 "
        "asksave:=0 loadsys:=0;"
    )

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

    def save_graph_template(
        self,
        graph_name: str,
        path: Path,
    ) -> AdapterTemplateSaveResult:
        self._require_responsive()
        requested = Path(path)
        normalized = requested.resolve(strict=False)
        if (
            not requested.is_absolute()
            or requested.suffix.lower() != ".otpu"
            or not normalized.parent.is_dir()
            or requested.is_symlink()
            or requested.exists()
        ):
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Template path must be an absolute .otpu path in an existing directory",
            )
        graph = self._find_exact_graph(graph_name)
        preview_paths = [normalized.with_suffix(".emf"), normalized.with_suffix(".bmp")]
        preview_sentinels: dict[Path, tuple[bool, bytes | None]] = {}
        try:
            for preview in preview_paths:
                exists = preview.exists() or preview.is_symlink()
                preview_sentinels[preview] = (
                    exists,
                    (
                        preview.read_bytes()
                        if preview.is_file() and not preview.is_symlink()
                        else None
                    ),
                )
        except OSError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin template preview ownership could not be recorded: {exc}",
            ) from exc
        primary: BaseException | None = None
        result: AdapterTemplateSaveResult | None = None
        cleanup_errors: list[BaseException] = []
        variable_cleanup_errors: list[BaseException] = []
        preview_cleanup_errors: list[BaseException] = []
        try:
            graph.activate()
            op.LT_set_str(self._TEMPLATE_DIR_VARIABLE, str(normalized.parent))
            op.LT_set_str(self._TEMPLATE_STEM_VARIABLE, normalized.stem)
            graph.LT_execute(self._TEMPLATE_SAVE_COMMAND)
            self._verify_template_previews(preview_sentinels)
            if (
                normalized.is_symlink()
                or not normalized.is_file()
                or normalized.stat().st_size <= 0
            ):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin did not create the exact non-empty OTPU output",
                )
            result = AdapterTemplateSaveResult(graph_name, normalized)
        except OriginMCPError as exc:
            primary = exc
        except Exception as exc:
            primary = OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to save graph template: {exc}",
            )
            primary.__cause__ = exc
        finally:
            for variable in (
                self._TEMPLATE_STEM_VARIABLE,
                self._TEMPLATE_DIR_VARIABLE,
            ):
                try:
                    op.LT_set_str(variable, "")
                except Exception as exc:
                    variable_cleanup_errors.append(exc)
            preview_cleanup_errors.extend(
                self._cleanup_template_previews(preview_sentinels)
            )
            if primary is None and variable_cleanup_errors:
                cleanup_cause = variable_cleanup_errors.pop(0)
                primary = OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin template variable cleanup failed: {cleanup_cause}",
                )
                primary.__cause__ = cleanup_cause
            elif primary is None and preview_cleanup_errors:
                cleanup_cause = preview_cleanup_errors.pop(0)
                primary = OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin template preview cleanup failed: {cleanup_cause}",
                )
                primary.__cause__ = cleanup_cause
            cleanup_errors.extend(variable_cleanup_errors)
            cleanup_errors.extend(preview_cleanup_errors)
            if primary is not None:
                try:
                    if normalized.exists() or normalized.is_symlink():
                        normalized.unlink()
                except Exception as exc:
                    cleanup_errors.append(exc)
        if primary is None:
            assert result is not None
            return result
        message = primary.message if isinstance(primary, OriginMCPError) else str(primary)
        if cleanup_errors:
            message += "; cleanup also failed: " + "; ".join(map(str, cleanup_errors))
        if isinstance(primary, OriginMCPError):
            if not cleanup_errors:
                raise primary
            raise OriginMCPError(primary.code, message) from primary
        raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from primary

    def create_graph_from_template(
        self,
        path: Path,
        book_name: str,
        sheet_name: str,
        x_column: str | None,
        y_columns: list[str],
    ) -> CreatedGraph:
        self._require_responsive()
        requested = Path(path)
        normalized = requested.resolve(strict=False)
        if (
            not requested.is_absolute()
            or requested.suffix.lower() != ".otpu"
            or requested.is_symlink()
            or not normalized.is_file()
            or normalized.stat().st_size <= 0
        ):
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Template input must be an exact non-empty managed .otpu file",
            )
        worksheet = self._find_worksheet(sheet_name, book_name)
        try:
            labels = [str(item) for item in worksheet.get_labels("L")]
        except Exception as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to read template source columns: {exc}",
            ) from exc
        required = ([] if x_column is None else [x_column]) + list(y_columns)
        if not y_columns or any(item not in labels for item in required):
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                "Origin template source column was not found",
            )
        x_index = None if x_column is None else labels.index(x_column)
        y_indices = [labels.index(item) for item in y_columns]
        graph = None
        owns_graph = False
        graph_cleanup_errors: list[BaseException] = []
        before_dirty = self._dirty
        try:
            before_pages = self._snapshot_graph_pages()
            before_by_name = {page.short_name: page for page in before_pages}
            if len(before_by_name) != len(before_pages):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin returned duplicate pre-existing graph short names",
                )
            ownership_marker = f"__MCP_TEMPLATE_{uuid4().hex}"
            graph = op.new_graph(
                lname=ownership_marker,
                template=str(normalized),
            )
            if graph is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin did not create a graph from the managed template",
                )
            returned_handle = getattr(graph, "obj", graph)
            graph_name_error: Exception | None = None
            try:
                graph_name = self._require_origin_short_name(graph, "graph")
            except Exception as exc:
                graph_name = None
                graph_name_error = exc
            reused_page = before_by_name.get(graph_name) if graph_name is not None else None
            if reused_page is not None:
                try:
                    graph.lname = reused_page.long_name
                except Exception as exc:
                    graph_cleanup_errors.append(exc)
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin did not return an independently created graph candidate",
                )
            marker_matches = graph.lname == ownership_marker
            for page in before_pages:
                if self._same_origin_object(returned_handle, page.handle):
                    reused_page = page
                    break
            if reused_page is not None:
                try:
                    graph.lname = reused_page.long_name
                except Exception as exc:
                    graph_cleanup_errors.append(exc)
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin did not return an independently created graph candidate",
                )
            owns_graph = marker_matches
            if graph_name_error is not None:
                raise graph_name_error
            assert graph_name is not None
            after_pages = self._snapshot_graph_pages()
            self._verify_new_graph_identity(
                graph, graph_name, before_pages, after_pages
            )
            graph.lname = ""
            if graph_name in self._graph_bindings:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "New Origin graph short name conflicts with a recorded binding",
                )
            layers = list(graph)
            if len(layers) != 1:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Managed template must create exactly one graph layer",
                )
            layer = layers[0]
            layer_name = self._require_origin_short_name(layer, "layer")
            if layer.plot_list():
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Managed template layer must not contain placeholder plots",
                )
            plots = []
            for y_index in y_indices:
                kwargs = {"coly": y_index, "type": "?"}
                if x_index is not None:
                    kwargs["colx"] = x_index
                plot = layer.add_plot(worksheet, **kwargs)
                if plot is None:
                    raise OriginMCPError(
                        ErrorCode.ORIGIN_ERROR,
                        "Origin did not bind a requested template plot",
                    )
                plots.append(plot)
            layer.rescale()
            actual_plots = layer.plot_list()
            if not self._same_origin_sequence(actual_plots, plots):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin template layer plots do not exactly match requested bindings",
                )
            plot_names = [self._require_origin_short_name(plot, "plot") for plot in plots]
            if len(plot_names) != len(y_columns) or len(set(plot_names)) != len(plot_names):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin template plot identities do not match requested bindings",
                )
            created = CreatedGraph(graph_name, layer_name, plot_names)
            self._mark_dirty()
            self._graph_bindings[created.graph_name] = _GraphBinding(
                layer_name=created.layer_name,
                plots=[
                    _PlotBinding(name, book_name, sheet_name, x_column, y_column)
                    for name, y_column in zip(plot_names, y_columns, strict=True)
                ],
            )
            return created
        except OriginMCPError as exc:
            cleanup = self._destroy_failed_graph(graph if owns_graph else None)
            if cleanup is not None:
                graph_cleanup_errors.append(cleanup)
            self._dirty = before_dirty
            if not graph_cleanup_errors:
                raise
            error = OriginMCPError(
                exc.code,
                f"{exc.message}; cleanup also failed: "
                + "; ".join(map(str, graph_cleanup_errors)),
            )
            raise error from exc
        except Exception as exc:
            cleanup = self._destroy_failed_graph(graph if owns_graph else None)
            if cleanup is not None:
                graph_cleanup_errors.append(cleanup)
            self._dirty = before_dirty
            message = f"Origin failed to create graph from template: {exc}"
            if graph_cleanup_errors:
                message += "; cleanup also failed: " + "; ".join(
                    map(str, graph_cleanup_errors)
                )
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from exc

    def edit_graph(
        self,
        graph_name: str,
        layer_names: list[str],
        plot_names: list[str],
        style: dict[str, object],
    ) -> None:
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
            layers = list(graph)
            actual_layer_names = [layer.name for layer in layers]
            plots = [plot for layer in layers for plot in layer.plot_list()]
            actual_plot_names = [plot.name for plot in plots]
            if (
                graph.name != graph_name
                or actual_layer_names != layer_names
                or actual_plot_names != plot_names
            ):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin graph structure does not match registered objects",
                )
        except OriginMCPError:
            raise
        except _STYLE_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to validate graph {graph_name} before styling: {exc}",
            ) from exc

        applied: list[str] = []
        if style:
            # A later property may fail after earlier properties have already
            # mutated Origin, so dirty state must be conservative.
            self._mark_dirty()
        for key, value in style.items():
            try:
                self._apply_graph_style_key(graph, layers, plots, key, value)
            except _STYLE_EXCEPTIONS as exc:
                context = ", ".join(applied) if applied else "none"
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin graph style update failed; "
                    f"applied: {context}; failed: {key}; error: {exc}",
                ) from exc
            applied.append(key)

    @staticmethod
    def _apply_graph_style_key(graph, layers, plots, key: str, value: object) -> None:
        if key == "canvas_width_inches":
            graph.obj.SetWidth(float(value))
            return
        if key == "canvas_height_inches":
            graph.obj.SetHeight(float(value))
            return
        if key in {"x_min", "x_max", "y_min", "y_max"}:
            axis_name, bound = key.split("_", 1)
            argument = "begin" if bound == "min" else "end"
            for layer in layers:
                layer.axis(axis_name).set_limits(**{argument: float(value)})
            return
        if key in {"x_scale", "y_scale"}:
            axis_name = key[0]
            for layer in layers:
                layer.axis(axis_name).scale = str(value)
            return
        if key == "font_family":
            # Font names never enter this expression dynamically: the validated
            # enum selects one of these fixed constants.
            font_index = int(op.lt_int(_FONT_EXPRESSIONS[str(value)]))
            for layer in layers:
                layer.set_int("x.label.font", font_index)
                layer.set_int("y.label.font", font_index)
                for name in ("xb", "yl", "legend"):
                    label = layer.label(name)
                    if label is not None:
                        label.set_int("font", font_index)
            return
        if key == "font_size":
            size = float(value)
            for layer in layers:
                layer.set_float("x.label.pt", size)
                layer.set_float("y.label.pt", size)
                for name in ("xb", "yl", "legend"):
                    label = layer.label(name)
                    if label is not None:
                        label.set_float("fsize", size)
            return
        if key == "title":
            graph.lname = str(value)
            return
        if key in {"x_title", "y_title"}:
            label_name = "xb" if key == "x_title" else "yl"
            for layer in layers:
                label = layer.label(label_name)
                if label is None:
                    raise ValueError(f"Origin graph has no {label_name} axis-title label")
                label.text = str(value)
            return
        if key == "legend_visible":
            for layer in layers:
                label = layer.label("legend")
                if label is None:
                    if bool(value):
                        raise ValueError("Origin graph has no legend label")
                    continue
                label.show = bool(value)
            return
        if key in {"x_grid_visible", "y_grid_visible"}:
            axis_name = key[0]
            for layer in layers:
                layer.set_int(f"{axis_name}.showgrids", int(bool(value)))
            return
        if key == "line_color":
            color = int(op.ocolor(str(value)))
            command = f"-cl {color}"
            for plot in plots:
                plot.set_cmd(command)
            return
        if key == "line_style":
            command = f"-d {_LINE_STYLE_IDS[str(value)]}"
            for plot in plots:
                plot.set_cmd(command)
            return
        if key == "line_width":
            command = f"-wp {float(value):g}"
            for plot in plots:
                plot.set_cmd(command)
            return
        if key == "symbol_kind":
            kind = _SYMBOL_KIND_IDS[str(value)]
            for plot in plots:
                plot.symbol_kind = kind
            return
        if key == "symbol_size":
            size = float(value)
            for plot in plots:
                plot.symbol_size = size
            return
        if key == "symbol_color":
            color = int(op.ocolor(str(value)))
            command = f"-cse {color}"
            for plot in plots:
                plot.set_cmd(command)
            return
        raise ValueError(f"Unsupported graph style field: {key}")

    def delete_graph(self, graph_name: str) -> None:
        self._require_responsive()
        try:
            graph = op.find_graph(graph_name)
            if graph is None or graph.name != graph_name:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin graph not found: {graph_name}",
                )
            graph.destroy()
        except OriginMCPError:
            raise
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to delete graph {graph_name}: {exc}",
            ) from exc
        self._graph_bindings.pop(graph_name, None)
        self._mark_dirty()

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
        self._require_responsive()
        self._validate_smoothing_parameters(
            method, window, polynomial_order, fraction
        )
        worksheet = self._find_worksheet(sheet_name, book_name)
        graph = self._find_exact_graph(graph_name)
        try:
            recorded = self._graph_bindings[graph_name]
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin graph has no recorded binding: {graph_name}",
            ) from exc
        layer = next(
            (item for item in graph if item.name == layer_name),
            None,
        )
        source = next(
            (
                item
                for item in recorded.plots
                if item.plot_name == source_plot_name
            ),
            None,
        )
        if (
            layer is None
            or recorded.layer_name != layer_name
            or source is None
            or source.book_name != book_name
            or source.sheet_name != sheet_name
            or source.x != x
            or source.y != y
        ):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin smoothing source does not match its registered binding",
            )
        labels = [str(item) for item in worksheet.get_labels("L")]
        try:
            source_index = labels.index(y)
            x_index = None if x is None else labels.index(x)
        except ValueError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                "Origin smoothing source column was not found",
            ) from exc

        destination_name = self._unique_smoothing_column(labels)
        destination_index = len(labels)
        dirty_before = self._dirty
        result_plot = None
        primary_error: BaseException | None = None
        cleanup_error: BaseException | None = None
        variables = (
            source_index + 1,
            destination_index + 1,
            0 if window is None else window,
            0 if polynomial_order is None else polynomial_order,
            0.0 if fraction is None else fraction,
        )
        try:
            worksheet.cols = destination_index + 1
            worksheet.set_label(destination_index, destination_name, "L")
            worksheet.activate()
            for variable, value in zip(self._SMOOTH_VARIABLES, variables, strict=True):
                op.set_lt_var(variable, value)
            worksheet.lt_exec(self._SMOOTH_COMMANDS[method])
            values = worksheet.to_list(destination_index)
            if not any(self._usable_numeric(value) for value in values):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin smoothing did not create a usable result column",
                )
            plot_kwargs = {"colx": x_index} if x_index is not None else {}
            result_plot = layer.add_plot(
                worksheet,
                coly=destination_index,
                type=200,
                **plot_kwargs,
            )
            if result_plot is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin smoothing did not create a result plot",
                )
            layer.rescale()
        except Exception as exc:
            primary_error = exc
        finally:
            for variable in reversed(self._SMOOTH_VARIABLES):
                try:
                    op.set_lt_var(variable, 0)
                except Exception as exc:
                    if cleanup_error is None:
                        cleanup_error = exc

        if primary_error is not None:
            object_cleanup = self._cleanup_smoothing_objects(
                worksheet, layer, result_plot, destination_index
            )
            if cleanup_error is None:
                cleanup_error = object_cleanup
            message = f"Origin failed to smooth plot {source_plot_name}: {primary_error}"
            if cleanup_error is not None:
                message += f"; cleanup also failed: {cleanup_error}"
            if isinstance(primary_error, OriginMCPError):
                raise OriginMCPError(primary_error.code, message) from primary_error
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from primary_error
        if cleanup_error is not None:
            object_cleanup = self._cleanup_smoothing_objects(
                worksheet, layer, result_plot, destination_index
            )
            message = f"Origin smoothing private-variable cleanup failed: {cleanup_error}"
            if object_cleanup is not None:
                message += f"; output cleanup also failed: {object_cleanup}"
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from cleanup_error

        created_binding = None
        try:
            result_plot_name = result_plot.name
            if type(result_plot_name) is not str or not result_plot_name:
                raise ValueError("Origin returned an invalid smoothing plot identity")
            result = AdapterSmoothResult(
                book_name=book_name,
                sheet_name=sheet_name,
                graph_name=graph_name,
                layer_name=layer_name,
                result_column_name=destination_name,
                result_plot_name=result_plot_name,
            )
            created_binding = _PlotBinding(
                plot_name=result.result_plot_name,
                book_name=book_name,
                sheet_name=sheet_name,
                x=x,
                y=destination_name,
            )
            recorded.plots.append(created_binding)
            self._mark_dirty()
            return result
        except Exception as exc:
            cleanup_errors: list[str] = []
            if created_binding is not None:
                try:
                    recorded.plots[:] = [
                        item for item in recorded.plots if item is not created_binding
                    ]
                except Exception as cleanup_exc:
                    cleanup_errors.append(str(cleanup_exc))
            object_cleanup = self._cleanup_smoothing_objects(
                worksheet, layer, result_plot, destination_index
            )
            if object_cleanup is not None:
                cleanup_errors.append(str(object_cleanup))
            self._dirty = dirty_before
            message = f"Origin smoothing post-creation verification failed: {exc}"
            if cleanup_errors:
                message += "; cleanup also failed: " + "; ".join(cleanup_errors)
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from exc

    def cleanup_smoothing(self, result: AdapterSmoothResult) -> None:
        self._require_responsive()
        worksheet = self._find_worksheet(result.sheet_name, result.book_name)
        graph = self._find_exact_graph(result.graph_name)
        layer = next(
            (item for item in graph if item.name == result.layer_name),
            None,
        )
        if layer is None:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin layer not found: {result.layer_name}",
            )
        labels = [str(item) for item in worksheet.get_labels("L")]
        try:
            column_index = labels.index(result.result_column_name)
        except ValueError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin column not found: {result.result_column_name}",
            ) from exc
        result_plot = next(
            (
                item
                for item in layer.plot_list()
                if item.name == result.result_plot_name
            ),
            None,
        )
        cleanup_error = self._cleanup_smoothing_objects(
            worksheet, layer, result_plot, column_index
        )
        if cleanup_error is not None:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin smoothing cleanup failed: {cleanup_error}",
            ) from cleanup_error
        recorded = self._graph_bindings.get(result.graph_name)
        if recorded is not None:
            recorded.plots[:] = [
                item
                for item in recorded.plots
                if item.plot_name != result.result_plot_name
            ]
        self._mark_dirty()

    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        self._require_responsive()
        target = Path(path)
        if not target.is_absolute():
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Origin graph export requires an absolute output path",
            )
        suffix = target.suffix.lower()
        expected_extensions = {
            "png": {".png"},
            "tiff": {".tif", ".tiff"},
            "pdf": {".pdf"},
            "svg": {".svg"},
        }
        if format not in expected_extensions or suffix not in expected_extensions[format]:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Invalid Origin graph export format or extension: {format} {suffix}",
            )
        if width is not None and (
            isinstance(width, bool) or not isinstance(width, int) or width <= 0
        ):
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Origin graph export width must be a positive integer",
            )
        try:
            graph = op.find_graph(graph_name)
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to resolve graph {graph_name}: {exc}",
            ) from exc
        if graph is None or graph.name != graph_name:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin graph not found: {graph_name}",
            )

        if format in {"png", "tiff"}:
            origin_type = suffix[1:]
            try:
                written = graph.save_fig(
                    str(target),
                    type=origin_type,
                    replace=True,
                    width=0 if width is None else width,
                )
            except _INSPECTION_EXCEPTIONS as exc:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin failed to export graph {graph_name} to {target}: {exc}",
                ) from exc
            if not written:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin failed to export graph {graph_name} to {target}",
                )
            if Path(written).resolve(strict=False) != target.resolve(strict=False):
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin exported the graph to an unexpected path: "
                    f"{written}",
                )
            return

        if width is not None:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Origin {format} export does not accept pixel width",
            )
        self._export_vector_graph(graph, graph_name, target, format)

    @classmethod
    def _export_vector_graph(
        cls,
        graph,
        graph_name: str,
        target: Path,
        format: str,
    ) -> None:
        primary_error: BaseException | None = None
        cleanup_error: BaseException | None = None
        try:
            if not op.po.LT_set_str(cls._EXPORT_PATH_VARIABLE, str(target.parent)):
                raise ValueError("Origin rejected the private export path variable")
            if not op.po.LT_set_str(cls._EXPORT_FILENAME_VARIABLE, target.stem):
                raise ValueError("Origin rejected the private export filename variable")
            graph.activate()
            graph.obj.LT_execute(cls._VECTOR_EXPORT_COMMANDS[format])
        except _INSPECTION_EXCEPTIONS as exc:
            primary_error = exc
        finally:
            for variable in (
                cls._EXPORT_FILENAME_VARIABLE,
                cls._EXPORT_PATH_VARIABLE,
            ):
                try:
                    if not op.po.LT_set_str(variable, ""):
                        raise ValueError(
                            f"Origin rejected cleanup of private variable {variable}"
                        )
                except _INSPECTION_EXCEPTIONS as exc:
                    if cleanup_error is None:
                        cleanup_error = exc

        if primary_error is not None:
            message = f"Origin failed to export graph {graph_name} to {target}: {primary_error}"
            if cleanup_error is not None:
                message += f"; private variable cleanup also failed: {cleanup_error}"
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from primary_error
        if cleanup_error is not None:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin graph export completed but private variable cleanup failed: "
                f"{cleanup_error}",
            ) from cleanup_error

    @staticmethod
    def _inspection_integer(value: object, field: str) -> int:
        if isinstance(value, bool):
            raise ValueError(f"Origin returned an invalid {field}")
        numeric = float(value)
        if not math.isfinite(numeric) or not numeric.is_integer():
            raise ValueError(f"Origin returned an invalid {field}")
        return int(numeric)

    @staticmethod
    def _validate_smoothing_parameters(
        method: SmoothMethod,
        window: int | None,
        polynomial_order: int | None,
        fraction: float | None,
    ) -> None:
        valid = False
        if method is SmoothMethod.MOVING_AVERAGE:
            valid = (
                type(window) is int
                and window > 0
                and polynomial_order is None
                and fraction is None
            )
        elif method is SmoothMethod.SAVITZKY_GOLAY:
            valid = (
                type(window) is int
                and window > 0
                and window % 2 == 1
                and type(polynomial_order) is int
                and 0 <= polynomial_order < window
                and fraction is None
            )
        elif method is SmoothMethod.LOWESS:
            valid = (
                window is None
                and polynomial_order is None
                and type(fraction) in (int, float)
                and math.isfinite(float(fraction))
                and 0 < fraction <= 1
            )
        if not valid:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Invalid method-specific Origin smoothing parameters",
            )

    @staticmethod
    def _unique_smoothing_column(labels: list[str]) -> str:
        while True:
            candidate = f"MCP_Smooth_{uuid4().hex[:12]}"
            if candidate not in labels:
                return candidate

    @staticmethod
    def _usable_numeric(value: object) -> bool:
        if isinstance(value, bool):
            return False
        try:
            return math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _cleanup_smoothing_objects(
        worksheet: object,
        layer: object,
        result_plot: object | None,
        destination_index: int,
    ) -> BaseException | None:
        cleanup_error = None
        if result_plot is not None:
            try:
                layer.remove_plot(result_plot)
            except Exception as exc:
                cleanup_error = exc
        try:
            if destination_index < worksheet.cols:
                worksheet.del_col(destination_index)
        except Exception as exc:
            if cleanup_error is None:
                cleanup_error = exc
        return cleanup_error

    @staticmethod
    def _find_exact_graph(graph_name: str):
        try:
            graph = op.find_graph(graph_name)
        except Exception as exc:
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
            exact = graph.name == graph_name
        except Exception as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to verify graph {graph_name}: {exc}",
            ) from exc
        if not exact:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin graph not found: {graph_name}",
            )
        return graph

    @staticmethod
    def _verify_template_previews(
        sentinels: dict[Path, tuple[bool, bytes | None]],
    ) -> None:
        changed: list[Path] = []
        inspection_errors: list[BaseException] = []
        for path, (existed, before) in sentinels.items():
            try:
                if not existed:
                    if path.exists() or path.is_symlink():
                        changed.append(path)
                    continue
                if before is None:
                    if not path.exists() and not path.is_symlink():
                        changed.append(path)
                    continue
                current = (
                    path.read_bytes()
                    if path.is_file() and not path.is_symlink()
                    else None
                )
                if current != before:
                    changed.append(path)
            except Exception as exc:
                changed.append(path)
                inspection_errors.append(exc)
        if changed:
            message = "Origin template save changed an unexpected preview sibling"
            if inspection_errors:
                message += "; preview inspection also failed: " + "; ".join(
                    str(item) for item in inspection_errors
                )
            error = OriginMCPError(ErrorCode.ORIGIN_ERROR, message)
            if inspection_errors:
                raise error from inspection_errors[0]
            raise error

    @staticmethod
    def _cleanup_template_previews(
        sentinels: dict[Path, tuple[bool, bytes | None]],
    ) -> list[BaseException]:
        errors: list[BaseException] = []
        for path, (existed, before) in sentinels.items():
            try:
                if not existed:
                    if path.is_file() and not path.is_symlink():
                        path.unlink()
                    continue
                if before is None:
                    continue
                current = (
                    path.read_bytes()
                    if path.is_file() and not path.is_symlink()
                    else None
                )
                if current != before:
                    if not path.is_symlink() and not path.is_dir():
                        path.write_bytes(before)
                    else:
                        errors.append(
                            RuntimeError(
                                f"Cannot safely restore preview sentinel: {path}"
                            )
                        )
            except Exception as exc:
                errors.append(exc)
        return errors

    @classmethod
    def _snapshot_graph_pages(cls) -> list[_GraphPageSnapshot]:
        pages = list(op.pages("g"))
        snapshot: list[_GraphPageSnapshot] = []
        for page in pages:
            long_name = page.lname
            if type(long_name) is not str:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin returned an invalid graph long name",
                )
            snapshot.append(
                _GraphPageSnapshot(
                    short_name=cls._require_origin_short_name(page, "graph"),
                    handle=getattr(page, "obj", page),
                    long_name=long_name,
                )
            )
        return snapshot

    @classmethod
    def _verify_new_graph_identity(
        cls,
        graph: object,
        graph_name: str,
        before: list[_GraphPageSnapshot],
        after: list[_GraphPageSnapshot],
    ) -> None:
        before_names = [page.short_name for page in before]
        after_names = [page.short_name for page in after]
        new_names = [name for name in after_names if name not in before_names]
        if (
            len(set(before_names)) != len(before_names)
            or len(set(after_names)) != len(after_names)
            or len(after) != len(before) + 1
            or new_names != [graph_name]
            or graph_name in before_names
        ):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin did not return a genuinely new graph page",
            )
        returned_handle = getattr(graph, "obj", graph)
        matching_handles = [
            page.handle for page in after if page.short_name == graph_name
        ]
        if len(matching_handles) != 1 or not cls._same_origin_object(
            matching_handles[0], returned_handle
        ):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin returned a graph identity that does not match the new page",
            )

    @staticmethod
    def _require_origin_short_name(item: object, label: str) -> str:
        name = item.name
        if type(name) is not str or not name.strip():
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin returned an invalid {label} short name",
            )
        return name

    @staticmethod
    def _same_origin_object(left: object, right: object) -> bool:
        if left is right:
            return True
        comparison = left == right
        return type(comparison) is bool and comparison

    @classmethod
    def _same_origin_sequence(
        cls,
        actual: list[object],
        expected: list[object],
    ) -> bool:
        return len(actual) == len(expected) and all(
            cls._same_origin_object(
                getattr(left, "obj", left), getattr(right, "obj", right)
            )
            for left, right in zip(actual, expected, strict=True)
        )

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
        try:
            if not Path(path).is_file() or Path(path).stat().st_size <= 0:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin reported a successful project save but did not create "
                    f"a non-empty file: {path}",
                )
        except OSError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin project save output could not be verified: {path}: {exc}",
            ) from exc
        self._project_path = Path(path).resolve(strict=False)
        self._dirty = False

    def mark_project_save_rolled_back(self, path: Path) -> None:
        """Conservatively restore local state after filesystem rollback.

        This deliberately performs no Origin command: the save already
        succeeded in Origin, but publication of that output failed locally.
        """
        self._require_responsive()
        self._project_path = Path(path).resolve(strict=False)
        self._dirty = True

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
        except Exception as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to resolve worksheet {source_range}: {exc}",
            ) from exc
        if worksheet is None:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin worksheet not found: {source_range}",
            )
        try:
            exact_sheet = worksheet.name == sheet_name
            exact_book = (
                True
                if book_name is None
                else worksheet.get_book().name == book_name
            )
        except Exception as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to verify worksheet {source_range}: {exc}",
            ) from exc
        if not exact_sheet or not exact_book:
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
        except Exception as exc:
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
