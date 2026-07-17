from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from origin_mcp.adapters.base import OriginAdapter
from origin_mcp.config import Settings
from origin_mcp.errors import OriginMCPError
from origin_mcp.models import (
    CloseAction,
    ObjectType,
    PlotType,
    SessionInfo,
    ToolEnvelope,
)
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, import_request_from_tool
from origin_mcp.services.analysis import (
    AnalysisService,
    OptionalStrictSmoothIntegerToolValue,
    OptionalStrictSmoothNumberToolValue,
    SmoothMethodToolValue,
    StrictSmoothStringToolValue,
    smooth_request_from_tool,
)
from origin_mcp.services.export import (
    ExportFormatToolValue,
    ExportService,
    OptionalStrictIntegerToolValue,
    StrictBooleanToolValue,
    StrictStringToolValue,
    export_request_from_tool,
    save_project_request_from_tool,
)
from origin_mcp.services.inspection import InspectionService
from origin_mcp.services.plotting import PlottingService, plot_request_from_tool
from origin_mcp.services.styling import (
    GraphStylePatchPayload,
    StylingService,
    ThemeName,
    edit_request_from_tool,
)
from origin_mcp.sessions import SessionManager


def create_app(settings: Settings, adapter: OriginAdapter) -> FastMCP:
    registry = ObjectRegistry()
    manager = SessionManager(
        adapter,
        visible=settings.visible,
        timeout_seconds=settings.operation_timeout_seconds,
        path_policy=PathPolicy(
            settings.allowed_roots,
            overwrite_by_default=settings.overwrite_by_default,
        ),
        registry=registry,
    )
    app = FastMCP("Origin MCP", json_response=True)
    start_lock = asyncio.Lock()
    data_service = DataService(manager)
    plotting_service = PlottingService(manager)
    inspection_service = InspectionService(manager)
    styling_service = StylingService(manager)
    export_service = ExportService(manager)
    analysis_service = AnalysisService(manager)

    @app.tool(name="origin_start_session")
    async def origin_start_session(
        visible: bool | None = None,
    ) -> dict[str, Any]:
        try:
            async with start_lock:
                manager.visible = settings.visible if visible is None else visible
                session = await manager.start()
            data = SessionInfo(
                session_id=session.session_id,
                origin_version=session.version,
                visible=session.visible,
            )
            return ToolEnvelope.success(data).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_get_status")
    async def origin_get_status() -> dict[str, Any]:
        try:
            status = await manager.status()
            if status.alive:
                object_counts = await manager.object_counts()
            else:
                object_counts = {object_type.value: 0 for object_type in ObjectType}
            data = {
                "alive": status.alive,
                "version": status.version,
                "visible": status.visible,
                "project_path": status.project_path,
                "dirty": status.dirty,
                "owned": status.owned,
                "object_counts": object_counts,
            }
            return ToolEnvelope.success(data).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_close_session")
    async def origin_close_session(
        action: CloseAction,
        save_path: str | None = None,
    ) -> dict[str, Any]:
        try:
            await manager.close(
                action,
                Path(save_path) if save_path is not None else None,
            )
            return ToolEnvelope.success(None).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_list_objects")
    async def origin_list_objects(
        object_type: ObjectType | None = None,
    ) -> dict[str, Any]:
        try:
            objects = await manager.list_objects(object_type)
            return ToolEnvelope.success(objects).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_import_data")
    async def origin_import_data(
        path: str,
        worksheet: str | int | None = None,
        header_row: int = 0,
        columns: list[str] | None = None,
        x: str | None = None,
        y: list[str] | None = None,
    ) -> dict[str, Any]:
        try:
            result = await data_service.import_data(
                import_request_from_tool(
                    path=Path(path),
                    worksheet=worksheet,
                    header_row=header_row,
                    columns=columns,
                    x=x,
                    y=y,
                )
            )
            return ToolEnvelope.success(result).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_create_plot")
    async def origin_create_plot(
        sheet_id: str,
        plot_type: PlotType,
        x: str | None = None,
        y: list[str] | None = None,
        title: str | None = None,
        theme: ThemeName = ThemeName.PUBLICATION,
    ) -> dict[str, Any]:
        try:
            result = await plotting_service.create_plot(
                plot_request_from_tool(
                    sheet_id=sheet_id,
                    plot_type=plot_type,
                    x=x,
                    y=y,
                    title=title,
                    theme=theme.value,
                )
            )
            return ToolEnvelope.success(result).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_inspect_graph")
    async def origin_inspect_graph(graph_id: str) -> dict[str, Any]:
        try:
            result = await inspection_service.inspect_graph(graph_id)
            return ToolEnvelope.success(result).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    async def run_origin_smooth_plot(
        plot_id: StrictSmoothStringToolValue,
        method: SmoothMethodToolValue,
        window: OptionalStrictSmoothIntegerToolValue = None,
        polynomial_order: OptionalStrictSmoothIntegerToolValue = None,
        fraction: OptionalStrictSmoothNumberToolValue = None,
        raw_extra: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        try:
            result = await analysis_service.smooth(
                smooth_request_from_tool(
                    plot_id=plot_id,
                    method=method,
                    window=window,
                    polynomial_order=polynomial_order,
                    fraction=fraction,
                    extra=raw_extra,
                )
            )
            return ToolEnvelope.success(
                result,
                warnings=result.warnings,
                origin_messages=result.origin_messages,
            ).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_smooth_plot")
    async def origin_smooth_plot(
        plot_id: StrictSmoothStringToolValue,
        method: SmoothMethodToolValue,
        window: OptionalStrictSmoothIntegerToolValue = None,
        polynomial_order: OptionalStrictSmoothIntegerToolValue = None,
        fraction: OptionalStrictSmoothNumberToolValue = None,
    ) -> dict[str, Any]:
        """Add an Origin-native smoothing result to an existing plot layer."""
        return await run_origin_smooth_plot(
            plot_id,
            method,
            window,
            polynomial_order,
            fraction,
        )

    @app.tool(name="origin_edit_graph")
    async def origin_edit_graph(
        graph_id: str,
        theme: ThemeName | None = None,
        patch: GraphStylePatchPayload | None = None,
    ) -> dict[str, Any]:
        """Apply a built-in theme and/or a partial validated graph-style patch.

        Canvas dimensions are inches. Colors accept #RRGGBB or black, white,
        red, green, blue, cyan, magenta, yellow, orange, and gray.
        """
        try:
            result = await styling_service.edit_graph(
                edit_request_from_tool(
                    graph_id,
                    None if theme is None else theme.value,
                    patch,
                )
            )
            return ToolEnvelope.success(result).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_export_graph")
    async def origin_export_graph(
        graph_id: StrictStringToolValue,
        path: StrictStringToolValue,
        format: ExportFormatToolValue,
        dpi: OptionalStrictIntegerToolValue = None,
        width: OptionalStrictIntegerToolValue = None,
        height: OptionalStrictIntegerToolValue = None,
        transparent: StrictBooleanToolValue = False,
        overwrite: StrictBooleanToolValue = False,
    ) -> dict[str, Any]:
        """Export a registered graph to PNG, TIFF, PDF, or SVG.

        Width is pixels and is supported only for PNG/TIFF. Installed
        originpro 1.1.15 does not support the dpi, height, or transparent
        fields through the required export APIs; non-default requests are
        rejected instead of being silently ignored.
        """
        try:
            result = await export_service.export_graph(
                export_request_from_tool(
                    graph_id=graph_id,
                    path=path,
                    format=format,
                    dpi=dpi,
                    width=width,
                    height=height,
                    transparent=transparent,
                    overwrite=overwrite,
                )
            )
            return ToolEnvelope.success(result).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_save_project")
    async def origin_save_project(
        path: StrictStringToolValue,
        overwrite: StrictBooleanToolValue = False,
    ) -> dict[str, Any]:
        """Save the active project as a non-empty OPJU file without closing."""
        try:
            request = save_project_request_from_tool(
                path=path, overwrite=overwrite
            )
            result = await export_service.save_project(
                request.path, request.overwrite
            )
            return ToolEnvelope.success(result).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    # FastMCP's default dynamic argument models ignore unknown fields. Close
    # strict public boundaries and regenerate their advertised schemas so
    # runtime behavior and JSON Schema agree.
    for tool_name in (
        "origin_export_graph",
        "origin_save_project",
    ):
        tool = app._tool_manager.get_tool(tool_name)
        if tool is None:
            raise RuntimeError(f"Registered MCP tool is unavailable: {tool_name}")
        tool.fn_metadata.arg_model.model_config["extra"] = "forbid"
        tool.fn_metadata.arg_model.model_rebuild(force=True)
        tool.parameters = tool.fn_metadata.arg_model.model_json_schema(
            by_alias=True
        )

    # Preserve raw unknown keys until the domain boundary can return a standard
    # INVALID_PARAMETER envelope. The advertised schema remains closed.
    smooth_tool = app._tool_manager.get_tool("origin_smooth_plot")
    if smooth_tool is None:
        raise RuntimeError("Registered MCP tool is unavailable: origin_smooth_plot")
    known_smooth_fields = {
        "plot_id",
        "method",
        "window",
        "polynomial_order",
        "fraction",
    }

    async def origin_smooth_plot_raw_boundary(**arguments: object) -> dict[str, Any]:
        raw = dict(arguments)
        return await run_origin_smooth_plot(
            plot_id=raw.pop("plot_id"),
            method=raw.pop("method"),
            window=raw.pop("window", None),
            polynomial_order=raw.pop("polynomial_order", None),
            fraction=raw.pop("fraction", None),
            raw_extra={
                key: value for key, value in raw.items() if key not in known_smooth_fields
            },
        )

    smooth_tool.fn = origin_smooth_plot_raw_boundary
    smooth_base_model = smooth_tool.fn_metadata.arg_model

    class SmoothRawArgumentModel(smooth_base_model):
        model_config = {
            **smooth_base_model.model_config,
            "extra": "allow",
        }

        def model_dump_one_level(self) -> dict[str, Any]:
            values = super().model_dump_one_level()
            values.update(self.__pydantic_extra__ or {})
            return values

    SmoothRawArgumentModel.model_rebuild(force=True)
    smooth_tool.fn_metadata.arg_model = SmoothRawArgumentModel
    smooth_schema = smooth_tool.fn_metadata.arg_model.model_json_schema(by_alias=True)
    smooth_schema["additionalProperties"] = False
    smooth_tool.parameters = smooth_schema

    return app
