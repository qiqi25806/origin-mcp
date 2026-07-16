from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import pytest

from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.sessions import SessionManager


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def _started_service(
    root: Path,
    adapter: FakeOriginAdapter | None = None,
) -> tuple[DataService, SessionManager, FakeOriginAdapter]:
    selected_adapter = adapter or FakeOriginAdapter()
    registry = ObjectRegistry()
    manager = SessionManager(
        selected_adapter,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy([root]),
        registry=registry,
    )
    await manager.start()
    return DataService(manager), manager, selected_adapter


@pytest.mark.asyncio
async def test_import_csv_registers_objects_roles_and_preserves_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force,Noise\n0,1,9\n1,3,8\n", encoding="utf-8")
    before = _sha256(source)
    service, manager, adapter = await _started_service(tmp_path)

    result = await service.import_data(
        ImportRequest(
            path=source,
            columns=["Time", "Force"],
            x="Time",
            y=["Force"],
        )
    )

    assert result.model_dump() == {
        "book_id": "book-001",
        "sheet_id": "sheet-001",
        "columns": ["Time", "Force"],
        "row_count": 2,
        "x": "Time",
        "y": ["Force"],
    }
    assert _sha256(source) == before
    assert adapter.imported_frames[0].columns.tolist() == ["Time", "Force"]
    assert adapter.imported_frames[0].attrs["origin_roles"] == {
        "x": "Time",
        "y": ["Force"],
    }
    registered = await manager.list_objects()
    assert [(item.object_type, item.parent_id) for item in registered] == [
        (ObjectType.BOOK, None),
        (ObjectType.SHEET, "book-001"),
    ]


@pytest.mark.asyncio
async def test_import_xlsx_selects_worksheet_and_preserves_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "force.xlsx"
    with pd.ExcelWriter(source, engine="openpyxl") as writer:
        pd.DataFrame({"Ignore": [99]}).to_excel(
            writer, sheet_name="Summary", index=False
        )
        pd.DataFrame({"Time": [0, 1], "Force": [2, 4]}).to_excel(
            writer, sheet_name="Run 1", index=False
        )
    before = _sha256(source)
    service, _, _ = await _started_service(tmp_path)

    result = await service.import_data(
        ImportRequest(
            path=source,
            worksheet="Run 1",
            header_row=0,
            x="Time",
            y=["Force"],
        )
    )

    assert result.book_id == "book-001"
    assert result.sheet_id == "sheet-001"
    assert result.columns == ["Time", "Force"]
    assert result.row_count == 2
    assert result.x == "Time"
    assert result.y == ["Force"]
    assert _sha256(source) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_kwargs", "missing_name"),
    [
        ({"columns": ["Time", "Missing"]}, "Missing"),
        ({"x": "Missing"}, "Missing"),
        ({"y": ["Force", "Missing"]}, "Missing"),
    ],
)
async def test_import_rejects_missing_selected_or_role_columns(
    tmp_path: Path,
    request_kwargs: dict[str, object],
    missing_name: str,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    service, manager, adapter = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(ImportRequest(path=source, **request_kwargs))

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert missing_name in caught.value.message
    assert adapter.imported_frames == []
    assert await manager.list_objects() == []


@pytest.mark.asyncio
async def test_import_rejects_unsupported_extension(tmp_path: Path) -> None:
    source = tmp_path / "force.txt"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    service, manager, adapter = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(ImportRequest(path=source))

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert adapter.imported_frames == []
    assert await manager.list_objects() == []


@pytest.mark.asyncio
async def test_import_rejects_invalid_excel_worksheet(tmp_path: Path) -> None:
    source = tmp_path / "force.xlsx"
    pd.DataFrame({"Time": [0], "Force": [1]}).to_excel(source, index=False)
    service, manager, adapter = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(
            ImportRequest(path=source, worksheet="Missing sheet")
        )

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert "Missing sheet" in caught.value.message
    assert adapter.imported_frames == []
    assert await manager.list_objects() == []


@pytest.mark.asyncio
async def test_import_maps_corrupt_xlsx_to_invalid_parameter_and_preserves_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "corrupt.xlsx"
    source.write_bytes(b"PK\x03\x04broken")
    before = _sha256(source)
    service, manager, adapter = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(ImportRequest(path=source))

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert _sha256(source) == before
    assert adapter.imported_frames == []
    assert await manager.list_objects() == []


@pytest.mark.asyncio
async def test_import_adapter_failure_does_not_pollute_registry(
    tmp_path: Path,
) -> None:
    class FailingImportAdapter(FakeOriginAdapter):
        def import_table(self, frame, book_name: str, sheet_name: str):
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "worksheet import failed")

    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    service, manager, _ = await _started_service(
        tmp_path, FailingImportAdapter()
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(ImportRequest(path=source))

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert await manager.list_objects() == []


@pytest.mark.asyncio
async def test_import_rejects_input_outside_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    source = tmp_path / "outside.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    service, manager, adapter = await _started_service(allowed)

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(ImportRequest(path=source))

    assert caught.value.code is ErrorCode.PATH_NOT_ALLOWED
    assert adapter.imported_frames == []
    assert await manager.list_objects() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("x", "y", "expected_message"),
    [
        ("Time", ["Force", "Force"], "duplicate Y"),
        ("Time", ["Time", "Force"], "both X and Y"),
    ],
)
async def test_import_rejects_ambiguous_column_roles_before_adapter_call(
    tmp_path: Path,
    x: str,
    y: list[str],
    expected_message: str,
) -> None:
    source = tmp_path / "force.csv"
    source.write_text("Time,Force\n0,1\n", encoding="utf-8")
    service, manager, adapter = await _started_service(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.import_data(ImportRequest(path=source, x=x, y=y))

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert expected_message in caught.value.message
    assert adapter.imported_frames == []
    assert await manager.list_objects() == []


def test_import_request_y_default_is_not_shared() -> None:
    first = ImportRequest(path=Path("first.csv"))
    second = ImportRequest(path=Path("second.csv"))

    first.y.append("Force")

    assert second.y == []
