# Origin MCP 数据与绘图实施计划

> **面向智能体执行者：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 逐项实施。

**目标：** 在基础服务上增加安全 CSV/XLSX 导入、常用二维绘图、图形检查与样式编辑、工程保存，以及 PNG/TIFF/PDF/SVG 导出。

**架构：** 各服务负责验证请求并调用适配器协议，不依赖活动窗口。生产适配器把注册名称映射到 `originpro` 对象，伪适配器用于无 Origin 的行为测试。

**技术栈：** 已批准的基础技术栈，加 `environment.yml` 中的 pandas 和 openpyxl。

## 全局约束

- 必须先完成基础设施计划。
- 不得修改源 CSV/XLSX 字节。
- 所有路径经过 `PathPolicy`，输出必须明确允许覆盖。
- 每个新对象都要注册并返回 MCP ID。
- 图形编辑采用局部更新，未提供字段保持不变。
- 中英文文档在同一提交中成对维护。

---

### 任务 1：数据导入服务和适配器契约

**文件：** 新建 `origin_mcp/services/__init__.py`、`data.py`、`tests/unit/test_data_service.py`；修改三个适配器文件。

**接口：** `ImportRequest(path, worksheet=None, header_row=0, columns=None, x=None, y=[])`、`DataService.import_data() -> ImportResult`、`adapter.import_table(frame, book_name, sheet_name) -> ImportedSheet`。

- [ ] **步骤 1：先写 CSV/XLSX 失败测试。** 临时创建两种文件并记录 SHA-256；通过伪适配器导入，检查 `book-001`、`sheet-001`、列名、行数和 X/Y 角色；检查源哈希不变；缺列或扩展名不支持返回稳定错误。

- [ ] **步骤 2：运行 `pytest tests/unit/test_data_service.py -v`，确认 RED。**

- [ ] **步骤 3：实现最小导入流程。** 输入路径先过 `require_input`；按扩展名调用 `pandas.read_csv/read_excel`；应用列选择和角色验证；适配器成功后才注册工作簿和工作表。生产适配器使用 `op.new_sheet('w')`、`wks.from_df(..., addindex=False)` 和 `wks.cols_axis()`。

- [ ] **步骤 4：重跑单元测试，并注册 `origin_import_data` MCP 工具，预期通过。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/services origin_mcp/adapters origin_mcp/app.py tests
git commit -m "feat: import CSV and Excel data into Origin"
```

### 任务 2：基本图形创建

**文件：** 新建 `origin_mcp/services/plotting.py`、`tests/unit/test_plotting_service.py`；修改模型及适配器。

**接口：** `PlotType` 包含 `line/scatter/line_symbol/column/area/histogram/box/multi_curve`；`CreatePlotRequest`；`PlottingService.create_plot() -> GraphResult`；MCP 工具 `origin_create_plot`。

- [ ] **步骤 1：为八种图形写参数化失败测试。** 检查图页和曲线 ID 数量，多曲线接受多个 Y，直方图和箱线图不要求 X，缺列返回 `INVALID_PARAMETER`。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：在生产适配器的一张映射表中维护 Origin 模板和绘图代码。** 使用 `op.new_graph(template=...)`、`graph[0].add_plot(...)` 和 `rescale()`；标题只有明确提供时才修改；全部成功后才注册 graph/layer/plot，不能只依赖 `%H`。

- [ ] **步骤 4：运行单元和 MCP 测试，八种类型均通过验证并出现在工具模式中。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: create basic Origin plots"
```

### 任务 3：图形检查与描述性统计

**文件：** 新建 `origin_mcp/services/inspection.py`、`tests/unit/test_inspection_service.py`；修改适配器。

**接口：** `GraphInspection` 包含图形层级、绑定、坐标范围、样式、点数、缺失数、最小值、最大值、均值和标准差；MCP 工具 `origin_inspect_graph`。

- [ ] **步骤 1：以 X `[0,1,2]`、Y `[1,None,5]` 写失败测试。** 断言点数 3、缺失 1、最小 1、最大 5、均值 3、源绑定和样式；未知 ID 返回 `OBJECT_NOT_FOUND`。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：实现基于对象和源数据的检查。** 所有 ID 经注册表解析，描述统计仅使用有限数值，不做像素推断，并增加 MCP 工具。

- [ ] **步骤 4：运行单元和 MCP 测试，预期结果与种子数据一致。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: inspect Origin graphs and source data"
```

### 任务 4：局部样式和内置主题

**文件：** 新建 `origin_mcp/services/styling.py`、`origin_mcp/themes.py`、`tests/unit/test_styling_service.py`；修改适配器。

**接口：** `GraphStylePatch` 的画布、坐标、字体、标题、图例、网格、线条、符号字段均可选；主题为 `publication`、`presentation`、`minimal`、`origin_default`；工具为 `origin_edit_graph`。

- [ ] **步骤 1：写失败合并测试。** 只传 Arial 时只能改变字体；主题先应用、显式字段后覆盖；未知字段被 Pydantic 拒绝；非法颜色返回 `INVALID_PARAMETER`。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：全部字段默认 `None`，用 `model_dump(exclude_none=True)` 生成补丁，按“主题→显式补丁”合并；适配器只修改实际出现的键。**

- [ ] **步骤 4：运行单元和 MCP 测试。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: edit Origin graph appearance"
```

### 任务 5：工程保存与图形导出

**文件：** 新建 `origin_mcp/services/export.py`、`tests/unit/test_export_service.py`；修改适配器。

**接口：** `ExportFormat` 为 `png/tiff/pdf/svg`；`ExportRequest` 包含图形 ID、路径、格式、DPI、尺寸、透明背景和覆盖标志；工具为 `origin_export_graph`、`origin_save_project`。

- [ ] **步骤 1：写安全与格式失败测试。** 四种格式均使用规范路径；已有目标拒绝；扩展名与格式不匹配拒绝；工程仅允许 `.opju`；适配器失败不得报告空文件成功。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：实现。** 所有输出先过 `require_output`；栅格图用 `GraphPage.save_fig`；PDF/SVG 使用适配器内部固定的 Origin 导出 X-Function，不接受调用者 LabTalk；OPJU 调用 `op.save()`；返回实际路径和设置。

- [ ] **步骤 4：运行单元和 MCP 测试。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: save Origin projects and export graphs"
```

### 任务 6：Origin 绘图集成工作流与双语文档

**文件：** 新建两个小型测试夹具、`tests/integration/test_origin_plotting_workflow.py`、`docs/plotting-en.md`、`docs/plotting-zh.md`。

- [ ] **步骤 1：在补齐生产适配器前先写集成测试。** 哈希输入，启动可见 Origin，导入两类文件，创建多曲线图，检查并改标题/字体/颜色/线宽，保存 OPJU，导出四种格式到临时允许目录，检查文件非空和源哈希不变，最后明确丢弃并关闭。

- [ ] **步骤 2：启用集成测试并确认在首个未实现适配器操作处 RED。**

- [ ] **步骤 3：只补齐该工作流需要的适配器映射。** 始终使用注册表保存的 Origin 短名；失败时清理本次新建页面；COM 异常映射到 `ORIGIN_ERROR`。

- [ ] **步骤 4：同时写中英文绘图指南，运行全部单元、MCP 和绘图集成测试，预期全部通过且四种输出非空。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests docs/plotting-en.md docs/plotting-zh.md
git commit -m "test: verify Origin data and plotting workflow"
```
