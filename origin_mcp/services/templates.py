from __future__ import annotations

import json
import os
import stat
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType, PlotBinding
from origin_mcp.sessions import SessionManager
from origin_mcp.template_models import (
    CreateFromTemplateRequest,
    CreateFromTemplateResult,
    SaveTemplateRequest,
    SaveTemplateResult,
    TemplateInfo,
    TemplateListResult,
    TemplateMetadata,
)


@dataclass(frozen=True, slots=True)
class _LoadedTemplate:
    info: TemplateInfo
    otpu_bytes: bytes
    metadata_bytes: bytes


class TemplateService:
    def __init__(self, manager: SessionManager, template_directory: Path) -> None:
        if manager.path_policy is None:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "Template storage requires a configured path policy",
            )
        raw_directory = Path(template_directory)
        if self._is_link_or_reparse(raw_directory):
            raise OriginMCPError(
                ErrorCode.PATH_NOT_ALLOWED,
                "Template directory must not be a symbolic link or reparse point",
            )
        self._manager = manager
        self._directory = manager.path_policy.require_output(
            raw_directory,
            overwrite=True,
        )
        self._directory.mkdir(parents=True, exist_ok=True)
        if not self._directory.is_dir() or self._is_link_or_reparse(self._directory):
            raise OriginMCPError(
                ErrorCode.PATH_NOT_ALLOWED,
                "Template directory is not a safe directory",
            )

    async def save_template(self, request: SaveTemplateRequest) -> SaveTemplateResult:
        def save_for_session(session_id: str) -> SaveTemplateResult:
            graph = self._manager.registry.get(request.graph_id, ObjectType.GRAPH)
            if graph.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {request.graph_id}",
                )
            self._validate_graph_roles(session_id, graph.object_id, request)
            status = self._manager.adapter.status()
            if not status.version:
                raise OriginMCPError(
                    ErrorCode.SESSION_UNAVAILABLE,
                    "Origin session version is unavailable",
                )
            metadata = TemplateMetadata(
                schema_version=1,
                name=request.name,
                description=request.description,
                x_roles=list(request.x_roles),
                y_roles=list(request.y_roles),
                default_theme=request.default_theme,
                created_at=datetime.now(timezone.utc),
                origin_version=status.version,
            )
            return self._save_pair(graph.origin_name, metadata, request.overwrite)

        return await self._manager.run_for_session(save_for_session)

    async def list_templates(self) -> TemplateListResult:
        def list_for_session(_: str) -> TemplateListResult:
            warnings: list[str] = []
            current_version = self._manager.adapter.status().version
            index = self._template_name_index()
            templates: list[TemplateInfo] = []
            candidates: list[str] = []
            for folded_name in sorted(index):
                variants = index[folded_name]
                if len(variants) != 1:
                    warnings.append(
                        "Ignored case-insensitive template name conflict: "
                        + ", ".join(sorted(variants))
                    )
                    continue
                candidates.extend(variants)
            for name in sorted(candidates):
                try:
                    info = self._load_pair(name).info
                    templates.append(
                        info.model_copy(
                            update={
                                "compatible": current_version is not None
                                and info.metadata.origin_version == current_version
                            }
                        )
                    )
                except OriginMCPError as exc:
                    warnings.append(f"Ignored template {name!r}: {exc.message}")
            return TemplateListResult(templates=templates, warnings=warnings)

        return await self._manager.run_for_session(list_for_session)

    async def create_from_template(
        self,
        request: CreateFromTemplateRequest,
    ) -> CreateFromTemplateResult:
        def create_for_session(session_id: str) -> CreateFromTemplateResult:
            loaded = self._load_pair(request.template_name)
            sheet = self._manager.registry.get(request.sheet_id, ObjectType.SHEET)
            if sheet.session_id != session_id:
                raise OriginMCPError(
                    ErrorCode.OBJECT_NOT_FOUND,
                    f"Origin object not found: {request.sheet_id}",
                )
            if sheet.parent_id is None:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Registered worksheet has no parent workbook",
                )
            book = self._manager.registry.get(sheet.parent_id, ObjectType.BOOK)
            metadata = loaded.info.metadata
            current_version = self._manager.adapter.status().version
            if current_version is None or metadata.origin_version != current_version:
                raise self._incompatible(
                    "Template Origin version is incompatible with the current session"
                )
            required_roles = [*metadata.x_roles, *metadata.y_roles]
            if set(request.bindings) != set(required_roles):
                raise self._incompatible("Bindings must contain every required role exactly")
            columns = [request.bindings[role] for role in required_roles]
            if len(set(columns)) != len(columns):
                raise self._incompatible("Bindings must not target duplicate columns")
            available = self._manager.adapter.sheet_columns(
                sheet.origin_name,
                book.origin_name,
            )
            missing = [column for column in columns if column not in available]
            if missing:
                raise self._incompatible(
                    "Bound columns are not present in the target worksheet: "
                    + ", ".join(missing)
                )

            immediate = self._load_pair(request.template_name)
            if (
                immediate.otpu_bytes != loaded.otpu_bytes
                or immediate.metadata_bytes != loaded.metadata_bytes
            ):
                raise self._incompatible("Template changed while it was being loaded")
            x_column = (
                None
                if not metadata.x_roles
                else request.bindings[metadata.x_roles[0]]
            )
            y_columns = [request.bindings[role] for role in metadata.y_roles]
            created = self._manager.adapter.create_graph_from_template(
                immediate.info.otpu_path,
                book.origin_name,
                sheet.origin_name,
                x_column,
                y_columns,
            )
            try:
                after_adapter = self._load_pair(request.template_name)
            except BaseException as primary:
                self._cleanup_created_graph(created.graph_name, primary)
                raise AssertionError("unreachable")
            if (
                after_adapter.otpu_bytes != immediate.otpu_bytes
                or after_adapter.metadata_bytes != immediate.metadata_bytes
            ):
                self._cleanup_created_graph(
                    created.graph_name,
                    self._incompatible("Template changed during adapter creation"),
                )
            if len(created.plot_names) != len(y_columns):
                self._cleanup_created_graph(
                    created.graph_name,
                    self._incompatible("Template produced an incompatible plot count"),
                )

            preexisting_ids = {
                item.object_id for item in self._manager.registry.list(session_id)
            }
            try:
                graph = self._manager.registry.register(
                    session_id, ObjectType.GRAPH, created.graph_name
                )
                layer = self._manager.registry.register(
                    session_id,
                    ObjectType.LAYER,
                    created.layer_name,
                    parent_id=graph.object_id,
                )
                plots = []
                bindings = []
                for plot_name, y_column in zip(
                    created.plot_names, y_columns, strict=True
                ):
                    plot = self._manager.registry.register(
                        session_id,
                        ObjectType.PLOT,
                        plot_name,
                        parent_id=layer.object_id,
                    )
                    plots.append(plot)
                    binding = PlotBinding(
                        plot_id=plot.object_id,
                        sheet_id=sheet.object_id,
                        x=x_column,
                        y=y_column,
                    )
                    self._manager.registry.bind_plot(binding)
                    bindings.append(binding)
                return CreateFromTemplateResult(
                    template_name=metadata.name,
                    graph_id=graph.object_id,
                    layer_id=layer.object_id,
                    plot_ids=[plot.object_id for plot in plots],
                    bindings=bindings,
                )
            except BaseException as primary:
                diagnostics = self._rollback_registry_to_snapshot(
                    session_id,
                    preexisting_ids,
                )
                try:
                    self._manager.adapter.delete_graph(created.graph_name)
                except BaseException as cleanup:
                    diagnostics.append(f"adapter cleanup failed: {cleanup}")
                self._raise_primary(primary, diagnostics)
                raise AssertionError("unreachable")

        return await self._manager.run_for_session(create_for_session)

    def _save_pair(
        self,
        graph_name: str,
        metadata: TemplateMetadata,
        overwrite: bool,
    ) -> SaveTemplateResult:
        self._require_casefold_save_identity(metadata.name)
        otpu, metadata_path = self._pair_paths(metadata.name)
        self._validate_existing_target(otpu)
        self._validate_existing_target(metadata_path)
        if not overwrite and (otpu.exists() or metadata_path.exists()):
            raise OriginMCPError(
                ErrorCode.FILE_EXISTS,
                f"Managed template already exists: {metadata.name}",
            )
        original = {
            otpu: otpu.read_bytes() if otpu.exists() else None,
            metadata_path: metadata_path.read_bytes() if metadata_path.exists() else None,
        }
        token = uuid.uuid4().hex
        staged_otpu = self._managed_path(f".{metadata.name}.{token}.tmp.otpu")
        staged_metadata = self._managed_path(
            f".{metadata.name}.{token}.tmp.template.json"
        )
        backup_otpu = self._managed_path(f".{metadata.name}.{token}.bak.otpu")
        backup_metadata = self._managed_path(
            f".{metadata.name}.{token}.bak.template.json"
        )
        task_paths = [staged_otpu, staged_metadata, backup_otpu, backup_metadata]
        primary: BaseException | None = None
        diagnostics: list[str] = []
        try:
            saved = self._manager.adapter.save_graph_template(graph_name, staged_otpu)
            if saved.path.resolve(strict=False) != staged_otpu or saved.graph_name != graph_name:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Adapter returned an unexpected template save identity",
                )
            if not self._is_safe_regular_file(staged_otpu) or staged_otpu.stat().st_size == 0:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin produced an empty or unsafe template file",
                )
            text = json.dumps(
                metadata.model_dump(mode="json"), ensure_ascii=False, indent=2
            )
            staged_metadata.write_text(text, encoding="utf-8")
            if not self._is_safe_regular_file(staged_metadata) or staged_metadata.stat().st_size == 0:
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Metadata staging file is empty or unsafe",
                )
            if otpu.exists():
                os.replace(otpu, backup_otpu)
            if metadata_path.exists():
                os.replace(metadata_path, backup_metadata)
            os.replace(staged_otpu, otpu)
            os.replace(staged_metadata, metadata_path)
            for backup in (backup_otpu, backup_metadata):
                if backup.exists():
                    backup.unlink()
        except BaseException as exc:
            primary = exc
        if primary is not None:
            diagnostics.extend(self._restore_originals(original, token))
        diagnostics.extend(self._cleanup_paths(task_paths))
        if primary is not None:
            self._raise_primary(primary, diagnostics)
        return SaveTemplateResult(
            name=metadata.name,
            otpu_path=otpu,
            metadata_path=metadata_path,
            metadata=metadata,
        )

    def _load_pair(self, name: str) -> _LoadedTemplate:
        try:
            # Reuse the request model's exact public-name validation.
            validated_name = CreateFromTemplateRequest(
                template_name=name,
                sheet_id="validation",
                bindings={},
            ).template_name
        except ValidationError as exc:
            raise self._incompatible("Unsafe template name") from exc
        self._require_unambiguous_load_identity(validated_name)
        raw_otpu = self._directory / f"{validated_name}.otpu"
        raw_metadata = self._directory / f"{validated_name}.template.json"
        if self._is_link_or_reparse(raw_otpu) or self._is_link_or_reparse(raw_metadata):
            raise self._incompatible("Template pair contains a link or reparse point")
        otpu, metadata_path = self._pair_paths(validated_name)
        if not self._is_safe_regular_file(otpu) or not self._is_safe_regular_file(metadata_path):
            raise self._incompatible("Template pair is incomplete or unsafe")
        try:
            otpu_bytes = otpu.read_bytes()
            metadata_bytes = metadata_path.read_bytes()
        except OSError as exc:
            raise self._incompatible(f"Template pair cannot be read: {exc}") from exc
        if not otpu_bytes or not metadata_bytes:
            raise self._incompatible("Template pair contains an empty file")
        try:
            text = metadata_bytes.decode("utf-8", errors="strict")
            metadata = TemplateMetadata.model_validate_json(text)
        except (UnicodeDecodeError, ValidationError) as exc:
            raise self._incompatible("Template metadata is malformed or incompatible") from exc
        if metadata.name != validated_name:
            raise self._incompatible("Template metadata name does not match its filename")
        return _LoadedTemplate(
            TemplateInfo(
                name=validated_name,
                otpu_path=otpu,
                metadata_path=metadata_path,
                metadata=metadata,
            ),
            otpu_bytes,
            metadata_bytes,
        )

    def _validate_graph_roles(
        self,
        session_id: str,
        graph_id: str,
        request: SaveTemplateRequest,
    ) -> None:
        layers = [
            item
            for item in self._manager.registry.list(session_id, ObjectType.LAYER)
            if item.parent_id == graph_id
        ]
        if len(layers) != 1:
            raise self._incompatible("Saved graph must contain exactly one registered layer")
        plots = [
            item
            for item in self._manager.registry.list(session_id, ObjectType.PLOT)
            if item.parent_id == layers[0].object_id
        ]
        if not plots:
            raise self._incompatible("Saved graph has no registered plots")
        bindings = [self._manager.registry.plot_binding(plot.object_id) for plot in plots]
        unique_x = list(dict.fromkeys(binding.x for binding in bindings))
        if len(unique_x) != 1:
            raise self._incompatible("Saved graph plots do not share one X binding")
        expected_x_count = 0 if unique_x[0] is None else 1
        if len(request.x_roles) != expected_x_count or len(request.y_roles) != len(bindings):
            raise self._incompatible("Template roles do not match graph binding cardinality")

    def _pair_paths(self, name: str) -> tuple[Path, Path]:
        return (
            self._managed_path(f"{name}.otpu"),
            self._managed_path(f"{name}.template.json"),
        )

    def _template_name_index(self) -> dict[str, set[str]]:
        index: dict[str, set[str]] = {}
        try:
            entries = self._directory.iterdir()
            for entry in entries:
                name: str | None = None
                if entry.name.endswith(".otpu"):
                    name = entry.name[:-5]
                elif entry.name.endswith(".template.json"):
                    name = entry.name[:-14]
                if name is not None:
                    index.setdefault(name.casefold(), set()).add(name)
        except OSError as exc:
            raise OriginMCPError(
                ErrorCode.ORIGIN_ERROR,
                f"Cannot inspect template directory: {exc}",
            ) from exc
        return index

    def _require_casefold_save_identity(self, name: str) -> None:
        variants = self._template_name_index().get(name.casefold(), set())
        if any(variant != name for variant in variants):
            raise OriginMCPError(
                ErrorCode.FILE_EXISTS,
                "A case-insensitive template name conflict exists for "
                f"{name}: {', '.join(sorted(variants))}",
            )

    def _require_unambiguous_load_identity(self, name: str) -> None:
        variants = self._template_name_index().get(name.casefold(), set())
        if variants and variants != {name}:
            raise self._incompatible(
                "Template name is ambiguous under case-insensitive matching: "
                + ", ".join(sorted(variants))
            )

    def _managed_path(self, filename: str) -> Path:
        path = self._manager.path_policy.require_output(
            self._directory / filename,
            overwrite=True,
        )
        if path.parent != self._directory:
            raise OriginMCPError(
                ErrorCode.PATH_NOT_ALLOWED,
                "Managed template path escaped the template directory",
            )
        return path

    def _validate_existing_target(self, path: Path) -> None:
        if path.exists() or self._is_link_or_reparse(path):
            if not self._is_safe_regular_file(path):
                raise OriginMCPError(
                    ErrorCode.PATH_NOT_ALLOWED,
                    f"Managed template target is not a safe regular file: {path.name}",
                )

    def _restore_originals(
        self,
        originals: dict[Path, bytes | None],
        token: str,
    ) -> list[str]:
        diagnostics: list[str] = []
        for path, content in originals.items():
            try:
                if self._is_link_or_reparse(path):
                    raise OSError("refusing to restore through a link or reparse point")
                if content is None:
                    if path.exists():
                        path.unlink()
                else:
                    restore = self._managed_path(f".{path.name}.{token}.restore.tmp")
                    try:
                        restore.write_bytes(content)
                        os.replace(restore, path)
                    finally:
                        if restore.exists():
                            restore.unlink()
            except BaseException as exc:
                diagnostics.append(f"restore failed for {path.name}: {exc}")
        return diagnostics

    @staticmethod
    def _cleanup_paths(paths: list[Path]) -> list[str]:
        diagnostics: list[str] = []
        retry: list[Path] = []
        for path in paths:
            try:
                if path.exists() or TemplateService._is_link_or_reparse(path):
                    path.unlink()
            except BaseException as exc:
                diagnostics.append(f"cleanup failed for {path.name}: {exc}")
                retry.append(path)
        for path in retry:
            try:
                if path.exists() or TemplateService._is_link_or_reparse(path):
                    path.unlink()
            except BaseException as exc:
                diagnostics.append(f"cleanup retry failed for {path.name}: {exc}")
        return diagnostics

    def _rollback_registry_to_snapshot(
        self,
        session_id: str,
        preexisting_ids: set[str],
    ) -> list[str]:
        diagnostics: list[str] = []
        created = [
            item
            for item in self._manager.registry.list(session_id)
            if item.object_id not in preexisting_ids
        ]
        created_plots = [
            item for item in created if item.object_type is ObjectType.PLOT
        ]
        for plot in reversed(created_plots):
            try:
                self._manager.registry.unbind_plot(plot.object_id)
            except BaseException as exc:
                diagnostics.append(
                    f"registry unbind failed for {plot.object_id}: {exc}"
                )
        removal_order = {
            ObjectType.PLOT: 0,
            ObjectType.LAYER: 1,
            ObjectType.GRAPH: 2,
        }
        created.sort(
            key=lambda item: removal_order.get(item.object_type, 0)
        )
        for item in created:
            try:
                self._manager.registry.unregister(
                    item.object_id,
                    item.object_type,
                )
            except BaseException as exc:
                diagnostics.append(
                    f"registry unregister failed for {item.object_id}: {exc}"
                )
        return diagnostics

    def _cleanup_created_graph(
        self,
        graph_name: str,
        primary: BaseException,
    ) -> None:
        diagnostics: list[str] = []
        try:
            self._manager.adapter.delete_graph(graph_name)
        except BaseException as cleanup:
            diagnostics.append(f"adapter cleanup failed: {cleanup}")
        self._raise_primary(primary, diagnostics)

    @staticmethod
    def _raise_primary(primary: BaseException, diagnostics: list[str]) -> None:
        suffix = "" if not diagnostics else "; " + "; ".join(diagnostics)
        if isinstance(primary, OriginMCPError):
            raise OriginMCPError(primary.code, primary.message + suffix) from primary
        raise OriginMCPError(ErrorCode.ORIGIN_ERROR, str(primary) + suffix) from primary

    @staticmethod
    def _incompatible(message: str) -> OriginMCPError:
        return OriginMCPError(ErrorCode.TEMPLATE_INCOMPATIBLE, message)

    @staticmethod
    def _is_link_or_reparse(path: Path) -> bool:
        try:
            details = path.lstat()
        except FileNotFoundError:
            return False
        return path.is_symlink() or bool(
            getattr(details, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        )

    @classmethod
    def _is_safe_regular_file(cls, path: Path) -> bool:
        try:
            details = path.lstat()
        except (FileNotFoundError, OSError):
            return False
        return stat.S_ISREG(details.st_mode) and not cls._is_link_or_reparse(path)
