# Repository operational instructions / 仓库操作说明

## Anaconda / Conda

English:

- The fixed Anaconda installation for this repository is `E:\Anaconda`.
- For automated commands, always call `E:\Anaconda\Scripts\conda.exe` by its absolute path. Do not rely on `conda` being present on `PATH`.
- The interactive activation command supplied by the user is:
  `%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda`
- The Origin MCP environment name is `origin-mcp`.
- Before reporting that Conda is unavailable, test `E:\Anaconda\Scripts\conda.exe --version`.

中文：

- 本仓库固定使用的 Anaconda 安装目录是 `E:\Anaconda`。
- 自动化命令必须通过绝对路径调用 `E:\Anaconda\Scripts\conda.exe`，不得依赖 `PATH` 中存在 `conda`。
- 用户提供的交互式激活命令为：
  `%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda`
- Origin MCP 环境名称为 `origin-mcp`。
- 在报告找不到 Conda 前，必须先运行 `E:\Anaconda\Scripts\conda.exe --version` 验证。

## Documentation / 文档

English: User-facing specifications, plans, README files, installation guides, configuration references, and user guides must be created or updated in paired `-en.md` and `-zh.md` files in the same commit.

中文：面向用户的规格、计划、README、安装指南、配置参考和用户指南必须在同一次提交中成对创建或更新 `-en.md` 与 `-zh.md` 文件。
