# Origin MCP 控制桥设计规格

## 1. 目标

在 Windows 上构建一个本地 Python MCP 服务，通过 Origin 官方 `originpro` 包和 COM Automation 接口控制 OriginPro 2026。第一阶段优先保证由 MCP 独立启动的 Origin 会话稳定可靠；第二阶段再增加连接用户手动打开的 Origin 会话。

服务必须支持导入实验数据、生成常用二维图、检查图形对象及其源数据、执行 Origin 原生平滑与拟合、编辑图形外观、保存 Origin 工程、导出图像，以及保存和复用 Origin 图形模板。

## 2. 第一阶段范围

### 2.1 包含的能力

- 启动、检查和关闭独立 Origin 会话。
- 导入 CSV 和 XLSX 数据，包括工作表选择、表头处理、列范围及 X/Y 列角色设置。
- 创建折线图、散点图、线加点图、柱状图、面积图、直方图、箱线图和多曲线图。
- 检查图页、图层、曲线、源数据列、坐标范围、样式、缺失值和描述性统计。
- 使用移动平均、Savitzky-Golay 和 LOWESS 方法平滑源数据。
- 使用线性、2 至 6 阶多项式、单指数和单峰高斯模型拟合源数据。
- 编辑画布尺寸、坐标轴、字体、标题、图例、网格、线条颜色、线型、线宽和符号。
- 保存 OPJU 工程。
- 导出 PNG、TIFF、PDF 和 SVG；在格式支持时设置尺寸、DPI 和背景。
- 保存 Origin OTPU 图形模板及 MCP 管理的元数据，并使用模板创建新图。
- 提供 `publication`、`presentation`、`minimal` 和 `origin_default` 四种内置样式主题。

### 2.2 延后实现的能力

- 连接并编辑用户手动打开的 Origin 实例。
- 热图、等高线图、三维曲面图、误差棒、双 Y 轴图和峰值分析。
- 向 MCP 客户端暴露任意 LabTalk 或任意 Python 执行工具。
- 基于导出图像像素的图形理解。
- 并发控制多个 Origin 进程。

内部会话接口和适配器接口必须允许后续增加连接模式、图形类型和分析类型，同时保持第一阶段 MCP 对象标识兼容。

## 3. 选定架构

采用分层式 stdio MCP 服务，并使用单一、串行化的 Origin Worker。

```text
Codex 或其他 MCP 客户端
          | MCP stdio
          v
工具层：模式定义、参数验证、稳定错误
          v
服务层：数据、绘图、分析、样式、导出、模板
          v
Origin 适配层：originpro 加受限 LabTalk
          v
一个由 MCP 独立启动的 OriginPro 会话
```

该架构把 COM 相关行为隔离在可测试的适配层之后，避免每个 MCP 工具直接调用 `originpro` 带来的维护问题，也避免第一阶段引入独立 Socket 或 HTTP 守护进程所需的安装、鉴权和状态同步复杂度。

服务运行在仓库 `environment.yml` 创建的专用 Anaconda 环境中，默认环境名为 `origin-mcp`。环境包含 MCP SDK、`originpro`、数据读取依赖、参数验证依赖和测试运行器。由于本机 OriginPro 为 64 位，必须使用 64 位 Python。

## 4. 包结构

```text
origin_mcp/
  __init__.py
  server.py             # stdio 入口和 MCP 工具注册
  config.py             # TOML 加载与标准化配置
  models.py             # 请求、结果、枚举和错误模型
  security.py           # 允许目录与覆盖策略
  sessions.py           # Origin 生命周期、脏状态、超时和串行锁
  registry.py           # MCP ID 到 Origin 对象名称的映射
  adapters/
    __init__.py
    base.py              # 适配器协议和适配器结果类型
    originpro.py         # originpro 与受限 LabTalk 实现
  services/
    __init__.py
    data.py              # CSV 和 XLSX 导入
    plotting.py          # 常用二维绘图
    analysis.py          # 检查、平滑和拟合
    styling.py           # 局部样式更新和内置主题
    export.py            # 工程和图像输出
    templates.py         # OTPU 与元数据目录
tests/
  unit/                  # 使用内存伪适配器的测试
  integration/           # 需要本机 OriginPro 2026 的测试
  mcp/                   # stdio 协议冒烟测试
origin_templates/        # 默认受管模板目录
environment.yml
origin-mcp.example.toml
```

每个服务只依赖适配器协议、对象注册表及其实际需要的配置对象。只有 `adapters/originpro.py` 可以直接导入 `originpro`。

## 5. 会话与对象模型

每个 MCP 服务进程在第一阶段只支持一个活动的独立 Origin 会话。所有 Origin 操作必须获取同一个会话锁并串行执行，因为 COM 和 Origin 的活动页面模型不视为并发安全。

服务分配进程内稳定标识，调用者不能依赖 Origin 当前活动窗口：

```json
{
  "session_id": "session-001",
  "book_id": "book-001",
  "sheet_id": "sheet-001",
  "graph_id": "graph-001",
  "plot_ids": ["plot-001", "plot-002"]
}
```

注册表保存每个 MCP 标识的对象类型、会话标识、Origin 短名称、父对象标识和创建元数据。标识只在所属 Origin 会话存活期间有效。如果 Origin 意外退出，该会话的全部标识立即失效，重启后不得复用。

会话可以显示或隐藏；第一阶段开发和集成测试默认显示。每项操作具有可配置超时。发生超时时，服务报告 Origin 响应状态和工程脏状态，不自动结束 Origin，也不丢弃工程。

## 6. MCP 工具

### 6.1 会话工具

- `origin_start_session`：启动独立的可见或隐藏 Origin 进程，返回版本和会话信息。
- `origin_get_status`：返回 Origin 版本、进程响应状态、当前工程路径、脏状态和已注册对象数量。
- `origin_close_session`：只有调用者选择保存或明确放弃未保存修改后才关闭。

### 6.2 数据与对象工具

- `origin_import_data`：导入 CSV 或 XLSX，返回工作簿、工作表、列、行数和列角色信息。
- `origin_list_objects`：列出已注册的工作簿、工作表、图页、图层、曲线和分析报告。

### 6.3 绘图与分析工具

- `origin_create_plot`：使用已注册源数据列创建第一阶段支持的图形。
- `origin_inspect_graph`：返回图形结构、数据绑定、样式属性、坐标范围、缺失值数量和源数据描述统计。
- `origin_smooth_plot`：执行 Origin 原生平滑，保留原始数据，创建结果列并添加结果曲线。
- `origin_fit_plot`：执行 Origin 原生拟合，返回参数估计、标准误差、置信区间、R²、调整 R²、残差统计、报告标识和拟合曲线标识。

### 6.4 样式、输出与模板工具

- `origin_edit_graph`：应用局部图形更新；请求中未提供的属性保持不变。
- `origin_export_graph`：将已注册图形导出为 PNG、TIFF、PDF 或 SVG。
- `origin_save_project`：把活动工程保存为 OPJU。
- `origin_save_template`：保存 OTPU 图形模板和 MCP 元数据。
- `origin_create_from_template`：验证列角色，加载 OTPU 并绑定新数据。
- `origin_list_templates`：列出受管模板、元数据、兼容信息及所需列角色。

所有工具返回统一外层结构：

```json
{
  "ok": true,
  "data": {},
  "warnings": [],
  "origin_messages": []
}
```

失败使用稳定错误码，包括 `PATH_NOT_ALLOWED`、`FILE_EXISTS`、`SESSION_UNAVAILABLE`、`SESSION_DIRTY`、`ORIGIN_ERROR`、`OBJECT_NOT_FOUND`、`INVALID_PARAMETER`、`OPERATION_TIMEOUT` 和 `TEMPLATE_INCOMPATIBLE`，并提供可读的中文信息。

## 7. 文件安全与配置

所有文件输入输出在使用前解析为规范化绝对路径。只有路径本身等于某个 `allowed_roots` 项，或位于其下级目录中时才允许访问。符号链接和相对路径解析不得使调用者逃逸允许目录。

初始配置只允许访问当前仓库：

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

保存、导出和模板工具在目标已存在时拒绝操作，除非调用明确传入 `overwrite=true`。该参数只对请求中指定的精确目标生效。工具必须返回实际写入的全部路径。

任何导入或分析工具都不得修改源 CSV 或 XLSX。分析结果写入新的 Origin 列和报告表。日志记录工具名、耗时、Origin 消息和对象 ID，但不记录完整实验数据。

## 8. 绘图、分析与样式语义

在图形类型允许多曲线时，`origin_create_plot` 接受一个 X 列和一个或多个 Y 列。第一阶段总是创建新图形，未来扩展才允许显式指定目标图层。调用者可以选择内置主题或提供初始局部样式。

第一阶段平滑参数如下：

- 移动平均：正整数窗口大小。
- Savitzky-Golay：正奇数窗口大小，以及小于窗口大小的多项式阶数。
- LOWESS：大于 0 且不大于 1 的局部数据比例。

默认保留原始曲线并添加平滑结果。Origin 原生结果列和分析关系保留在 OPJU 工程中。

第一阶段拟合方法如下：

- 线性回归。
- 2 至 6 阶多项式回归。
- 单指数回归。
- 单峰高斯回归。

拟合由 Origin 执行。服务把 Origin 报告转换成稳定的结构化结果，同时保留 Origin 报告表和拟合曲线。

图形检查基于 Origin 对象和源数据，不从导出图片像素推断含义。图形编辑只修改请求中出现的属性。内置主题为 `publication`、`presentation`、`minimal` 和 `origin_default`。

## 9. 模板模型

每个受管模板由一个 Origin OTPU 文件和一个同名 JSON 元数据文件组成：

```text
origin_templates/
  force_time.otpu
  force_time.template.json
```

元数据包含稳定模板名、说明、所需 X/Y 列角色、默认主题、创建时间、Origin 版本和 MCP 模板模式版本。模板名重复时拒绝创建，除非明确传入 `overwrite=true`。复用模板时先验证源数据列角色；列缺失或不兼容时返回错误，不注册不完整图形。

## 10. 故障恢复

- 导入失败不得修改源文件，也不得留下只注册了一半的 MCP 对象。
- 绘图或分析失败时，在安全可行的情况下删除仅为本次失败操作创建的临时页面，同时保留原有对象。
- Origin 意外退出后，使受影响会话的全部对象标识失效。
- MCP 关闭时，不得静默关闭包含未保存修改的 Origin 会话。
- 操作超时不得自动触发强制结束进程。
- 第一阶段不暴露任意 LabTalk 或 Python 执行，因此调用者不能通过通用命令绕过路径和覆盖限制。

## 11. 测试策略

### 11.1 单元测试

使用内存伪适配器，在不启动 Origin 的情况下验证请求参数、允许目录、路径逃逸拒绝、覆盖策略、对象注册、会话丢失后的标识失效、样式合并、模板元数据、统一结果结构和稳定错误映射。

### 11.2 Origin 集成测试

标记为需要 OriginPro 2026 的测试在本地 Windows 机器运行，并验证：

1. 启动独立 Origin 会话。
2. 导入由仓库数据派生的小型 CSV 和 XLSX 测试夹具。
3. 创建基本多曲线图。
4. 执行一次移动平均或 Savitzky-Golay 平滑。
5. 执行一次线性拟合并检查结构化结果。
6. 修改标题、字体、颜色和线宽。
7. 保存 OPJU 工程。
8. 导出 PNG、TIFF、PDF 和 SVG。
9. 保存 OTPU 模板，并使用第二份夹具复用模板。
10. 通过明确的保存或放弃选项关闭会话。

### 11.3 MCP 冒烟测试

子进程通过 stdio 启动服务，完成 MCP 初始化、工具列表、一个完整的小型工作流、JSON 外层结构和稳定错误码检查，然后干净关闭服务器。

## 12. 第一阶段验收标准

- `origin-mcp` Anaconda 环境中的全部单元测试通过。
- Origin 集成工作流从一个 CSV 夹具生成可编辑 OPJU、Origin 原生平滑与拟合结果、一个 OTPU 模板，以及 PNG、TIFF、PDF 和 SVG 输出。
- 源测试夹具的字节内容保持不变。
- `allowed_roots` 之外的路径以 `PATH_NOT_ALLOWED` 拒绝。
- 已存在的输出以 `FILE_EXISTS` 拒绝，除非请求明确使用 `overwrite=true`。
- 所有返回对象 ID 均定位到预期 Origin 对象，不依赖活动窗口。
- 关闭脏会话必须明确选择保存或放弃。

## 13. 第二阶段方向

第二阶段通过 `origin_attach_session` 工具连接用户手动打开的 Origin 会话，并把现有 Origin 对象导入 MCP 注册表。随后可以增加热图、等高线图、三维曲面图、误差棒、双 Y 轴图和峰值分析，同时保持第一阶段的对象标识、安全策略、结果外层结构和适配器边界。

## 14. 文档语言策略

项目设计规格、实施计划、README、安装说明、配置参考和用户指南必须同时维护中文和英文版本。成对文件使用相同基础名称，并分别以 `-zh.md` 和 `-en.md` 结尾。两个版本必须描述相同的行为、约束、命令和验收标准。修改任一版本时，必须在同一次提交中同步更新对应版本，否则该修改不完整。
