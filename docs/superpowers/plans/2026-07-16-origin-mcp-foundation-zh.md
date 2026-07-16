# Origin MCP 基础设施实施计划

> **面向智能体执行者：** 必须使用子技能 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans`，逐项执行本计划。所有步骤使用复选框跟踪。

**目标：** 构建经过测试、基于 Anaconda 的 stdio MCP 服务，能够安全启动、检查、列出对象并关闭一个独立 OriginPro 会话。

**架构：** FastMCP v1 工具通过类型化模型调用会话服务。会话服务把所有访问串行转交给适配器协议；生产适配器封装 `originpro`，单元测试使用内存伪适配器。路径安全与进程内对象 ID 分别由独立模块负责。

**技术栈：** 64 位 Python 3.11、Anaconda、`mcp[cli]==1.28.1`、`originpro==1.1.15`、Pydantic 2、pytest、pytest-asyncio、stdio MCP。

## 全局约束

- 集成测试要求 Windows 和本地 64 位 OriginPro 2026。
- 使用名为 `origin-mcp` 的专用 Anaconda 环境，不安装到 Codex 内置运行时。
- 每个 MCP 进程最多控制一个独立 Origin 会话，所有适配器调用串行执行。
- 文件访问受 `allowed_roots` 限制；除非明确指定，否则不覆盖已有文件。
- 不暴露任意 LabTalk 或 Python 执行。
- 面向用户的文档必须在同一次提交中维护 `-en.md` 与 `-zh.md` 成对版本。
- 固定使用稳定 MCP v1，不使用 MCP v2 预发布版。

---

### 任务 1：可复现 Anaconda 环境与 Python 包骨架

**文件：**
- 新建：`environment.yml`
- 新建：`pyproject.toml`
- 新建：`origin_mcp/__init__.py`
- 新建：`tests/unit/test_environment_contract.py`

**接口：**
- 产出：可导入包 `origin_mcp`；后续使用控制台入口 `origin-mcp = origin_mcp.server:main`。

- [ ] **步骤 1：先写失败的环境契约测试**

```python
from pathlib import Path


def test_environment_pins_supported_runtime() -> None:
    text = Path("environment.yml").read_text(encoding="utf-8")
    assert "name: origin-mcp" in text
    assert "python=3.11" in text
    assert "mcp[cli]==1.28.1" in text
    assert "originpro==1.1.15" in text
```

- [ ] **步骤 2：运行测试并确认 RED**

运行：`pytest tests/unit/test_environment_contract.py -v`

预期：由于 `environment.yml` 不存在而失败。

- [ ] **步骤 3：添加环境和包元数据**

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

`pyproject.toml` 使用 `setuptools.build_meta`，项目名和控制台入口均为 `origin-mcp`，Python 约束为 `>=3.11,<3.12`，依赖与环境文件一致，并注册 pytest 的 `origin` 标记。`origin_mcp.__version__ = "0.1.0"`。

- [ ] **步骤 4：确认 GREEN 并创建环境**

运行：`pytest tests/unit/test_environment_contract.py -v`

预期：PASS。

运行：`& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml`；已有环境时运行 `& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune`。

预期：`& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -c "import mcp, originpro, origin_mcp"` 返回 0。

- [ ] **步骤 5：提交**

```powershell
git add environment.yml pyproject.toml origin_mcp/__init__.py tests/unit/test_environment_contract.py
git commit -m "build: add Origin MCP conda environment"
```

### 任务 2：稳定的结果、错误和请求模型

**文件：** 新建 `origin_mcp/models.py`、`origin_mcp/errors.py`、`tests/unit/test_models.py`。

**接口：** `ErrorCode`、`OriginMCPError`、`ToolEnvelope[T]`、`CloseAction`、`ObjectType`、`SessionInfo`、`ObjectInfo`。

- [ ] **步骤 1：先写失败测试**

```python
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ToolEnvelope


def test_error_serializes_stable_code_and_chinese_message() -> None:
    error = OriginMCPError(ErrorCode.SESSION_UNAVAILABLE, "Origin 会话不可用")
    assert error.to_envelope()["error"]["code"] == "SESSION_UNAVAILABLE"


def test_success_envelope_has_required_keys() -> None:
    body = ToolEnvelope.success({"session_id": "session-001"}).model_dump()
    assert body["ok"] is True and body["warnings"] == [] and body["error"] is None
```

- [ ] **步骤 2：运行 `pytest tests/unit/test_models.py -v`，确认模块缺失导致 RED。**

- [ ] **步骤 3：实现模型。** `ErrorCode` 必须包含规格中的九个稳定错误码；`ToolEnvelope` 必须包含 `ok`、`data`、`warnings`、`origin_messages`、`error` 及成功/失败构造器；`CloseAction` 为 `save/discard/cancel`；`ObjectType` 为 `book/sheet/graph/layer/plot/report`。

- [ ] **步骤 4：再次运行测试，预期 2 个测试通过。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/models.py origin_mcp/errors.py tests/unit/test_models.py
git commit -m "feat: add stable Origin MCP result models"
```

### 任务 3：配置和允许目录限制

**文件：** 新建 `origin_mcp/config.py`、`origin_mcp/security.py`、`origin-mcp.example.toml`、`tests/unit/test_security.py`。

**接口：** `Settings.load(path: Path) -> Settings`、`PathPolicy.require_input(path) -> Path`、`PathPolicy.require_output(path, overwrite=False) -> Path`。

- [ ] **步骤 1：写失败测试。** 覆盖允许目录之外输入返回 `PATH_NOT_ALLOWED`、已有输出在未显式覆盖时返回 `FILE_EXISTS`、`overwrite=True` 只允许精确目标。

- [ ] **步骤 2：运行 `pytest tests/unit/test_security.py -v`，确认 RED。**

- [ ] **步骤 3：实现。** 候选路径和允许根目录均使用 `Path.resolve(strict=False)`；仅接受 `candidate == root or root in candidate.parents`；输入必须存在；输出遵循有效覆盖标志。使用 `tomllib` 加载配置，并写入规格已批准的示例 TOML。

- [ ] **步骤 4：再次运行测试，预期全部通过。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/config.py origin_mcp/security.py origin-mcp.example.toml tests/unit/test_security.py
git commit -m "feat: enforce Origin MCP file boundaries"
```

### 任务 4：进程内对象注册表

**文件：** 新建 `origin_mcp/registry.py`、`tests/unit/test_registry.py`。

**接口：** `register(session_id, object_type, origin_name, parent_id=None)`、`get(object_id, expected_type=None)`、`invalidate_session(session_id)`、`list(session_id, object_type=None)`。

- [ ] **步骤 1：写失败测试。** 首个工作簿为 `book-001`；会话失效后旧 ID 查询返回 `OBJECT_NOT_FOUND`；新会话同名对象为 `book-002`，不得复用旧 ID。

- [ ] **步骤 2：运行 `pytest tests/unit/test_registry.py -v`，确认 RED。**

- [ ] **步骤 3：按对象类型实现单调递增计数器、父链接、类型检查与会话失效；计数器永不回退。**

- [ ] **步骤 4：再次运行测试，预期 PASS。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/registry.py tests/unit/test_registry.py
git commit -m "feat: add stable Origin object registry"
```

### 任务 5：适配器协议、伪适配器和串行会话管理器

**文件：** 新建 `origin_mcp/adapters/__init__.py`、`base.py`、`fake.py`、`origin_mcp/sessions.py`、`tests/unit/test_sessions.py`。

**接口：** 适配器提供 `start/status/list_objects/save/close`；会话管理器提供异步 `start/status/close/run`。

- [ ] **步骤 1：写失败测试。** 验证脏会话的 `cancel` 返回 `SESSION_DIRTY`，并发执行两个伪操作时 `max_concurrent_operations == 1`。

- [ ] **步骤 2：运行 `pytest tests/unit/test_sessions.py -v`，确认 RED。**

- [ ] **步骤 3：实现 `Protocol` 和内存状态机。** `SessionManager` 拥有 `asyncio.Lock`；`run()` 用 `asyncio.to_thread` 和 `asyncio.timeout`，超时映射到 `OPERATION_TIMEOUT`；适配器报告进程死亡时使注册表失效。`save` 必须先验证路径再保存关闭，`discard` 不保存，`cancel` 不关闭。

- [ ] **步骤 4：再次运行测试，预期 2 个测试通过。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/adapters origin_mcp/sessions.py tests/unit/test_sessions.py
git commit -m "feat: manage one serialized Origin session"
```

### 任务 6：OriginPro 生命周期适配器

**文件：** 新建 `origin_mcp/adapters/originpro.py`、`tests/integration/test_origin_lifecycle.py`。

**接口：** `OriginProAdapter` 实现独立启动、状态、保存、列出对象和关闭。

- [ ] **步骤 1：写由 `ORIGIN_MCP_RUN_INTEGRATION=1` 控制的失败集成测试。** 测试启动可见 Origin、读取版本、确认存活、明确丢弃并关闭。

- [ ] **步骤 2：启用集成测试运行，确认因适配器缺失而 RED。**

- [ ] **步骤 3：仅在该模块导入 `originpro as op`。** `start()` 调用 `op.set_show(visible)`；通过 LabTalk 版本变量读取版本；`status()` 用只读探针判断 COM 存活；`save()` 调用 `op.save`；`close(discard=True)` 调用 `op.exit()`。第一阶段不得调用 `op.attach()`。

- [ ] **步骤 4：重跑集成测试和全部单元测试，预期通过。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/adapters/originpro.py tests/integration/test_origin_lifecycle.py
git commit -m "feat: control independent Origin lifecycle"
```

### 任务 7：FastMCP 服务与会话工具

**文件：** 新建 `origin_mcp/server.py`、`origin_mcp/app.py`、`tests/mcp/test_session_tools.py`。

**接口：** MCP 工具 `origin_start_session`、`origin_get_status`、`origin_close_session`、`origin_list_objects`；`create_app(settings, adapter) -> FastMCP`；`main() -> None`。

- [ ] **步骤 1：使用 MCP SDK v1.28.1 的内存客户端先写失败测试。** 检查四个工具名，并调用启动工具，断言结构化响应 `ok is True`。

- [ ] **步骤 2：运行 `pytest tests/mcp/test_session_tools.py -v`，确认 RED。**

- [ ] **步骤 3：创建 `FastMCP("Origin MCP", json_response=True)`。** 四个异步工具委托给 `SessionManager`，只捕获 `OriginMCPError`，统一返回 `ToolEnvelope.model_dump(mode="json")`。`main()` 从 `ORIGIN_MCP_CONFIG` 或 `origin-mcp.toml` 加载配置，构造生产适配器，并以 `stdio` 运行。日志不得写到 stdout。

- [ ] **步骤 4：运行内存 MCP 测试及 stdio 子进程初始化测试，预期工具列表准确。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/server.py origin_mcp/app.py tests/mcp/test_session_tools.py
git commit -m "feat: expose Origin session MCP tools"
```

### 任务 8：双语基础文档与验证

**文件：** 新建 `README-en.md`、`README-zh.md`、`docs/install-en.md`、`docs/install-zh.md`、`tests/unit/test_bilingual_docs.py`。

- [ ] **步骤 1：先写失败测试，断言 README 和安装文档均存在 `-en/-zh` 配对文件。**

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：同时编写中英文版本。** 必须包含固定 Anaconda 根目录 `E:\Anaconda`、交互式激活命令 `%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda`、使用 `E:\Anaconda\Scripts\conda.exe` 绝对路径的自动化命令、示例配置复制方式、四个工具和集成测试开关。

- [ ] **步骤 4：运行完整基础验证。**

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v
```

预期：全部基础测试通过，Origin 可见启动并明确关闭。

- [ ] **步骤 5：提交。**

```powershell
git add README-en.md README-zh.md docs/install-en.md docs/install-zh.md tests/unit/test_bilingual_docs.py
git commit -m "docs: add bilingual Origin MCP foundation guide"
```
