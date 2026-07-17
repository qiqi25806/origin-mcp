# Origin MCP 第一阶段公开发布实施计划

> **面向智能代理执行者：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans`，逐项实施本计划。步骤使用复选框（`- [ ]`）跟踪。

**目标：** 为第一阶段补齐 Conda/pip 安装、MIT 许可证、中英文社区文档、Windows CI 和清晰的 Origin 启动诊断，并保留完整历史发布到 `qiqi25806/origin-mcp`。

**架构：** MCP 架构保持不变，只添加发布外围文件；用测试约束依赖和文档，仅改进现有适配器启动错误，最后直接发布验证后的 `main`。

**技术栈：** Python 3.11、setuptools/PEP 517、MCP 1.28.1、originpro 1.1.15、pytest、PowerShell、GitHub Actions、GitHub CLI。

## 全局约束

- 目标为 Windows、合法授权的 64 位 OriginPro 和 64 位 Python 3.11。
- Conda 自动化使用 `E:\Anaconda\Scripts\conda.exe` 与 `origin-mcp` 环境。
- 保留 `main` 和完整历史，禁止强制推送。
- 不暂存或修改无关的未跟踪力异常标注文件。
- 面向用户的文档必须在同一次提交中维护成对的 `-en.md` 与 `-zh.md`。
- 不安装或激活 Origin，不读取、修改或绕过许可证。
- 托管 CI 运行伪适配器单元/MCP 测试；真实 Origin 集成测试只在本地显式启用。

---

### 任务 1：pip 清单与依赖漂移契约

**文件：**
- 新建：`requirements.txt`、`requirements-dev.txt`
- 修改：`tests/unit/test_environment_contract.py`

**接口：**
- 输入：`pyproject.toml` 项目依赖与 `environment.yml`。
- 输出：运行/开发 pip 清单及直接运行依赖相等契约。

- [ ] **步骤 1：编写失败测试**

加入 `tomllib`、忽略空行/注释的读取函数，并断言以下集合与 `pyproject.toml`、`requirements.txt` 精确相等，且每项都存在于 `environment.yml`：

```python
{
    "mcp[cli]==1.28.1", "originpro==1.1.15", "pandas>=2.2,<3",
    "openpyxl>=3.1,<4", "pydantic>=2.8,<3",
}
```

断言开发清单精确包含 `-r requirements.txt`、`pytest>=8,<9`、`pytest-asyncio>=0.23,<1`、`build>=1.2,<2`、`twine>=5,<7`。

- [ ] **步骤 2：确认 RED**

运行 `& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/unit/test_environment_contract.py -v`；预期因两个清单不存在而失败。

- [ ] **步骤 3：添加最小清单**

运行清单只含五项运行依赖；开发清单只含步骤 1 指定的五行。

- [ ] **步骤 4：确认 GREEN 并提交**

重跑步骤 2，要求全部通过；只提交三个文件，消息为 `build: add pip installation manifests`。

### 任务 2：Origin 启动失败指引

**文件：**
- 修改：`tests/unit/test_originpro_adapter.py`
- 修改：`tests/mcp/test_session_tools.py`
- 修改：`origin_mcp/adapters/originpro.py:148-175`

**接口：**
- 输入：`OriginProAdapter.start(visible: bool) -> AdapterSession`。
- 输出：错误码仍为 `ORIGIN_ERROR`，消息提供操作指引；无会话操作仍为 `SESSION_UNAVAILABLE`。

- [ ] **步骤 1：编写失败的单元/MCP 测试**

假的 `set_show` 抛出 `pywintypes.com_error`，断言 `ORIGIN_ERROR` 且消息包含 `installed`、`licensed`、`first-run`、`64-bit`。MCP 启动失败适配器验证相同结构化信封；保留无会话的 `SESSION_UNAVAILABLE` 断言。

- [ ] **步骤 2：确认 RED**

用 `-k startup_failure_guidance` 运行聚焦测试；预期消息断言失败。

- [ ] **步骤 3：实现最小消息**

两条启动清理路径附加以下文本，不检测许可证：

```python
guidance = (
    " Verify that compatible 64-bit OriginPro is installed and licensed, "
    "that first-run setup has completed, and that Python and Origin bitness match."
)
```

- [ ] **步骤 4：确认 GREEN 与回归**

重跑聚焦测试，再运行 `pytest tests/unit/test_originpro_adapter.py tests/unit/test_sessions.py tests/mcp/test_session_tools.py -q`；均须退出 0。

- [ ] **步骤 5：提交**

只提交三个文件，消息为 `fix: clarify Origin startup failures`。

### 任务 3：MIT 许可证与中英文社区/安装文档

**文件：**
- 新建：`LICENSE`、`CONTRIBUTING-en.md`、`CONTRIBUTING-zh.md`
- 修改：`README-en.md`、`README-zh.md`
- 修改：`docs/install-en.md`、`docs/install-zh.md`
- 修改：`tests/unit/test_bilingual_docs.py`

**接口：**
- 输入：任务 1–2 的安装和错误契约。
- 输出：成对的公开安装/贡献说明及自动化前置条件契约。

- [ ] **步骤 1：编写失败文档测试**

把贡献指南加入 `USER_DOCS` 并要求成对存在。要求中英文对应表达：合法授权 Origin、首次手动启动、Python 3.11 pip 备用路径、`requirements.txt`、`SESSION_UNAVAILABLE`、`ORIGIN_ERROR`、不读取或绕过授权。许可证必须包含 `MIT License`、`Copyright (c) 2026 qiqi25806` 和标准授权/免责声明。

- [ ] **步骤 2：确认 RED**

运行 `pytest tests/unit/test_bilingual_docs.py -v`；预期因缺少文件和相关说明失败。

- [ ] **步骤 3：创建许可证与贡献指南**

使用未改写 MIT 正文。两份贡献指南以相同顺序说明第一阶段边界、Origin 前置条件/不绕过策略、固定 Conda、Python 3.11 venv/pip、伪适配器测试、本地真实 Origin 测试、分支/提交和双语文档规则。

- [ ] **步骤 4：更新 README 与安装指南**

加入检查清单：安装并激活 64 位 OriginPro、首次手动启动、完成许可证/用户文件目录提示、确认可打开；说明不存储或读取密钥。加入：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

说明启动失败使用 `ORIGIN_ERROR`，无可用自有会话使用 `SESSION_UNAVAILABLE`。

- [ ] **步骤 5：验证并提交**

重跑文档测试，要求全部通过；只提交列出文件，消息为 `docs: add public contribution and license guidance`。

### 任务 4：Windows CI 与发布徽章

**文件：**
- 新建：`.github/workflows/ci.yml`
- 修改：`tests/unit/test_environment_contract.py`
- 修改：`README-en.md`、`README-zh.md`

**接口：**
- 输入：开发依赖、测试路径和 PEP 517 元数据。
- 输出：最小权限 Windows CI 与等价公开徽章。

- [ ] **步骤 1：编写失败 CI 契约测试**

要求工作流包含 `windows-latest`、Python `3.11`、`permissions:`、`contents: read`、`requirements-dev.txt`、`pytest tests/unit tests/mcp`、`python -m build`、`python -m twine check`，且不含 `ORIGIN_MCP_RUN_INTEGRATION`。

- [ ] **步骤 2：确认 RED**

运行环境契约测试；预期因工作流不存在失败。

- [ ] **步骤 3：创建工作流**

响应 push/PR，使用 `permissions: contents: read`、`windows-latest`、`actions/checkout@v4`、`actions/setup-python@v5`、Python 3.11/pip 缓存；依次安装开发依赖和当前包、运行单元/MCP 测试、`python -m build`、`python -m twine check dist/*`。

- [ ] **步骤 4：添加相同徽章**

两份 README 标题下加入 CI、MIT、Python 3.11、版本 0.1.0；CI 地址为 `https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml/badge.svg`。

- [ ] **步骤 5：验证并提交**

运行环境契约与双语文档测试；只提交列出文件，消息为 `ci: verify Windows package release`。

### 任务 5：最新验证与公开发布

**文件：**
- 只验证，不创建新的受跟踪发布文件。

**接口：**
- 输入：`main` 上所有前序提交。
- 输出：远端 `main` 等于本地 HEAD 的公开仓库 `https://github.com/qiqi25806/origin-mcp`。

- [ ] **步骤 1：确认前提**

运行固定 Conda 版本、`gh --version`、`gh auth status`、`git status -sb`、`git remote -v`。当前未安装 GitHub CLI；本任务前须安装官方 CLI 并以 `qiqi25806` 登录。确认仓库名未占用，无关文件未暂存。

- [ ] **步骤 2：完整伪适配器测试**

通过固定 Conda 运行 `pytest tests/unit tests/mcp -q`，要求零失败。

- [ ] **步骤 3：构建与验证**

确认解析后的 `dist`、`build` 位于仓库内后只清理它们。运行 `python -m build`、`python -m twine check dist/*`，要求一个 wheel、一个源码包且均为 `PASSED`。

- [ ] **步骤 4：验证安装产物**

临时 Python 3.11 venv 安装 wheel，断言版本 `0.1.0`、成功导入 `origin_mcp`、控制台脚本存在，不启动阻塞的 stdio。

- [ ] **步骤 5：真实 Origin 测试**

设置 `ORIGIN_MCP_RUN_INTEGRATION=1`，通过固定 Conda 运行 `pytest tests/integration -v -s`，随后移除变量；要求全部测试及自有实例清理通过。

- [ ] **步骤 6：创建并推送**

```powershell
gh repo create qiqi25806/origin-mcp --public --source . --remote origin --push
```

不预初始化远端文件，不强制推送。

- [ ] **步骤 7：验证远端**

比较 `git ls-remote --heads origin main` 与 `git rev-parse HEAD`；通过 `gh repo view` 确认 `PUBLIC`、默认 `main`、URL 正确，报告链接与最新测试/构建证据。
