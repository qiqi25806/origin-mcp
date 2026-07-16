from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from origin_mcp.adapters.base import AdapterSession, AdapterStatus, OriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import CloseAction
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy


T = TypeVar("T")


class SessionManager:
    def __init__(
        self,
        adapter: OriginAdapter,
        visible: bool,
        timeout_seconds: float,
        path_policy: PathPolicy | None = None,
        registry: ObjectRegistry | None = None,
    ) -> None:
        self.adapter = adapter
        self.visible = visible
        self.timeout_seconds = timeout_seconds
        self.path_policy = path_policy
        self.registry = registry or ObjectRegistry()
        self._lock = asyncio.Lock()
        self._session: AdapterSession | None = None

    async def start(self) -> AdapterSession:
        return await self._run(
            lambda: self.adapter.start(self.visible),
            on_success=self._adopt_session,
        )

    async def status(self) -> AdapterStatus:
        self._require_session()
        return await self.run(self.adapter.status)

    async def close(
        self,
        action: CloseAction,
        save_path: Path | None = None,
    ) -> None:
        self._require_session()
        status = await self.status()
        if action is CloseAction.CANCEL:
            if status.dirty:
                raise OriginMCPError(
                    ErrorCode.SESSION_DIRTY,
                    "Origin session contains unsaved changes",
                )
            return
        if action is CloseAction.SAVE:
            if save_path is None or self.path_policy is None:
                raise OriginMCPError(
                    ErrorCode.INVALID_PARAMETER,
                    "A validated save path is required",
                )
            validated_path = self.path_policy.require_output(save_path)
            await self.run(lambda: self.adapter.save(validated_path))
            await self._run(
                lambda: self.adapter.close(discard=False),
                on_success=self._complete_close,
            )
            return
        if action is CloseAction.DISCARD:
            await self._run(
                lambda: self.adapter.close(discard=True),
                on_success=self._complete_close,
            )
            return
        raise NotImplementedError

    async def run(self, operation: Callable[[], T]) -> T:
        return await self._run(operation)

    async def _run(
        self,
        operation: Callable[[], T],
        *,
        on_success: Callable[[T], None] | None = None,
    ) -> T:
        await self._lock.acquire()
        worker = asyncio.create_task(asyncio.to_thread(operation))
        try:
            async with asyncio.timeout(self.timeout_seconds):
                result = await asyncio.shield(worker)
        except TimeoutError as exc:
            self._reconcile_when_done(worker, on_success)
            raise OriginMCPError(
                ErrorCode.OPERATION_TIMEOUT,
                f"Origin operation timed out after {self.timeout_seconds} seconds",
            ) from exc
        except BaseException:
            if worker.done():
                self._lock.release()
            else:
                self._reconcile_when_done(worker, on_success)
            raise
        else:
            try:
                self._reconcile_result(result)
                if on_success is not None:
                    on_success(result)
                return result
            finally:
                self._lock.release()

    def _reconcile_when_done(
        self,
        worker: asyncio.Task[T],
        on_success: Callable[[T], None] | None,
    ) -> None:
        def finish(completed: asyncio.Task[T]) -> None:
            try:
                result = completed.result()
            except BaseException:
                pass
            else:
                self._reconcile_result(result)
                if on_success is not None:
                    on_success(result)
            finally:
                self._lock.release()

        worker.add_done_callback(finish)

    def _reconcile_result(self, result: object) -> None:
        if isinstance(result, AdapterStatus) and not result.alive:
            self._invalidate_current_session()

    def _adopt_session(self, session: AdapterSession) -> None:
        self._session = session

    def _complete_close(self, _result: None) -> None:
        self._invalidate_current_session()

    def _require_session(self) -> AdapterSession:
        if self._session is None:
            raise OriginMCPError(
                ErrorCode.SESSION_UNAVAILABLE,
                "Origin session is unavailable",
            )
        return self._session

    def _invalidate_current_session(self) -> None:
        if self._session is not None:
            self.registry.invalidate_session(self._session.session_id)
            self._session = None
