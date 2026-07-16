from __future__ import annotations

from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType
from origin_mcp.sessions import SessionManager


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Path
    worksheet: str | int | None = None
    header_row: int = Field(default=0, ge=0)
    columns: list[str] | None = Field(default=None, min_length=1)
    x: str | None = None
    y: list[str] = Field(default_factory=list)


class ImportResult(BaseModel):
    book_id: str
    sheet_id: str
    columns: list[str]
    row_count: int
    x: str | None
    y: list[str] = Field(default_factory=list)


class DataService:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    async def import_data(self, request: ImportRequest) -> ImportResult:
        policy = self._manager.path_policy
        if policy is None:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "A path policy is required to import data",
            )
        source = policy.require_input(request.path)
        frame = self._read_source(source, request)
        frame.columns = [str(column) for column in frame.columns]
        frame = self._select_columns(frame, request.columns)
        self._validate_roles(frame, request.x, request.y)
        frame.attrs["origin_roles"] = {"x": request.x, "y": list(request.y)}

        book_name = source.stem
        sheet_name = (
            request.worksheet
            if isinstance(request.worksheet, str)
            else source.stem
        )

        def import_for_session(session_id: str) -> ImportResult:
            imported = self._manager.adapter.import_table(
                frame.copy(deep=True),
                book_name,
                sheet_name,
            )
            book = self._manager.registry.register(
                session_id,
                ObjectType.BOOK,
                imported.book_name,
            )
            sheet = self._manager.registry.register(
                session_id,
                ObjectType.SHEET,
                imported.sheet_name,
                parent_id=book.object_id,
            )
            return ImportResult(
                book_id=book.object_id,
                sheet_id=sheet.object_id,
                columns=list(frame.columns),
                row_count=len(frame.index),
                x=request.x,
                y=list(request.y),
            )

        return await self._manager.run_for_session(import_for_session)

    @staticmethod
    def _read_source(source: Path, request: ImportRequest) -> pd.DataFrame:
        extension = source.suffix.lower()
        try:
            if extension == ".csv":
                return pd.read_csv(source, header=request.header_row).copy(deep=True)
            if extension == ".xlsx":
                worksheet = 0 if request.worksheet is None else request.worksheet
                return pd.read_excel(
                    source,
                    sheet_name=worksheet,
                    header=request.header_row,
                ).copy(deep=True)
        except (ImportError, OSError, UnicodeError, ValueError) as exc:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Unable to read data from {source}: {exc}",
            ) from exc
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Unsupported data file extension: {extension or '<none>'}",
        )

    @staticmethod
    def _select_columns(
        frame: pd.DataFrame,
        columns: list[str] | None,
    ) -> pd.DataFrame:
        if columns is None:
            return frame.copy(deep=True)
        missing = [column for column in columns if column not in frame.columns]
        if missing:
            raise DataService._missing_columns_error(missing)
        return frame.loc[:, columns].copy(deep=True)

    @staticmethod
    def _validate_roles(
        frame: pd.DataFrame,
        x: str | None,
        y: list[str],
    ) -> None:
        roles = ([x] if x is not None else []) + list(y)
        missing = [column for column in roles if column not in frame.columns]
        if missing:
            raise DataService._missing_columns_error(missing)

    @staticmethod
    def _missing_columns_error(columns: list[str]) -> OriginMCPError:
        unique = list(dict.fromkeys(columns))
        return OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Columns are not present in the imported data: {', '.join(unique)}",
        )
