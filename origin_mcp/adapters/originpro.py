from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pandas as pd
import originpro as op
import pywintypes

from origin_mcp.adapters.base import (
    AdapterObject,
    AdapterSession,
    AdapterStatus,
    ImportedSheet,
)
from origin_mcp.errors import ErrorCode, OriginMCPError


_COM_EXCEPTIONS = (OSError, RuntimeError, pywintypes.com_error)


class OriginProAdapter:
    def __init__(self) -> None:
        self._owns_instance = False
        self._responsive = False
        self._version: str | None = None
        self._visible = False
        self._project_path: Path | None = None
        self._dirty = False

    def start(self, visible: bool) -> AdapterSession:
        if self._owns_instance:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                "An independent Origin session is already running",
            )

        self._owns_instance = True
        try:
            op.set_show(visible)
            version = str(op.get_lt_str("$(@V)"))
            if not version:
                version = str(op.org_ver())
        except _COM_EXCEPTIONS as exc:
            try:
                op.exit()
            except _COM_EXCEPTIONS as cleanup_exc:
                self._responsive = False
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin failed to start and its independent instance "
                    f"could not be closed: {cleanup_exc}",
                ) from exc
            self._release_ownership()
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to start: {exc}",
            ) from exc

        self._responsive = True
        self._version = version
        self._visible = visible
        return AdapterSession(
            session_id=f"origin-{uuid4()}",
            version=version,
            visible=visible,
        )

    def status(self) -> AdapterStatus:
        if self._owns_instance:
            try:
                op.get_lt_str("%H")
                self._refresh_dirty()
            except _COM_EXCEPTIONS:
                self._responsive = False
            else:
                self._responsive = True

        return AdapterStatus(
            alive=self._responsive,
            version=self._version if self._responsive else None,
            visible=self._visible,
            project_path=self._project_path,
            dirty=self._dirty,
            owned=self._owns_instance,
        )

    def list_objects(self) -> list[AdapterObject]:
        self._require_responsive()
        return []

    def import_table(
        self,
        frame: pd.DataFrame,
        book_name: str,
        sheet_name: str,
    ) -> ImportedSheet:
        self._require_responsive()
        worksheet = None
        book = None
        try:
            worksheet = op.new_sheet("w", lname=book_name)
            if worksheet is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin did not create a worksheet for the import",
                )
            book = worksheet.get_book()
            worksheet.name = sheet_name
            worksheet.from_df(frame, addindex=False)
            roles = frame.attrs.get("origin_roles", {})
            x = roles.get("x")
            y = set(roles.get("y", []))
            if x is not None or y:
                designations = "".join(
                    "X" if column == x else "Y" if column in y else "N"
                    for column in frame.columns
                )
                worksheet.cols_axis(designations)
        except OriginMCPError:
            self._destroy_failed_import(book, worksheet)
            raise
        except _COM_EXCEPTIONS as exc:
            cleanup_error = self._destroy_failed_import(book, worksheet)
            message = f"Origin failed to import the data table: {exc}"
            if cleanup_error is not None:
                message += f"; cleanup also failed: {cleanup_error}"
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, message) from exc

        self._mark_dirty()
        return ImportedSheet(
            book_name=book.name,
            sheet_name=worksheet.name,
        )

    def save(self, path: Path) -> None:
        self._require_responsive()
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
        self._require_owned_instance()
        if not discard:
            if self._dirty:
                raise OriginMCPError(
                    ErrorCode.SESSION_DIRTY,
                    "Origin session contains unsaved changes",
                )
            if not self._responsive:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin project state cannot be verified before close",
                )
            try:
                self._refresh_dirty()
            except _COM_EXCEPTIONS as exc:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin project state could not be checked before close: {exc}",
                ) from exc
            if self._dirty:
                raise OriginMCPError(
                    ErrorCode.SESSION_DIRTY,
                    "Origin session contains unsaved changes",
                )
        try:
            op.exit()
        except _COM_EXCEPTIONS as exc:
            self._responsive = False
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Origin failed to close its independent instance: {exc}",
            ) from exc
        self._release_ownership()

    def _require_owned_instance(self) -> None:
        if not self._owns_instance:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )

    def _require_responsive(self) -> None:
        self._require_owned_instance()
        if not self._responsive:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unresponsive",
            )

    def _mark_dirty(self) -> None:
        self._require_responsive()
        self._dirty = True

    def _refresh_dirty(self) -> None:
        self._dirty = self._dirty or bool(op.po.GetIsModified())

    def _release_ownership(self) -> None:
        self._owns_instance = False
        self._responsive = False
        self._version = None
        self._visible = False
        self._project_path = None
        self._dirty = False

    @staticmethod
    def _destroy_failed_import(
        book: object | None,
        worksheet: object | None,
    ) -> BaseException | None:
        target = book if book is not None else worksheet
        if target is None:
            return None
        try:
            target.destroy()
        except _COM_EXCEPTIONS as exc:
            return exc
        return None
