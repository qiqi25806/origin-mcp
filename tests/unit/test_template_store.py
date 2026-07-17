from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

import origin_mcp.services.templates as template_service_module
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.adapters.base import AdapterTemplateSaveResult
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.services.templates import TemplateService
from origin_mcp.sessions import SessionManager
from origin_mcp.template_models import (
    CreateFromTemplateRequest,
    SaveTemplateRequest,
    TemplateMetadata,
)


async def _context(root: Path, adapter: FakeOriginAdapter | None = None):
    selected = adapter or FakeOriginAdapter()
    manager = SessionManager(
        selected,
        visible=False,
        timeout_seconds=3,
        path_policy=PathPolicy([root]),
        registry=ObjectRegistry(),
    )
    await manager.start()
    source = root / "force.csv"
    source.write_text("Time,Force,Aux\n0,1,3\n1,2,4\n", encoding="utf-8")
    imported = await DataService(manager).import_data(
        ImportRequest(path=source, x="Time", y=["Force", "Aux"])
    )
    plotted = await PlottingService(manager).create_plot(
        CreatePlotRequest(
            sheet_id=imported.sheet_id,
            plot_type=PlotType.MULTI_CURVE,
            x="Time",
            y=["Force", "Aux"],
        )
    )
    directory = root / "templates"
    directory.mkdir()
    return TemplateService(manager, directory), manager, selected, imported, plotted


def _metadata(name: str = "force") -> TemplateMetadata:
    return TemplateMetadata(
        schema_version=1,
        name=name,
        description="力–位移模板",
        x_roles=["time"],
        y_roles=["force", "aux"],
        default_theme="publication",
        created_at=datetime(2026, 7, 17, tzinfo=timezone.utc),
        origin_version="2026",
    )


def test_metadata_is_strict_and_unicode_json_round_trips() -> None:
    metadata = _metadata()
    text = json.dumps(metadata.model_dump(mode="json"), ensure_ascii=False, indent=2)
    loaded = TemplateMetadata.model_validate_json(text)
    assert loaded == metadata
    assert "力–位移模板" in text
    assert loaded.schema_version == 1 and type(loaded.schema_version) is int
    for bad in (True, "1", 2):
        with pytest.raises(ValidationError):
            TemplateMetadata.model_validate(
                {**metadata.model_dump(), "schema_version": bad}
            )
    with pytest.raises(ValidationError):
        TemplateMetadata.model_validate({**metadata.model_dump(), "unknown": 1})


@pytest.mark.parametrize("name", ["a", "a" * 64])
def test_safe_template_name_boundaries(name: str) -> None:
    assert SaveTemplateRequest(
        graph_id="graph-001", name=name, x_roles=["x"], y_roles=["y"]
    ).name == name


@pytest.mark.parametrize(
    "name",
    ["", "a" * 65, "../escape", "a/b", "a\\b", ".hidden", "a\n", "CON", "nul.txt", ".."],
)
def test_unsafe_template_names_are_rejected(name: str) -> None:
    with pytest.raises(ValidationError):
        SaveTemplateRequest(
            graph_id="graph-001", name=name, x_roles=["x"], y_roles=["y"]
        )


@pytest.mark.parametrize(
    ("x_roles", "y_roles"),
    [([], []), ([""], ["y"]), (["x", "x"], ["y"]), (["x"], ["x"]), (["x"], ["y", "y"])],
)
def test_roles_are_non_empty_unique_and_disjoint(x_roles, y_roles) -> None:
    with pytest.raises(ValidationError):
        SaveTemplateRequest(
            graph_id="graph-001", name="safe", x_roles=x_roles, y_roles=y_roles
        )


def test_metadata_rejects_invalid_theme_timestamp_and_role_data() -> None:
    base = _metadata().model_dump(mode="json")
    for update in (
        {"default_theme": "unknown"},
        {"created_at": "not-a-time"},
        {"origin_version": ""},
        {"x_roles": ["x"], "y_roles": ["x"]},
    ):
        with pytest.raises(ValidationError):
            TemplateMetadata.model_validate({**base, **update})


@pytest.mark.asyncio
async def test_save_creates_only_exact_non_empty_pair_and_lists_it(tmp_path: Path) -> None:
    service, _, _, _, plotted = await _context(tmp_path)
    result = await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            description="力模板",
            x_roles=["time"],
            y_roles=["force", "aux"],
        )
    )
    assert result.name == "force"
    assert result.otpu_path == (tmp_path / "templates" / "force.otpu").resolve()
    assert result.metadata_path == (tmp_path / "templates" / "force.template.json").resolve()
    assert result.otpu_path.stat().st_size > 0
    assert "力模板" in result.metadata_path.read_text(encoding="utf-8")
    assert sorted(path.name for path in (tmp_path / "templates").iterdir()) == [
        "force.otpu", "force.template.json"
    ]
    listed = await service.list_templates()
    assert [item.name for item in listed.templates] == ["force"]


@pytest.mark.asyncio
async def test_save_requires_explicit_overwrite_before_adapter_mutation(tmp_path: Path) -> None:
    service, _, adapter, _, plotted = await _context(tmp_path)
    directory = tmp_path / "templates"
    (directory / "force.otpu").write_bytes(b"old-otpu")
    (directory / "force.template.json").write_bytes(b"old-json")
    before = len(adapter.template_save_calls)
    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id,
                name="force",
                x_roles=["time"],
                y_roles=["force", "aux"],
            )
        )
    assert caught.value.code is ErrorCode.FILE_EXISTS
    assert len(adapter.template_save_calls) == before
    assert (directory / "force.otpu").read_bytes() == b"old-otpu"
    assert (directory / "force.template.json").read_bytes() == b"old-json"


@pytest.mark.asyncio
async def test_overwrite_replaces_exact_pair_only(tmp_path: Path) -> None:
    service, _, _, _, plotted = await _context(tmp_path)
    directory = tmp_path / "templates"
    (directory / "force.otpu").write_bytes(b"old-otpu")
    (directory / "force.template.json").write_bytes(b"old-json")
    sibling = directory / "force.notes"
    sibling.write_bytes(b"keep")
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            x_roles=["time"],
            y_roles=["force", "aux"],
            overwrite=True,
        )
    )
    assert (directory / "force.otpu").read_bytes() != b"old-otpu"
    assert sibling.read_bytes() == b"keep"
    assert not any(".tmp" in path.name or ".bak" in path.name for path in directory.iterdir())


@pytest.mark.asyncio
async def test_adapter_save_failure_preserves_original_pair(tmp_path: Path) -> None:
    adapter = FakeOriginAdapter(template_failure="save_after_write")
    service, _, _, _, plotted = await _context(tmp_path, adapter)
    directory = tmp_path / "templates"
    (directory / "force.otpu").write_bytes(b"old-otpu")
    (directory / "force.template.json").write_bytes(b"old-json")
    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id, name="force", x_roles=["time"],
                y_roles=["force", "aux"], overwrite=True
            )
        )
    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert (directory / "force.otpu").read_bytes() == b"old-otpu"
    assert (directory / "force.template.json").read_bytes() == b"old-json"
    assert sorted(path.name for path in directory.iterdir()) == ["force.otpu", "force.template.json"]


@pytest.mark.asyncio
async def test_same_target_concurrent_saves_serialize_and_only_one_creates(tmp_path: Path) -> None:
    adapter = FakeOriginAdapter(operation_delay=0.02)
    service, _, adapter, _, plotted = await _context(tmp_path, adapter)
    request = SaveTemplateRequest(
        graph_id=plotted.graph_id, name="force", x_roles=["time"],
        y_roles=["force", "aux"]
    )
    outcomes = await asyncio.gather(
        service.save_template(request), service.save_template(request), return_exceptions=True
    )
    assert sum(not isinstance(value, BaseException) for value in outcomes) == 1
    assert sum(isinstance(value, OriginMCPError) and value.code is ErrorCode.FILE_EXISTS for value in outcomes) == 1
    assert adapter.max_concurrent_operations == 1


@pytest.mark.asyncio
async def test_listing_ignores_incomplete_malformed_empty_and_mismatched_pairs(tmp_path: Path) -> None:
    service, _, _, _, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="good", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    directory = tmp_path / "templates"
    (directory / "empty.otpu").write_bytes(b"")
    (directory / "empty.template.json").write_text("{}", encoding="utf-8")
    (directory / "bad.otpu").write_bytes(b"x")
    (directory / "bad.template.json").write_text("not json", encoding="utf-8")
    (directory / "mismatch.otpu").write_bytes(b"x")
    (directory / "mismatch.template.json").write_text(
        json.dumps({**_metadata("other").model_dump(mode="json")}), encoding="utf-8"
    )
    (directory / "lonely.otpu").write_bytes(b"x")
    result = await service.list_templates()
    assert [item.name for item in result.templates] == ["good"]
    assert len(result.warnings) >= 4


@pytest.mark.asyncio
async def test_symlink_pair_is_not_followed_or_mutated(tmp_path: Path) -> None:
    service, _, _, _, _ = await _context(tmp_path)
    outside = tmp_path / "outside.otpu"
    outside.write_bytes(b"outside")
    link = tmp_path / "templates" / "link.otpu"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is not permitted on this platform")
    (tmp_path / "templates" / "link.template.json").write_text(
        json.dumps(_metadata("link").model_dump(mode="json")), encoding="utf-8"
    )
    result = await service.list_templates()
    assert result.templates == []
    assert outside.read_bytes() == b"outside"


@pytest.mark.asyncio
async def test_compatible_create_registers_graph_layer_plots_and_bindings(tmp_path: Path) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    result = await service.create_from_template(
        CreateFromTemplateRequest(
            template_name="force", sheet_id=imported.sheet_id,
            bindings={"time": "Time", "force": "Force", "aux": "Aux"}
        )
    )
    assert manager.registry.get(result.graph_id, ObjectType.GRAPH)
    assert manager.registry.get(result.layer_id, ObjectType.LAYER)
    assert len(result.plot_ids) == 2
    assert [manager.registry.plot_binding(plot_id).y for plot_id in result.plot_ids] == ["Force", "Aux"]
    assert adapter.template_create_calls[-1].y_columns == ["Force", "Aux"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bindings",
    [
        {"time": "Time", "force": "Force"},
        {"time": "Time", "force": "Force", "aux": "Aux", "extra": "Aux"},
        {"time": "Time", "force": "Missing", "aux": "Aux"},
        {"time": "Time", "force": "Aux", "aux": "Aux"},
    ],
)
async def test_incompatible_bindings_create_nothing(tmp_path: Path, bindings: dict[str, str]) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    graph_count = len(await manager.list_objects(ObjectType.GRAPH))
    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force", sheet_id=imported.sheet_id, bindings=bindings
            )
        )
    assert caught.value.code is ErrorCode.TEMPLATE_INCOMPATIBLE
    assert len(await manager.list_objects(ObjectType.GRAPH)) == graph_count
    assert adapter.template_create_calls == []


@pytest.mark.asyncio
async def test_adapter_partial_create_failure_cleans_new_graph_and_registers_nothing(tmp_path: Path) -> None:
    adapter = FakeOriginAdapter(template_failure="create_after_graph")
    service, manager, _, imported, plotted = await _context(tmp_path, adapter)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    before = {item.origin_name for item in await manager.list_objects()}
    with pytest.raises(OriginMCPError):
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force", sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"}
            )
        )
    assert {item.origin_name for item in await manager.list_objects()} == before
    assert all(not name.startswith("TemplateGraph") for name in adapter.graph_records)


@pytest.mark.asyncio
async def test_reuse_rejects_metadata_from_an_incompatible_origin_version(
    tmp_path: Path,
) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            x_roles=["time"],
            y_roles=["force", "aux"],
        )
    )
    metadata_path = tmp_path / "templates" / "force.template.json"
    document = json.loads(metadata_path.read_text(encoding="utf-8"))
    document["origin_version"] = "1900"
    metadata_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    graph_count = len(await manager.list_objects(ObjectType.GRAPH))

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force",
                sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"},
            )
        )

    assert caught.value.code is ErrorCode.TEMPLATE_INCOMPATIBLE
    assert len(await manager.list_objects(ObjectType.GRAPH)) == graph_count
    assert adapter.template_create_calls == []


@pytest.mark.asyncio
async def test_empty_otpu_and_metadata_write_failures_restore_original_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class EmptyTemplateAdapter(FakeOriginAdapter):
        def save_graph_template(self, graph_name: str, path: Path):
            normalized = path.resolve()
            normalized.write_bytes(b"")
            return AdapterTemplateSaveResult(graph_name, normalized)

    for mode in ("empty", "metadata"):
        root = tmp_path / mode
        root.mkdir()
        adapter = EmptyTemplateAdapter() if mode == "empty" else FakeOriginAdapter()
        service, _, _, _, plotted = await _context(root, adapter)
        directory = root / "templates"
        otpu = directory / "force.otpu"
        metadata = directory / "force.template.json"
        otpu.write_bytes(b"old-otpu")
        metadata.write_bytes(b"old-json")
        original_write_text = Path.write_text
        if mode == "metadata":
            def fail_metadata(path: Path, *args, **kwargs):
                if ".tmp.template.json" in path.name:
                    raise OSError("metadata injection")
                return original_write_text(path, *args, **kwargs)
            monkeypatch.setattr(Path, "write_text", fail_metadata)
        with pytest.raises(OriginMCPError) as caught:
            await service.save_template(
                SaveTemplateRequest(
                    graph_id=plotted.graph_id,
                    name="force",
                    x_roles=["time"],
                    y_roles=["force", "aux"],
                    overwrite=True,
                )
            )
        assert caught.value.code is ErrorCode.ORIGIN_ERROR
        assert otpu.read_bytes() == b"old-otpu"
        assert metadata.read_bytes() == b"old-json"
        assert sorted(path.name for path in directory.iterdir()) == [
            "force.otpu", "force.template.json"
        ]
        monkeypatch.setattr(Path, "write_text", original_write_text)


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_replace", [3, 4])
async def test_each_pair_commit_failure_restores_exact_original_pair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failed_replace: int,
) -> None:
    service, _, _, _, plotted = await _context(tmp_path)
    directory = tmp_path / "templates"
    otpu = directory / "force.otpu"
    metadata = directory / "force.template.json"
    otpu.write_bytes(b"old-otpu")
    metadata.write_bytes(b"old-json")
    real_replace = os.replace
    calls = 0
    def fail_once(source, target):
        nonlocal calls
        calls += 1
        if calls == failed_replace:
            raise OSError(f"replace injection {failed_replace}")
        return real_replace(source, target)
    monkeypatch.setattr(os, "replace", fail_once)

    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id,
                name="force",
                x_roles=["time"],
                y_roles=["force", "aux"],
                overwrite=True,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert f"replace injection {failed_replace}" in caught.value.message
    assert otpu.read_bytes() == b"old-otpu"
    assert metadata.read_bytes() == b"old-json"
    assert sorted(path.name for path in directory.iterdir()) == [
        "force.otpu", "force.template.json"
    ]


@pytest.mark.asyncio
async def test_backup_cleanup_failure_is_transaction_failure_and_restores_pair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, _, plotted = await _context(tmp_path)
    directory = tmp_path / "templates"
    otpu = directory / "force.otpu"
    metadata = directory / "force.template.json"
    otpu.write_bytes(b"old-otpu")
    metadata.write_bytes(b"old-json")
    real_unlink = Path.unlink
    injected = False
    def fail_backup_once(path: Path, *args, **kwargs):
        nonlocal injected
        if not injected and ".bak." in path.name:
            injected = True
            raise OSError("backup cleanup injection")
        return real_unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", fail_backup_once)

    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id,
                name="force",
                x_roles=["time"],
                y_roles=["force", "aux"],
                overwrite=True,
            )
        )

    assert "backup cleanup injection" in caught.value.message
    assert otpu.read_bytes() == b"old-otpu"
    assert metadata.read_bytes() == b"old-json"
    assert sorted(path.name for path in directory.iterdir()) == [
        "force.otpu", "force.template.json"
    ]


@pytest.mark.asyncio
async def test_registry_bind_failure_rolls_back_task_ids_and_adapter_graph(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            x_roles=["time"],
            y_roles=["force", "aux"],
        )
    )
    before_ids = {item.object_id for item in await manager.list_objects()}
    before_graphs = set(adapter.graph_records)
    real_bind = manager.registry.bind_plot
    calls = 0
    def fail_second_binding(binding):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "bind injection")
        return real_bind(binding)
    monkeypatch.setattr(manager.registry, "bind_plot", fail_second_binding)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force",
                sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"},
            )
        )

    assert caught.value.message.startswith("bind injection")
    assert {item.object_id for item in await manager.list_objects()} == before_ids
    assert set(adapter.graph_records) == before_graphs


@pytest.mark.asyncio
async def test_fake_template_adapter_rejects_non_otpu_paths(tmp_path: Path) -> None:
    _, _, adapter, _, _ = await _context(tmp_path)
    with pytest.raises(OriginMCPError) as save_error:
        adapter.save_graph_template("Graph1", (tmp_path / "wrong.bin").resolve())
    assert save_error.value.code is ErrorCode.INVALID_PARAMETER

    invalid = tmp_path / "wrong.bin"
    invalid.write_bytes(b"not-an-otpu")
    with pytest.raises(OriginMCPError) as create_error:
        adapter.create_graph_from_template(
            invalid.resolve(), "Book1", "force", "Time", ["Force"]
        )
    assert create_error.value.code is ErrorCode.INVALID_PARAMETER


@pytest.mark.asyncio
async def test_unexpected_transient_cleanup_failure_preserves_primary_and_leaves_no_stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeOriginAdapter(template_failure="save_after_write")
    service, _, _, _, plotted = await _context(tmp_path, adapter)
    real_unlink = Path.unlink
    injected = False
    def fail_stage_cleanup_once(path: Path, *args, **kwargs):
        nonlocal injected
        if not injected and ".tmp.otpu" in path.name:
            injected = True
            raise OSError("cleanup injection")
        return real_unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", fail_stage_cleanup_once)

    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id,
                name="force",
                x_roles=["time"],
                y_roles=["force", "aux"],
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.message.startswith("fake template save failed after writing")
    assert "cleanup injection" in caught.value.message
    assert list((tmp_path / "templates").iterdir()) == []


@pytest.mark.parametrize("overwrite", [0, 1, "true", "false"])
def test_overwrite_accepts_only_an_actual_boolean(overwrite: object) -> None:
    with pytest.raises(ValidationError):
        SaveTemplateRequest(
            graph_id="graph-001",
            name="force",
            x_roles=["time"],
            y_roles=["force"],
            overwrite=overwrite,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("overwrite", [False, True])
async def test_case_variant_save_never_overwrites_canonical_pair(
    tmp_path: Path,
    overwrite: bool,
) -> None:
    service, _, adapter, _, plotted = await _context(tmp_path)
    canonical = await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            x_roles=["time"],
            y_roles=["force", "aux"],
        )
    )
    old_otpu = canonical.otpu_path.read_bytes()
    old_json = canonical.metadata_path.read_bytes()
    sibling = tmp_path / "templates" / "FORCE.notes"
    sibling.write_bytes(b"sibling")
    calls = len(adapter.template_save_calls)

    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id,
                name="Force",
                x_roles=["time"],
                y_roles=["force", "aux"],
                overwrite=overwrite,
            )
        )

    assert caught.value.code is ErrorCode.FILE_EXISTS
    assert len(adapter.template_save_calls) == calls
    assert canonical.otpu_path.read_bytes() == old_otpu
    assert canonical.metadata_path.read_bytes() == old_json
    assert sibling.read_bytes() == b"sibling"
    assert "Force.otpu" not in {
        path.name for path in (tmp_path / "templates").iterdir()
    }


@pytest.mark.asyncio
async def test_casefold_duplicate_pairs_are_ambiguous_for_list_load_and_create(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            x_roles=["time"],
            y_roles=["force", "aux"],
        )
    )
    directory = tmp_path / "templates"
    sibling = directory / "fOrCe.notes"
    sibling.write_bytes(b"keep")
    real_iterdir = Path.iterdir
    duplicate_entries = [
        directory / "force.otpu",
        directory / "force.template.json",
        directory / "Force.otpu",
        directory / "Force.template.json",
        sibling,
    ]
    def casefold_duplicate_iterdir(path: Path):
        if path == directory:
            return iter(duplicate_entries)
        return real_iterdir(path)
    monkeypatch.setattr(
        Path,
        "iterdir",
        casefold_duplicate_iterdir,
    )

    listed = await service.list_templates()
    assert listed.templates == []
    assert any("case-insensitive" in warning for warning in listed.warnings)
    before_ids = {item.object_id for item in await manager.list_objects()}
    before_calls = len(adapter.template_create_calls)
    for name in ("force", "Force", "FORCE"):
        with pytest.raises(OriginMCPError) as caught:
            await service.create_from_template(
                CreateFromTemplateRequest(
                    template_name=name,
                    sheet_id=imported.sheet_id,
                    bindings={"time": "Time", "force": "Force", "aux": "Aux"},
                )
            )
        assert caught.value.code is ErrorCode.TEMPLATE_INCOMPATIBLE
    assert {item.object_id for item in await manager.list_objects()} == before_ids
    assert len(adapter.template_create_calls) == before_calls
    assert sibling.read_bytes() == b"keep"


def test_fake_graph_names_are_collision_safe_across_deletion_holes(
    tmp_path: Path,
) -> None:
    adapter = FakeOriginAdapter()
    adapter.start(False)
    imported = adapter.import_table(
        pd.DataFrame({"Time": [0, 1], "Force": [1, 2]}),
        "book",
        "force",
    )
    first = adapter.create_plot(
        imported.sheet_name, PlotType.LINE, "Time", ["Force"], None,
        book_name=imported.book_name,
    )
    second = adapter.create_plot(
        imported.sheet_name, PlotType.LINE, "Time", ["Force"], None,
        book_name=imported.book_name,
    )
    assert (second.graph_name, second.layer_name, second.plot_names) == (
        "Graph2", "Layer2", ["Plot2"]
    )
    second_record = adapter.graph_records["Graph2"]
    template = tmp_path / "safe.otpu"
    template.write_bytes(b"OTPU\x00safe")
    adapter.delete_graph(first.graph_name)

    replacement = adapter.create_graph_from_template(
        template.resolve(), imported.book_name, imported.sheet_name,
        "Time", ["Force"],
    )
    assert replacement.graph_name != "Graph2"
    assert adapter.graph_records["Graph2"] == second_record
    adapter.delete_graph(replacement.graph_name)
    adapter.template_failure = "create_after_graph"
    with pytest.raises(OriginMCPError):
        adapter.create_graph_from_template(
            template.resolve(), imported.book_name, imported.sheet_name,
            "Time", ["Force"],
        )
    assert adapter.graph_records == {"Graph2": second_record}
    assert any(
        item.object_type is ObjectType.LAYER and item.origin_name == "Layer2"
        for item in adapter.objects
    )
    assert any(
        item.object_type is ObjectType.PLOT and item.origin_name == "Plot2"
        for item in adapter.objects
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["register", "bind"])
async def test_post_mutation_registry_failure_rolls_back_snapshot_diff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id,
            name="force",
            x_roles=["time"],
            y_roles=["force", "aux"],
        )
    )
    before_objects = {item.object_id for item in await manager.list_objects()}
    before_graphs = set(adapter.graph_records)
    before_bindings = {
        item.object_id: manager.registry.plot_binding(item.object_id).model_dump()
        for item in await manager.list_objects(ObjectType.PLOT)
    }
    if mutation == "register":
        real_register = manager.registry.register
        def mutate_then_raise(*args, **kwargs):
            result = real_register(*args, **kwargs)
            if args[1] is ObjectType.GRAPH:
                raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "post-register injection")
            return result
        monkeypatch.setattr(manager.registry, "register", mutate_then_raise)
    else:
        real_bind = manager.registry.bind_plot
        injected = False
        def mutate_then_raise(binding):
            nonlocal injected
            real_bind(binding)
            if not injected:
                injected = True
                raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "post-bind injection")
        monkeypatch.setattr(manager.registry, "bind_plot", mutate_then_raise)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force",
                sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"},
            )
        )

    assert caught.value.message.startswith(f"post-{mutation} injection")
    assert {item.object_id for item in await manager.list_objects()} == before_objects
    assert set(adapter.graph_records) == before_graphs
    assert {
        plot_id: manager.registry.plot_binding(plot_id).model_dump()
        for plot_id in before_bindings
    } == before_bindings


@pytest.mark.asyncio
async def test_result_construction_failure_rolls_back_all_task_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, manager, adapter, imported, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    before_ids = {item.object_id for item in await manager.list_objects()}
    before_graphs = set(adapter.graph_records)
    def fail_result(**kwargs):
        raise RuntimeError("result construction injection")
    monkeypatch.setattr(template_service_module, "CreateFromTemplateResult", fail_result)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force", sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"}
            )
        )

    assert caught.value.message.startswith("result construction injection")
    assert {item.object_id for item in await manager.list_objects()} == before_ids
    assert set(adapter.graph_records) == before_graphs


@pytest.mark.asyncio
async def test_wrong_session_sheet_is_rejected_without_adapter_creation(
    tmp_path: Path,
) -> None:
    service, manager, adapter, _, plotted = await _context(tmp_path)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    foreign_book = manager.registry.register("foreign", ObjectType.BOOK, "ForeignBook")
    foreign_sheet = manager.registry.register(
        "foreign", ObjectType.SHEET, "ForeignSheet", parent_id=foreign_book.object_id
    )
    calls = len(adapter.template_create_calls)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force", sheet_id=foreign_sheet.object_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"}
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert len(adapter.template_create_calls) == calls


@pytest.mark.asyncio
async def test_pair_change_during_adapter_entry_is_detected_and_created_graph_cleaned(
    tmp_path: Path,
) -> None:
    class MutatingTemplateAdapter(FakeOriginAdapter):
        def create_graph_from_template(self, path, *args, **kwargs):
            path.write_bytes(path.read_bytes() + b"changed")
            return super().create_graph_from_template(path, *args, **kwargs)

    adapter = MutatingTemplateAdapter()
    service, manager, _, imported, plotted = await _context(tmp_path, adapter)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    before_ids = {item.object_id for item in await manager.list_objects()}
    before_graphs = set(adapter.graph_records)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force", sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"}
            )
        )

    assert caught.value.code is ErrorCode.TEMPLATE_INCOMPATIBLE
    assert {item.object_id for item in await manager.list_objects()} == before_ids
    assert set(adapter.graph_records) == before_graphs


@pytest.mark.asyncio
async def test_pair_becoming_invalid_during_adapter_entry_cleans_created_graph(
    tmp_path: Path,
) -> None:
    class InvalidatingTemplateAdapter(FakeOriginAdapter):
        def create_graph_from_template(self, path, *args, **kwargs):
            created = super().create_graph_from_template(path, *args, **kwargs)
            path.with_name(path.stem + ".template.json").write_text(
                "not-json", encoding="utf-8"
            )
            return created

    adapter = InvalidatingTemplateAdapter()
    service, manager, _, imported, plotted = await _context(tmp_path, adapter)
    await service.save_template(
        SaveTemplateRequest(
            graph_id=plotted.graph_id, name="force", x_roles=["time"],
            y_roles=["force", "aux"]
        )
    )
    before_ids = {item.object_id for item in await manager.list_objects()}
    before_graphs = set(adapter.graph_records)

    with pytest.raises(OriginMCPError) as caught:
        await service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force", sheet_id=imported.sheet_id,
                bindings={"time": "Time", "force": "Force", "aux": "Aux"}
            )
        )

    assert caught.value.code is ErrorCode.TEMPLATE_INCOMPATIBLE
    assert {item.object_id for item in await manager.list_objects()} == before_ids
    assert set(adapter.graph_records) == before_graphs


@pytest.mark.asyncio
async def test_persistent_cleanup_failure_preserves_pair_and_reports_only_task_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeOriginAdapter(template_failure="save_after_write")
    service, _, _, _, plotted = await _context(tmp_path, adapter)
    directory = tmp_path / "templates"
    otpu = directory / "force.otpu"
    metadata = directory / "force.template.json"
    sibling = directory / "caller.txt"
    otpu.write_bytes(b"old-otpu")
    metadata.write_bytes(b"old-json")
    sibling.write_bytes(b"caller")
    real_unlink = Path.unlink
    def deny_task_stage(path: Path, *args, **kwargs):
        if ".tmp.otpu" in path.name:
            raise PermissionError("persistent cleanup denial")
        return real_unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", deny_task_stage)

    with pytest.raises(OriginMCPError) as caught:
        await service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id, name="force", x_roles=["time"],
                y_roles=["force", "aux"], overwrite=True
            )
        )

    artifacts = [path for path in directory.iterdir() if ".tmp.otpu" in path.name]
    assert caught.value.message.startswith("fake template save failed after writing")
    assert "persistent cleanup denial" in caught.value.message
    assert len(artifacts) == 1 and artifacts[0].name in caught.value.message
    assert "caller.txt" not in caught.value.message
    assert otpu.read_bytes() == b"old-otpu"
    assert metadata.read_bytes() == b"old-json"
    assert sibling.read_bytes() == b"caller"
