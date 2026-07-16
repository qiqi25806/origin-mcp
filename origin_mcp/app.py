from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from origin_mcp.adapters.base import OriginAdapter
from origin_mcp.config import Settings
from origin_mcp.errors import OriginMCPError
from origin_mcp.models import CloseAction, ObjectType, SessionInfo, ToolEnvelope
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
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
    active_session_id: str | None = None

    @app.tool(name="origin_start_session")
    async def origin_start_session(
        visible: bool | None = None,
    ) -> dict[str, Any]:
        nonlocal active_session_id
        try:
            async with start_lock:
                manager.visible = settings.visible if visible is None else visible
                session = await manager.start()
                active_session_id = session.session_id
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
            return ToolEnvelope.success(status).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_close_session")
    async def origin_close_session(
        action: CloseAction,
        save_path: str | None = None,
    ) -> dict[str, Any]:
        nonlocal active_session_id
        try:
            await manager.close(
                action,
                Path(save_path) if save_path is not None else None,
            )
            if action in (CloseAction.SAVE, CloseAction.DISCARD):
                active_session_id = None
            return ToolEnvelope.success(None).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    @app.tool(name="origin_list_objects")
    async def origin_list_objects(
        object_type: ObjectType | None = None,
    ) -> dict[str, Any]:
        try:
            objects = await manager.run(
                lambda: registry.list(active_session_id or "", object_type)
            )
            return ToolEnvelope.success(objects).model_dump(mode="json")
        except OriginMCPError as exc:
            return exc.to_envelope()

    return app
