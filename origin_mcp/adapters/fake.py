from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
import time

import pandas as pd

from origin_mcp.adapters.base import (
    AdapterObject,
    AdapterSession,
    AdapterStatus,
    CreatedGraph,
    ImportedSheet,
)
from origin_mcp.models import ObjectType, PlotType
from origin_mcp.errors import ErrorCode, OriginMCPError


@dataclass(frozen=True, slots=True)
class FakeCreatedPlot:
    sheet_name: str
    plot_type: PlotType
    x: str | None
    y: list[str]
    title: str | None
    graph_name: str
    layer_name: str
    plot_names: list[str]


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
        self.sheet_columns_by_name: dict[str, list[str]] = {}
        self.created_plots: list[FakeCreatedPlot] = []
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
        self.sheet_columns_by_name[origin_sheet_name] = [
            str(column) for column in frame.columns
        ]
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

    def sheet_columns(self, sheet_name: str) -> list[str]:
        self._require_alive()
        try:
            return list(self.sheet_columns_by_name[sheet_name])
        except KeyError as exc:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin worksheet not found: {sheet_name}",
            ) from exc

    def create_plot(
        self,
        sheet_name: str,
        plot_type: PlotType,
        x: str | None,
        y: list[str],
        title: str | None,
    ) -> CreatedGraph:
        self._require_alive()
        if sheet_name not in self.sheet_columns_by_name:
            raise OriginMCPError(
                ErrorCode.OBJECT_NOT_FOUND,
                f"Origin worksheet not found: {sheet_name}",
            )
        graph_number = len(self.created_plots) + 1
        graph_name = f"Graph{graph_number}"
        layer_name = f"Layer{graph_number}"
        first_plot = sum(len(item.plot_names) for item in self.created_plots) + 1
        plot_names = [
            f"Plot{index}" for index in range(first_plot, first_plot + len(y))
        ]
        created = FakeCreatedPlot(
            sheet_name=sheet_name,
            plot_type=plot_type,
            x=x,
            y=list(y),
            title=title,
            graph_name=graph_name,
            layer_name=layer_name,
            plot_names=plot_names,
        )
        self.created_plots.append(created)
        self.objects.extend(
            [
                AdapterObject(ObjectType.GRAPH, graph_name),
                AdapterObject(ObjectType.LAYER, layer_name, graph_name),
            ]
            + [
                AdapterObject(ObjectType.PLOT, plot_name, layer_name)
                for plot_name in plot_names
            ]
        )
        self.dirty = True
        return CreatedGraph(graph_name, layer_name, plot_names)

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
        self.sheet_columns_by_name.clear()
        self.created_plots.clear()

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
