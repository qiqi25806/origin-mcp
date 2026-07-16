# 安装与运行 Origin MCP

本指南说明如何安装基础服务、配置安全边界、通过 stdio 启动、验证真实 Origin 生命周期，以及显式关闭会话。对应英文指南为 [install-en.md](install-en.md)。

## 1. 前置条件

使用 Windows、兼容的 64 位 OriginPro，以及本仓库固定的 Anaconda 安装目录 `E:\Anaconda`。专用环境名为 `origin-mcp`。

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

## 3. 复制并编辑 TOML 配置

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_templates
```

编辑 `origin-mcp.toml`。基础版读取以下内容：

```toml
[origin]
visible = true
operation_timeout_seconds = 120

[files]
allowed_roots = [
  "D:/PhD/codex-project/balance-forece_person-reader"
]
overwrite_by_default = false

[templates]
directory = "D:/PhD/codex-project/balance-forece_person-reader/origin_templates"
```

如果检出位置不同，请替换示例路径。模板目录必须已经存在，并且等于某个 `allowed_roots` 项或位于其下。相对路径按配置文件所在目录解析。

安全规则采用默认拒绝：至少需要一个允许根目录；规范化路径位于所有允许目录之外时返回 `PATH_NOT_ALLOWED`；当 `overwrite_by_default = false` 时，已有输出目标返回 `FILE_EXISTS`。基础版 `origin_close_session` 的模式没有逐次请求覆盖选项，因此请保存到新文件名，或有意识地修改配置默认值。`allowed_roots` 应尽可能收窄，绝不能借此授权访问无关的敏感数据。

## 4. 通过 stdio 启动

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

## 5. 只使用四个基础版工具

- `origin_start_session` 启动一个全新、独立、由服务拥有的 Origin 进程。它从不执行附加，也不会接管已有交互式实例。在所拥有实例显式关闭或清理完成前，同一服务不能再次启动会话。
- `origin_get_status` 探测所拥有进程，并返回版本、可见性、项目路径、未保存状态、所有权和对象计数。
- `origin_list_objects` 返回当前会话范围内注册的对象，可按 `book`、`sheet`、`graph`、`layer`、`plot` 或 `report` 过滤。会话结束后，其 ID 立即失效。
- `origin_close_session` 执行调用者显式选择的关闭动作。

三种关闭行为有意区分：

- `action=save`：必须给出 `save_path`；路径通过 `allowed_roots` 与覆盖策略验证，保存成功后才执行非丢弃关闭。
- `action=discard`：不保存并关闭所拥有实例；测试或清理会话必须显式选择它。
- `action=cancel`：绝不关闭。干净会话保持打开；脏会话返回 `SESSION_DIRTY`，要求调用者改选保存或丢弃。

终止客户端前始终显式执行关闭。如果启动或操作超时，不要假定 Origin 已被终止：串行工作线程可能稍后完成，在所有权协调完成前，服务可能只允许丢弃清理。

## 6. 运行自动化与真实 Origin 验证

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

## 7. 故障排查

1. 运行 `& 'E:\Anaconda\Scripts\conda.exe' --version`。在完成这个精确的绝对路径检查前，不得报告 Conda 不可用。
2. 如果 `pytest.exe` 无法导入 `origin_mcp`，请在仓库根目录重新运行 `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .`。
3. 如果 stdio 初始化挂起，请确认客户端参数包含 `--no-capture-output`、工作目录正确，并且 stdout 只包含 MCP 消息。
4. 如果配置失败，请检查绝对 `ORIGIN_MCP_CONFIG` 值，确认 TOML 有效，创建模板目录，并将其置于 `allowed_roots` 内。
5. 如果保存返回 `FILE_EXISTS`，请选择新目标。不要为了绕过意外冲突而削弱覆盖策略。
6. 如果客户端中断后 Origin 仍然可见，请识别本服务创建的独立实例。优先显式执行丢弃清理；不要关闭无关的交互式 Origin 工作。
