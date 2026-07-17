# 安装与运行 Origin MCP

本指南说明如何安装基础服务、配置安全边界、通过 stdio 启动、验证真实 Origin 生命周期，以及显式关闭会话。对应英文指南为 [install-en.md](install-en.md)。面向用户的文档在同一次提交中以英文和中文成对维护。

## 1. 前置条件

使用 Windows、独立安装的兼容且已合法授权的 64 位 OriginPro，以及本仓库固定的 Anaconda 安装目录 `E:\Anaconda`。专用环境名为 `origin-mcp`。本基础版将稳定 MCP v1 固定为 `mcp[cli]==1.28.1`，并排除 MCP v2 预发布版本。

启动桥接器前，请完成以下预检清单：

1. 至少手动启动 OriginPro 一次。
2. 完成许可证或网络许可证提示以及用户文件文件夹（User Files Folder）提示。
3. 确认将运行桥接器的 Windows 用户能够正常打开 OriginPro。
4. 使用 64 位 Python 3.11，确保 Python 与 OriginPro 位数兼容。

Python 依赖不能替代 OriginPro 或其许可证。本桥接器不会存储产品密钥或账户凭据，也不会检查、修改、模拟或绕过 Origin 许可证状态。Origin 启动自动化失败返回 `ORIGIN_ERROR`；没有可用的自有会话时，操作返回 `SESSION_UNAVAILABLE`。

交互式激活命令必须原样使用：

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

自动化必须直接调用 `E:\Anaconda\Scripts\conda.exe`，而不能依赖激活状态或 `PATH`。在诊断 Conda 缺失前，先验证固定可执行文件：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
```

## 2. 创建或更新环境

在仓库根目录打开 PowerShell。新建环境时运行：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
```

如果 `origin-mcp` 已存在，改为更新：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
```

安装当前检出，使 `pytest.exe` 入口和 MCP 客户端都能导入它：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

Conda 仍是推荐的配置方式。

## 3. Python 3.11 pip 备用方案

如果固定 Conda 工作流程不适用，请使用 Windows 64 位 Python 3.11 和 `requirements.txt` 中的运行时依赖：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

此备用方案只安装 Python 依赖。它不会安装 OriginPro，也不会提供 Origin 许可证。

## 4. 复制并编辑 TOML 配置

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_workspace\origin_templates
```

编辑 `origin-mcp.toml`。基础版读取以下内容：

```toml
[origin]
visible = true
operation_timeout_seconds = 120

[files]
allowed_roots = ["origin_workspace"]
overwrite_by_default = false

[templates]
directory = "origin_workspace/origin_templates"
```

两个路径都相对于配置文件所在目录解析。创建命令会在服务加载配置前建立 `origin_workspace` 及其子目录 `origin_workspace/origin_templates`。这个收窄后的默认值只公开该工作目录，不公开仓库根目录或 `.git`。如果有意迁移工作目录，仍须把模板目录置于某个允许根目录内，并在启动前创建它。

安全规则采用默认拒绝：至少需要一个允许根目录；规范化路径位于所有允许目录之外时返回 `PATH_NOT_ALLOWED`；当 `overwrite_by_default = false` 时，已有输出目标返回 `FILE_EXISTS`。基础版 `origin_close_session` 的模式没有逐次请求覆盖选项，因此请保存到新文件名，或有意识地修改配置默认值。`allowed_roots` 应尽可能收窄，绝不能借此授权访问无关的敏感数据。

## 5. 通过 stdio 启动

```powershell
$env:ORIGIN_MCP_CONFIG = (Resolve-Path .\origin-mcp.toml).Path
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp python -m origin_mcp.server
```

传输方式为 stdio。通过 `conda run` 运行时，`--no-capture-output` 是必要的操作参数，因为捕获输出可能缓冲初始化和后续 MCP 消息。不得把普通日志写入 stdout。

MCP 客户端应使用：

- 命令：`E:\Anaconda\Scripts\conda.exe`
- 参数：`run`、`--no-capture-output`、`-n`、`origin-mcp`、`python`、`-m`、`origin_mcp.server`
- 工作目录：仓库根目录
- 环境变量：`ORIGIN_MCP_CONFIG` 指向 `origin-mcp.toml` 的绝对路径

## 6. 只使用四个基础版工具

- `origin_start_session` 启动一个全新、独立、由服务拥有的 Origin 进程。它从不执行附加，也不会接管已有交互式实例。在所拥有实例显式关闭或清理完成前，同一服务不能再次启动会话。
- `origin_get_status` 探测所拥有进程，并返回版本、可见性、项目路径、未保存状态、所有权和对象计数。
- `origin_list_objects` 返回当前会话范围内注册的对象，可按 `book`、`sheet`、`graph`、`layer`、`plot` 或 `report` 过滤。会话结束后，其 ID 立即失效。
- `origin_close_session` 执行调用者显式选择的关闭动作。

三种关闭行为有意区分：

- `action=save`：必须给出 `save_path`；路径通过 `allowed_roots` 与覆盖策略验证，保存成功后才执行非丢弃关闭。
- `action=discard`：不保存并关闭所拥有实例；测试或清理会话必须显式选择它。
- `action=cancel`：绝不关闭。干净会话保持打开；脏会话返回 `SESSION_DIRTY`，要求调用者改选保存或丢弃。

终止客户端前始终显式执行关闭。如果启动或操作超时，不要假定 Origin 已被终止：串行工作线程可能稍后完成，在所有权协调完成前，服务可能只允许丢弃清理。

## 7. 运行自动化与真实 Origin 验证

运行单元测试和 MCP 测试：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
```

真实 Origin 生命周期测试需要显式启用。只在允许启动可见 Origin 的机器上运行：

```powershell
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v
```

集成测试创建一个可见的独立 Origin 实例并进行探测，随后在 `finally` 中显式执行 `adapter.close(discard=True)`。命令结束后，应确认没有残留 Origin 进程，也没有来自 `E:\Anaconda\envs\origin-mcp` 的 Python 进程。

## 8. 故障排查

1. 运行 `& 'E:\Anaconda\Scripts\conda.exe' --version`。在完成这个精确的绝对路径检查前，不得报告 Conda 不可用。
2. 如果 `pytest.exe` 无法导入 `origin_mcp`，请在仓库根目录重新运行 `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .`。
3. 如果 stdio 初始化挂起，请确认客户端参数包含 `--no-capture-output`、工作目录正确，并且 stdout 只包含 MCP 消息。
4. 如果配置失败，请检查绝对 `ORIGIN_MCP_CONFIG` 值，确认 TOML 有效，创建模板目录，并将其置于 `allowed_roots` 内。
5. 如果保存返回 `FILE_EXISTS`，请选择新目标。不要为了绕过意外冲突而削弱覆盖策略。
6. 第一阶段不能附加到先前服务进程的会话，也不能恢复其所有权。如果服务/stdio 进程已经退出但它的 Origin 实例仍在，请识别并手动关闭仅由本桥接器启动的独立实例；绝不能关闭无关的交互式 Origin 工作。手动关闭而不保存会丢弃未保存更改，因此需要保留的内容应先在该独立 Origin 界面中保存。
