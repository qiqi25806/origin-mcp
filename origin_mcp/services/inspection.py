from __future__ import annotations

import math
import statistics

from pydantic import ValidationError

from origin_mcp.adapters.base import AdapterAxisInspection, AdapterPlotStyle
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import (
    AxisInspection,
    DescriptiveStatistics,
    GraphInspection,
    LayerInspection,
    ObjectType,
    PlotInspection,
    PlotStyleInspection,
)
from origin_mcp.sessions import SessionManager


class InspectionService:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    async def inspect_graph(self, graph_id: str) -> GraphInspection:
        def inspect_for_session(session_id: str) -> GraphInspection:
            graph = self._manager.registry.get(graph_id, ObjectType.GRAPH)
            if graph.session_id != session_id:
                raise self._not_found(graph_id)

            layers = [
                item
                for item in self._manager.registry.list(
                    session_id,
                    ObjectType.LAYER,
                )
                if item.parent_id == graph.object_id
            ]
            registered_plots = [
                [
                    item
                    for item in self._manager.registry.list(
                        session_id,
                        ObjectType.PLOT,
                    )
                    if item.parent_id == layer.object_id
                ]
                for layer in layers
            ]
            bindings = [
                [self._manager.registry.plot_binding(plot.object_id) for plot in plots]
                for plots in registered_plots
            ]
            adapter_result = self._manager.adapter.inspect_graph(graph.origin_name)
            self._validate_structure(
                graph.origin_name,
                layers,
                registered_plots,
                bindings,
                adapter_result,
            )

            inspected_layers = []
            for layer, plots, plot_bindings, adapter_layer in zip(
                layers,
                registered_plots,
                bindings,
                adapter_result.layers,
                strict=True,
            ):
                inspected_plots = []
                for plot, binding, adapter_plot in zip(
                    plots,
                    plot_bindings,
                    adapter_layer.plots,
                    strict=True,
                ):
                    inspected_plots.append(
                        PlotInspection(
                            plot_id=plot.object_id,
                            origin_name=plot.origin_name,
                            binding=binding,
                            style=self._style(adapter_plot.style),
                            statistics=self._statistics(adapter_plot.y_values),
                        )
                    )
                inspected_layers.append(
                    LayerInspection(
                        layer_id=layer.object_id,
                        origin_name=layer.origin_name,
                        x_axis=self._axis(adapter_layer.x_axis),
                        y_axis=self._axis(adapter_layer.y_axis),
                        plots=inspected_plots,
                    )
                )
            return GraphInspection(
                graph_id=graph.object_id,
                origin_name=graph.origin_name,
                layers=inspected_layers,
            )

        return await self._manager.run_for_session(inspect_for_session)

    @staticmethod
    def _axis(axis: AdapterAxisInspection) -> AxisInspection:
        try:
            values = tuple(float(value) for value in axis.limits)
        except (OverflowError, TypeError, ValueError) as exc:
            raise InspectionService._malformed_error() from exc
        if len(values) != 3:
            raise InspectionService._malformed_error()
        if not all(math.isfinite(value) for value in values):
            raise InspectionService._non_finite_error()
        start, end, increment = values
        scale = InspectionService._integer_like(axis.scale)
        try:
            return AxisInspection(
                start=float(start),
                end=float(end),
                increment=float(increment),
                scale=scale,
            )
        except ValidationError as exc:
            raise InspectionService._malformed_error() from exc

    @staticmethod
    def _style(style: AdapterPlotStyle) -> PlotStyleInspection:
        try:
            color = tuple(style.color)
        except (OverflowError, TypeError, ValueError) as exc:
            raise InspectionService._malformed_error() from exc
        if (
            len(color) != 3
            or any(
                isinstance(channel, bool)
                or not isinstance(channel, int)
                or not 0 <= channel <= 255
                for channel in color
            )
        ):
            raise InspectionService._malformed_error()
        try:
            symbol_size = float(style.symbol_size)
            transparency = float(style.transparency)
        except (OverflowError, TypeError, ValueError) as exc:
            raise InspectionService._malformed_error() from exc
        if not math.isfinite(symbol_size) or not math.isfinite(transparency):
            raise InspectionService._non_finite_error()
        symbol_kind = InspectionService._integer_like(style.symbol_kind)
        try:
            return PlotStyleInspection(
                color=color,
                symbol_kind=symbol_kind,
                symbol_size=symbol_size,
                transparency=transparency,
            )
        except ValidationError as exc:
            raise InspectionService._malformed_error() from exc

    @staticmethod
    def _integer_like(value: object) -> int:
        if isinstance(value, bool):
            raise InspectionService._malformed_error()
        try:
            numeric = float(value)
        except (OverflowError, TypeError, ValueError) as exc:
            raise InspectionService._malformed_error() from exc
        if not math.isfinite(numeric) or not numeric.is_integer():
            raise InspectionService._malformed_error()
        try:
            return int(numeric)
        except (OverflowError, ValueError) as exc:
            raise InspectionService._malformed_error() from exc

    @staticmethod
    def _statistics(values: list[object]) -> DescriptiveStatistics:
        finite: list[float] = []
        for value in values:
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(numeric):
                finite.append(numeric)
        try:
            mean = statistics.mean(finite) if finite else None
            deviation = statistics.stdev(finite) if len(finite) >= 2 else None
        except OverflowError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Source statistics exceed the supported numeric range",
            ) from exc
        if any(
            value is not None and not math.isfinite(value)
            for value in (mean, deviation)
        ):
            raise InspectionService._non_finite_error()
        return DescriptiveStatistics(
            point_count=len(values),
            missing_count=len(values) - len(finite),
            minimum=min(finite) if finite else None,
            maximum=max(finite) if finite else None,
            mean=mean,
            standard_deviation=deviation,
        )

    def _validate_structure(
        self,
        graph_name,
        layers,
        plots,
        bindings,
        adapter_result,
    ) -> None:
        valid = adapter_result.graph_name == graph_name
        valid = valid and len(adapter_result.layers) == len(layers)
        if valid:
            for layer, registered_plots, registered_bindings, actual in zip(
                layers,
                plots,
                bindings,
                adapter_result.layers,
                strict=True,
            ):
                valid = valid and actual.layer_name == layer.origin_name
                valid = valid and len(actual.plots) == len(registered_plots)
                if not valid:
                    break
                for plot, binding, actual_plot in zip(
                    registered_plots,
                    registered_bindings,
                    actual.plots,
                    strict=True,
                ):
                    sheet = self._manager.registry.get(
                        binding.sheet_id,
                        ObjectType.SHEET,
                    )
                    if sheet.parent_id is None:
                        valid = False
                        break
                    book = self._manager.registry.get(
                        sheet.parent_id,
                        ObjectType.BOOK,
                    )
                    if (
                        actual_plot.plot_name != plot.origin_name
                        or actual_plot.book_name != book.origin_name
                        or actual_plot.sheet_name != sheet.origin_name
                        or actual_plot.x != binding.x
                        or actual_plot.y != binding.y
                    ):
                        valid = False
                        break
                if not valid:
                    break
        if not valid:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin graph contradicts registered graph structure or bindings",
            )

    @staticmethod
    def _not_found(object_id: str) -> OriginMCPError:
        return OriginMCPError(
            ErrorCode.OBJECT_NOT_FOUND,
            f"Origin object not found: {object_id}",
        )

    @staticmethod
    def _non_finite_error() -> OriginMCPError:
        return OriginMCPError(
            ErrorCode.ORIGIN_ERROR,
            "Origin inspection returned a non-finite numeric value",
        )

    @staticmethod
    def _malformed_error() -> OriginMCPError:
        return OriginMCPError(
            ErrorCode.ORIGIN_ERROR,
            "Origin inspection returned malformed numeric data",
        )
