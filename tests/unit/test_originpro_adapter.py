from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import pywintypes

from origin_mcp.adapters import originpro as originpro_module
from origin_mcp.adapters.originpro import OriginProAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError


class FakeOriginProAPI:
    def __init__(self) -> None:
        self.po = self
        self.modified = False
        self.exit_calls = 0
        self.exit_error: RuntimeError | None = None
        self.probe_error: RuntimeError | None = None
        self.saved_paths: list[str] = []
        self.show_calls: list[bool] = []
        self.created_worksheets: list[FakeWorksheet] = []
        self.new_sheet_error: RuntimeError | None = None
        self.new_sheet_calls: list[tuple[str, str]] = []

    def set_show(self, visible: bool) -> None:
        self.show_calls.append(visible)

    def get_lt_str(self, expression: str) -> str:
        if expression == "$(@V)":
            return "2026"
        if expression == "%H":
            if self.probe_error is not None:
                raise self.probe_error
            return ""
        raise AssertionError(f"unexpected LabTalk expression: {expression}")

    def org_ver(self) -> float:
        return 10.2

    def GetIsModified(self) -> bool:
        return self.modified

    def save(self, path: str) -> bool:
        self.saved_paths.append(path)
        self.modified = False
        return True

    def exit(self) -> None:
        self.exit_calls += 1
        if self.exit_error is not None:
            raise self.exit_error

    def new_sheet(self, kind: str, lname: str = ""):
        if self.new_sheet_error is not None:
            raise self.new_sheet_error
        assert kind == "w"
        self.new_sheet_calls.append((kind, lname))
        worksheet = FakeWorksheet("Book1")
        self.created_worksheets.append(worksheet)
        return worksheet


class FakeBook:
    def __init__(self, name: str) -> None:
        self.name = name
        self.destroy_calls = 0
        self.destroy_error: BaseException | None = None

    def destroy(self) -> None:
        self.destroy_calls += 1
        if self.destroy_error is not None:
            raise self.destroy_error


class FakeWorksheet:
    def __init__(self, book_name: str) -> None:
        self.book = FakeBook(book_name)
        self.name = "Sheet1"
        self.from_df_calls: list[tuple[pd.DataFrame, bool]] = []
        self.axis_calls: list[str] = []
        self.from_df_error: BaseException | None = None
        self.get_book_error: BaseException | None = None
        self.destroy_error: BaseException | None = None
        self.destroy_calls = 0

    def from_df(self, frame: pd.DataFrame, addindex: bool) -> None:
        self.from_df_calls.append((frame.copy(deep=True), addindex))
        if self.from_df_error is not None:
            raise self.from_df_error

    def cols_axis(self, designation: str) -> None:
        self.axis_calls.append(designation)

    def get_book(self) -> FakeBook:
        if self.get_book_error is not None:
            raise self.get_book_error
        return self.book

    def destroy(self) -> None:
        self.destroy_calls += 1
        if self.destroy_error is not None:
            raise self.destroy_error


@pytest.fixture
def origin_api(monkeypatch: pytest.MonkeyPatch) -> FakeOriginProAPI:
    api = FakeOriginProAPI()
    monkeypatch.setattr(originpro_module, "op", api)
    return api


def test_status_reports_origin_modified_state(origin_api: FakeOriginProAPI) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.modified = True

    assert adapter.status().dirty is True


def test_non_discard_close_rejects_dirty_origin(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.modified = True

    with pytest.raises(OriginMCPError) as caught:
        adapter.close(discard=False)

    assert caught.value.code is ErrorCode.SESSION_DIRTY
    assert origin_api.exit_calls == 0


def test_private_mutation_hook_marks_session_dirty(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)

    adapter._mark_dirty()

    assert adapter.status().dirty is True


def test_save_clears_dirty_state_and_allows_non_discard_close(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    adapter._mark_dirty()
    save_path = tmp_path / "saved.opju"

    adapter.save(save_path)
    adapter.close(discard=False)

    assert origin_api.saved_paths == [str(save_path)]
    assert origin_api.exit_calls == 1


def test_probe_failure_still_allows_explicit_discard_cleanup(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.probe_error = RuntimeError("RPC server unavailable")

    assert adapter.status().alive is False
    adapter.close(discard=True)

    assert origin_api.exit_calls == 1


def test_probe_failure_preserves_one_session_guard_until_cleanup(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.probe_error = RuntimeError("RPC server unavailable")
    assert adapter.status().alive is False

    with pytest.raises(OriginMCPError) as caught:
        adapter.start(visible=False)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert origin_api.show_calls == [True]


def test_failed_exit_preserves_one_session_guard(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.probe_error = RuntimeError("RPC server unavailable")
    assert adapter.status().alive is False
    origin_api.exit_error = RuntimeError("exit failed")

    with pytest.raises(OriginMCPError) as close_error:
        adapter.close(discard=True)
    with pytest.raises(OriginMCPError) as start_error:
        adapter.start(visible=False)

    assert close_error.value.code is ErrorCode.ORIGIN_ERROR
    assert start_error.value.code is ErrorCode.ORIGIN_ERROR
    assert origin_api.show_calls == [True]


def test_import_table_uses_created_worksheet_short_names_and_roles(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    frame = pd.DataFrame({"Time": [0, 1], "Force": [2, 4], "Aux": [5, 6]})
    frame.attrs["origin_roles"] = {"x": "Time", "y": ["Force"]}

    imported = adapter.import_table(frame, "Requested book", "Requested sheet")

    worksheet = origin_api.created_worksheets[0]
    assert origin_api.new_sheet_calls == [("w", "Requested book")]
    assert imported.book_name == "Book1"
    assert imported.sheet_name == "Requested sheet"
    assert worksheet.name == "Requested sheet"
    assert worksheet.from_df_calls[0][1] is False
    pd.testing.assert_frame_equal(worksheet.from_df_calls[0][0], frame)
    assert worksheet.axis_calls == ["XYN"]
    assert adapter.status().dirty is True


def test_import_table_cleans_up_created_page_after_load_failure(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    frame = pd.DataFrame({"Time": [0], "Force": [1]})
    worksheet = FakeWorksheet("Book1")
    worksheet.from_df_error = RuntimeError("load failed")
    origin_api.created_worksheets.append(worksheet)

    def return_failing_sheet(kind: str, lname: str = "") -> FakeWorksheet:
        assert kind == "w"
        return worksheet

    origin_api.new_sheet = return_failing_sheet

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(frame, "Requested book", "Requested sheet")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert worksheet.book.destroy_calls == 1


def test_import_table_maps_com_error_and_cleans_up_created_page(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.from_df_error = pywintypes.com_error(
        -2147467259,
        "load failed",
        None,
        None,
    )
    origin_api.created_worksheets.append(worksheet)
    origin_api.new_sheet = lambda kind, lname="": worksheet

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0], "Force": [1]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert worksheet.book.destroy_calls == 1


def test_import_table_reports_com_error_during_failed_import_cleanup(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.from_df_error = RuntimeError("load failed")
    worksheet.book.destroy_error = pywintypes.com_error(
        -2147467259,
        "cleanup failed",
        None,
        None,
    )
    origin_api.created_worksheets.append(worksheet)
    origin_api.new_sheet = lambda kind, lname="": worksheet

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0], "Force": [1]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "cleanup also failed" in caught.value.message
    assert worksheet.book.destroy_calls == 1


def test_import_table_destroys_created_worksheet_when_get_book_fails(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    created = FakeWorksheet("Book1")
    unrelated = FakeWorksheet("Book2")
    get_book_error = pywintypes.com_error(
        -2147467259,
        "get book failed",
        None,
        None,
    )
    created.get_book_error = get_book_error
    origin_api.created_worksheets.extend((unrelated, created))
    origin_api.new_sheet = lambda kind, lname="": created

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0], "Force": [1]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is get_book_error
    assert created.destroy_calls == 1
    assert created.book.destroy_calls == 0
    assert unrelated.destroy_calls == 0
    assert unrelated.book.destroy_calls == 0


def test_get_book_error_remains_primary_when_worksheet_cleanup_fails(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    created = FakeWorksheet("Book1")
    get_book_error = pywintypes.com_error(
        -2147467259,
        "get book failed",
        None,
        None,
    )
    created.get_book_error = get_book_error
    created.destroy_error = pywintypes.com_error(
        -2147467259,
        "worksheet cleanup failed",
        None,
        None,
    )
    origin_api.new_sheet = lambda kind, lname="": created

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.__cause__ is get_book_error
    assert "get book failed" in caught.value.message
    assert "cleanup also failed" in caught.value.message
    assert "worksheet cleanup failed" in caught.value.message
    assert created.destroy_calls == 1
