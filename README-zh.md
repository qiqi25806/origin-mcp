# Origin MCP 基础版

Origin MCP 是一个在 Windows 上通过 stdio 运行的 MCP 服务，用于控制一个独立的 OriginPro 会话。基础版有意只公开四个会话工具；它不会附加到用户已经打开的 Origin 实例，也不提供任意 Python 或 LabTalk 执行入口。

完整安装步骤与故障排查见 [docs/install-zh.md](docs/install-zh.md)。

## 环境要求

- Windows 和兼容的 64 位 OriginPro。
- 固定 Anaconda 根目录为 `E:\Anaconda`，环境名为 `origin-mcp`。
- 基础版将稳定 MCP v1 固定为 `mcp[cli]==1.28.1`，并排除 MCP v2 预发布版本。
- 如需打开交互式 Anaconda 命令提示符，请原样使用：

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

自动化不得依赖激活状态或 `PATH`，必须通过绝对路径调用 `E:\Anaconda\Scripts\conda.exe`。在报告 Conda 不可用前，先运行：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
```

## 安装与配置

在仓库根目录创建环境；若环境已存在则更新；随后安装当前检出：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

前两条环境命令只运行其中一条。复制示例配置，并根据当前检出位置编辑其中的路径：

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_workspace\origin_templates
```

示例包含 `[origin]`、`[files]` 和 `[templates]` 三部分。其收窄后的默认值为 `allowed_roots = ["origin_workspace"]` 和 `directory = "origin_workspace/origin_templates"`。相对路径从配置文件所在目录解析。上面的命令会同时创建工作目录及其模板目录；仓库根目录和 `.git` 仍在允许的文件系统边界之外。

## 启动 stdio 服务

```powershell
$env:ORIGIN_MCP_CONFIG = (Resolve-Path .\origin-mcp.toml).Path
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp python -m origin_mcp.server
```

通过 `conda run` 启动 stdio 服务时必须使用 `--no-capture-output`；否则 Conda 可能缓冲 MCP 协议流。服务只把 stdout 用于 MCP 通信。MCP 客户端应配置相同的绝对可执行文件、参数、工作目录和 `ORIGIN_MCP_CONFIG` 环境变量。

## 基础版工具

- `origin_start_session`：启动一个由服务拥有的新 Origin 进程。`visible` 可覆盖本次启动的可见性配置。它不会附加已有 Origin；在所拥有会话关闭或清理前，也拒绝再次启动。
- `origin_get_status`：返回存活状态、Origin 版本、可见性、项目路径、未保存状态、所有权以及已注册对象数量。
- `origin_list_objects`：列出当前会话注册的对象，可按 `book`、`sheet`、`graph`、`layer`、`plot` 或 `report` 过滤。基础版还没有导入或绘图工具，因此列表通常为空。
- `origin_close_session`：必须选择 `action=save`、`action=discard` 或 `action=cancel`。保存要求 `save_path`，在验证、保存后关闭；丢弃不保存直接关闭；取消让干净会话保持打开，但未保存的脏会话会返回 `SESSION_DIRTY`。

每个服务进程拥有自己的独立会话，不会复用用户交互式 Origin 进程。对象 ID 只在创建它的会话中有效。停止 MCP 客户端前始终要显式关闭会话。

## 文件系统与覆盖安全

所有配置路径和请求路径都会被规范化，而且必须等于某个 `allowed_roots` 项或位于其下。允许目录之外的输入以 `PATH_NOT_ALLOWED` 拒绝。当 `overwrite_by_default = false` 时，已有输出以 `FILE_EXISTS` 拒绝。基础版关闭工具没有逐次调用的覆盖参数：请使用新保存路径；只有在明确授权更宽泛的默认行为后才修改配置。把敏感目录加入允许根目录不属于这些控制可代替的授权。

## 验证

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v
```

集成测试是显式启用项，因为它会启动一个可见、独立的真实 Origin 实例。测试的 `finally` 块会以丢弃语义显式关闭该实例。

## 故障排查

首先运行 `& 'E:\Anaconda\Scripts\conda.exe' --version`；在测试这个绝对路径之前，不得声称 Conda 缺失。如果导入失败，请使用上面的可编辑安装命令安装当前检出。如果 MCP 客户端初始化时挂起，请确认存在 `--no-capture-output`，并确认日志没有写入 stdout。如果配置加载失败，请检查 `ORIGIN_MCP_CONFIG`、每个 `allowed_roots` 路径和已经存在的模板目录。第一阶段不能附加到先前服务进程的会话，也不能恢复其所有权。如果服务/stdio 进程已经退出但它的 Origin 实例仍在，请识别并手动关闭仅由本桥接器启动的独立 Origin 实例；绝不能关闭无关的用户会话。不保存就关闭会丢弃未保存工作，因此如需保留内容，应先在该独立 Origin 界面中手动保存，再将其关闭。
