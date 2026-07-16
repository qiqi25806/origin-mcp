from __future__ import annotations

from pydantic import BaseModel, ConfigDict, ValidationError

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import (
    GraphResult,
    ObjectType,
    PlotBinding,
    PlotType,
)
from origin_mcp.sessions import SessionManager
from origin_mcp.themes import THEMES


class CreatePlotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet_id: str
    plot_type: PlotType
    x: str | None = None
    y: list[str]
    title: str | None = None
    theme: str = "publication"


def plot_request_from_tool(
    *,
    sheet_id: str,
    plot_type: PlotType,
    x: str | None,
    y: list[str] | None,
    title: str | None,
    theme: str,
) -> CreatePlotRequest:
    try:
        return CreatePlotRequest(
            sheet_id=sheet_id,
            plot_type=plot_type,
            x=x,
            y=[] if y is None else y,
            title=title,
            theme=theme,
        )
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Invalid plot request: {details}",
        ) from exc


class PlottingService:
    _SINGLE_XY_TYPES = {
        PlotType.LINE,
        PlotType.SCATTER,
        PlotType.LINE_SYMBOL,
        PlotType.COLUMN,
        PlotType.AREA,
    }
    _SINGLE_Y_TYPES = {PlotType.HISTOGRAM, PlotType.BOX}

    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    async def create_plot(self, request: CreatePlotRequest) -> GraphResult:
        self._validate_request(request)

        def create_for_session(session_id: str) -> GraphResult:
            sheet = self._manager.registry.get(
                request.sheet_id,
                ObjectType.SHEET,
            )
            if sheet.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {request.sheet_id}",
                )
            if sheet.parent_id is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Registered worksheet has no parent workbook",
                )
            book = self._manager.registry.get(sheet.parent_id, ObjectType.BOOK)
            columns = self._manager.adapter.sheet_columns(
                sheet.origin_name,
                book.origin_name,
            )
            self._validate_columns(columns, request.x, request.y)
            created = self._manager.adapter.create_plot(
                sheet.origin_name,
                request.plot_type,
                request.x,
                list(request.y),
                request.title,
                book_name=book.origin_name,
            )
            if len(created.plot_names) != len(request.y):
                try:
                    self._manager.adapter.delete_graph(created.graph_name)
                except OriginMCPError as cleanup_exc:
                    raise OriginMCPError(
                        ErrorCode.ORIGIN_ERROR,
                        "Origin returned an incomplete plot result; "
                        f"cleanup also failed: {cleanup_exc.message}",
                    ) from cleanup_exc
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin returned an incomplete plot result",
                )

            try:
                self._manager.adapter.edit_graph(
                    created.graph_name,
                    [created.layer_name],
                    list(created.plot_names),
                    dict(THEMES[request.theme]),
                )
            except OriginMCPError as exc:
                try:
                    self._manager.adapter.delete_graph(created.graph_name)
                except OriginMCPError as cleanup_exc:
                    raise OriginMCPError(
                        exc.code,
                        f"{exc.message}; cleanup also failed: {cleanup_exc.message}",
                    ) from exc
                raise

            graph = self._manager.registry.register(
                session_id,
                ObjectType.GRAPH,
                created.graph_name,
            )
            layer = self._manager.registry.register(
                session_id,
                ObjectType.LAYER,
                created.layer_name,
                parent_id=graph.object_id,
            )
            plots = [
                self._manager.registry.register(
                    session_id,
                    ObjectType.PLOT,
                    plot_name,
                    parent_id=layer.object_id,
                )
                for plot_name in created.plot_names
            ]
            bindings = [
                PlotBinding(
                    plot_id=plot.object_id,
                    sheet_id=sheet.object_id,
                    x=request.x,
                    y=column,
                )
                for plot, column in zip(plots, request.y, strict=True)
            ]
            for binding in bindings:
                self._manager.registry.bind_plot(binding)
            return GraphResult(
                graph_id=graph.object_id,
                layer_id=layer.object_id,
                plot_ids=[plot.object_id for plot in plots],
                plot_type=request.plot_type,
                theme=request.theme,
                bindings=bindings,
            )

        return await self._manager.run_for_session(create_for_session)

    @classmethod
    def _validate_request(cls, request: CreatePlotRequest) -> None:
        if not request.sheet_id.strip():
            raise cls._invalid("Sheet ID must not be empty")
        if request.x is not None and not request.x.strip():
            raise cls._invalid("X column name must not be empty")
        if any(not column.strip() for column in request.y):
            raise cls._invalid("Y column names must not be empty")
        if request.theme not in THEMES:
            raise cls._invalid(
                "Plot theme must be one of: " + ", ".join(THEMES)
            )
        if request.title is not None and not request.title.strip():
            raise cls._invalid("Plot title must not be empty")
        if len(set(request.y)) != len(request.y):
            raise cls._invalid("Plot bindings contain duplicate Y columns")
        if request.x is not None and request.x in request.y:
            raise cls._invalid(
                f"Column {request.x} cannot be designated as both X and Y"
            )

        if request.plot_type in cls._SINGLE_XY_TYPES:
            if request.x is None:
                raise cls._invalid(
                    f"Plot type {request.plot_type.value} requires one X column"
                )
            if len(request.y) != 1:
                raise cls._invalid(
                    f"Plot type {request.plot_type.value} requires exactly one Y column"
                )
            return
        if request.plot_type is PlotType.MULTI_CURVE:
            if request.x is None:
                raise cls._invalid("Plot type multi_curve requires one X column")
            if not request.y:
                raise cls._invalid(
                    "Plot type multi_curve requires one or more Y columns"
                )
            return
        if request.plot_type in cls._SINGLE_Y_TYPES:
            if request.x is not None:
                raise cls._invalid(
                    f"Plot type {request.plot_type.value} does not accept X columns"
                )
            if len(request.y) != 1:
                raise cls._invalid(
                    f"Plot type {request.plot_type.value} requires exactly one Y column"
                )

    @staticmethod
    def _validate_columns(
        columns: list[str],
        x: str | None,
        y: list[str],
    ) -> None:
        requested = ([] if x is None else [x]) + list(y)
        missing = list(dict.fromkeys(column for column in requested if column not in columns))
        if missing:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Columns are not present in the source worksheet: "
                + ", ".join(missing),
            )

    @staticmethod
    def _invalid(message: str) -> OriginMCPError:
        return OriginMCPError(ErrorCode.INVALID_PARAMETER, message)
