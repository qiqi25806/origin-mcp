from __future__ import annotations

from pathlib import Path

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.app import create_app
from origin_mcp.config import Settings


EXPECTED_TOOLS = {
    "origin_start_session", "origin_get_status", "origin_close_session",
    "origin_list_objects", "origin_import_data", "origin_create_plot",
    "origin_smooth_plot", "origin_inspect_graph", "origin_edit_graph",
    "origin_export_graph", "origin_save_project", "origin_save_template",
    "origin_list_templates", "origin_create_from_template",
}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    templates = tmp_path / "templates"
    templates.mkdir()
    return Settings(
        visible=False,
        operation_timeout_seconds=2,
        allowed_roots=(tmp_path.resolve(),),
        overwrite_by_default=False,
        template_directory=templates.resolve(),
    )


@pytest.mark.asyncio
async def test_exact_analysis_template_surface_and_closed_schemas(settings: Settings) -> None:
    app = create_app(settings, FakeOriginAdapter())
    async with create_connected_server_and_client_session(app, raise_exceptions=True) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    assert set(tools) == EXPECTED_TOOLS
    assert "origin_fit_plot" not in tools
    expected = {
        "origin_save_template": {
            "graph_id", "name", "description", "x_roles", "y_roles",
            "default_theme", "overwrite",
        },
        "origin_list_templates": set(),
        "origin_create_from_template": {"template_name", "sheet_id", "bindings"},
    }
    for name, fields in expected.items():
        schema = tools[name].inputSchema
        assert schema["additionalProperties"] is False
        assert set(schema.get("properties", {})) == fields
        serialized = str(schema).lower()
        assert "path" not in serialized
        assert "command" not in serialized


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": ["x"],
            "y_roles": ["y"], "overwrite": 1,
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": ["x"],
            "y_roles": ["y"], "overwrite": "false",
        }),
        ("origin_save_template", {
            "graph_id": "", "name": "force", "description": 7,
            "x_roles": ["x"], "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": 7, "name": "force", "x_roles": ["x"],
            "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": 7, "x_roles": ["x"],
            "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "description": 7,
            "x_roles": ["x"], "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": "x",
            "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": [1],
            "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": [""],
            "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": [["x"]],
            "y_roles": ["y"],
        }),
        ("origin_save_template", {
            "graph_id": "graph-001", "name": "force", "x_roles": ["x"],
            "y_roles": ["y"], "unexpected": True,
        }),
        ("origin_create_from_template", {
            "template_name": 7, "sheet_id": "sheet-001", "bindings": {"x": "X"},
        }),
        ("origin_create_from_template", {
            "template_name": "force", "sheet_id": 7, "bindings": {"x": "X"},
        }),
        ("origin_create_from_template", {
            "template_name": "force", "sheet_id": "sheet-001", "bindings": [],
        }),
        ("origin_create_from_template", {
            "template_name": "force", "sheet_id": "sheet-001", "bindings": {"x": 1},
        }),
        ("origin_create_from_template", {
            "template_name": "force", "sheet_id": "sheet-001", "bindings": {"": "X"},
        }),
        ("origin_create_from_template", {
            "template_name": "force", "sheet_id": "sheet-001", "bindings": {"x": ""},
        }),
        ("origin_create_from_template", {
            "template_name": "force", "sheet_id": "sheet-001",
            "bindings": {"x": "X"}, "unexpected": True,
        }),
        ("origin_list_templates", {"unexpected": "value"}),
    ],
)
async def test_raw_invalid_values_return_standard_invalid_parameter_envelope(
    settings: Settings,
    tool_name: str,
    arguments: dict[str, object],
) -> None:
    app = create_app(settings, FakeOriginAdapter())
    async with create_connected_server_and_client_session(app, raise_exceptions=True) as client:
        result = await client.call_tool(tool_name, arguments)

    assert result.isError is False
    assert result.structuredContent["ok"] is False
    assert result.structuredContent["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.asyncio
async def test_fake_template_workflow_returns_envelopes_and_resolvable_ids(
    settings: Settings,
    tmp_path: Path,
) -> None:
    first = tmp_path / "first.csv"
    first.write_text("Time,Force\n0,1\n1,3\n2,2\n", encoding="utf-8")
    second = tmp_path / "second.csv"
    second.write_text(
        "Time,Force,Smoothed\n0,2,2\n1,4,3\n2,1,2\n", encoding="utf-8"
    )
    adapter = FakeOriginAdapter(
        smoothing_report=True,
        smoothing_warnings=("smoothing warning",),
        smoothing_messages=("Origin smoothing message",),
    )
    app = create_app(settings, adapter)
    async with create_connected_server_and_client_session(app, raise_exceptions=True) as client:
        await client.call_tool("origin_start_session", {"visible": False})
        imported = await client.call_tool("origin_import_data", {
            "path": str(first), "x": "Time", "y": ["Force"],
        })
        plotted = await client.call_tool("origin_create_plot", {
            "sheet_id": imported.structuredContent["data"]["sheet_id"],
            "plot_type": "line", "x": "Time", "y": ["Force"],
        })
        smoothed = await client.call_tool("origin_smooth_plot", {
            "plot_id": plotted.structuredContent["data"]["plot_ids"][0],
            "method": "moving_average", "window": 3,
        })
        adapter.template_failure = "save_after_write"
        failed_save = await client.call_tool("origin_save_template", {
            "graph_id": plotted.structuredContent["data"]["graph_id"],
            "name": "failed", "x_roles": ["time"],
            "y_roles": ["force", "smooth"],
        })
        adapter.template_failure = None
        failed_save_entries = sorted(path.name for path in settings.template_directory.iterdir())
        saved = await client.call_tool("origin_save_template", {
            "graph_id": plotted.structuredContent["data"]["graph_id"],
            "name": "force", "description": "Force template",
            "x_roles": ["time"], "y_roles": ["force", "smooth"],
            "default_theme": "publication", "overwrite": False,
        })
        listed = await client.call_tool("origin_list_templates", {})
        duplicate = await client.call_tool("origin_save_template", {
            "graph_id": plotted.structuredContent["data"]["graph_id"],
            "name": "force", "x_roles": ["time"],
            "y_roles": ["force", "smooth"],
        })
        imported2 = await client.call_tool("origin_import_data", {
            "path": str(second), "x": "Time", "y": ["Force"],
        })
        created = await client.call_tool("origin_create_from_template", {
            "template_name": "force",
            "sheet_id": imported2.structuredContent["data"]["sheet_id"],
            "bindings": {
                "time": "Time", "force": "Force", "smooth": "Smoothed",
            },
        })
        incompatible = await client.call_tool("origin_create_from_template", {
            "template_name": "force",
            "sheet_id": imported2.structuredContent["data"]["sheet_id"],
            "bindings": {"force": "Force"},
        })
        unknown = await client.call_tool("origin_create_from_template", {
            "template_name": "missing",
            "sheet_id": imported2.structuredContent["data"]["sheet_id"],
            "bindings": {
                "time": "Time", "force": "Force", "smooth": "Smoothed",
            },
        })
        before_failure = await client.call_tool("origin_list_objects", {})
        adapter.template_failure = "create_after_graph"
        failed = await client.call_tool("origin_create_from_template", {
            "template_name": "force",
            "sheet_id": imported2.structuredContent["data"]["sheet_id"],
            "bindings": {
                "time": "Time", "force": "Force", "smooth": "Smoothed",
            },
        })
        adapter.template_failure = None
        objects = await client.call_tool("origin_list_objects", {})
        await client.call_tool("origin_close_session", {"action": "discard"})
        await client.call_tool("origin_start_session", {"visible": False})
        stale = await client.call_tool("origin_create_from_template", {
            "template_name": "force",
            "sheet_id": imported2.structuredContent["data"]["sheet_id"],
            "bindings": {
                "time": "Time", "force": "Force", "smooth": "Smoothed",
            },
        })

    assert saved.structuredContent["ok"] is True
    assert smoothed.structuredContent["ok"] is True
    assert smoothed.structuredContent["warnings"] == ["smoothing warning"]
    assert smoothed.structuredContent["origin_messages"] == [
        "Origin smoothing message"
    ]
    assert ".tmp." not in str(saved.structuredContent["data"])
    assert failed_save.structuredContent["error"]["code"] == "ORIGIN_ERROR"
    assert failed_save_entries == []
    saved_data = saved.structuredContent["data"]
    otpu_path = Path(saved_data["otpu_path"])
    metadata_path = Path(saved_data["metadata_path"])
    assert otpu_path.read_bytes().startswith(b"OTPU")
    metadata_text = metadata_path.read_text(encoding="utf-8")
    assert '"name": "force"' in metadata_text
    assert '"description": "Force template"' in metadata_text
    assert listed.structuredContent["ok"] is True
    assert listed.structuredContent["warnings"] == []
    assert listed.structuredContent["data"]["templates"][0]["metadata"]["name"] == "force"
    assert listed.structuredContent["data"]["templates"][0]["compatible"] is True
    assert created.structuredContent["ok"] is True
    ids = {
        item["object_id"] for item in objects.structuredContent["data"]
    }
    output = created.structuredContent["data"]
    assert {output["graph_id"], output["layer_id"], *output["plot_ids"]} <= ids
    smooth_output = smoothed.structuredContent["data"]
    assert {
        smooth_output["result_column_id"], smooth_output["result_plot_id"]
    } <= ids
    returned_ids = {
        imported.structuredContent["data"]["book_id"],
        imported.structuredContent["data"]["sheet_id"],
        plotted.structuredContent["data"]["graph_id"],
        plotted.structuredContent["data"]["layer_id"],
        *plotted.structuredContent["data"]["plot_ids"],
        imported2.structuredContent["data"]["book_id"],
        imported2.structuredContent["data"]["sheet_id"],
    }
    if smooth_output["report_id"] is not None:
        returned_ids.add(smooth_output["report_id"])
    assert returned_ids <= ids
    assert duplicate.structuredContent["error"]["code"] == "FILE_EXISTS"
    assert incompatible.structuredContent["error"]["code"] == "TEMPLATE_INCOMPATIBLE"
    assert unknown.structuredContent["error"]["code"] == "TEMPLATE_INCOMPATIBLE"
    assert failed.structuredContent["error"]["code"] == "ORIGIN_ERROR"
    assert stale.structuredContent["error"]["code"] == "OBJECT_NOT_FOUND"
    for response in (
        saved, listed, created, duplicate, incompatible, unknown, failed, stale,
    ):
        assert response.structuredContent["warnings"] == []
        assert response.structuredContent["origin_messages"] == []
    assert len(objects.structuredContent["data"]) == len(
        before_failure.structuredContent["data"]
    )
