import asyncio
from pathlib import Path
import threading
import time

import pytest

from origin_mcp.adapters.base import AdapterObject, AdapterSession, OriginAdapter
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import CloseAction, ObjectType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.sessions import SessionManager


@pytest.mark.asyncio
async def test_dirty_session_requires_explicit_close_choice() -> None:
    adapter = FakeOriginAdapter(dirty=True)
    manager = SessionManager(adapter, visible=True, timeout_seconds=2)
    await manager.start()

    with pytest.raises(OriginMCPError) as exc:
        await manager.close(CloseAction.CANCEL)

    assert exc.value.code is ErrorCode.SESSION_DIRTY


@pytest.mark.asyncio
async def test_cancel_keeps_a_clean_session_open() -> None:
    adapter = FakeOriginAdapter(dirty=False)
    manager = SessionManager(adapter, visible=True, timeout_seconds=2)
    await manager.start()

    await manager.close(CloseAction.CANCEL)

    assert (await manager.status()).alive is True
    assert adapter.close_calls == []


@pytest.mark.asyncio
async def test_save_validates_saves_then_closes_without_discard(tmp_path) -> None:
    adapter = FakeOriginAdapter(dirty=True)
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=2,
        path_policy=PathPolicy([tmp_path]),
    )
    await manager.start()
    project_path = tmp_path / "saved.opju"

    await manager.close(CloseAction.SAVE, project_path)

    assert adapter.saved_paths == [project_path.resolve()]
    assert adapter.close_calls == [False]
    assert adapter.alive is False


@pytest.mark.asyncio
async def test_save_requires_both_a_path_and_a_path_policy(tmp_path) -> None:
    with_policy_adapter = FakeOriginAdapter(dirty=True)
    with_policy = SessionManager(
        with_policy_adapter,
        visible=True,
        timeout_seconds=2,
        path_policy=PathPolicy([tmp_path]),
    )
    await with_policy.start()

    with pytest.raises(OriginMCPError) as missing_path:
        await with_policy.close(CloseAction.SAVE)

    assert missing_path.value.code is ErrorCode.INVALID_PARAMETER
    assert with_policy_adapter.alive is True

    without_policy_adapter = FakeOriginAdapter(dirty=True)
    without_policy = SessionManager(
        without_policy_adapter,
        visible=True,
        timeout_seconds=2,
    )
    await without_policy.start()

    with pytest.raises(OriginMCPError) as missing_policy:
        await without_policy.close(CloseAction.SAVE, tmp_path / "saved.opju")

    assert missing_policy.value.code is ErrorCode.INVALID_PARAMETER
    assert without_policy_adapter.alive is True


@pytest.mark.asyncio
async def test_discard_closes_without_saving() -> None:
    adapter = FakeOriginAdapter(dirty=True)
    manager = SessionManager(adapter, visible=True, timeout_seconds=2)
    await manager.start()

    await manager.close(CloseAction.DISCARD)

    assert adapter.saved_paths == []
    assert adapter.close_calls == [True]
    assert adapter.alive is False


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [CloseAction.SAVE, CloseAction.DISCARD])
async def test_successful_close_invalidates_session_registry(
    tmp_path: Path,
    action: CloseAction,
) -> None:
    adapter = FakeOriginAdapter(dirty=True)
    registry = ObjectRegistry()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=2,
        path_policy=PathPolicy([tmp_path]),
        registry=registry,
    )
    session = await manager.start()
    book = registry.register(session.session_id, ObjectType.BOOK, "Book1")
    save_path = tmp_path / "saved.opju" if action is CloseAction.SAVE else None

    await manager.close(action, save_path)

    with pytest.raises(OriginMCPError) as stale_object:
        registry.get(book.object_id)
    assert stale_object.value.code is ErrorCode.OBJECT_NOT_FOUND


@pytest.mark.asyncio
async def test_late_close_completion_invalidates_manager_and_registry() -> None:
    class SlowCloseAdapter(FakeOriginAdapter):
        def close(self, discard: bool) -> None:
            time.sleep(0.15)
            super().close(discard)

    adapter = SlowCloseAdapter(dirty=True)
    registry = ObjectRegistry()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=0.04,
        registry=registry,
    )
    session = await manager.start()
    book = registry.register(session.session_id, ObjectType.BOOK, "Book1")

    with pytest.raises(OriginMCPError) as exc:
        await manager.close(CloseAction.DISCARD)
    await asyncio.sleep(0.16)

    assert exc.value.code is ErrorCode.OPERATION_TIMEOUT
    assert adapter.alive is False
    with pytest.raises(OriginMCPError) as stale_object:
        registry.get(book.object_id)
    assert stale_object.value.code is ErrorCode.OBJECT_NOT_FOUND
    with pytest.raises(OriginMCPError) as stale_session:
        await manager.status()
    assert stale_session.value.code is ErrorCode.SESSION_UNAVAILABLE


@pytest.mark.asyncio
async def test_adapter_operations_are_serialized() -> None:
    adapter = FakeOriginAdapter(operation_delay=0.02)
    manager = SessionManager(adapter, visible=True, timeout_seconds=2)
    await manager.start()

    await asyncio.gather(manager.run(adapter.probe), manager.run(adapter.probe))

    assert adapter.max_concurrent_operations == 1


@pytest.mark.asyncio
async def test_operation_timeout_maps_to_stable_error_without_killing_origin() -> None:
    adapter = FakeOriginAdapter(operation_delay=0.2)
    manager = SessionManager(adapter, visible=True, timeout_seconds=0.05)
    await manager.start()

    with pytest.raises(OriginMCPError) as exc:
        await manager.run(adapter.probe)

    assert exc.value.code is ErrorCode.OPERATION_TIMEOUT
    assert adapter.alive is True
    await asyncio.sleep(0.2)


@pytest.mark.asyncio
async def test_timed_out_worker_stays_serialized_until_its_thread_finishes() -> None:
    adapter = FakeOriginAdapter(operation_delay=0.15)
    manager = SessionManager(adapter, visible=True, timeout_seconds=0.04)
    await manager.start()

    with pytest.raises(OriginMCPError) as first_timeout:
        await manager.run(adapter.probe)
    second_operation = asyncio.create_task(manager.run(adapter.probe))
    with pytest.raises(OriginMCPError) as second_timeout:
        await second_operation
    await asyncio.sleep(0.16)

    assert first_timeout.value.code is ErrorCode.OPERATION_TIMEOUT
    assert second_timeout.value.code is ErrorCode.OPERATION_TIMEOUT
    assert adapter.max_concurrent_operations == 1


@pytest.mark.asyncio
async def test_late_start_completion_restores_manager_session_state() -> None:
    class SlowStartAdapter(FakeOriginAdapter):
        def start(self, visible: bool) -> AdapterSession:
            time.sleep(0.15)
            return super().start(visible)

    adapter = SlowStartAdapter()
    manager = SessionManager(adapter, visible=True, timeout_seconds=0.04)

    with pytest.raises(OriginMCPError) as exc:
        await manager.start()
    await asyncio.sleep(0.16)

    assert exc.value.code is ErrorCode.OPERATION_TIMEOUT
    assert (await manager.status()).alive is True


@pytest.mark.asyncio
async def test_late_start_reconciliation_drives_registered_object_listing() -> None:
    class ControlledSlowStartAdapter(FakeOriginAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.release_start = threading.Event()
            self.start_finished = threading.Event()

        def start(self, visible: bool) -> AdapterSession:
            if not self.release_start.wait(timeout=2):
                raise AssertionError("test did not release the blocked start")
            try:
                return super().start(visible)
            finally:
                self.start_finished.set()

    adapter = ControlledSlowStartAdapter()
    registry = ObjectRegistry()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=0.04,
        registry=registry,
    )

    with pytest.raises(OriginMCPError) as timed_out:
        await manager.start()
    registered = registry.register("session-001", ObjectType.BOOK, "Book1")
    adapter.release_start.set()
    worker_finished = await asyncio.to_thread(adapter.start_finished.wait, 1)

    assert timed_out.value.code is ErrorCode.OPERATION_TIMEOUT
    assert worker_finished is True
    async with asyncio.timeout(1):
        while True:
            try:
                objects = await manager.list_objects()
            except OriginMCPError as exc:
                assert exc.code is ErrorCode.SESSION_UNAVAILABLE
                await asyncio.sleep(0)
            else:
                break

    assert objects == [registered]


@pytest.mark.asyncio
async def test_registered_object_counts_include_zero_and_multiple_types() -> None:
    registry = ObjectRegistry()
    manager = SessionManager(
        FakeOriginAdapter(),
        visible=True,
        timeout_seconds=2,
        registry=registry,
    )
    session = await manager.start()
    registry.register(session.session_id, ObjectType.BOOK, "Book1")
    registry.register(session.session_id, ObjectType.BOOK, "Book2")
    registry.register(session.session_id, ObjectType.PLOT, "Data1_B")

    assert await manager.object_counts() == {
        "book": 2,
        "sheet": 0,
        "graph": 0,
        "layer": 0,
        "plot": 1,
        "column": 0,
        "report": 0,
    }


@pytest.mark.asyncio
async def test_object_queries_do_not_leak_without_a_runnable_session() -> None:
    adapter = FakeOriginAdapter()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=2,
    )

    for operation in (manager.list_objects, manager.object_counts):
        with pytest.raises(OriginMCPError) as no_session:
            await operation()
        assert no_session.value.code is ErrorCode.SESSION_UNAVAILABLE

    session = await manager.start()
    manager.registry.register(session.session_id, ObjectType.BOOK, "Book1")
    adapter.alive = False
    dead_status = await manager.status()
    adapter.alive = True
    manager.registry.register(session.session_id, ObjectType.BOOK, "StaleBook")

    assert dead_status.alive is False
    for operation in (manager.list_objects, manager.object_counts):
        with pytest.raises(OriginMCPError) as cleanup_only:
            await operation()
        assert cleanup_only.value.code is ErrorCode.SESSION_UNAVAILABLE


@pytest.mark.asyncio
async def test_late_failed_start_reconciles_ownership_before_cleanup() -> None:
    class LateFailingStartAdapter(FakeOriginAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.release_start = threading.Event()
            self.status_checked = threading.Event()
            self.start_calls = 0

        def start(self, visible: bool) -> AdapterSession:
            self.start_calls += 1
            if self.start_calls == 1:
                if not self.release_start.wait(timeout=2):
                    raise AssertionError("test did not release the blocked start")
                self.owns_instance = True
                self.alive = True
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin failed after retaining ownership",
                )
            return super().start(visible)

        def status(self):
            result = super().status()
            self.status_checked.set()
            return result

    adapter = LateFailingStartAdapter()
    manager = SessionManager(adapter, visible=True, timeout_seconds=0.04)

    with pytest.raises(OriginMCPError) as timed_out:
        await manager.start()

    queued_restart = asyncio.create_task(manager.start())
    asyncio.get_running_loop().call_soon(adapter.release_start.set)

    with pytest.raises(OriginMCPError) as pending_restart:
        await queued_restart

    assert timed_out.value.code is ErrorCode.OPERATION_TIMEOUT
    ownership_reconciled = await asyncio.to_thread(adapter.status_checked.wait, 1)
    assert ownership_reconciled is True
    assert pending_restart.value.code is ErrorCode.ORIGIN_ERROR
    assert adapter.start_calls == 1

    await manager.close(CloseAction.DISCARD)
    restarted = await manager.start()

    assert adapter.close_calls == [True]
    assert restarted.session_id == "session-001"


@pytest.mark.asyncio
async def test_dead_adapter_status_invalidates_the_session_registry() -> None:
    adapter = FakeOriginAdapter()
    registry = ObjectRegistry()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=2,
        registry=registry,
    )
    session = await manager.start()
    book = registry.register(session.session_id, ObjectType.BOOK, "Book1")
    adapter.alive = False
    adapter.owns_instance = False

    status = await manager.status()

    assert status.alive is False
    with pytest.raises(OriginMCPError) as stale_object:
        registry.get(book.object_id)
    assert stale_object.value.code is ErrorCode.OBJECT_NOT_FOUND
    with pytest.raises(OriginMCPError) as stale_session:
        await manager.status()
    assert stale_session.value.code is ErrorCode.SESSION_UNAVAILABLE


@pytest.mark.asyncio
async def test_recovered_owned_session_remains_cleanup_only_until_discard() -> None:
    adapter = FakeOriginAdapter()
    registry = ObjectRegistry()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=2,
        registry=registry,
    )
    session = await manager.start()
    book = registry.register(session.session_id, ObjectType.BOOK, "Book1")
    adapter.alive = False

    status = await manager.status()

    assert status.alive is False
    with pytest.raises(OriginMCPError) as stale_object:
        registry.get(book.object_id)
    with pytest.raises(OriginMCPError) as pending_restart:
        await manager.start()

    adapter.alive = True
    with pytest.raises(OriginMCPError) as unavailable_operation:
        await manager.run(adapter.status)

    assert stale_object.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert pending_restart.value.code is ErrorCode.ORIGIN_ERROR
    assert unavailable_operation.value.code is ErrorCode.SESSION_UNAVAILABLE

    await manager.close(CloseAction.DISCARD)
    restarted = await manager.start()

    assert adapter.close_calls == [True]
    assert restarted.session_id == "session-002"


@pytest.mark.asyncio
async def test_failed_start_with_residual_ownership_can_be_cleaned_up() -> None:
    class ResidualOwnershipAdapter(FakeOriginAdapter):
        fail_next_start = True

        def start(self, visible: bool) -> AdapterSession:
            if self.fail_next_start:
                self.fail_next_start = False
                self.owns_instance = True
                self.alive = True
                raise OriginMCPError(
                    ErrorCode.ORIGIN_ERROR,
                    "Origin failed to start and cleanup failed",
                )
            return super().start(visible)

    adapter = ResidualOwnershipAdapter()
    manager = SessionManager(adapter, visible=True, timeout_seconds=2)

    with pytest.raises(OriginMCPError) as start_error:
        await manager.start()
    with pytest.raises(OriginMCPError) as pending_restart:
        await manager.start()
    with pytest.raises(OriginMCPError) as unavailable_operation:
        await manager.run(adapter.probe)

    assert start_error.value.code is ErrorCode.ORIGIN_ERROR
    assert pending_restart.value.code is ErrorCode.ORIGIN_ERROR
    assert unavailable_operation.value.code is ErrorCode.SESSION_UNAVAILABLE

    await manager.close(CloseAction.DISCARD)
    restarted = await manager.start()

    assert adapter.close_calls == [True]
    assert restarted.session_id == "session-001"


def test_fake_adapter_tracks_lifecycle_and_project_state(tmp_path) -> None:
    adapter = FakeOriginAdapter(dirty=True)
    assert isinstance(adapter, OriginAdapter)

    session = adapter.start(visible=False)
    sheet = AdapterObject(ObjectType.SHEET, "Sheet1", "Book1")
    adapter.objects.append(sheet)

    assert session.session_id == "session-001"
    assert adapter.status().alive is True
    assert adapter.status().visible is False
    assert adapter.list_objects() == [sheet]

    project_path = tmp_path / "result.opju"
    adapter.save(project_path)

    assert adapter.status().project_path == project_path.resolve()
    assert adapter.status().dirty is False

    adapter.close(discard=False)

    assert adapter.status().alive is False


def test_fake_adapter_restart_starts_with_independent_project_state(tmp_path) -> None:
    adapter = FakeOriginAdapter(dirty=True)
    adapter.start(visible=True)
    adapter.objects.append(AdapterObject(ObjectType.BOOK, "Book1"))
    adapter.save(tmp_path / "first.opju")
    adapter.dirty = True

    adapter.close(discard=True)
    restarted = adapter.start(visible=False)

    assert restarted.session_id == "session-002"
    assert adapter.status().dirty is False
    assert adapter.status().project_path is None
    assert adapter.list_objects() == []
