from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.json_schema import WithJsonSchema

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType
from origin_mcp.sessions import SessionManager


class ExportFormat(str, Enum):
    PNG = "png"
    TIFF = "tiff"
    PDF = "pdf"
    SVG = "svg"


# FastMCP normally validates and coerces annotated handler parameters before
# the handler runs. These aliases retain the public JSON schema while passing
# the raw JSON values to the closed domain-validation boundary below.
StrictStringToolValue = Annotated[Any, WithJsonSchema({"type": "string"})]
ExportFormatToolValue = Annotated[
    Any,
    WithJsonSchema(
        {"type": "string", "enum": [item.value for item in ExportFormat]}
    ),
]
OptionalStrictIntegerToolValue = Annotated[
    Any,
    WithJsonSchema({"anyOf": [{"type": "integer"}, {"type": "null"}]}),
]
StrictBooleanToolValue = Annotated[Any, WithJsonSchema({"type": "boolean"})]


class ExportRequest(BaseModel):
    """Validated graph export request.

    ``width`` is a pixel width and is supported only for PNG/TIFF. Installed
    originpro 1.1.15 does not expose DPI, height, or transparency through the
    required ``GPage.save_fig`` raster path. Vector sizing has no unambiguous
    pixel mapping, so PDF/SVG reject all optional rendering settings.
    """

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    graph_id: str
    path: Path
    format: ExportFormat
    dpi: int | None = Field(default=None, strict=True, gt=0)
    width: int | None = Field(default=None, strict=True, gt=0)
    height: int | None = Field(default=None, strict=True, gt=0)
    transparent: bool = Field(default=False, strict=True)
    overwrite: bool = Field(default=False, strict=True)


class _ExportToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_id: str = Field(strict=True)
    path: str = Field(strict=True)
    format: str = Field(strict=True)
    dpi: int | None = Field(default=None, strict=True, gt=0)
    width: int | None = Field(default=None, strict=True, gt=0)
    height: int | None = Field(default=None, strict=True, gt=0)
    transparent: bool = Field(default=False, strict=True)
    overwrite: bool = Field(default=False, strict=True)


class SaveProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    path: Path
    overwrite: bool = Field(default=False, strict=True)


class _SaveProjectToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(strict=True)
    overwrite: bool = Field(default=False, strict=True)


class EffectiveExportSettings(BaseModel):
    dpi: int | None
    width: int | None
    height: int | None
    transparent: bool


class GraphExportResult(BaseModel):
    path: Path
    format: ExportFormat
    settings: EffectiveExportSettings


class ProjectSaveResult(BaseModel):
    path: Path


def export_request_from_tool(
    *,
    graph_id: object,
    path: object,
    format: object,
    dpi: object,
    width: object,
    height: object,
    transparent: object,
    overwrite: object,
) -> ExportRequest:
    try:
        raw = _ExportToolRequest(
            graph_id=graph_id,
            path=path,
            format=format,
            dpi=dpi,
            width=width,
            height=height,
            transparent=transparent,
            overwrite=overwrite,
        )
        try:
            export_format = ExportFormat(raw.format)
        except ValueError as exc:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Invalid export request: format: unsupported value {raw.format!r}",
            ) from exc
        return ExportRequest(
            graph_id=raw.graph_id,
            path=Path(raw.path),
            format=export_format,
            dpi=raw.dpi,
            width=raw.width,
            height=raw.height,
            transparent=raw.transparent,
            overwrite=raw.overwrite,
        )
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Invalid export request: {details}",
        ) from exc


def save_project_request_from_tool(
    *, path: object, overwrite: object
) -> SaveProjectRequest:
    try:
        raw = _SaveProjectToolRequest(path=path, overwrite=overwrite)
        return SaveProjectRequest(path=Path(raw.path), overwrite=raw.overwrite)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"Invalid project save request: {details}",
        ) from exc


class ExportService:
    _EXTENSIONS = {
        ExportFormat.PNG: {".png"},
        ExportFormat.TIFF: {".tif", ".tiff"},
        ExportFormat.PDF: {".pdf"},
        ExportFormat.SVG: {".svg"},
    }
    _RASTER_FORMATS = {ExportFormat.PNG, ExportFormat.TIFF}

    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    async def export_graph(self, request: ExportRequest) -> GraphExportResult:
        self._validate_export_request(request)
        target = self._validated_output(request.path, request.overwrite)

        def export_for_session(session_id: str) -> GraphExportResult:
            graph = self._manager.registry.get(request.graph_id, ObjectType.GRAPH)
            if graph.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {request.graph_id}",
                )

            self._write_transactionally(
                target,
                lambda: self._manager.adapter.export_graph(
                    graph.origin_name,
                    target,
                    request.format.value,
                    request.width,
                ),
                description="graph export",
                overwrite=request.overwrite,
            )
            return GraphExportResult(
                path=target,
                format=request.format,
                settings=EffectiveExportSettings(
                    dpi=None,
                    width=request.width,
                    height=None,
                    transparent=False,
                ),
            )

        return await self._manager.run_for_session(export_for_session)

    async def save_project(
        self,
        path: Path,
        overwrite: bool = False,
    ) -> ProjectSaveResult:
        if Path(path).suffix.lower() != ".opju":
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Origin project output must use the .opju extension",
            )
        target = self._validated_output(path, overwrite)

        def save_for_session(_session_id: str) -> ProjectSaveResult:
            self._write_transactionally(
                target,
                lambda: self._manager.adapter.save(target),
                description="project save",
                overwrite=overwrite,
                on_committed_output_rollback=lambda: (
                    self._manager.adapter.mark_project_save_rolled_back(target)
                ),
            )
            return ProjectSaveResult(path=target)

        return await self._manager.run_for_session(save_for_session)

    def _validated_output(self, path: Path, overwrite: bool) -> Path:
        if self._manager.path_policy is None:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "A configured output path policy is required",
            )
        target = self._manager.path_policy.require_output(Path(path), overwrite)
        if target.exists() and not overwrite:
            raise OriginMCPError(
                ErrorCode.FILE_EXISTS,
                "Output path already exists; explicit overwrite=true is required: "
                f"{target}",
            )
        if not target.parent.exists() or not target.parent.is_dir():
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Output parent directory does not exist: {target.parent}",
            )
        if target.exists() and not target.is_file():
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Output path is not a file: {target}",
            )
        return target

    @classmethod
    def _validate_export_request(cls, request: ExportRequest) -> None:
        if not request.graph_id.strip():
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Graph ID must not be empty",
            )
        if request.path.suffix.lower() not in cls._EXTENSIONS[request.format]:
            allowed = ", ".join(sorted(cls._EXTENSIONS[request.format]))
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"Export format {request.format.value} requires extension: {allowed}",
            )
        unsupported = []
        if request.dpi is not None:
            unsupported.append("dpi")
        if request.height is not None:
            unsupported.append("height")
        if request.transparent:
            unsupported.append("transparent")
        if request.width is not None and request.format not in cls._RASTER_FORMATS:
            unsupported.append("width")
        if unsupported:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Unsupported export settings for "
                f"{request.format.value}: {', '.join(unsupported)}",
            )

    @staticmethod
    def _write_transactionally(
        target: Path,
        operation: Callable[[], None],
        *,
        description: str,
        overwrite: bool,
        on_committed_output_rollback: Callable[[], None] | None = None,
    ) -> None:
        backup: Path | None = None
        if not overwrite:
            try:
                target.touch(exist_ok=False)
            except FileExistsError as exc:
                raise OriginMCPError(
                    ErrorCode.FILE_EXISTS,
                    "Output path already exists; explicit overwrite=true is required: "
                    f"{target}",
                ) from exc
            except OSError as exc:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Could not reserve output for {description}: {target}: {exc}",
                ) from exc
        elif target.exists():
            backup = target.with_name(
                f".{target.name}.origin-mcp-{uuid4().hex}.bak"
            )
            try:
                target.replace(backup)
            except OSError as exc:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Could not prepare output for {description}: {target}: {exc}",
                ) from exc
        operation_committed = False
        try:
            operation()
            operation_committed = True
            if not target.is_file() or target.stat().st_size <= 0:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    f"Origin {description} did not create a non-empty file: {target}",
                )
        except BaseException as exc:
            restoration_error = ExportService._restore_failed_output(
                target, backup
            )
            compensation_error: BaseException | None = None
            if operation_committed and on_committed_output_rollback is not None:
                try:
                    on_committed_output_rollback()
                except BaseException as rollback_exc:
                    compensation_error = rollback_exc

            diagnostics = ExportService._rollback_failure_diagnostics(
                restoration_error, compensation_error
            )
            if isinstance(exc, OriginMCPError):
                if diagnostics:
                    raise OriginMCPError(
                        exc.code,
                        f"{exc.message}; {'; '.join(diagnostics)}",
                    ) from exc
                raise
            if operation_committed and isinstance(exc, OSError):
                message = (
                    f"Could not verify Origin {description} output: "
                    f"{target}: {exc}"
                )
                if diagnostics:
                    message += f"; {'; '.join(diagnostics)}"
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    message,
                ) from exc
            for diagnostic in diagnostics:
                exc.add_note(diagnostic)
            raise
        if backup is not None:
            try:
                backup.unlink()
            except BaseException as exc:
                restoration_error = ExportService._restore_failed_output(
                    target, backup
                )
                compensation_error: BaseException | None = None
                if on_committed_output_rollback is not None:
                    try:
                        on_committed_output_rollback()
                    except BaseException as rollback_exc:
                        compensation_error = rollback_exc

                diagnostics: list[str] = []
                if restoration_error is None:
                    diagnostics.append("original output restored")
                else:
                    diagnostics.extend(
                        ExportService._rollback_failure_diagnostics(
                            restoration_error, compensation_error
                        )
                    )
                if compensation_error is not None and restoration_error is None:
                    diagnostics.append(
                        "project state compensation also failed: "
                        f"{compensation_error}"
                    )

                if isinstance(exc, OSError):
                    raise OriginMCPError(
                        ErrorCode.ORIGIN_ERROR,
                        f"Origin {description} completed but backup cleanup failed: "
                        f"{exc}; {'; '.join(diagnostics)}",
                    ) from exc
                for diagnostic in diagnostics:
                    if diagnostic != "original output restored":
                        exc.add_note(diagnostic)
                raise

    @staticmethod
    def _rollback_failure_diagnostics(
        restoration_error: BaseException | None,
        compensation_error: BaseException | None,
    ) -> list[str]:
        diagnostics: list[str] = []
        if restoration_error is not None:
            diagnostics.append(
                f"output restoration also failed: {restoration_error}"
            )
        if compensation_error is not None:
            diagnostics.append(
                "project state compensation also failed: "
                f"{compensation_error}"
            )
        return diagnostics

    @staticmethod
    def _restore_failed_output(
        target: Path,
        backup: Path | None,
    ) -> BaseException | None:
        try:
            if target.exists() and (target.is_file() or target.is_symlink()):
                target.unlink()
            if backup is not None:
                if target.exists():
                    raise OSError(f"cannot restore over non-file target: {target}")
                backup.replace(target)
        except BaseException as exc:
            return exc
        return None
