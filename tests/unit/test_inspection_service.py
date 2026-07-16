from __future__ import annotations

from dataclasses import replace
from math import sqrt
from pathlib import Path

import pytest

from origin_mcp.adapters.base import AdapterGraphInspection
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import CloseAction, ObjectType, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.inspection import InspectionService
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.sessions import SessionManager


async def _started_graph(
    root: Path,
    rows: list[str],
    *,
    y: list[str],
    adapter: FakeOriginAdapter | None = None,
) -> tuple[InspectionService, SessionManager, FakeOriginAdapter, str]:
    selected_adapter = adapter or FakeOriginAdapter()
    manager = SessionManager(
        selected_adapter,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy([root]),
        registry=ObjectRegistry(),
    )
    await manager.start()
    source = root / "inspection.csv"
    source.write_text("\n".join(rows) + "\n", encoding="utf-8")
    imported = await DataService(manager).import_data(
        ImportRequest(path=source, x="X", y=y)
    )
    plotted = await PlottingService(manager).create_plot(
        CreatePlotRequest(
            sheet_id=imported.sheet_id,
            plot_type=(PlotType.LINE if len(y) == 1 else PlotType.MULTI_CURVE),
            x="X",
            y=y,
        )
    )
    return InspectionService(manager), manager, selected_adapter, plotted.graph_id


@pytest.mark.asyncio
async def test_inspect_graph_returns_structure_binding_style_ranges_and_statistics(
    tmp_path: Path,
) -> None:
    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1", "1,", "2,5"],
        y=["Y"],
    )

    result = await service.inspect_graph(graph_id)

    assert result.graph_id == "graph-001"
    assert result.origin_name == "Graph1"
    assert len(result.layers) == 1
    layer = result.layers[0]
    assert layer.layer_id == "layer-001"
    assert layer.origin_name == "Layer1"
    assert layer.x_axis.model_dump() == {
        "start": 0.0,
        "end": 2.0,
        "increment": 1.0,
        "scale": 1,
    }
    assert layer.y_axis.model_dump() == {
        "start": 1.0,
        "end": 5.0,
        "increment": 2.0,
        "scale": 1,
    }
    assert len(layer.plots) == 1
    plot = layer.plots[0]
    assert plot.plot_id == "plot-001"
    assert plot.origin_name == "Plot1"
    assert plot.binding.model_dump() == {
        "plot_id": "plot-001",
        "sheet_id": "sheet-001",
        "x": "X",
        "y": "Y",
    }
    assert plot.style.model_dump() == {
        "color": (31, 119, 180),
        "symbol_kind": 3,
        "symbol_size": 8.0,
        "transparency": 0.0,
    }
    assert plot.statistics.point_count == 3
    assert plot.statistics.missing_count == 1
    assert plot.statistics.minimum == 1.0
    assert plot.statistics.maximum == 5.0
    assert plot.statistics.mean == 3.0
    assert plot.statistics.standard_deviation == pytest.approx(sqrt(8))


@pytest.mark.asyncio
async def test_inspect_graph_treats_nan_and_infinities_as_missing(
    tmp_path: Path,
) -> None:
    service, _, _, graph_id = await _started_graph(
        tmp_path,
        [
            "X,Mixed,AllMissing,Single",
            "0,1,NaN,2",
            "1,NaN,inf,NaN",
            "2,inf,-inf,",
            "3,-inf,,",
        ],
        y=["Mixed", "AllMissing", "Single"],
    )

    result = await service.inspect_graph(graph_id)

    assert [plot.binding.y for plot in result.layers[0].plots] == [
        "Mixed",
        "AllMissing",
        "Single",
    ]
    mixed, all_missing, single = [
        plot.statistics for plot in result.layers[0].plots
    ]
    assert mixed.model_dump() == {
        "point_count": 4,
        "missing_count": 3,
        "minimum": 1.0,
        "maximum": 1.0,
        "mean": 1.0,
        "standard_deviation": None,
    }
    assert all_missing.model_dump() == {
        "point_count": 4,
        "missing_count": 4,
        "minimum": None,
        "maximum": None,
        "mean": None,
        "standard_deviation": None,
    }
    assert single.model_dump() == {
        "point_count": 4,
        "missing_count": 3,
        "minimum": 2.0,
        "maximum": 2.0,
        "mean": 2.0,
        "standard_deviation": None,
    }


@pytest.mark.asyncio
async def test_inspect_graph_keeps_multi_curve_statistics_in_registration_order(
    tmp_path: Path,
) -> None:
    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Force,Aux", "0,1,2", "1,3,4", "2,5,8"],
        y=["Force", "Aux"],
    )

    plots = (await service.inspect_graph(graph_id)).layers[0].plots

    assert [plot.plot_id for plot in plots] == ["plot-001", "plot-002"]
    assert [plot.binding.y for plot in plots] == ["Force", "Aux"]
    assert [plot.statistics.mean for plot in plots] == [3.0, pytest.approx(14 / 3)]


@pytest.mark.asyncio
async def test_inspect_graph_keeps_book_qualified_source_identity(
    tmp_path: Path,
) -> None:
    adapter = FakeOriginAdapter()
    manager = SessionManager(
        adapter,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy([tmp_path]),
        registry=ObjectRegistry(),
    )
    await manager.start()
    first_source = tmp_path / "first.csv"
    first_source.write_text("X,Y\n0,1\n1,3\n", encoding="utf-8")
    first = await DataService(manager).import_data(
        ImportRequest(
            path=first_source,
            worksheet="Data",
            x="X",
            y=["Y"],
        )
    )
    plotted = await PlottingService(manager).create_plot(
        CreatePlotRequest(
            sheet_id=first.sheet_id,
            plot_type=PlotType.LINE,
            x="X",
            y=["Y"],
        )
    )
    second_source = tmp_path / "second.csv"
    second_source.write_text("X,Y\n0,100\n1,200\n", encoding="utf-8")
    await DataService(manager).import_data(
        ImportRequest(
            path=second_source,
            worksheet="Data",
            x="X",
            y=["Y"],
        )
    )

    inspected = await InspectionService(manager).inspect_graph(plotted.graph_id)

    assert inspected.layers[0].plots[0].statistics.mean == 2.0
    assert adapter.created_plots[0].book_name == "Book1"


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_id", ["graph-999", "book-001"])
async def test_inspect_graph_rejects_unknown_or_wrong_type_id(
    tmp_path: Path,
    invalid_id: str,
) -> None:
    service, _, _, _ = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(invalid_id)

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND


@pytest.mark.asyncio
async def test_inspect_graph_rejects_stale_id_after_close_and_restart(
    tmp_path: Path,
) -> None:
    service, manager, adapter, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
    )
    await manager.close(CloseAction.DISCARD)
    assert adapter.graph_records == {}
    await manager.start()

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND


@pytest.mark.asyncio
async def test_inspect_graph_preserves_adapter_domain_failure(tmp_path: Path) -> None:
    class FailingInspectionAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "inspection failed")

    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
        adapter=FailingInspectionAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.message == "inspection failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("contradiction", ["layer", "plot", "binding"])
async def test_inspect_graph_rejects_adapter_structure_contradictions(
    tmp_path: Path,
    contradiction: str,
) -> None:
    class ContradictingAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
            result = super().inspect_graph(graph_name)
            layer = result.layers[0]
            plot = layer.plots[0]
            if contradiction == "layer":
                layer = replace(layer, layer_name="OtherLayer")
            elif contradiction == "plot":
                layer = replace(
                    layer,
                    plots=[replace(plot, plot_name="OtherPlot")],
                )
            else:
                layer = replace(layer, plots=[replace(plot, y="OtherY")])
            return replace(result, layers=[layer])

    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
        adapter=ContradictingAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "contradicts registered graph structure" in caught.value.message


@pytest.mark.asyncio
async def test_inspection_adapter_read_is_session_serialized(tmp_path: Path) -> None:
    service, manager, adapter, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
    )

    await __import__("asyncio").gather(
        service.inspect_graph(graph_id),
        manager.run(adapter.probe),
    )

    assert adapter.max_concurrent_operations == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("non_finite_field", ["axis", "style"])
async def test_inspect_graph_rejects_non_finite_adapter_values(
    tmp_path: Path,
    non_finite_field: str,
) -> None:
    class NonFiniteAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
            result = super().inspect_graph(graph_name)
            layer = result.layers[0]
            if non_finite_field == "axis":
                layer = replace(
                    layer,
                    x_axis=replace(layer.x_axis, limits=(float("nan"), 1.0, 0.1)),
                )
            else:
                plot = layer.plots[0]
                layer = replace(
                    layer,
                    plots=[
                        replace(
                            plot,
                            style=replace(
                                plot.style,
                                symbol_size=float("inf"),
                            ),
                        )
                    ],
                )
            return replace(result, layers=[layer])

    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
        adapter=NonFiniteAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "non-finite" in caught.value.message


@pytest.mark.asyncio
@pytest.mark.parametrize("malformed_field", ["axis", "style"])
async def test_inspect_graph_rejects_malformed_adapter_numeric_shapes(
    tmp_path: Path,
    malformed_field: str,
) -> None:
    class MalformedAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
            result = super().inspect_graph(graph_name)
            layer = result.layers[0]
            if malformed_field == "axis":
                layer = replace(layer, x_axis=replace(layer.x_axis, limits=(0.0, 1.0)))
            else:
                plot = layer.plots[0]
                layer = replace(
                    layer,
                    plots=[
                        replace(
                            plot,
                            style=replace(plot.style, color=(1, 2)),
                        )
                    ],
                )
            return replace(result, layers=[layer])

    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
        adapter=MalformedAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "malformed" in caught.value.message


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["axis_scale", "symbol_kind"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, 1.5])
async def test_inspect_graph_rejects_invalid_integer_like_adapter_values(
    tmp_path: Path,
    field: str,
    value: object,
) -> None:
    class InvalidIntegerAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
            result = super().inspect_graph(graph_name)
            layer = result.layers[0]
            if field == "axis_scale":
                layer = replace(
                    layer,
                    x_axis=replace(layer.x_axis, scale=value),
                )
            else:
                plot = layer.plots[0]
                layer = replace(
                    layer,
                    plots=[
                        replace(
                            plot,
                            style=replace(plot.style, symbol_kind=value),
                        )
                    ],
                )
            return replace(result, layers=[layer])

    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
        adapter=InvalidIntegerAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "malformed" in caught.value.message


@pytest.mark.asyncio
async def test_inspect_graph_rejects_none_style_color_container(
    tmp_path: Path,
) -> None:
    class NoneColorAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str) -> AdapterGraphInspection:
            result = super().inspect_graph(graph_name)
            layer = result.layers[0]
            plot = layer.plots[0]
            return replace(
                result,
                layers=[
                    replace(
                        layer,
                        plots=[
                            replace(
                                plot,
                                style=replace(plot.style, color=None),
                            )
                        ],
                    )
                ],
            )

    service, _, _, graph_id = await _started_graph(
        tmp_path,
        ["X,Y", "0,1"],
        y=["Y"],
        adapter=NoneColorAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.inspect_graph(graph_id)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "malformed" in caught.value.message
