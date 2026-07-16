from __future__ import annotations

from pathlib import Path
import threading
import time

import pandas as pd

from origin_mcp.adapters.base import (
    AdapterObject,
    AdapterSession,
    AdapterStatus,
    ImportedSheet,
)
from origin_mcp.models import ObjectType
from origin_mcp.errors import ErrorCode, OriginMCPError


class FakeOriginAdapter:
    def __init__(
        self,
        *,
        dirty: bool = False,
        operation_delay: float = 0.0,
        version: str = "2026",
    ) -> None:
        self.alive = False
        self.owns_instance = False
        self.dirty = dirty
        self.operation_delay = operation_delay
        self.version = version
        self.visible = False
        self.project_path: Path | None = None
        self.objects: list[AdapterObject] = []
        self.saved_paths: list[Path] = []
        self.close_calls: list[bool] = []
        self.imported_frames: list[pd.DataFrame] = []
        self.imported_names: list[tuple[str, str]] = []
        self.max_concurrent_operations = 0
        self._active_operations = 0
        self._operation_lock = threading.Lock()
        self._session_number = 0

    def start(self, visible: bool) -> AdapterSession:
        if self.owns_instance:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "Origin session is already running",
            )
        self._session_number += 1
        self.owns_instance = True
        self.alive = True
        self.visible = visible
        return AdapterSession(
            session_id=f"session-{self._session_number:03d}",
            version=self.version,
            visible=visible,
        )

    def status(self) -> AdapterStatus:
        return AdapterStatus(
            alive=self.alive,
            version=self.version if self.alive else None,
            visible=self.visible,
            project_path=self.project_path,
            dirty=self.dirty,
            owned=self.owns_instance,
        )

    def list_objects(self) -> list[AdapterObject]:
        self._require_alive()
        return list(self.objects)

    def import_table(
        self,
        frame: pd.DataFrame,
        book_name: str,
        sheet_name: str,
    ) -> ImportedSheet:
        self._require_alive()
        sequence = len(self.imported_frames) + 1
        origin_book_name = f"Book{sequence}"
        origin_sheet_name = sheet_name or "Sheet1"
        self.imported_frames.append(frame)
        self.imported_names.append((book_name, sheet_name))
        self.objects.extend(
            (
                AdapterObject(ObjectType.BOOK, origin_book_name),
                AdapterObject(
                    ObjectType.SHEET,
                    origin_sheet_name,
                    origin_book_name,
                ),
            )
        )
        self.dirty = True
        return ImportedSheet(origin_book_name, origin_sheet_name)

    def save(self, path: Path) -> None:
        self._require_alive()
        normalized = Path(path).resolve(strict=False)
        self.project_path = normalized
        self.saved_paths.append(normalized)
        self.dirty = False

    def close(self, discard: bool) -> None:
        self._require_owned_instance()
        if self.dirty and not discard:
            raise OriginMCPError(
                ErrorCode.SESSION_DIRTY,
                "Origin session contains unsaved changes",
            )
        self.close_calls.append(discard)
        self.owns_instance = False
        self.alive = False
        self.dirty = False
        self.project_path = None
        self.objects.clear()
        self.imported_frames.clear()
        self.imported_names.clear()

    def probe(self) -> bool:
        self._require_alive()
        with self._operation_lock:
            self._active_operations += 1
            self.max_concurrent_operations = max(
                self.max_concurrent_operations,
                self._active_operations,
            )
        try:
            if self.operation_delay:
                time.sleep(self.operation_delay)
            return True
        finally:
            with self._operation_lock:
                self._active_operations -= 1

    def _require_alive(self) -> None:
        if not self.alive:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )

    def _require_owned_instance(self) -> None:
        if not self.owns_instance:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )
