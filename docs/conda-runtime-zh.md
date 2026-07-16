# 本仓库的 Conda 运行环境

## 固定安装目录

本 Windows 计算机的 Anaconda 根目录为：

```text
E:\Anaconda
```

已于 2026-07-16 验证：

- 激活脚本：`E:\Anaconda\Scripts\activate.bat`
- Conda 可执行文件：`E:\Anaconda\Scripts\conda.exe`
- Conda 版本：`24.5.0`

## 交互式终端

使用用户提供的命令打开已经激活 Anaconda 的命令提示符：

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

## 自动化与子智能体

自动化不得依赖 Shell 激活状态或 `PATH`，必须使用绝对路径：

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env list
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python --version
```

本项目的专用环境名称为 `origin-mcp`。
