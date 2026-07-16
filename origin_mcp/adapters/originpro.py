from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import originpro as op

from origin_mcp.adapters.base import AdapterObject, AdapterSession, AdapterStatus
from origin_mcp.errors import ErrorCode, OriginMCPError


_COM_EXCEPTIONS = (OSError, RuntimeError)


class OriginProAdapter:
    def __init__(self) -> None:
        self._alive = False
        self._version: str | None = None
        self._visible = False
        self._project_path: Path | None = None
        self._dirty = False

    def start(self, visible: bool) -> AdapterSession:
        if self._alive:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "An independent Origin session is already running",
            )

        try:
            op.set_show(visible)
            version = str(op.get_lt_str("$(@V)"))
            if not version:
                version = str(op.org_ver())
        except _COM_EXCEPTIONS as exc:
            self._clear_state()
            try:
                op.exit()
            except _COM_EXCEPTIONS as cleanup_exc:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin failed to start and its independent instance "
                    f"could not be closed: {cleanup_exc}",
                ) from exc
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to start: {exc}",
            ) from exc

        self._alive = True
        self._version = version
        self._visible = visible
        return AdapterSession(
            session_id=f"origin-{uuid4()}",
            version=version,
            visible=visible,
        )

    def status(self) -> AdapterStatus:
        if self._alive:
            try:
                op.get_lt_str("%H")
            except _COM_EXCEPTIONS:
                self._clear_state()

        return AdapterStatus(
            alive=self._alive,
            version=self._version,
            visible=self._visible,
            project_path=self._project_path,
            dirty=self._dirty,
        )

    def list_objects(self) -> list[AdapterObject]:
        self._require_alive()
        return []

    def save(self, path: Path) -> None:
        self._require_alive()
        try:
            saved = op.save(str(path))
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to save the project to {path}: {exc}",
            ) from exc
        if not saved:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to save the project to {path}",
            )
        self._project_path = Path(path).resolve(strict=False)
        self._dirty = False

    def close(self, discard: bool) -> None:
        self._require_alive()
        try:
            op.exit()
        except _COM_EXCEPTIONS as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to close its independent instance: {exc}",
            ) from exc
        self._clear_state()

    def _require_alive(self) -> None:
        if not self._alive:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )

    def _clear_state(self) -> None:
        self._alive = False
        self._version = None
        self._visible = False
        self._project_path = None
        self._dirty = False
