# Origin MCP 第一阶段公开发布设计

## 1. 目标

将现有 Origin MCP 第一阶段实现发布为名为 `origin-mcp` 的 GitHub 公开仓库。保留当前 `main` 分支及其完整 Git 历史。发布版本既要支持仓库推荐的 Conda 工作流，也要允许没有 Conda 的用户通过标准 64 位 Python 3.11、`venv` 和 pip 安装。

本次发布补充社区与封装设施，不扩展第一阶段 Origin 自动化能力。

## 2. 范围

现有第一阶段工具和架构保持不变：由服务拥有的 Origin 会话、CSV/XLSX 导入、二维绘图、图形检查与样式编辑、Origin 原生平滑、项目与图像导出，以及受管图形模板。

本次发布新增：

- 标准 MIT `LICENSE`；
- 成对的 `CONTRIBUTING-en.md` 与 `CONTRIBUTING-zh.md`；
- 用于测试和包构建的 Windows GitHub Actions 工作流；
- 两份 README 中的 CI、许可证、Python 和包版本徽章；
- 运行时依赖文件 `requirements.txt`；
- 测试和包构建依赖文件 `requirements-dev.txt`；
- 成对的 Conda 与 pip 安装说明；
- 防止受支持安装定义相互漂移的依赖契约自动化测试。

本次发布不增加第二阶段 Origin 功能，不连接已有 Origin 会话，不发布 PyPI，不创建 GitHub Release，不增加 Issue 模板，也不引入自动发版管理。

## 3. 安装契约

### 3.1 Origin 安装与授权前置条件

Origin MCP 不包含也不授予 Origin/OriginPro 许可证。配置 MCP 服务前，用户必须在同一台 Windows 电脑上安装兼容且已合法授权的 64 位 OriginPro，手动启动一次 Origin，完成适用的 OriginLab 激活或网络许可证设置，完成包括用户文件目录在内的首次启动提示，并确认 Origin 可以正常打开。

MCP 配置不保存 Origin 产品密钥、许可证文本、API Token 或 OriginLab 账户凭据。服务通过 `originpro` 使用本机已注册的 Origin Automation COM 接口；它不安装 Origin，不执行激活，不读取或修改许可证材料，不绕过许可证校验，也不接管已经打开的交互式 Origin 会话。

### 3.2 推荐的 Conda 路径

`environment.yml` 继续作为推荐的环境定义。仓库自动化按照仓库操作说明，使用固定 Conda 可执行文件 `E:\Anaconda\Scripts\conda.exe` 和 `origin-mcp` 环境。

### 3.3 pip 备用路径

没有 Conda 的用户可以在 Windows 上使用 64 位 Python 3.11，创建本地 `.venv`，安装声明的依赖并安装当前检出。运行时依赖文件公开与 `pyproject.toml` 一致的直接依赖：

- `mcp[cli]==1.28.1`；
- `originpro==1.1.15`；
- `pandas>=2.2,<3`；
- `openpyxl>=3.1,<4`；
- `pydantic>=2.8,<3`。

开发依赖文件包含运行时依赖，并增加 pytest、pytest-asyncio 和包构建工具。安装 Python 依赖不能替代兼容、已授权的 64 位 OriginPro 本体。

## 4. 社区文件与文档

根目录 MIT 许可证使用 2026 年，并以已认证的 GitHub 账户名称作为版权人。成对的贡献指南说明受支持环境、Origin 安装/授权/首次启动前置条件、安装方式、分支和提交要求、测试层级、本地真实 Origin 验证，以及面向用户的文档必须成对维护英文和中文版本的规则。

两份 README 添加等价的徽章，并分别链接到对应语言的贡献指南和安装指南。成对的 README 与安装指南明确区分采用 MIT 许可证的桥接器和需要另行安装、授权的 Origin 产品，并提供运行前检查清单。面向用户的英文和中文变更在同一次提交中保持成对。

## 5. 持续集成

GitHub Actions 在 Windows Runner 和 Python 3.11 上运行，并使用最小 `contents: read` 权限。工作流通过 pip 备用路径安装，运行使用伪适配器的单元测试和 MCP 协议测试，构建 wheel 与源码分发包，并验证构建产物。

真实 Origin 集成测试继续采用显式启用的本地运行方式，因为托管 Runner 不提供 OriginPro 或 Origin 许可证。工作流不得保存本地 Origin 配置、数据集、凭据或生成的 Origin 工程。

## 6. 验证与失败处理

发布前，候选版本必须通过：

1. 固定路径 Conda 可用性和环境检查；
2. 单元测试与 MCP 协议测试；
3. wheel 与源码分发包构建；
4. 已安装包的元数据与 CLI 入口检查；
5. 在本地授权工作站上显式启用的真实 Origin 集成测试。

任何检查失败都会阻止发布。修复仅限于安装、封装、文档、CI，或直接阻止现有第一阶段契约发布的问题。新增或变化的行为采用测试优先开发。

当 Origin 无法启动或其 Automation 接口不可用时，公开 MCP 边界返回标准失败信封：无法建立可用的自有会话时使用 `SESSION_UNAVAILABLE`，Origin 报告自动化失败时使用 `ORIGIN_ERROR`。错误消息引导用户检查安装、激活或网络许可证可用性、首次启动初始化及位数兼容性。服务不得读取、暴露、修改、模拟或绕过 Origin 许可证状态。单元测试与 MCP 测试覆盖稳定错误信封；真实许可证获取仍属于由 Origin 控制的本地运行前检查和集成验证事项。

依赖契约测试比较 `pyproject.toml`、`requirements.txt` 和 `environment.yml` 中的直接运行时依赖，同时允许不同格式的语法差异，以及 Conda 文件中仅用于测试的依赖。

## 7. Git 与 GitHub 发布

只暂存属于 Origin MCP 和本次发布的文件。现有未跟踪的力异常标注脚本、计划、依赖和测试保持不动，也不会上传。

完成最新验证后，按照用户明确要求，将发布准备变更直接提交到现有 `main` 分支。在已认证的 GitHub 账户下创建名为 `origin-mcp` 的公开仓库，将其配置为 `origin`，并推送当前完整历史，不改写历史，也不强制推送。

如果创建仓库或推送失败，保留本地提交且不改写历史。只有在确认远端仓库和已推送的 `main` 分支后，发布才算完成。
