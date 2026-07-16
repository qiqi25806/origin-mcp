from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

import pandas as pd

from origin_mcp.models import ObjectType, PlotType


@dataclass(frozen=True, slots=True)
class AdapterSession:
    session_id: str
    version: str
    visible: bool


@dataclass(frozen=True, slots=True)
class AdapterStatus:
    alive: bool
    version: str | None
    visible: bool
    project_path: Path | None
    dirty: bool
    owned: bool = False


@dataclass(frozen=True, slots=True)
class AdapterObject:
    object_type: ObjectType
    origin_name: str
    parent_origin_name: str | None = None


@dataclass(frozen=True, slots=True)
class ImportedSheet:
    book_name: str
    sheet_name: str


@dataclass(frozen=True, slots=True)
class CreatedGraph:
    graph_name: str
    layer_name: str
    plot_names: list[str]


@runtime_checkable
class OriginAdapter(Protocol):
    def start(self, visible: bool) -> AdapterSession: ...

    def status(self) -> AdapterStatus: ...

    def list_objects(self) -> list[AdapterObject]: ...

    def import_table(
        self,
        frame: pd.DataFrame,
        book_name: str,
        sheet_name: str,
    ) -> ImportedSheet: ...

    def sheet_columns(self, sheet_name: str) -> list[str]: ...

    def create_plot(
        self,
        sheet_name: str,
        plot_type: PlotType,
        x: str | None,
        y: list[str],
        title: str | None,
    ) -> CreatedGraph: ...

    def save(self, path: Path) -> None: ...

    def close(self, discard: bool) -> None: ...
