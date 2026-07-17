from __future__ import annotations

import asyncio
from dataclasses import replace
import os
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.app import create_app
from origin_mcp.config import Settings
from origin_mcp.errors import ErrorCode, OriginMCPError


FOUNDATION_TOOLS = {
    "origin_start_session",
    "origin_get_status",
    "origin_close_session",
    "origin_list_objects",
    "origin_import_data",
    "origin_create_plot",
    "origin_smooth_plot",
    "origin_inspect_graph",
    "origin_edit_graph",
    "origin_export_graph",
    "origin_save_project",
    "origin_save_template",
    "origin_list_templates",
    "origin_create_from_template",
}
CONDA_EXE = Path(r"E:\Anaconda\Scripts\conda.exe")
WORKTREE = Path(__file__).resolve().parents[2]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    template_directory = tmp_path / "templates"
    template_directory.mkdir()
    return Settings(
        visible=True,
        operation_timeout_seconds=2,
        allowed_roots=(tmp_path.resolve(),),
        overwrite_by_default=False,
        template_directory=template_directory.resolve(),
    )


@pytest.mark.asyncio
async def test_session_tools_return_structured_envelopes(settings: Settings) -> None:
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert names == FOUNDATION_TOOLS

        started = await client.call_tool("origin_start_session", {"visible": False})
        assert started.structuredContent == {
            "ok": True,
            "data": {
                "session_id": "session-001",
                "origin_version": "2026",
                "visible": False,
            },
            "warnings": [],
            "origin_messages": [],
            "error": None,
        }

        status = await client.call_tool("origin_get_status", {})
        assert status.structuredContent["ok"] is True
        assert status.structuredContent["data"]["alive"] is True
        assert status.structuredContent["data"]["version"] == "2026"
        assert status.structuredContent["data"]["visible"] is False
        assert status.structuredContent["data"]["project_path"] is None
        assert status.structuredContent["data"]["dirty"] is False
        assert status.structuredContent["data"]["object_counts"] == {
            "book": 0,
            "sheet": 0,
            "graph": 0,
            "layer": 0,
            "plot": 0,
            "column": 0,
            "report": 0,
        }

        objects = await client.call_tool("origin_list_objects", {})
        assert objects.structuredContent["ok"] is True
        assert objects.structuredContent["data"] == []

        closed = await client.call_tool(
            "origin_close_session", {"action": "discard"}
        )
        assert closed.structuredContent["ok"] is True
        assert closed.structuredContent["data"] is None


@pytest.mark.asyncio
async def test_origin_errors_return_failure_envelopes(settings: Settings) -> None:
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        result = await client.call_tool("origin_get_status", {})

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "SESSION_UNAVAILABLE"


@pytest.mark.asyncio
async def test_start_failure_returns_actionable_origin_error_envelope(
    settings: Settings,
) -> None:
    class StartFailingAdapter(FakeOriginAdapter):
        def start(self, visible: bool):
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin failed to start. Verify that compatible 64-bit OriginPro is "
                "installed and licensed, that first-run setup has completed, and that "
                "Python and Origin bitness match.",
            )

    app = create_app(settings, StartFailingAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        result = await client.call_tool("origin_start_session", {"visible": False})

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "ORIGIN_ERROR"
    for fragment in ("installed", "licensed", "first-run", "64-bit"):
        assert fragment in result.structuredContent["error"]["message"]


@pytest.mark.asyncio
async def test_import_data_tool_returns_structured_result(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n1,3\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool(
            "origin_import_data",
            {
                "path": str(source),
                "columns": ["Time", "Force"],
                "x": "Time",
                "y": ["Force"],
            },
        )

    assert result.structuredContent == {
        "ok": True,
        "data": {
            "book_id": "book-001",
            "sheet_id": "sheet-001",
            "columns": ["Time", "Force"],
            "row_count": 2,
            "x": "Time",
            "y": ["Force"],
        },
        "warnings": [],
        "origin_messages": [],
        "error": None,
    }


@pytest.mark.asyncio
async def test_create_plot_tool_schema_and_structured_result(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force,Aux\n0,1,3\n1,2,4\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["origin_create_plot"].inputSchema
        plot_type_schema = schema["properties"]["plot_type"]
        if "$ref" in plot_type_schema:
            definition = plot_type_schema["$ref"].rsplit("/", 1)[-1]
            plot_type_schema = schema["$defs"][definition]
        assert set(plot_type_schema["enum"]) == {
            "line",
            "scatter",
            "line_symbol",
            "column",
            "area",
            "histogram",
            "box",
            "multi_curve",
        }
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "Time", "y": ["Force", "Aux"]},
        )
        result = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "multi_curve",
                "x": "Time",
                "y": ["Force", "Aux"],
                "title": "Forces",
                "theme": "presentation",
            },
        )

    assert result.structuredContent == {
        "ok": True,
        "data": {
            "graph_id": "graph-001",
            "layer_id": "layer-001",
            "plot_ids": ["plot-001", "plot-002"],
            "plot_type": "multi_curve",
            "theme": "presentation",
            "bindings": [
                {
                    "plot_id": "plot-001",
                    "sheet_id": "sheet-001",
                    "x": "Time",
                    "y": "Force",
                },
                {
                    "plot_id": "plot-002",
                    "sheet_id": "sheet-001",
                    "x": "Time",
                    "y": "Aux",
                },
            ],
        },
        "warnings": [],
        "origin_messages": [],
        "error": None,
    }


@pytest.mark.asyncio
async def test_smooth_plot_tool_has_closed_schema_and_structured_result(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n1,3\n2,2\n", encoding="utf-8")
    adapter = FakeOriginAdapter(
        smoothing_warnings=("window adjusted",),
        smoothing_messages=("Origin smooth complete",),
    )
    app = create_app(settings, adapter)

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["origin_smooth_plot"].inputSchema
        assert schema["additionalProperties"] is False
        method_schema = schema["properties"]["method"]
        assert set(method_schema["enum"]) == {
            "moving_average",
            "savitzky_golay",
            "lowess",
        }
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "Time", "y": ["Force"]},
        )
        plotted = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "line",
                "x": "Time",
                "y": ["Force"],
            },
        )
        result = await client.call_tool(
            "origin_smooth_plot",
            {
                "plot_id": plotted.structuredContent["data"]["plot_ids"][0],
                "method": "moving_average",
                "window": 3,
            },
        )
        listed = await client.call_tool("origin_list_objects", {})

    assert result.structuredContent == {
        "ok": True,
        "data": {
            "source_plot_id": "plot-001",
            "result_column_id": "column-001",
            "result_plot_id": "plot-002",
            "method": "moving_average",
            "report_id": None,
        },
        "warnings": ["window adjusted"],
        "origin_messages": ["Origin smooth complete"],
        "error": None,
    }
    listed_types = {
        item["object_id"]: item["object_type"]
        for item in listed.structuredContent["data"]
    }
    assert listed_types["column-001"] == "column"
    assert listed_types["plot-002"] == "plot"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"plot_id": 1, "method": "moving_average", "window": 3},
        {"plot_id": "plot-001", "method": 1, "window": 3},
        {"plot_id": "plot-001", "method": "moving_average", "window": True},
        {"plot_id": "plot-001", "method": "moving_average", "window": "3"},
        {
            "plot_id": "plot-001",
            "method": "savitzky_golay",
            "window": 5,
            "polynomial_order": "2",
        },
        {"plot_id": "plot-001", "method": "lowess", "fraction": True},
        {"plot_id": "plot-001", "method": "lowess", "fraction": "0.5"},
    ],
)
async def test_smooth_plot_tool_strictly_rejects_raw_scalar_coercion(
    settings: Settings,
    arguments: dict[str, object],
) -> None:
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool("origin_smooth_plot", arguments)

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_smooth_plot_unknown_field_returns_standard_failure_envelope(
    settings: Settings,
) -> None:
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert tools["origin_smooth_plot"].inputSchema["additionalProperties"] is False
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool(
            "origin_smooth_plot",
            {
                "plot_id": "plot-001",
                "method": "moving_average",
                "window": 3,
                "unexpected": "reject me",
            },
        )

    assert result.isError is False
    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_create_plot_tool_returns_stable_domain_failure(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "Time", "y": ["Force"]},
        )
        result = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "line",
                "x": "Time",
                "y": [],
            },
        )

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_inspect_graph_tool_schema_and_structured_result(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "inspection.csv"
    source.write_text("X,Y\n0,1\n1,\n2,5\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["origin_inspect_graph"].inputSchema
        assert schema["required"] == ["graph_id"]
        assert set(schema["properties"]) == {"graph_id"}
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "X", "y": ["Y"]},
        )
        plotted = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "line",
                "x": "X",
                "y": ["Y"],
            },
        )
        result = await client.call_tool(
            "origin_inspect_graph",
            {"graph_id": plotted.structuredContent["data"]["graph_id"]},
        )

    assert result.structuredContent["ok"] is True
    assert result.structuredContent["warnings"] == []
    assert result.structuredContent["origin_messages"] == []
    assert result.structuredContent["error"] is None
    data = result.structuredContent["data"]
    assert data["graph_id"] == "graph-001"
    assert data["origin_name"] == "Graph1"
    assert data["layers"][0]["layer_id"] == "layer-001"
    plot = data["layers"][0]["plots"][0]
    assert plot["binding"] == {
        "plot_id": "plot-001",
        "sheet_id": "sheet-001",
        "x": "X",
        "y": "Y",
    }
    assert plot["style"] == {
        "color": [31, 119, 180],
        "symbol_kind": 3,
        "symbol_size": 8.0,
        "transparency": 0.0,
    }
    assert plot["statistics"]["point_count"] == 3
    assert plot["statistics"]["missing_count"] == 1
    assert plot["statistics"]["standard_deviation"] == pytest.approx(8**0.5)


@pytest.mark.asyncio
async def test_inspect_graph_tool_returns_stable_object_failure(
    settings: Settings,
) -> None:
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool(
            "origin_inspect_graph",
            {"graph_id": "graph-999"},
        )

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "OBJECT_NOT_FOUND"


@pytest.mark.asyncio
async def test_edit_graph_tool_schema_result_and_validation_envelopes(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "style.csv"
    source.write_text("X,Y\n0,1\n1,2\n", encoding="utf-8")
    adapter = FakeOriginAdapter()
    app = create_app(settings, adapter)

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["origin_edit_graph"].inputSchema
        assert schema["required"] == ["graph_id"]
        assert set(schema["properties"]) == {"graph_id", "theme", "patch"}
        patch_schema = next(
            item
            for item in schema["properties"]["patch"]["anyOf"]
            if item.get("type") == "object"
        )
        assert patch_schema["additionalProperties"] is False
        assert set(patch_schema["properties"]) == {
            "canvas_width_inches",
            "canvas_height_inches",
            "x_min",
            "x_max",
            "y_min",
            "y_max",
            "x_scale",
            "y_scale",
            "font_family",
            "font_size",
            "title",
            "x_title",
            "y_title",
            "legend_visible",
            "x_grid_visible",
            "y_grid_visible",
            "line_color",
            "line_style",
            "line_width",
            "symbol_kind",
            "symbol_size",
            "symbol_color",
        }
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "X", "y": ["Y"]},
        )
        plotted = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "line",
                "x": "X",
                "y": ["Y"],
                "theme": "origin_default",
            },
        )
        graph_id = plotted.structuredContent["data"]["graph_id"]
        edited = await client.call_tool(
            "origin_edit_graph",
            {
                "graph_id": graph_id,
                "theme": "minimal",
                "patch": {"legend_visible": False, "title": "", "line_width": 0},
            },
        )
        invalid_color = await client.call_tool(
            "origin_edit_graph",
            {"graph_id": graph_id, "patch": {"line_color": "not-a-color"}},
        )
        unknown = await client.call_tool(
            "origin_edit_graph",
            {"graph_id": graph_id, "patch": {"mystery_style": 1}},
        )
        coerced_bool = await client.call_tool(
            "origin_edit_graph",
            {"graph_id": graph_id, "patch": {"legend_visible": 1}},
        )
        numeric_string = await client.call_tool(
            "origin_edit_graph",
            {"graph_id": graph_id, "patch": {"font_size": "12"}},
        )

    assert edited.structuredContent["ok"] is True
    assert edited.structuredContent["data"]["graph_id"] == "graph-001"
    assert edited.structuredContent["data"]["theme"] == "minimal"
    assert edited.structuredContent["data"]["applied_style"]["legend_visible"] is False
    assert edited.structuredContent["data"]["applied_style"]["title"] == ""
    assert edited.structuredContent["data"]["applied_style"]["line_width"] == 0.0
    assert invalid_color.structuredContent["ok"] is False
    assert invalid_color.structuredContent["error"]["code"] == "INVALID_PARAMETER"
    assert unknown.structuredContent["ok"] is False
    assert unknown.structuredContent["error"]["code"] == "INVALID_PARAMETER"
    assert coerced_bool.structuredContent["ok"] is False
    assert coerced_bool.structuredContent["error"]["code"] == "INVALID_PARAMETER"
    assert numeric_string.structuredContent["ok"] is False
    assert numeric_string.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_export_graph_tool_schema_and_structured_envelopes(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "export.csv"
    source.write_text("X,Y\n0,1\n1,2\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["origin_export_graph"].inputSchema
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["graph_id", "path", "format"]
        assert set(schema["properties"]) == {
            "graph_id",
            "path",
            "format",
            "dpi",
            "width",
            "height",
            "transparent",
            "overwrite",
        }
        format_schema = schema["properties"]["format"]
        if "$ref" in format_schema:
            format_schema = schema["$defs"][format_schema["$ref"].rsplit("/", 1)[-1]]
        assert format_schema["enum"] == ["png", "tiff", "pdf", "svg"]

        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "X", "y": ["Y"]},
        )
        plotted = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "line",
                "x": "X",
                "y": ["Y"],
                "theme": "origin_default",
            },
        )
        graph_id = plotted.structuredContent["data"]["graph_id"]
        exported = await client.call_tool(
            "origin_export_graph",
            {
                "graph_id": graph_id,
                "path": str(tmp_path / "plot.PNG"),
                "format": "png",
                "width": 800,
            },
        )
        unsupported = await client.call_tool(
            "origin_export_graph",
            {
                "graph_id": graph_id,
                "path": str(tmp_path / "bad.svg"),
                "format": "svg",
                "width": 800,
            },
        )

    assert exported.structuredContent == {
        "ok": True,
        "data": {
            "path": str((tmp_path / "plot.PNG").resolve()),
            "format": "png",
            "settings": {
                "dpi": None,
                "width": 800,
                "height": None,
                "transparent": False,
            },
        },
        "warnings": [],
        "origin_messages": [],
        "error": None,
    }
    assert unsupported.structuredContent["ok"] is False
    assert unsupported.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_save_project_tool_saves_without_closing_and_returns_envelopes(
    settings: Settings,
    tmp_path: Path,
) -> None:
    adapter = FakeOriginAdapter(dirty=True)
    app = create_app(settings, adapter)
    target = tmp_path / "session.OPJU"

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["origin_save_project"].inputSchema
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["path"]
        assert set(schema["properties"]) == {"path", "overwrite"}
        await client.call_tool("origin_start_session", {"visible": False})
        saved = await client.call_tool(
            "origin_save_project", {"path": str(target)}
        )
        status = await client.call_tool("origin_get_status", {})
        invalid = await client.call_tool(
            "origin_save_project", {"path": str(tmp_path / "bad.opj")}
        )

    assert saved.structuredContent == {
        "ok": True,
        "data": {"path": str(target.resolve())},
        "warnings": [],
        "origin_messages": [],
        "error": None,
    }
    assert status.structuredContent["data"]["alive"] is True
    assert status.structuredContent["data"]["dirty"] is False
    assert adapter.close_calls == []
    assert invalid.structuredContent["ok"] is False
    assert invalid.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_export_and_save_tools_strictly_validate_raw_top_level_inputs(
    settings: Settings,
    tmp_path: Path,
) -> None:
    app = create_app(settings, FakeOriginAdapter())
    valid_export = {
        "graph_id": "graph-001",
        "path": str(tmp_path / "plot.png"),
        "format": "png",
    }
    invalid_export_values = [
        ("graph_id", 1),
        ("path", 1),
        ("format", 1),
        ("dpi", "300"),
        ("dpi", True),
        ("width", "800"),
        ("width", False),
        ("height", "480"),
        ("height", True),
        ("transparent", 1),
        ("transparent", "false"),
        ("overwrite", 0),
        ("overwrite", "true"),
    ]
    invalid_save_values = [
        {"path": 1},
        {"path": str(tmp_path / "project.opju"), "overwrite": 1},
        {"path": str(tmp_path / "project.opju"), "overwrite": "false"},
    ]

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        export_results = []
        for field, value in invalid_export_values:
            arguments = dict(valid_export)
            arguments[field] = value
            export_results.append(
                await client.call_tool("origin_export_graph", arguments)
            )
        save_results = [
            await client.call_tool("origin_save_project", arguments)
            for arguments in invalid_save_values
        ]
        unknown_export = await client.call_tool(
            "origin_export_graph", {**valid_export, "unknown": 1}
        )
        unknown_save = await client.call_tool(
            "origin_save_project",
            {"path": str(tmp_path / "project.opju"), "unknown": 1},
        )

    for result in [*export_results, *save_results]:
        assert result.structuredContent["ok"] is False
        assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"
    assert unknown_export.isError is True
    assert unknown_export.structuredContent is None
    assert unknown_save.isError is True
    assert unknown_save.structuredContent is None


@pytest.mark.asyncio
async def test_inspect_graph_tool_maps_malformed_adapter_value_to_domain_envelope(
    settings: Settings,
    tmp_path: Path,
) -> None:
    class InvalidScaleAdapter(FakeOriginAdapter):
        def inspect_graph(self, graph_name: str):
            result = super().inspect_graph(graph_name)
            layer = result.layers[0]
            return replace(
                result,
                layers=[
                    replace(
                        layer,
                        x_axis=replace(layer.x_axis, scale=float("inf")),
                    )
                ],
            )

    source = tmp_path / "inspection.csv"
    source.write_text("X,Y\n0,1\n", encoding="utf-8")
    app = create_app(settings, InvalidScaleAdapter())
    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool(
            "origin_import_data",
            {"path": str(source), "x": "X", "y": ["Y"]},
        )
        plotted = await client.call_tool(
            "origin_create_plot",
            {
                "sheet_id": imported.structuredContent["data"]["sheet_id"],
                "plot_type": "line",
                "x": "X",
                "y": ["Y"],
            },
        )
        result = await client.call_tool(
            "origin_inspect_graph",
            {"graph_id": plotted.structuredContent["data"]["graph_id"]},
        )

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "ORIGIN_ERROR"


@pytest.mark.asyncio
async def test_import_data_tool_maps_corrupt_xlsx_to_failure_envelope(
    settings: Settings,
    tmp_path: Path,
) -> None:
    source = tmp_path / "corrupt.xlsx"
    source.write_bytes(b"PK\x03\x04broken")
    before = source.read_bytes()
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool("origin_import_data", {"path": str(source)})

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"
    assert source.read_bytes() == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid_arguments",
    [
        {"header_row": -1},
        {"columns": []},
    ],
)
async def test_import_data_tool_maps_request_validation_to_failure_envelope(
    settings: Settings,
    tmp_path: Path,
    invalid_arguments: dict[str, object],
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool(
            "origin_import_data",
            {"path": str(source), **invalid_arguments},
        )

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "roles",
    [
        {"x": "Time", "y": ["Force", "Force"]},
        {"x": "Time", "y": ["Time", "Force"]},
    ],
)
async def test_import_data_tool_rejects_ambiguous_roles(
    settings: Settings,
    tmp_path: Path,
    roles: dict[str, object],
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    app = create_app(settings, FakeOriginAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        result = await client.call_tool(
            "origin_import_data",
            {"path": str(source), **roles},
        )

    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_unexpected_tool_exceptions_are_not_converted(
    settings: Settings,
) -> None:
    class UnexpectedStatusAdapter(FakeOriginAdapter):
        def status(self):
            raise RuntimeError("unexpected adapter defect")

    app = create_app(settings, UnexpectedStatusAdapter())

    async with create_connected_server_and_client_session(
        app, raise_exceptions=True
    ) as client:
        await client.call_tool("origin_start_session", {"visible": True})
        result = await client.call_tool("origin_get_status", {})

    assert result.isError is True
    assert result.structuredContent is None
    assert "unexpected adapter defect" in result.content[0].text


@pytest.mark.asyncio
async def test_stdio_server_initializes_and_lists_exact_foundation_tools(
    tmp_path: Path,
) -> None:
    template_directory = tmp_path / "templates"
    template_directory.mkdir()
    config_path = tmp_path / "origin-mcp.toml"
    config_path.write_text(
        "\n".join(
            (
                "[origin]",
                "visible = true",
                "operation_timeout_seconds = 2",
                "",
                "[files]",
                f'allowed_roots = ["{tmp_path.as_posix()}"]',
                "overwrite_by_default = false",
                "",
                "[templates]",
                f'directory = "{template_directory.as_posix()}"',
            )
        ),
        encoding="utf-8",
    )
    server = StdioServerParameters(
        command=str(CONDA_EXE),
        args=[
            "run",
            "--no-capture-output",
            "-n",
            "origin-mcp",
            "python",
            "-m",
            "origin_mcp.server",
        ],
        cwd=WORKTREE,
        env={**os.environ, "ORIGIN_MCP_CONFIG": str(config_path)},
    )

    async with asyncio.timeout(20):
        async with stdio_client(server) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as client:
                initialized = await client.initialize()
                tools = await client.list_tools()

    assert initialized.serverInfo.name == "Origin MCP"
    assert {tool.name for tool in tools.tools} == FOUNDATION_TOOLS
