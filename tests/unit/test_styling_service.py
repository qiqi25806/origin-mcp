from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import CloseAction, ObjectType, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.services.styling import (
    EditGraphRequest,
    FontFamily,
    GraphStylePatch,
    StylingService,
    edit_request_from_tool,
)
from origin_mcp.sessions import SessionManager
from origin_mcp.themes import THEMES


async def _started_graph(
    root: Path,
    adapter: FakeOriginAdapter | None = None,
    *,
    y: list[str] | None = None,
) -> tuple[StylingService, SessionManager, FakeOriginAdapter, str]:
    selected = adapter or FakeOriginAdapter()
    manager = SessionManager(
        selected,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy([root]),
        registry=ObjectRegistry(),
    )
    await manager.start()
    source = root / "style.csv"
    source.write_text("X,Y,Z\n0,1,2\n1,2,3\n", encoding="utf-8")
    imported = await DataService(manager).import_data(
        ImportRequest(path=source, x="X", y=["Y", "Z"])
    )
    columns = y or ["Y"]
    plotted = await PlottingService(manager).create_plot(
        CreatePlotRequest(
            sheet_id=imported.sheet_id,
            plot_type=(PlotType.MULTI_CURVE if len(columns) > 1 else PlotType.LINE),
            x="X",
            y=columns,
            theme="origin_default",
        )
    )
    return StylingService(manager), manager, selected, plotted.graph_id


def test_nested_theme_values_are_immutable() -> None:
    before = THEMES["publication"]["font_size"]

    with pytest.raises(TypeError):
        THEMES["publication"]["font_size"] = 999

    assert THEMES["publication"]["font_size"] == before


def test_graph_style_patch_is_partial_and_preserves_false_zero_and_empty_string() -> None:
    patch = GraphStylePatch(
        font_family=FontFamily.ARIAL,
        legend_visible=False,
        title="",
        line_width=0,
        symbol_size=0,
    )

    assert patch.model_dump(exclude_none=True, mode="json") == {
        "font_family": "Arial",
        "title": "",
        "legend_visible": False,
        "line_width": 0.0,
        "symbol_size": 0.0,
    }


def test_graph_style_patch_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        GraphStylePatch.model_validate({"font_family": "Arial", "unknown": 1})


@pytest.mark.parametrize("color", ["#12345", "#GG0000", "chartreuse", "red;quit"])
def test_edit_request_maps_invalid_colors_to_invalid_parameter(color: str) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, {"line_color": color})

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert "line_color" in caught.value.message


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("canvas_width_inches", 0),
        ("canvas_height_inches", -1),
        ("font_size", 0),
        ("font_size", 201),
        ("line_width", -0.01),
        ("line_width", 101),
        ("symbol_size", -0.01),
        ("symbol_size", 501),
        ("x_min", float("nan")),
        ("x_max", float("inf")),
        ("y_min", float("-inf")),
    ],
)
def test_edit_request_maps_all_invalid_numeric_ranges_to_invalid_parameter(
    field: str,
    value: float,
) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, {field: value})

    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    "field",
    [
        "canvas_width_inches",
        "canvas_height_inches",
        "x_min",
        "x_max",
        "y_min",
        "y_max",
        "font_size",
        "line_width",
        "symbol_size",
    ],
)
def test_numeric_style_fields_reject_boolean_values(field: str) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, {field: True})

    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    "field",
    ["legend_visible", "x_grid_visible", "y_grid_visible"],
)
@pytest.mark.parametrize("value", [0, 1, "true", "false", "yes", "no"])
def test_boolean_style_fields_reject_coercible_values(
    field: str,
    value: object,
) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, {field: value})

    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    "field",
    [
        "canvas_width_inches",
        "canvas_height_inches",
        "x_min",
        "x_max",
        "y_min",
        "y_max",
        "font_size",
        "line_width",
        "symbol_size",
    ],
)
def test_numeric_style_fields_reject_numeric_strings(field: str) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, {field: "1.5"})

    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize("value", [Decimal("1.5"), np.float64(1.5)])
def test_numeric_style_fields_reject_non_builtin_numeric_lookalikes(
    value: object,
) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, {"font_size": value})

    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    "patch",
    [
        {"x_min": 2, "x_max": 2},
        {"x_min": 3, "x_max": 2},
        {"y_min": 2, "y_max": 2},
        {"y_min": 3, "y_max": 2},
    ],
)
def test_edit_request_rejects_non_increasing_axis_ranges(patch: dict[str, float]) -> None:
    with pytest.raises(OriginMCPError) as caught:
        edit_request_from_tool("graph-001", None, patch)

    assert caught.value.code is ErrorCode.INVALID_PARAMETER


def test_four_themes_are_deterministic_supported_nonempty_patches() -> None:
    assert list(THEMES) == [
        "publication",
        "presentation",
        "minimal",
        "origin_default",
    ]
    assert all(values for values in THEMES.values())
    for values in THEMES.values():
        assert GraphStylePatch.model_validate(values).model_dump(exclude_none=True)


@pytest.mark.asyncio
async def test_font_only_edit_preserves_every_omitted_property(tmp_path: Path) -> None:
    service, _, adapter, graph_id = await _started_graph(tmp_path)
    before = dict(adapter.graph_styles["Graph1"])

    result = await service.edit_graph(
        EditGraphRequest(
            graph_id=graph_id,
            patch=GraphStylePatch(font_family="Times New Roman"),
        )
    )

    assert result.applied_style == {"font_family": "Times New Roman"}
    assert adapter.graph_styles["Graph1"] == {
        **before,
        "font_family": "Times New Roman",
    }


@pytest.mark.asyncio
async def test_theme_is_applied_before_explicit_false_and_empty_patch(tmp_path: Path) -> None:
    service, _, adapter, graph_id = await _started_graph(tmp_path)

    result = await service.edit_graph(
        EditGraphRequest(
            graph_id=graph_id,
            theme="presentation",
            patch=GraphStylePatch(
                legend_visible=False,
                title="",
                line_width=0,
            ),
        )
    )

    expected = {
        **THEMES["presentation"],
        "legend_visible": False,
        "title": "",
        "line_width": 0.0,
    }
    assert result.applied_style == expected
    assert adapter.style_applications[-1].style == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_id", ["graph-999", "book-001"])
async def test_edit_rejects_unknown_or_wrong_graph_before_mutation(
    tmp_path: Path,
    invalid_id: str,
) -> None:
    service, _, adapter, _ = await _started_graph(tmp_path)
    before = list(adapter.style_applications)

    with pytest.raises(OriginMCPError) as caught:
        await service.edit_graph(
            EditGraphRequest(
                graph_id=invalid_id,
                patch=GraphStylePatch(font_size=12),
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert adapter.style_applications == before


@pytest.mark.asyncio
async def test_edit_rejects_graph_from_another_session_before_mutation(
    tmp_path: Path,
) -> None:
    service, manager, adapter, _ = await _started_graph(tmp_path)
    foreign = manager.registry.register("other", ObjectType.GRAPH, "Graph1")
    before = list(adapter.style_applications)

    with pytest.raises(OriginMCPError) as caught:
        await service.edit_graph(
            EditGraphRequest(
                graph_id=foreign.object_id,
                patch=GraphStylePatch(font_size=12),
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert adapter.style_applications == before


@pytest.mark.asyncio
async def test_edit_rejects_stale_live_graph_structure_before_mutation(
    tmp_path: Path,
) -> None:
    service, _, adapter, graph_id = await _started_graph(tmp_path)
    adapter.graph_records["Graph1"].plot_names[0] = "RenamedPlot"
    before = dict(adapter.graph_styles["Graph1"])

    with pytest.raises(OriginMCPError) as caught:
        await service.edit_graph(
            EditGraphRequest(
                graph_id=graph_id,
                patch=GraphStylePatch(font_size=12),
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert adapter.graph_styles["Graph1"] == before


@pytest.mark.asyncio
async def test_midway_adapter_failure_reports_applied_and_failed_context(
    tmp_path: Path,
) -> None:
    adapter = FakeOriginAdapter()
    service, _, adapter, graph_id = await _started_graph(tmp_path, adapter)
    adapter.save(tmp_path / "clean-before-failure.opju")
    assert adapter.dirty is False
    adapter.style_failure_key = "line_width"

    with pytest.raises(OriginMCPError) as caught:
        await service.edit_graph(
            EditGraphRequest(
                graph_id=graph_id,
                patch=GraphStylePatch(font_size=12, line_width=2),
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "applied: font_size" in caught.value.message
    assert "failed: line_width" in caught.value.message
    assert adapter.graph_styles["Graph1"]["font_size"] == 12
    assert adapter.dirty is True


@pytest.mark.asyncio
async def test_plot_style_applies_to_all_registered_live_plots_in_order(
    tmp_path: Path,
) -> None:
    service, _, adapter, graph_id = await _started_graph(tmp_path, y=["Y", "Z"])

    await service.edit_graph(
        EditGraphRequest(
            graph_id=graph_id,
            patch=GraphStylePatch(
                line_color="#112233",
                symbol_kind="square",
                symbol_color="red",
            ),
        )
    )

    application = adapter.style_applications[-1]
    assert application.plot_names == ["Plot1", "Plot2"]
    assert adapter.plot_styles[("Graph1", "Plot1")]["line_color"] == "#112233"
    assert adapter.plot_styles[("Graph1", "Plot2")]["symbol_kind"] == "square"
    assert adapter.plot_styles[("Graph1", "Plot2")]["symbol_color"] == "red"


@pytest.mark.asyncio
async def test_fake_close_resets_all_style_state(tmp_path: Path) -> None:
    service, manager, adapter, graph_id = await _started_graph(tmp_path)
    await service.edit_graph(
        EditGraphRequest(
            graph_id=graph_id,
            patch=GraphStylePatch(font_size=14),
        )
    )

    await manager.close(CloseAction.DISCARD)

    assert adapter.graph_styles == {}
    assert adapter.plot_styles == {}
    assert adapter.style_applications == []
