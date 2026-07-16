from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from origin_mcp.adapters.base import AdapterObject
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import CloseAction, ObjectType, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.themes import THEMES
from origin_mcp.sessions import SessionManager


async def _started_service(
    root: Path,
    adapter: FakeOriginAdapter | None = None,
) -> tuple[PlottingService, SessionManager, FakeOriginAdapter, str]:
    selected_adapter = adapter or FakeOriginAdapter()
    manager = SessionManager(
        selected_adapter,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy([root]),
        registry=ObjectRegistry(),
    )
    await manager.start()
    source = root / "force.csv"
    source.write_text(
        "Time,Force,Aux\n0,1,3\n1,2,4\n",
        encoding="utf-8",
    )
    imported = await DataService(manager).import_data(
        ImportRequest(path=source, x="Time", y=["Force", "Aux"])
    )
    return PlottingService(manager), manager, selected_adapter, imported.sheet_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plot_type", "x", "y", "plot_count"),
    [
        (PlotType.LINE, "Time", ["Force"], 1),
        (PlotType.SCATTER, "Time", ["Force"], 1),
        (PlotType.LINE_SYMBOL, "Time", ["Force"], 1),
        (PlotType.COLUMN, "Time", ["Force"], 1),
        (PlotType.AREA, "Time", ["Force"], 1),
        (PlotType.HISTOGRAM, None, ["Force"], 1),
        (PlotType.BOX, None, ["Force"], 1),
        (PlotType.MULTI_CURVE, "Time", ["Force", "Aux"], 2),
    ],
)
async def test_create_plot_registers_expected_objects_and_bindings(
    tmp_path: Path,
    plot_type: PlotType,
    x: str | None,
    y: list[str],
    plot_count: int,
) -> None:
    service, manager, adapter, sheet_id = await _started_service(tmp_path)

    result = await service.create_plot(
        CreatePlotRequest(
            sheet_id=sheet_id,
            plot_type=plot_type,
            x=x,
            y=y,
            title="Force plot",
        )
    )

    assert result.graph_id == "graph-001"
    assert result.layer_id == "layer-001"
    assert result.plot_ids == [f"plot-{index:03d}" for index in range(1, plot_count + 1)]
    assert result.plot_type is plot_type
    assert result.theme == "publication"
    assert [binding.model_dump() for binding in result.bindings] == [
        {
            "plot_id": f"plot-{index:03d}",
            "sheet_id": sheet_id,
            "x": x,
            "y": column,
        }
        for index, column in enumerate(y, start=1)
    ]
    registered = await manager.list_objects()
    assert sum(item.object_type is ObjectType.GRAPH for item in registered) == 1
    assert sum(item.object_type is ObjectType.LAYER for item in registered) == 1
    assert sum(item.object_type is ObjectType.PLOT for item in registered) == plot_count
    assert adapter.created_plots[-1].sheet_name == "force"


@pytest.mark.asyncio
async def test_create_plot_applies_selected_theme_before_returning(
    tmp_path: Path,
) -> None:
    service, _, adapter, sheet_id = await _started_service(tmp_path)

    await service.create_plot(
        CreatePlotRequest(
            sheet_id=sheet_id,
            plot_type=PlotType.LINE,
            x="Time",
            y=["Force"],
            theme="presentation",
        )
    )

    application = adapter.style_applications[-1]
    assert application.graph_name == "Graph1"
    assert application.style == THEMES["presentation"]


@pytest.mark.asyncio
async def test_create_plot_theme_failure_deletes_only_new_graph_and_registers_nothing(
    tmp_path: Path,
) -> None:
    class FailingThemeAdapter(FakeOriginAdapter):
        def edit_graph(self, graph_name, layer_names, plot_names, style):
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "theme failed")

    service, manager, adapter, sheet_id = await _started_service(
        tmp_path,
        FailingThemeAdapter(),
    )
    colliders = [
        AdapterObject(ObjectType.BOOK, "Graph1"),
        AdapterObject(ObjectType.SHEET, "Layer1", "Graph1"),
        AdapterObject(ObjectType.GRAPH, "Graph1"),
        AdapterObject(ObjectType.LAYER, "Layer1", "Graph1"),
        AdapterObject(ObjectType.GRAPH, "OtherGraph"),
        AdapterObject(ObjectType.LAYER, "Layer1", "OtherGraph"),
        AdapterObject(ObjectType.PLOT, "Plot1", "Layer1"),
    ]
    adapter.objects[0:0] = colliders
    collision_frame = pd.DataFrame({"A": [1.0]})
    adapter.sheet_columns_by_identity[("Graph1", "Layer1")] = ["A"]
    adapter.sheet_frames_by_identity[("Graph1", "Layer1")] = collision_frame

    with pytest.raises(OriginMCPError) as caught:
        await service.create_plot(
            CreatePlotRequest(
                sheet_id=sheet_id,
                plot_type=PlotType.LINE,
                x="Time",
                y=["Force"],
                theme="publication",
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.message == "theme failed"
    assert adapter.created_plots == []
    assert adapter.graph_records == {}
    assert await manager.list_objects(ObjectType.GRAPH) == []
    assert all(any(item is collider for item in adapter.objects) for collider in colliders)
    assert adapter.sheet_columns_by_identity[("Graph1", "Layer1")] == ["A"]
    assert adapter.sheet_frames_by_identity[("Graph1", "Layer1")].equals(
        collision_frame
    )
    assert ("Book1", "force") in adapter.sheet_columns_by_identity


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_kwargs", "message"),
    [
        ({"plot_type": PlotType.LINE, "x": None, "y": ["Force"]}, "requires one X"),
        ({"plot_type": PlotType.LINE, "x": "Time", "y": []}, "requires exactly one Y"),
        ({"plot_type": PlotType.LINE, "x": "Time", "y": ["Force", "Aux"]}, "requires exactly one Y"),
        ({"plot_type": PlotType.MULTI_CURVE, "x": None, "y": ["Force"]}, "requires one X"),
        ({"plot_type": PlotType.HISTOGRAM, "x": "Time", "y": ["Force"]}, "does not accept X"),
        ({"plot_type": PlotType.BOX, "x": None, "y": ["Force", "Aux"]}, "requires exactly one Y"),
        ({"plot_type": PlotType.MULTI_CURVE, "x": "Time", "y": ["Force", "Force"]}, "duplicate Y"),
        ({"plot_type": PlotType.MULTI_CURVE, "x": "Time", "y": ["Time", "Force"]}, "both X and Y"),
        ({"plot_type": PlotType.LINE, "x": " ", "y": ["Force"]}, "X column name"),
        ({"plot_type": PlotType.LINE, "x": "Time", "y": [""]}, "Y column name"),
        ({"plot_type": PlotType.LINE, "x": "Time", "y": ["Force"], "theme": ""}, "theme"),
        ({"plot_type": PlotType.LINE, "x": "Time", "y": ["Force"], "title": "  "}, "title"),
        ({"plot_type": PlotType.LINE, "x": "Missing", "y": ["Force"]}, "Missing"),
        ({"plot_type": PlotType.LINE, "x": "Time", "y": ["Missing"]}, "Missing"),
    ],
)
async def test_create_plot_rejects_invalid_bindings_before_adapter_creation(
    tmp_path: Path,
    request_kwargs: dict[str, object],
    message: str,
) -> None:
    service, manager, adapter, sheet_id = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_plot(
            CreatePlotRequest(sheet_id=sheet_id, **request_kwargs)
        )

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert message in caught.value.message
    assert adapter.created_plots == []
    assert await manager.list_objects(ObjectType.GRAPH) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_id", ["sheet-999", "book-001"])
async def test_create_plot_rejects_unknown_or_wrong_type_sheet_id(
    tmp_path: Path,
    invalid_id: str,
) -> None:
    service, manager, adapter, _ = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_plot(
            CreatePlotRequest(
                sheet_id=invalid_id,
                plot_type=PlotType.LINE,
                x="Time",
                y=["Force"],
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert adapter.created_plots == []
    assert await manager.list_objects(ObjectType.GRAPH) == []


@pytest.mark.asyncio
async def test_create_plot_rejects_sheet_from_a_different_session(
    tmp_path: Path,
) -> None:
    service, manager, adapter, _ = await _started_service(tmp_path)
    foreign = manager.registry.register(
        "different-session",
        ObjectType.SHEET,
        "force",
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.create_plot(
            CreatePlotRequest(
                sheet_id=foreign.object_id,
                plot_type=PlotType.LINE,
                x="Time",
                y=["Force"],
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert adapter.created_plots == []


@pytest.mark.asyncio
async def test_adapter_failure_does_not_register_partial_graph_objects(
    tmp_path: Path,
) -> None:
    class FailingPlotAdapter(FakeOriginAdapter):
        def create_plot(self, *args, **kwargs):
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "plot failed")

    service, manager, _, sheet_id = await _started_service(
        tmp_path,
        FailingPlotAdapter(),
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.create_plot(
            CreatePlotRequest(
                sheet_id=sheet_id,
                plot_type=PlotType.LINE,
                x="Time",
                y=["Force"],
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert await manager.list_objects(ObjectType.GRAPH) == []
    assert await manager.list_objects(ObjectType.LAYER) == []
    assert await manager.list_objects(ObjectType.PLOT) == []


@pytest.mark.asyncio
async def test_fake_plot_lifecycle_is_cleared_on_close(tmp_path: Path) -> None:
    service, manager, adapter, sheet_id = await _started_service(tmp_path)
    await service.create_plot(
        CreatePlotRequest(
            sheet_id=sheet_id,
            plot_type=PlotType.LINE,
            x="Time",
            y=["Force"],
        )
    )

    assert adapter.created_plots
    assert any(item.object_type is ObjectType.GRAPH for item in adapter.objects)

    await manager.close(CloseAction.DISCARD)

    assert adapter.created_plots == []
    assert adapter.objects == []
