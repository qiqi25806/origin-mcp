from __future__ import annotations

from pathlib import Path

import pytest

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
