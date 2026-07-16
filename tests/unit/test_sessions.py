import asyncio

import pytest

from origin_mcp.adapters.base import AdapterObject, OriginAdapter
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

    status = await manager.status()

    assert status.alive is False
    with pytest.raises(OriginMCPError) as stale_object:
        registry.get(book.object_id)
    assert stale_object.value.code is ErrorCode.OBJECT_NOT_FOUND
    with pytest.raises(OriginMCPError) as stale_session:
        await manager.status()
    assert stale_session.value.code is ErrorCode.SESSION_UNAVAILABLE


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
