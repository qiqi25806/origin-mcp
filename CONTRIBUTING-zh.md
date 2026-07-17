# 为 Origin MCP 做贡献

感谢参与贡献。本指南与对应的英文指南 [CONTRIBUTING-en.md](CONTRIBUTING-en.md) 成对维护。

## 第一阶段范围

贡献应保持在现有第一阶段边界内：服务拥有的独立 Origin 会话、安全的 CSV/XLSX 导入、二维绘图、图形检查与样式编辑、Origin 原生平滑、项目与图像导出，以及受管图形模板。第一阶段不会连接已经打开的 Origin 实例，不会暴露任意 Python 或 LabTalk，也不会增加拟合功能。

项目使用稳定的 MCP v1，固定为 `mcp[cli]==1.28.1`；不支持 MCP v2 预发布版本。

## Origin 前置条件与不绕过策略

运行依赖 Origin 的代码前，请完成以下预检清单：

1. 独立安装兼容且已合法授权的 64 位 OriginPro。
2. 至少手动启动 OriginPro 一次，并完成许可证或网络许可证提示以及用户文件文件夹（User Files Folder）提示。
3. 确认 OriginPro 能由运行测试的同一 Windows 用户正常打开。
4. 使用 64 位 Python 3.11，确保 Python 与 OriginPro 位数兼容。

Python 依赖不能替代 OriginPro 或其许可证。本桥接器不会存储产品密钥或账户凭据，也不会检查、修改、模拟或绕过 Origin 许可证状态。Origin 仍负责安装、激活和许可证获取。

Origin 启动自动化失败使用 `ORIGIN_ERROR`。没有可用的服务自有会话时，操作使用 `SESSION_UNAVAILABLE`。这些错误码用于诊断桥接边界，不会检查许可证状态。

## 推荐的固定 Conda 配置

推荐的开发路径使用安装在 `E:\Anaconda` 的 Anaconda 和 `origin-mcp` 环境。自动化命令必须直接调用固定的可执行文件：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

创建和更新命令只运行其中一条。复制 `origin-mcp.example.toml`，并将受管模板目录保持为收窄的相对路径 `origin_workspace/origin_templates`。

## Python 3.11 pip 备用方案

当固定 Conda 安装不适合本地工作流程时，使用 Windows 64 位 Python 3.11 和 `requirements.txt`：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

此 pip 备用方案只安装 Python 依赖；它不会安装 OriginPro，也不会提供 Origin 许可证。

## 假适配器单元与 MCP 测试

单元测试与 MCP 协议测试使用假适配器，不需要 OriginPro：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/unit tests/mcp -v
```

假适配器测试应保持确定性。请覆盖公开的成功与失败响应结构，包括 `ORIGIN_ERROR` 与 `SESSION_UNAVAILABLE`，但不读取本地许可证状态。

## 本地显式启用的真实 Origin 测试

只在已通过 Origin 预检、并且允许启动可见独立实例的本地工作站上运行真实 Origin 测试：

```powershell
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/integration -v -s
```

这些测试必须显式启用。每个测试只可关闭自己拥有的 Origin 实例，并应使用 `finally`；适用时应明确采用丢弃语义。

## 聚焦的分支与提交

除非维护者明确授权其他分支，否则使用聚焦的 `codex/` 分支。变更应保持在约定范围内，保留工作树中无关的修改，编写清晰的提交标题，且绝不重写共享历史或强制推送。

## 双语文档

面向用户的文档必须在同一次提交中以英文和中文成对维护。配对文件应采用相同的章节顺序并保持语义等价；修改一份公开指南时，也要更新其对应文件。此规则覆盖规格、计划、README、安装指南、配置参考、贡献指南和用户指南。
