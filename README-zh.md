# Origin MCP 第一阶段
[![CI](https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE) [![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/) [![Version 0.1.0](https://img.shields.io/badge/version-0.1.0-blue.svg)](https://github.com/qiqi25806/origin-mcp/releases/tag/v0.1.0)

Origin MCP 是一个在 Windows 上通过 stdio 运行的 MCP 服务，用于控制一个独立的 OriginPro 会话。第一阶段支持安全数据导入、基本绘图与外观编辑、图形检查、Origin 原生平滑、项目与图像导出以及受管图形模板。它不会连接到已经打开的 Origin 实例，不会暴露任意 Python 或 LabTalk，也不提供拟合功能。

用户指南：

- [安装与配置](docs/install-zh.md)
- [数据、绘图、样式、检查、保存与导出](docs/plotting-zh.md)
- [平滑与受管图形模板](docs/analysis-templates-zh.md)
- [贡献指南](CONTRIBUTING-zh.md)

面向用户的文档在同一次提交中以英文和中文成对维护。

## 环境要求与固定 Conda 位置

- Windows 和兼容且已合法授权的 64 位 OriginPro。
- Anaconda 固定安装在 `E:\Anaconda`，环境名为 `origin-mcp`。
- MCP v1 固定为 `mcp[cli]==1.28.1`，排除 MCP v2 预发布版本。

## Origin 预检与许可证边界

启动桥接器前：

1. 独立安装 OriginPro，然后至少手动启动 OriginPro 一次。
2. 完成许可证或网络许可证提示以及用户文件文件夹（User Files Folder）提示。
3. 确认将运行桥接器的 Windows 用户能够正常打开 OriginPro。
4. 使用 64 位 Python 3.11，确保 Python 与 OriginPro 位数兼容。

Python 依赖不能替代 OriginPro 或其许可证。本桥接器不会存储产品密钥或账户凭据，也不会检查、修改、模拟或绕过 Origin 许可证状态。Origin 启动自动化失败返回 `ORIGIN_ERROR`；没有可用的自有会话时，操作返回 `SESSION_UNAVAILABLE`。

用户提供的交互式激活命令为：

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

自动化命令必须使用绝对路径，不得依赖激活状态或 `PATH`。在报告 Conda 不可用前，先运行：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
```

## 安装与配置

在仓库根目录创建环境；如果环境已存在，则更新环境；随后安装当前检出：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

前两条命令只运行其中一条。复制示例配置并创建收窄的工作目录：

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_workspace\origin_templates
New-Item -ItemType Directory -Force .\origin_workspace\results
```

示例配置包含 `[origin]`、`[files]` 和 `[templates]`。相对路径从配置文件所在目录解析。其安全默认值把受管模板放在 `origin_workspace/origin_templates`，把输出放在 `origin_workspace/results`，两者都位于收窄的 `origin_workspace` 允许根目录下。应保持 `allowed_roots` 范围收窄；加入敏感目录属于授权决定，而不是普通便利设置。

### pip 备用方案

推荐使用 Conda。如果固定 Conda 工作流程不适用，请使用 Windows 64 位 Python 3.11 和 `requirements.txt`：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

此备用方案只安装 Python 依赖；它不会安装 OriginPro，也不会提供 Origin 许可证。

## 启动 stdio 服务

```powershell
$env:ORIGIN_MCP_CONFIG = (Resolve-Path .\origin-mcp.toml).Path
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp python -m origin_mcp.server
```

必须使用 `--no-capture-output`，避免 Conda 缓冲 MCP 协议流。stdout 仅用于 MCP 通信。

## 第一阶段工具表面

会话与注册表：

- `origin_start_session`、`origin_get_status`、`origin_list_objects`、`origin_close_session`

数据与绘图：

- `origin_import_data`、`origin_create_plot`、`origin_inspect_graph`、`origin_edit_graph`

分析与输出：

- `origin_smooth_plot`、`origin_export_graph`、`origin_save_project`

受管模板：

- `origin_save_template`、`origin_list_templates`、`origin_create_from_template`

对象 ID 只在创建它们的会话中有效。停止 MCP 客户端前，必须使用保存或丢弃语义显式关闭会话。

## 文件系统与覆盖安全

输入和输出解析后必须位于配置的允许根目录内。已有项目与导出目标要求明确设置 `overwrite: true`。受管模板同样要求逐次调用明确授权覆盖，并在配置的模板目录中保存为配对的 `.otpu` 和 `.template.json`。不安全的模板名称和用户提供的模板路径会被拒绝。

## 验证

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/unit tests/mcp -q
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/integration -v -s
```

集成测试需要显式启用，因为它们会启动可见、独立的 Origin 实例。每个测试都在 `finally` 中使用丢弃语义，只关闭自己拥有的实例。

## 故障排查

首先验证 `E:\Anaconda\Scripts\conda.exe`。如果导入失败，将当前检出安装到 `origin-mcp`。如果 MCP 客户端挂起，确认存在 `--no-capture-output`，并确保日志没有写入 stdout。若配置失败，检查 `ORIGIN_MCP_CONFIG`、所有允许根目录以及已存在的模板目录。

本桥接器不能附加到先前服务进程的会话，也不能恢复其所有权。如果 stdio 进程退出后仍留下由桥接器拥有的 Origin 实例，只能识别并关闭该独立实例，绝不能终止无关用户会话。关闭前应先在该 Origin 界面中保存需要保留的工作。
