from __future__ import annotations

from typing import Annotated, Any

from pydantic import ValidationError
from pydantic.json_schema import WithJsonSchema

from origin_mcp.adapters.base import AdapterSmoothResult
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType, PlotBinding, SmoothRequest, SmoothResult
from origin_mcp.sessions import SessionManager


StrictSmoothStringToolValue = Annotated[
    Any,
    WithJsonSchema({"type": "string"}),
]
SmoothMethodToolValue = Annotated[
    Any,
    WithJsonSchema(
        {
            "type": "string",
            "enum": ["moving_average", "savitzky_golay", "lowess"],
        }
    ),
]
OptionalStrictSmoothIntegerToolValue = Annotated[
    Any,
    WithJsonSchema({"anyOf": [{"type": "integer"}, {"type": "null"}]}),
]
OptionalStrictSmoothNumberToolValue = Annotated[
    Any,
    WithJsonSchema({"anyOf": [{"type": "number"}, {"type": "null"}]}),
]


def smooth_request_from_tool(
    *,
    plot_id: object,
    method: object,
    window: object,
    polynomial_order: object,
    fraction: object,
) -> SmoothRequest:
    try:
        return SmoothRequest(
            plot_id=plot_id,
            method=method,
            window=window,
            polynomial_order=polynomial_order,
            fraction=fraction,
        )
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Invalid smoothing request: {details}",
        ) from exc


class AnalysisService:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    async def smooth(self, request: SmoothRequest) -> SmoothResult:
        def smooth_for_session(session_id: str) -> SmoothResult:
            plot = self._manager.registry.get(request.plot_id, ObjectType.PLOT)
            if plot.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {request.plot_id}",
                )
            binding = self._manager.registry.plot_binding(plot.object_id)
            sheet = self._same_session(binding.sheet_id, ObjectType.SHEET, session_id)
            if sheet.parent_id is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Registered worksheet has no parent workbook",
                )
            book = self._same_session(sheet.parent_id, ObjectType.BOOK, session_id)
            if plot.parent_id is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Registered plot has no parent layer",
                )
            layer = self._same_session(plot.parent_id, ObjectType.LAYER, session_id)
            if layer.parent_id is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Registered layer has no parent graph",
                )
            graph = self._same_session(layer.parent_id, ObjectType.GRAPH, session_id)

            created = self._manager.adapter.smooth_plot(
                book_name=book.origin_name,
                sheet_name=sheet.origin_name,
                graph_name=graph.origin_name,
                layer_name=layer.origin_name,
                source_plot_name=plot.origin_name,
                x=binding.x,
                y=binding.y,
                method=request.method,
                window=request.window,
                polynomial_order=request.polynomial_order,
                fraction=(
                    None if request.fraction is None else float(request.fraction)
                ),
            )
            problem = self._result_problem(
                created,
                book.origin_name,
                sheet.origin_name,
                graph.origin_name,
                layer.origin_name,
            )
            if problem is not None:
                try:
                    self._manager.adapter.cleanup_smoothing(created)
                except Exception as cleanup_exc:
                    raise OriginMCPError(
                        ErrorCode.ORIGIN_ERROR,
                        f"{problem}; cleanup also failed: {cleanup_exc}",
                    ) from cleanup_exc
                raise OriginMCPError(ErrorCode.ORIGIN_ERROR, problem)

            column = self._manager.registry.register(
                session_id,
                ObjectType.COLUMN,
                created.result_column_name,
                parent_id=sheet.object_id,
            )
            smoothed_plot = self._manager.registry.register(
                session_id,
                ObjectType.PLOT,
                created.result_plot_name,
                parent_id=layer.object_id,
            )
            self._manager.registry.bind_plot(
                PlotBinding(
                    plot_id=smoothed_plot.object_id,
                    sheet_id=sheet.object_id,
                    x=binding.x,
                    y=created.result_column_name,
                )
            )
            report = (
                None
                if created.report_name is None
                else self._manager.registry.register(
                    session_id,
                    ObjectType.REPORT,
                    created.report_name,
                )
            )
            return SmoothResult(
                source_plot_id=plot.object_id,
                result_column_id=column.object_id,
                result_plot_id=smoothed_plot.object_id,
                method=request.method,
                report_id=None if report is None else report.object_id,
                warnings=list(created.warnings),
                origin_messages=list(created.origin_messages),
            )

        return await self._manager.run_for_session(smooth_for_session)

    def _same_session(
        self,
        object_id: str,
        object_type: ObjectType,
        session_id: str,
    ):
        item = self._manager.registry.get(object_id, object_type)
        if item.session_id != session_id:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin object not found: {object_id}",
            )
        return item

    @staticmethod
    def _result_problem(
        result: AdapterSmoothResult,
        book_name: str,
        sheet_name: str,
        graph_name: str,
        layer_name: str,
    ) -> str | None:
        if (
            result.book_name != book_name
            or result.sheet_name != sheet_name
            or result.graph_name != graph_name
            or result.layer_name != layer_name
        ):
            return "Origin returned smoothing output under unexpected parents"
        if not result.result_column_name or not result.result_plot_name:
            return "Origin returned an incomplete smoothing result"
        if result.report_name is not None and not result.report_name:
            return "Origin returned an incomplete smoothing report identity"
        return None
