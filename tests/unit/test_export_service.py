from __future__ import annotations

import asyncio
import os
from pathlib import Path
import threading

import pytest

from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.export import (
    ExportFormat,
    ExportRequest,
    ExportService,
    export_request_from_tool,
    save_project_request_from_tool,
)
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.sessions import SessionManager


async def _started_service(
    root: Path,
    adapter: FakeOriginAdapter | None = None,
    *,
    overwrite_by_default: bool = False,
) -> tuple[ExportService, SessionManager, FakeOriginAdapter, str]:
    selected = adapter or FakeOriginAdapter()
    manager = SessionManager(
        selected,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy(
            [root], overwrite_by_default=overwrite_by_default
        ),
        registry=ObjectRegistry(),
    )
    await manager.start()
    source = root / "force.csv"
    source.write_text("X,Y\n0,1\n1,2\n", encoding="utf-8")
    imported = await DataService(manager).import_data(
        ImportRequest(path=source, x="X", y=["Y"])
    )
    plotted = await PlottingService(manager).create_plot(
        CreatePlotRequest(
            sheet_id=imported.sheet_id,
            plot_type=PlotType.LINE,
            x="X",
            y=["Y"],
            theme="origin_default",
        )
    )
    return ExportService(manager), manager, selected, plotted.graph_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("image_format", "suffix", "expected_adapter_format"),
    [
        (ExportFormat.PNG, ".PNG", "png"),
        (ExportFormat.TIFF, ".tif", "tiff"),
        (ExportFormat.TIFF, ".TIFF", "tiff"),
        (ExportFormat.PDF, ".pdf", "pdf"),
        (ExportFormat.SVG, ".SVG", "svg"),
    ],
)
async def test_export_normalizes_paths_and_calls_adapter_for_all_formats(
    tmp_path: Path,
    image_format: ExportFormat,
    suffix: str,
    expected_adapter_format: str,
) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    target = tmp_path / "nested" / ".." / f"force plot{suffix}"

    result = await service.export_graph(
        ExportRequest(graph_id=graph_id, path=target, format=image_format)
    )

    normalized = target.resolve(strict=False)
    assert result.path == normalized
    assert result.format is image_format
    assert result.settings.model_dump() == {
        "dpi": None,
        "width": None,
        "height": None,
        "transparent": False,
    }
    assert adapter.export_calls[-1].graph_name == "Graph1"
    adapter_path = adapter.export_calls[-1].path
    if image_format is ExportFormat.TIFF and normalized.suffix.lower() == ".tiff":
        assert adapter_path.parent == normalized.parent
        assert adapter_path.suffix.lower() == ".tif"
        assert ".origin-mcp-" in adapter_path.name
        assert not adapter_path.exists()
    else:
        assert adapter_path == normalized
    assert adapter.export_calls[-1].format == expected_adapter_format
    assert adapter.export_calls[-1].width is None
    assert normalized.stat().st_size > 0


@pytest.mark.asyncio
async def test_raster_width_is_pixels_and_forwarded_exactly(tmp_path: Path) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    target = tmp_path / "wide.png"

    result = await service.export_graph(
        ExportRequest(
            graph_id=graph_id,
            path=target,
            format=ExportFormat.PNG,
            width=640,
        )
    )

    assert result.settings.width == 640
    assert adapter.export_calls[-1].width == 640


@pytest.mark.parametrize(
    "kwargs",
    [
        {"dpi": 300},
        {"height": 480},
        {"transparent": True},
        {"format": ExportFormat.PDF, "width": 640},
        {"format": ExportFormat.SVG, "width": 640},
    ],
)
@pytest.mark.asyncio
async def test_export_rejects_settings_not_supported_by_originpro_1_1_15(
    tmp_path: Path,
    kwargs: dict[str, object],
) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    image_format = kwargs.get("format", ExportFormat.PNG)
    suffix = ".pdf" if image_format is ExportFormat.PDF else ".svg" if image_format is ExportFormat.SVG else ".png"
    request_kwargs = dict(kwargs)
    request_kwargs.setdefault("format", ExportFormat.PNG)

    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / f"unsupported{suffix}",
                **request_kwargs,
            )
        )

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert adapter.export_calls == []


@pytest.mark.parametrize("width", [0, -1, True, 1.5, "640"])
def test_export_request_rejects_invalid_width_types_and_values(width: object) -> None:
    with pytest.raises(OriginMCPError) as caught:
        export_request_from_tool(
            graph_id="graph-001",
            path=Path("plot.png"),
            format=ExportFormat.PNG,
            dpi=None,
            width=width,
            height=None,
            transparent=False,
            overwrite=False,
        )
    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("graph_id", 1),
        ("path", 1),
        ("format", 1),
        ("format", "PNG"),
        ("dpi", "300"),
        ("dpi", True),
        ("height", "480"),
        ("height", False),
        ("transparent", 1),
        ("transparent", "false"),
        ("overwrite", 0),
        ("overwrite", "true"),
    ],
)
def test_export_tool_boundary_rejects_non_strict_values(
    field: str,
    value: object,
) -> None:
    values: dict[str, object] = {
        "graph_id": "graph-001",
        "path": "plot.png",
        "format": "png",
        "dpi": None,
        "width": None,
        "height": None,
        "transparent": False,
        "overwrite": False,
    }
    values[field] = value
    with pytest.raises(OriginMCPError) as caught:
        export_request_from_tool(**values)
    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    ("path", "overwrite"),
    [(1, False), ("project.opju", 1), ("project.opju", 0), ("project.opju", "true")],
)
def test_save_tool_boundary_rejects_non_strict_values(
    path: object,
    overwrite: object,
) -> None:
    with pytest.raises(OriginMCPError) as caught:
        save_project_request_from_tool(path=path, overwrite=overwrite)
    assert caught.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.parametrize(
    ("image_format", "filename"),
    [
        (ExportFormat.PNG, "plot.pdf"),
        (ExportFormat.TIFF, "plot.png"),
        (ExportFormat.PDF, "plot.svg"),
        (ExportFormat.SVG, "plot.SVG.txt"),
    ],
)
@pytest.mark.asyncio
async def test_export_rejects_format_extension_mismatch(
    tmp_path: Path,
    image_format: ExportFormat,
    filename: str,
) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / filename,
                format=image_format,
            )
        )
    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert adapter.export_calls == []


@pytest.mark.asyncio
async def test_export_requires_existing_parent_directory(tmp_path: Path) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / "missing" / "plot.png",
                format=ExportFormat.PNG,
            )
        )
    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert adapter.export_calls == []


@pytest.mark.asyncio
async def test_export_rejects_existing_target_without_overwrite(tmp_path: Path) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    target = tmp_path / "plot.png"
    target.write_bytes(b"original")

    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
            )
        )

    assert caught.value.code is ErrorCode.FILE_EXISTS
    assert target.read_bytes() == b"original"
    assert adapter.export_calls == []


@pytest.mark.asyncio
async def test_export_requires_explicit_overwrite_even_if_policy_default_is_true(
    tmp_path: Path,
) -> None:
    service, _, adapter, graph_id = await _started_service(
        tmp_path, overwrite_by_default=True
    )
    target = tmp_path / "plot.png"
    target.write_bytes(b"original")

    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
            )
        )

    assert caught.value.code is ErrorCode.FILE_EXISTS
    assert target.read_bytes() == b"original"
    assert adapter.export_calls == []


class _PartialFailingExportAdapter(FakeOriginAdapter):
    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        path.write_bytes(b"partial")
        raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "export failed")


class _MissingExportAdapter(FakeOriginAdapter):
    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        return None


class _EmptyExportAdapter(FakeOriginAdapter):
    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        path.write_bytes(b"")


class _UnexpectedFailingExportAdapter(FakeOriginAdapter):
    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        path.write_bytes(b"partial")
        raise RuntimeError("unexpected adapter defect")


class _OriginCanonicalizingTiffAdapter(FakeOriginAdapter):
    def export_graph(
        self,
        graph_name: str,
        path: Path,
        format: str,
        width: int | None,
    ) -> None:
        if format == "tiff" and path.suffix.lower() == ".tiff":
            path.with_suffix(".tif").write_bytes(b"real Origin TIFF export")
            return
        super().export_graph(graph_name, path, format, width)


@pytest.mark.asyncio
@pytest.mark.parametrize("overwrite", [False, True])
async def test_tiff_export_never_authorizes_or_overwrites_existing_tif_sibling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    overwrite: bool,
) -> None:
    adapter = _OriginCanonicalizingTiffAdapter()
    service, manager, _, graph_id = await _started_service(tmp_path, adapter)
    target = tmp_path / "plot.tiff"
    sibling = tmp_path / "plot.tif"
    sibling.write_bytes(b"protected sibling")
    if overwrite:
        target.write_bytes(b"old target")
    policy_calls: list[tuple[Path, bool]] = []
    assert manager.path_policy is not None
    real_require_output = manager.path_policy.require_output

    def record_require_output(path: Path, overwrite: bool = False) -> Path:
        policy_calls.append((Path(path), overwrite))
        return real_require_output(path, overwrite)

    monkeypatch.setattr(manager.path_policy, "require_output", record_require_output)

    await service.export_graph(
        ExportRequest(
            graph_id=graph_id,
            path=target,
            format=ExportFormat.TIFF,
            overwrite=overwrite,
        )
    )

    assert sibling.read_bytes() == b"protected sibling"
    assert target.is_file() and target.stat().st_size > 0
    staging_calls = [
        path.resolve(strict=False)
        for path, _ in policy_calls
        if path.suffix.lower() == ".tif" and path.name != sibling.name
    ]
    assert len(staging_calls) == 1
    staging = staging_calls[0]
    assert staging.parent == target.parent
    assert ".origin-mcp-" in staging.name
    assert not staging.exists()
    assert adapter.export_calls[-1].path == staging
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_tiff_export_does_not_follow_existing_tif_sibling_reparse_point(
    tmp_path: Path,
) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside-sentinel.bin"
    outside.write_bytes(b"outside sentinel")
    sibling = tmp_path / "plot.tif"
    try:
        sibling.symlink_to(outside)
    except OSError:
        os.link(outside, sibling)
    service, _, _, graph_id = await _started_service(
        tmp_path, _OriginCanonicalizingTiffAdapter()
    )

    try:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / "plot.tiff",
                format=ExportFormat.TIFF,
            )
        )

        assert outside.read_bytes() == b"outside sentinel"
    finally:
        sibling.unlink(missing_ok=True)
        outside.unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_tiff_staging_commit_permission_failure_restores_exact_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, graph_id = await _started_service(tmp_path)
    target = tmp_path / "plot.tiff"
    target.write_bytes(b"original target")
    real_replace = Path.replace

    def deny_staging_commit(path: Path, destination: Path) -> Path:
        if path.suffix.lower() == ".tif" and ".origin-mcp-" in path.name:
            raise PermissionError("TIFF staging commit denied")
        return real_replace(path, destination)

    monkeypatch.setattr(Path, "replace", deny_staging_commit)

    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.TIFF,
                overwrite=True,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert isinstance(caught.value.__cause__, PermissionError)
    assert "TIFF staging commit denied" in caught.value.message
    assert target.read_bytes() == b"original target"
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_tiff_unexpected_staging_cleanup_does_not_replace_primary_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, graph_id = await _started_service(
        tmp_path, _PartialFailingExportAdapter()
    )
    real_unlink = Path.unlink
    denied = False

    def fail_staging_unlink(path: Path, *args, **kwargs) -> None:
        nonlocal denied
        if not denied and path.suffix.lower() == ".tif" and ".origin-mcp-" in path.name:
            denied = True
            raise RuntimeError("unexpected TIFF staging cleanup defect")
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_staging_unlink)

    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / "plot.tiff",
                format=ExportFormat.TIFF,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "export failed" in caught.value.message
    assert "unexpected TIFF staging cleanup defect" in caught.value.message
    leftovers = list(tmp_path.glob(".*.origin-mcp-*.tif"))
    assert len(leftovers) == 1
    real_unlink(leftovers[0])


@pytest.mark.parametrize(
    "adapter",
    [_PartialFailingExportAdapter(), _MissingExportAdapter(), _EmptyExportAdapter()],
)
@pytest.mark.asyncio
async def test_failed_or_invalid_new_export_removes_exact_partial_target(
    tmp_path: Path,
    adapter: FakeOriginAdapter,
) -> None:
    service, _, _, graph_id = await _started_service(tmp_path, adapter)
    target = tmp_path / "plot.png"

    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert not target.exists()


@pytest.mark.asyncio
async def test_failed_overwrite_restores_original_bytes(tmp_path: Path) -> None:
    service, _, _, graph_id = await _started_service(
        tmp_path, _PartialFailingExportAdapter()
    )
    target = tmp_path / "plot.png"
    target.write_bytes(b"original bytes")

    with pytest.raises(OriginMCPError):
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
                overwrite=True,
            )
        )

    assert target.read_bytes() == b"original bytes"
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_backup_cleanup_failure_rolls_back_graph_and_keeps_primary_cause(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, graph_id = await _started_service(tmp_path)
    target = tmp_path / "plot.png"
    target.write_bytes(b"original bytes")
    real_unlink = Path.unlink

    def deny_backup_unlink(path: Path, *args, **kwargs) -> None:
        if ".origin-mcp-" in path.name:
            raise PermissionError("backup cleanup denied")
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", deny_backup_unlink)
    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
                overwrite=True,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert isinstance(caught.value.__cause__, PermissionError)
    assert "backup cleanup denied" in caught.value.message
    assert "original output restored" in caught.value.message
    assert target.read_bytes() == b"original bytes"
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_unexpected_backup_cleanup_error_keeps_type_and_rolls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, graph_id = await _started_service(tmp_path)
    target = tmp_path / "plot.png"
    target.write_bytes(b"original bytes")
    real_unlink = Path.unlink

    def fail_backup_unlink(path: Path, *args, **kwargs) -> None:
        if ".origin-mcp-" in path.name:
            raise RuntimeError("unexpected cleanup defect")
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_backup_unlink)
    with pytest.raises(RuntimeError, match="unexpected cleanup defect"):
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
                overwrite=True,
            )
        )

    assert target.read_bytes() == b"original bytes"
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_overwrite_backup_move_permission_failure_preserves_original(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, adapter, graph_id = await _started_service(tmp_path)
    target = tmp_path / "plot.png"
    target.write_bytes(b"original bytes")
    real_replace = Path.replace

    def deny_initial_backup_move(path: Path, destination: Path):
        if path == target and ".origin-mcp-" in Path(destination).name:
            raise PermissionError("backup move denied")
        return real_replace(path, destination)

    monkeypatch.setattr(Path, "replace", deny_initial_backup_move)
    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
                overwrite=True,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert target.read_bytes() == b"original bytes"
    assert adapter.export_calls == []
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_restore_permission_failure_preserves_primary_and_backup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, graph_id = await _started_service(
        tmp_path, _PartialFailingExportAdapter()
    )
    target = tmp_path / "plot.png"
    target.write_bytes(b"original bytes")
    real_replace = Path.replace

    def deny_backup_restore(path: Path, destination: Path):
        if ".origin-mcp-" in path.name and Path(destination) == target:
            raise PermissionError("restore denied")
        return real_replace(path, destination)

    monkeypatch.setattr(Path, "replace", deny_backup_restore)
    with pytest.raises(OriginMCPError) as caught:
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
                overwrite=True,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "export failed" in caught.value.message
    assert "restoration also failed" in caught.value.message
    assert "restore denied" in caught.value.message
    assert not target.exists()
    backups = list(tmp_path.glob(".*.origin-mcp-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == b"original bytes"


@pytest.mark.asyncio
async def test_unexpected_export_exception_is_not_converted_but_is_cleaned(
    tmp_path: Path,
) -> None:
    service, _, _, graph_id = await _started_service(
        tmp_path, _UnexpectedFailingExportAdapter()
    )
    target = tmp_path / "plot.png"

    with pytest.raises(RuntimeError, match="unexpected adapter defect"):
        await service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=target,
                format=ExportFormat.PNG,
            )
        )

    assert not target.exists()


@pytest.mark.asyncio
async def test_export_rejects_wrong_type_stale_session_and_wrong_live_name(
    tmp_path: Path,
) -> None:
    service, manager, adapter, graph_id = await _started_service(tmp_path)
    book_id = manager.registry.list("session-001", ObjectType.BOOK)[0].object_id
    stale = manager.registry.register("old-session", ObjectType.GRAPH, "Graph1")
    wrong_live = manager.registry.register("session-001", ObjectType.GRAPH, "Missing")

    for candidate, filename in (
        (book_id, "book.png"),
        (stale.object_id, "stale.png"),
        (wrong_live.object_id, "missing.png"),
    ):
        with pytest.raises(OriginMCPError) as caught:
            await service.export_graph(
                ExportRequest(
                    graph_id=candidate,
                    path=tmp_path / filename,
                    format=ExportFormat.PNG,
                )
            )
        assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert graph_id == "graph-001"
    assert adapter.export_calls == []


@pytest.mark.asyncio
async def test_exports_are_serialized_and_fake_state_resets_on_close(
    tmp_path: Path,
) -> None:
    service, manager, adapter, graph_id = await _started_service(
        tmp_path, FakeOriginAdapter(operation_delay=0.02)
    )
    await asyncio.gather(
        service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / "one.png",
                format=ExportFormat.PNG,
            )
        ),
        service.export_graph(
            ExportRequest(
                graph_id=graph_id,
                path=tmp_path / "two.png",
                format=ExportFormat.PNG,
            )
        ),
    )
    assert adapter.max_concurrent_operations == 1
    assert len(adapter.export_calls) == 2

    from origin_mcp.models import CloseAction

    await manager.close(CloseAction.DISCARD)
    assert adapter.export_calls == []


@pytest.mark.asyncio
async def test_concurrent_same_target_exports_never_overwrite_without_permission(
    tmp_path: Path,
) -> None:
    service, _, adapter, graph_id = await _started_service(
        tmp_path, FakeOriginAdapter(operation_delay=0.02)
    )
    target = tmp_path / "same.png"

    results = await asyncio.gather(
        *(
            service.export_graph(
                ExportRequest(
                    graph_id=graph_id,
                    path=target,
                    format=ExportFormat.PNG,
                )
            )
            for _ in range(2)
        ),
        return_exceptions=True,
    )

    assert sum(not isinstance(item, BaseException) for item in results) == 1
    failures = [item for item in results if isinstance(item, OriginMCPError)]
    assert len(failures) == 1
    assert failures[0].code is ErrorCode.FILE_EXISTS
    assert len(adapter.export_calls) == 1
    assert target.stat().st_size > 0


@pytest.mark.asyncio
async def test_save_project_only_accepts_opju_and_does_not_close(tmp_path: Path) -> None:
    service, manager, adapter, _ = await _started_service(tmp_path)
    target = tmp_path / "project.OPJU"

    result = await service.save_project(target)

    assert result.path == target.resolve(strict=False)
    assert target.stat().st_size > 0
    assert adapter.saved_paths == [target.resolve(strict=False)]
    assert adapter.dirty is False
    assert adapter.close_calls == []
    assert (await manager.status()).alive is True


@pytest.mark.asyncio
async def test_concurrent_same_target_saves_never_overwrite_without_permission(
    tmp_path: Path,
) -> None:
    service, _, adapter, _ = await _started_service(
        tmp_path, FakeOriginAdapter(operation_delay=0.02)
    )
    target = tmp_path / "same.opju"

    results = await asyncio.gather(
        service.save_project(target),
        service.save_project(target),
        return_exceptions=True,
    )

    assert sum(not isinstance(item, BaseException) for item in results) == 1
    failures = [item for item in results if isinstance(item, OriginMCPError)]
    assert len(failures) == 1
    assert failures[0].code is ErrorCode.FILE_EXISTS
    assert adapter.saved_paths == [target.resolve(strict=False)]
    assert target.stat().st_size > 0


@pytest.mark.parametrize("filename", ["project.opj", "project.opju.txt", "project"])
@pytest.mark.asyncio
async def test_save_project_rejects_non_opju_extension(
    tmp_path: Path,
    filename: str,
) -> None:
    service, _, adapter, _ = await _started_service(tmp_path)
    with pytest.raises(OriginMCPError) as caught:
        await service.save_project(tmp_path / filename)
    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert adapter.saved_paths == []


class _PartialFailingSaveAdapter(FakeOriginAdapter):
    def save(self, path: Path) -> None:
        path.write_bytes(b"partial project")
        raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "save failed")


class _CommittedSaveContextAdapter(FakeOriginAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.manager: SessionManager | None = None
        self.save_committed = False
        self.save_thread: int | None = None
        self.compensation_thread: int | None = None
        self.compensation_lock_held: bool | None = None

    def save(self, path: Path) -> None:
        super().save(path)
        self.save_committed = True
        self.save_thread = threading.get_ident()

    def mark_project_save_rolled_back(self, path: Path) -> None:
        self.compensation_thread = threading.get_ident()
        assert self.manager is not None
        self.compensation_lock_held = self.manager._lock.locked()
        super().mark_project_save_rolled_back(path)


class _UnexpectedOSErrorSaveAdapter(FakeOriginAdapter):
    def save(self, path: Path) -> None:
        path.write_bytes(b"partial project")
        raise PermissionError("unexpected adapter permission defect")


class _FailingCompensationAdapter(_CommittedSaveContextAdapter):
    def mark_project_save_rolled_back(self, path: Path) -> None:
        super().mark_project_save_rolled_back(path)
        raise RuntimeError("unexpected compensation defect")


@pytest.mark.parametrize("failure_point", ["is_file", "stat"])
@pytest.mark.asyncio
async def test_committed_project_save_verification_oserror_rolls_back_and_compensates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    adapter = _CommittedSaveContextAdapter()
    service, manager, adapter, _ = await _started_service(tmp_path, adapter)
    adapter.manager = manager
    target = tmp_path / "project.opju"
    target.write_bytes(b"original project")
    failed = False
    real_is_file = Path.is_file
    real_stat = Path.stat

    if failure_point == "is_file":
        def fail_committed_is_file(path: Path) -> bool:
            nonlocal failed
            if path == target and adapter.save_committed and not failed:
                failed = True
                raise PermissionError("post-save is_file denied")
            return real_is_file(path)

        monkeypatch.setattr(Path, "is_file", fail_committed_is_file)
    else:
        def bypass_committed_is_file(path: Path) -> bool:
            if path == target and adapter.save_committed and not failed:
                return True
            return real_is_file(path)

        def fail_committed_stat(path: Path, *args, **kwargs):
            nonlocal failed
            if path == target and adapter.save_committed and not failed:
                failed = True
                raise PermissionError("post-save stat denied")
            return real_stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "is_file", bypass_committed_is_file)
        monkeypatch.setattr(Path, "stat", fail_committed_stat)

    with pytest.raises(OriginMCPError) as caught:
        await service.save_project(target, overwrite=True)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert isinstance(caught.value.__cause__, PermissionError)
    assert failure_point in caught.value.message
    assert target.read_bytes() == b"original project"
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []
    assert adapter.dirty is True
    assert adapter.project_path == target.resolve(strict=False)
    assert adapter.compensation_thread == adapter.save_thread
    assert adapter.compensation_lock_held is True


@pytest.mark.asyncio
async def test_unexpected_adapter_oserror_keeps_type_traceback_and_restores(
    tmp_path: Path,
) -> None:
    service, _, _, _ = await _started_service(
        tmp_path, _UnexpectedOSErrorSaveAdapter()
    )
    target = tmp_path / "project.opju"
    target.write_bytes(b"original project")

    with pytest.raises(
        PermissionError, match="unexpected adapter permission defect"
    ) as caught:
        await service.save_project(target, overwrite=True)

    frame_names = [entry.name for entry in caught.traceback]
    assert "save" in frame_names
    assert target.read_bytes() == b"original project"
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []


@pytest.mark.asyncio
async def test_compensation_failure_is_diagnostic_not_post_commit_primary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _FailingCompensationAdapter()
    service, manager, adapter, _ = await _started_service(tmp_path, adapter)
    adapter.manager = manager
    target = tmp_path / "project.opju"
    target.write_bytes(b"original project")
    failed = False
    real_is_file = Path.is_file

    def fail_committed_is_file(path: Path) -> bool:
        nonlocal failed
        if path == target and adapter.save_committed and not failed:
            failed = True
            raise PermissionError("post-save is_file denied")
        return real_is_file(path)

    monkeypatch.setattr(Path, "is_file", fail_committed_is_file)
    with pytest.raises(OriginMCPError) as caught:
        await service.save_project(target, overwrite=True)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert isinstance(caught.value.__cause__, PermissionError)
    assert "post-save is_file denied" in caught.value.message
    assert "compensation also failed" in caught.value.message
    assert "unexpected compensation defect" in caught.value.message
    assert target.read_bytes() == b"original project"


@pytest.mark.asyncio
async def test_failed_project_overwrite_restores_bytes_and_preserves_dirty(
    tmp_path: Path,
) -> None:
    adapter = _PartialFailingSaveAdapter()
    service, _, adapter, _ = await _started_service(tmp_path, adapter)
    assert adapter.dirty is True
    target = tmp_path / "project.opju"
    target.write_bytes(b"original project")

    with pytest.raises(OriginMCPError):
        await service.save_project(target, overwrite=True)

    assert target.read_bytes() == b"original project"
    assert adapter.dirty is True


@pytest.mark.asyncio
async def test_project_backup_cleanup_failure_rolls_back_and_marks_dirty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, adapter, _ = await _started_service(tmp_path)
    target = tmp_path / "project.opju"
    target.write_bytes(b"original project")
    real_unlink = Path.unlink

    def deny_backup_unlink(path: Path, *args, **kwargs) -> None:
        if ".origin-mcp-" in path.name:
            raise PermissionError("backup cleanup denied")
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", deny_backup_unlink)
    with pytest.raises(OriginMCPError) as caught:
        await service.save_project(target, overwrite=True)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert isinstance(caught.value.__cause__, PermissionError)
    assert target.read_bytes() == b"original project"
    assert adapter.dirty is True
    assert adapter.project_path == target.resolve(strict=False)
    assert list(tmp_path.glob(".*.origin-mcp-*")) == []
