# Origin MCP Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a tested Anaconda-based stdio MCP server that can safely start, inspect, list objects in, and close one independent OriginPro session.

**Architecture:** FastMCP v1 tools call a session service through typed models. The service serializes all access to an adapter protocol; the production adapter wraps `originpro`, while unit tests use an in-memory fake. Path security and process-local object IDs are independent modules.

**Tech Stack:** 64-bit Python 3.11, Anaconda, `mcp[cli]==1.28.1`, `originpro==1.1.15`, Pydantic 2, pytest, pytest-asyncio, stdio MCP.

## Global Constraints

- Windows and a local 64-bit OriginPro 2026 installation are required for integration tests.
- Use the dedicated Anaconda environment named `origin-mcp`; do not install into the Codex bundled runtime.
- One MCP process controls at most one independent Origin session, and all adapter calls are serialized.
- Filesystem access is restricted to configured `allowed_roots`; overwrite is false unless explicitly requested.
- Do not expose arbitrary LabTalk or Python execution.
- Maintain paired `-en.md` and `-zh.md` user-facing documentation in the same commit.
- Pin the stable MCP v1 line; do not use MCP v2 prereleases.

---

### Task 1: Reproducible Anaconda and Python package scaffold

**Files:**
- Create: `environment.yml`
- Create: `pyproject.toml`
- Create: `origin_mcp/__init__.py`
- Create: `tests/unit/test_environment_contract.py`

**Interfaces:**
- Produces: importable package `origin_mcp`; console script `origin-mcp = origin_mcp.server:main` for later tasks.

- [ ] **Step 1: Write the failing environment contract test**

```python
from pathlib import Path


def test_environment_pins_supported_runtime() -> None:
    text = Path("environment.yml").read_text(encoding="utf-8")
    assert "name: origin-mcp" in text
    assert "python=3.11" in text
    assert "mcp[cli]==1.28.1" in text
    assert "originpro==1.1.15" in text
```

- [ ] **Step 2: Run the test and verify RED**

Run: `pytest tests/unit/test_environment_contract.py -v`

Expected: FAIL because `environment.yml` does not exist.

- [ ] **Step 3: Add the environment and package metadata**

```yaml
name: origin-mcp
channels:
  - conda-forge
dependencies:
  - python=3.11
  - pip
  - pandas>=2.2,<3
  - openpyxl>=3.1,<4
  - pydantic>=2.8,<3
  - pytest>=8,<9
  - pytest-asyncio>=0.23,<1
  - pip:
      - "mcp[cli]==1.28.1"
      - originpro==1.1.15
```

```toml
[build-system]
requires = ["setuptools>=75", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "origin-mcp"
version = "0.1.0"
requires-python = ">=3.11,<3.12"
dependencies = ["mcp[cli]==1.28.1", "originpro==1.1.15", "pandas>=2.2,<3", "openpyxl>=3.1,<4", "pydantic>=2.8,<3"]

[project.scripts]
origin-mcp = "origin_mcp.server:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["origin: requires local OriginPro"]
```

Set `origin_mcp.__version__ = "0.1.0"`.

- [ ] **Step 4: Verify GREEN and create the environment**

Run: `pytest tests/unit/test_environment_contract.py -v`

Expected: PASS.

Run: `& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml` or, when the environment already exists, `& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune`.

Expected: `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -c "import mcp, originpro, origin_mcp"` exits 0.

- [ ] **Step 5: Commit**

```powershell
git add environment.yml pyproject.toml origin_mcp/__init__.py tests/unit/test_environment_contract.py
git commit -m "build: add Origin MCP conda environment"
```

### Task 2: Stable result, error, and request models

**Files:**
- Create: `origin_mcp/models.py`
- Create: `origin_mcp/errors.py`
- Create: `tests/unit/test_models.py`

**Interfaces:**
- Produces: `ErrorCode`, `OriginMCPError`, `ToolEnvelope[T]`, `CloseAction`, `ObjectType`, `SessionInfo`, and `ObjectInfo`.

- [ ] **Step 1: Write failing model tests**

```python
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ToolEnvelope


def test_error_serializes_stable_code_and_chinese_message() -> None:
    error = OriginMCPError(ErrorCode.SESSION_UNAVAILABLE, "Origin 会话不可用")
    assert error.to_envelope()["error"]["code"] == "SESSION_UNAVAILABLE"
    assert error.to_envelope()["error"]["message"] == "Origin 会话不可用"


def test_success_envelope_has_required_keys() -> None:
    body = ToolEnvelope.success({"session_id": "session-001"}).model_dump()
    assert body == {"ok": True, "data": {"session_id": "session-001"}, "warnings": [], "origin_messages": [], "error": None}
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_models.py -v`

Expected: FAIL because the modules do not exist.

- [ ] **Step 3: Implement the models**

Define `ErrorCode(str, Enum)` with `PATH_NOT_ALLOWED`, `FILE_EXISTS`, `SESSION_UNAVAILABLE`, `SESSION_DIRTY`, `ORIGIN_ERROR`, `OBJECT_NOT_FOUND`, `INVALID_PARAMETER`, `OPERATION_TIMEOUT`, and `TEMPLATE_INCOMPATIBLE`. Define `ToolEnvelope(BaseModel, Generic[T])` with fields `ok`, `data`, `warnings`, `origin_messages`, and `error`, plus `success()` and `failure()` constructors. Define `CloseAction` as `save`, `discard`, or `cancel`; define `ObjectType` as `book`, `sheet`, `graph`, `layer`, `plot`, or `report`. `OriginMCPError.to_envelope()` must call `ToolEnvelope.failure()`.

- [ ] **Step 4: Verify GREEN**

Run: `pytest tests/unit/test_models.py -v`

Expected: 2 passed.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/models.py origin_mcp/errors.py tests/unit/test_models.py
git commit -m "feat: add stable Origin MCP result models"
```

### Task 3: Configuration and allowed-root enforcement

**Files:**
- Create: `origin_mcp/config.py`
- Create: `origin_mcp/security.py`
- Create: `origin-mcp.example.toml`
- Create: `tests/unit/test_security.py`

**Interfaces:**
- Produces: `Settings.load(path: Path) -> Settings`; `PathPolicy.require_input(path: Path) -> Path`; `PathPolicy.require_output(path: Path, overwrite: bool = False) -> Path`.

- [ ] **Step 1: Write failing security tests**

```python
from pathlib import Path
import pytest
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.security import PathPolicy


def test_rejects_path_outside_allowed_root(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"; allowed.mkdir()
    policy = PathPolicy([allowed], overwrite_by_default=False)
    with pytest.raises(OriginMCPError) as exc:
        policy.require_input(tmp_path / "outside.csv")
    assert exc.value.code is ErrorCode.PATH_NOT_ALLOWED


def test_existing_output_requires_explicit_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "plot.png"; target.write_bytes(b"old")
    policy = PathPolicy([tmp_path], overwrite_by_default=False)
    with pytest.raises(OriginMCPError) as exc:
        policy.require_output(target)
    assert exc.value.code is ErrorCode.FILE_EXISTS
    assert policy.require_output(target, overwrite=True) == target.resolve()
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_security.py -v`

Expected: FAIL because `PathPolicy` is missing.

- [ ] **Step 3: Implement normalized path checks and TOML loading**

Resolve each candidate and allowed root with `Path.resolve(strict=False)`, accept only `candidate == root or root in candidate.parents`, require input existence, and reject existing output unless effective overwrite is true. `Settings.load()` uses `tomllib`, requires at least one allowed root, and validates the template directory through the same policy. Add the approved example TOML from the design specification.

- [ ] **Step 4: Verify GREEN**

Run: `pytest tests/unit/test_security.py -v`

Expected: 2 passed.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/config.py origin_mcp/security.py origin-mcp.example.toml tests/unit/test_security.py
git commit -m "feat: enforce Origin MCP file boundaries"
```

### Task 4: Process-local object registry

**Files:**
- Create: `origin_mcp/registry.py`
- Create: `tests/unit/test_registry.py`

**Interfaces:**
- Produces: `ObjectRegistry.register(session_id, object_type, origin_name, parent_id=None) -> ObjectInfo`; `get(object_id, expected_type=None) -> ObjectInfo`; `invalidate_session(session_id) -> None`; `list(session_id, object_type=None) -> list[ObjectInfo]`.

- [ ] **Step 1: Write failing registry tests**

```python
import pytest
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType
from origin_mcp.registry import ObjectRegistry


def test_ids_are_stable_and_not_reused_after_invalidation() -> None:
    registry = ObjectRegistry()
    first = registry.register("session-001", ObjectType.BOOK, "Book1")
    registry.invalidate_session("session-001")
    second = registry.register("session-002", ObjectType.BOOK, "Book1")
    assert first.object_id == "book-001"
    assert second.object_id == "book-002"
    with pytest.raises(OriginMCPError) as exc:
        registry.get(first.object_id)
    assert exc.value.code is ErrorCode.OBJECT_NOT_FOUND
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_registry.py -v`

Expected: FAIL because the registry is missing.

- [ ] **Step 3: Implement counters, parent links, type checks, and invalidation**

Use one monotonically increasing counter per `ObjectType`; store objects in a dictionary keyed by MCP ID; never decrement counters. `get(..., expected_type=...)` raises `OBJECT_NOT_FOUND` for missing, invalid, or type-mismatched objects.

- [ ] **Step 4: Verify GREEN**

Run: `pytest tests/unit/test_registry.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/registry.py tests/unit/test_registry.py
git commit -m "feat: add stable Origin object registry"
```

### Task 5: Adapter protocol, fake adapter, and serialized session manager

**Files:**
- Create: `origin_mcp/adapters/__init__.py`
- Create: `origin_mcp/adapters/base.py`
- Create: `origin_mcp/adapters/fake.py`
- Create: `origin_mcp/sessions.py`
- Create: `tests/unit/test_sessions.py`

**Interfaces:**
- Produces: `OriginAdapter.start(visible: bool) -> AdapterSession`; `status() -> AdapterStatus`; `list_objects() -> list[AdapterObject]`; `save(path: Path) -> None`; `close(discard: bool) -> None`; `SessionManager.start()`, `status()`, `close(action, save_path=None)`, and `run(operation)`.

- [ ] **Step 1: Write failing session lifecycle tests**

```python
import pytest
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import CloseAction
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
async def test_adapter_operations_are_serialized() -> None:
    adapter = FakeOriginAdapter(operation_delay=0.02)
    manager = SessionManager(adapter, visible=True, timeout_seconds=2)
    await manager.start()
    await __import__("asyncio").gather(manager.run(adapter.probe), manager.run(adapter.probe))
    assert adapter.max_concurrent_operations == 1
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_sessions.py -v`

Expected: FAIL because adapters and manager are missing.

- [ ] **Step 3: Implement protocol and manager**

Declare the adapter methods in a `Protocol`. Implement `FakeOriginAdapter` as an in-memory state machine. `SessionManager` owns an `asyncio.Lock`; `run()` wraps `asyncio.to_thread(operation)` in `asyncio.timeout(timeout_seconds)`, maps timeout to `OPERATION_TIMEOUT`, and invalidates the registry when adapter status reports a dead process. `close(save)` requires a validated save path and calls save before close; `close(discard)` closes without saving; `cancel` returns `SESSION_DIRTY` when dirty and otherwise leaves the session open.

- [ ] **Step 4: Verify GREEN**

Run: `pytest tests/unit/test_sessions.py -v`

Expected: 2 passed.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/adapters origin_mcp/sessions.py tests/unit/test_sessions.py
git commit -m "feat: manage one serialized Origin session"
```

### Task 6: OriginPro lifecycle adapter

**Files:**
- Create: `origin_mcp/adapters/originpro.py`
- Create: `tests/integration/test_origin_lifecycle.py`

**Interfaces:**
- Consumes: `OriginAdapter` protocol.
- Produces: `OriginProAdapter` implementing independent start, status, save, list, and close operations.

- [ ] **Step 1: Write the opt-in integration test**

```python
import os
import pytest
from origin_mcp.adapters.originpro import OriginProAdapter

pytestmark = pytest.mark.origin


@pytest.mark.skipif(os.getenv("ORIGIN_MCP_RUN_INTEGRATION") != "1", reason="set ORIGIN_MCP_RUN_INTEGRATION=1")
def test_starts_visible_independent_origin_and_closes() -> None:
    adapter = OriginProAdapter()
    started = adapter.start(visible=True)
    assert started.version
    assert adapter.status().alive is True
    adapter.close(discard=True)
```

- [ ] **Step 2: Verify RED with integration enabled**

Run: `$env:ORIGIN_MCP_RUN_INTEGRATION='1'; & 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v`

Expected: FAIL because `OriginProAdapter` is missing.

- [ ] **Step 3: Implement lifecycle calls**

Import `originpro as op` only inside this module. `start()` calls `op.set_show(visible)`, reads `$(@V)` through `op.get_lt_str`, and returns version metadata. `status()` probes Origin through `op.get_lt_str('%H')` and reports dead on COM exceptions. `save()` calls `op.save(str(path))`; `close(discard=True)` calls `op.exit()` and clears local state. Do not call `op.attach()` in Phase 1.

- [ ] **Step 4: Verify GREEN and unit regression**

Run the enabled integration command again, then `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit -v`.

Expected: integration PASS and all unit tests PASS.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/adapters/originpro.py tests/integration/test_origin_lifecycle.py
git commit -m "feat: control independent Origin lifecycle"
```

### Task 7: FastMCP server and session tools

**Files:**
- Create: `origin_mcp/server.py`
- Create: `origin_mcp/app.py`
- Create: `tests/mcp/test_session_tools.py`

**Interfaces:**
- Produces MCP tools: `origin_start_session`, `origin_get_status`, `origin_close_session`, and `origin_list_objects`; produces `create_app(settings, adapter) -> FastMCP` and `main() -> None`.

- [ ] **Step 1: Write failing in-memory MCP tests**

```python
import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.app import create_app


@pytest.mark.asyncio
async def test_session_tools_return_structured_envelopes(settings) -> None:
    app = create_app(settings, FakeOriginAdapter())
    async with create_connected_server_and_client_session(app, raise_exceptions=True) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert {"origin_start_session", "origin_get_status", "origin_close_session", "origin_list_objects"} <= names
        result = await client.call_tool("origin_start_session", {"visible": True})
        assert result.structuredContent["ok"] is True
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/mcp/test_session_tools.py -v`

Expected: FAIL because the MCP app is missing.

- [ ] **Step 3: Implement the application factory and stdio entry point**

Create `FastMCP("Origin MCP", json_response=True)`. Register four typed async tools that delegate to `SessionManager`, catch only `OriginMCPError`, and return `ToolEnvelope.model_dump(mode="json")`. `main()` loads `ORIGIN_MCP_CONFIG` or `origin-mcp.toml`, constructs `OriginProAdapter`, then calls `mcp.run(transport="stdio")`. Never write logs to stdout; stdio protocol output must remain clean.

- [ ] **Step 4: Verify GREEN and stdio startup**

Run: `pytest tests/mcp/test_session_tools.py -v`.

Run: `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m origin_mcp.server` through an MCP client subprocess test and assert `initialize` plus `tools/list` succeeds.

Expected: tests PASS and the tool list contains exactly the four foundation tools.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/server.py origin_mcp/app.py tests/mcp/test_session_tools.py
git commit -m "feat: expose Origin session MCP tools"
```

### Task 8: Paired foundation documentation and verification

**Files:**
- Create: `README-en.md`
- Create: `README-zh.md`
- Create: `docs/install-en.md`
- Create: `docs/install-zh.md`
- Create: `tests/unit/test_bilingual_docs.py`

**Interfaces:**
- Produces: repeatable Anaconda creation, configuration, stdio launch, and integration-test instructions in both languages.

- [ ] **Step 1: Write the failing paired-doc test**

```python
from pathlib import Path


def test_user_docs_exist_in_language_pairs() -> None:
    for base in (Path("README"), Path("docs/install")):
        assert base.with_name(base.name + "-en.md").exists()
        assert base.with_name(base.name + "-zh.md").exists()
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_bilingual_docs.py -v`

Expected: FAIL because paired docs do not exist.

- [ ] **Step 3: Write both language versions**

Both versions must include: the fixed Anaconda root `E:\Anaconda`; the interactive activation command `%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda`; absolute-path automation commands using `E:\Anaconda\Scripts\conda.exe`; the example TOML copy command; the four available tools; and `ORIGIN_MCP_RUN_INTEGRATION=1`.

- [ ] **Step 4: Run complete foundation verification**

Run: `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v`.

Run: `$env:ORIGIN_MCP_RUN_INTEGRATION='1'; & 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v`.

Expected: all foundation tests PASS; Origin starts visibly and closes explicitly.

- [ ] **Step 5: Commit**

```powershell
git add README-en.md README-zh.md docs/install-en.md docs/install-zh.md tests/unit/test_bilingual_docs.py
git commit -m "docs: add bilingual Origin MCP foundation guide"
```
