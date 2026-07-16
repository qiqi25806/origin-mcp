# Origin MCP 分析与模板实施计划

> **面向智能体执行者：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 逐项实施。

**目标：** 增加 Origin 原生平滑、拟合、受管 OTPU 模板，以及完整的第一阶段 MCP 验收工作流。

**架构：** 分析服务验证各模型参数，并调用适配器内部构建的固定 Origin X-Function 命令。模板存储把 OTPU 与带版本的 JSON 元数据配对，创建图形前验证列角色。

**技术栈：** 已完成的基础与绘图技术栈，以及 Origin 的 `smooth`、`fitLR`、`fitpoly`、`nlbegin/nlfit/nlend` X-Function。

## 全局约束

- 必须先完成基础和绘图计划。
- 平滑与拟合由 Origin 执行；Python 只验证、编排并结构化结果。
- 原始数据列不变，结果进入新列和 Origin 报告表。
- 只允许内部固定构造的 LabTalk 命令。
- 模板由配置目录中的 OTPU 与 JSON 元数据配对组成。
- 中英文文档在同一次提交中成对维护。

---

### 任务 1：平滑模型与服务

**文件：** 修改 `origin_mcp/models.py`；新建 `origin_mcp/services/analysis.py`、`tests/unit/test_smoothing_service.py`；修改适配器协议和伪适配器。

**接口：** `SmoothMethod` 为 `moving_average/savitzky_golay/lowess`；`SmoothRequest`；`AnalysisService.smooth() -> SmoothResult`。

- [ ] **步骤 1：写各方法参数的失败测试。** 移动平均要求正窗口；SG 要求正奇数窗口且阶数小于窗口；LOWESS 要求 `0 < fraction <= 1`；有效请求返回新结果列和曲线 ID，并保留原曲线。

- [ ] **步骤 2：运行 `pytest tests/unit/test_smoothing_service.py -v`，确认 RED。**

- [ ] **步骤 3：实现服务和固定命令。** 解析曲线绑定，创建目标列，并在适配器内部构造以下之一：

```text
smooth iy:=<range> method:=aav npts:=<window> oy:=<dest>;
smooth iy:=<range> method:=sg npts:=<window> polyorder:=<order> oy:=<dest>;
smooth iy:=<range> method:=lw prop:=prop span:=<fraction> oy:=<dest>;
```

把结果曲线加入原图，注册结果列/报告/曲线并返回 Origin 警告。

- [ ] **步骤 4：运行单元和 MCP 测试，并暴露 `origin_smooth_plot`。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: smooth Origin plots with native analysis"
```

### 任务 2：线性与多项式拟合

**文件：** 修改分析服务和适配器；新建 `tests/unit/test_regression_service.py`。

**接口：** `FitMethod` 增加 `linear/polynomial`；`FitRequest`；`FitResult` 包含参数、标准误差、置信区间、R²、调整 R²、残差统计、报告和曲线 ID。

- [ ] **步骤 1：写失败测试。** 精确线性数据验证参数名和统计；多项式参数化验证 2 阶和 6 阶，拒绝范围外阶数；适配器成功后才注册报告和曲线。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：实现 Origin 原生回归。** 线性使用固定 `fitLR iy:=... a:=... b:=... aerr:=... berr:=... r:=... oy:=...;`；多项式使用 `fitpoly iy:=... polyorder:=... coef:=... err:=... RSqCOD:=... AdjRSq:=... oy:=...;`。把 Origin 树/数据集转换为参数记录；不得用 NumPy/SciPy 重算系数。

- [ ] **步骤 4：运行单元和 MCP 测试。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: fit linear and polynomial Origin models"
```

### 任务 3：指数与高斯拟合

**文件：** 修改分析服务和适配器；新建 `tests/unit/test_nonlinear_fit_service.py`。

**接口：** `FitMethod` 增加 `exponential/gaussian`，对应 Origin `ExpGrow1` 与 `Gauss`。

- [ ] **步骤 1：写失败测试。** 检查参数值、误差、上下置信限、拟合状态、迭代数、R²、调整 R²、RMSE、SSR、报告和曲线 ID；不收敛返回包含 Origin 状态的 `ORIGIN_ERROR`。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：实现受限 NLFit 序列。** 内部执行 `nlbegin iy:=<xy> func:=ExpGrow1 nltree:=__mcpfit; nlfit; nlend 1;` 或 `func:=Gauss`；提取 `pN/eN/lN/uN`、参数名、`cod/adjr/rmse/ssr/niter/fitstatus`；捕获本次产生的报告和拟合曲线名称；`finally` 中确保结束 NLFit 会话。

- [ ] **步骤 4：运行四种拟合的单元和 MCP 测试，并暴露 `origin_fit_plot`。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests
git commit -m "feat: fit exponential and Gaussian Origin models"
```

### 任务 4：受管模板元数据存储

**文件：** 新建 `origin_mcp/services/templates.py`、`origin_mcp/template_models.py`、`tests/unit/test_template_store.py`；修改适配器协议和伪适配器。

**接口：** `TemplateMetadata(schema_version=1, name, description, x_roles, y_roles, default_theme, created_at, origin_version)`；保存、列出和用模板创建图形的方法。

- [ ] **步骤 1：写失败测试。** 保存产生 `.otpu` 和 `.template.json`；重复名默认拒绝；列表忽略不完整配对并告警；`../escape` 等名称拒绝；缺少列角色返回 `TEMPLATE_INCOMPATIBLE`；适配器失败清理临时元数据。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：实现原子配对存储。** 名称只允许 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`；两个目标均经过路径策略；JSON 以 UTF-8 写入同目录临时文件；OTPU 成功后才原子替换 JSON；覆盖只影响同名精确配对；加载前验证模式版本与列绑定。

- [ ] **步骤 4：运行单元测试。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp/services/templates.py origin_mcp/template_models.py origin_mcp/adapters tests/unit/test_template_store.py
git commit -m "feat: manage Origin graph templates"
```

### 任务 5：模板适配器与 MCP 工具

**文件：** 修改 `origin_mcp/adapters/originpro.py`、`origin_mcp/app.py`；新建 `tests/mcp/test_analysis_template_tools.py`。

**接口：** `origin_save_template`、`origin_create_from_template`、`origin_list_templates`，并补齐平滑/拟合工具模式。

- [ ] **步骤 1：先写失败的 MCP 模式和工作流测试。** 检查六个分析/模板工具；通过伪适配器依次平滑、拟合、保存模板、列出模板、用模板创建第二张图；每个响应使用统一外层结构，所有 ID 可通过对象列表解析。

- [ ] **步骤 2：运行测试，确认 RED。**

- [ ] **步骤 3：实现处理器和 OTPU 操作。** 处理器构造类型化请求并委托服务；生产适配器按注册短名激活图页，执行内部固定模板保存命令并验证文件存在；用 `op.new_graph(template=str(path))` 创建模板图，再绑定已验证源列。不得公开激活或 LabTalk 工具。

- [ ] **步骤 4：运行全部单元和 MCP 测试。**

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests/mcp/test_analysis_template_tools.py
git commit -m "feat: expose Origin analysis and template tools"
```

### 任务 6：完整 Origin 集成验收工作流

**文件：** 新建 `tests/integration/test_origin_phase1_acceptance.py`、`docs/analysis-templates-en.md`、`docs/analysis-templates-zh.md`；修改两个 README。

- [ ] **步骤 1：先写失败的端到端验收测试。** 启动可见 Origin；导入 CSV；创建线加点图；执行 SG 平滑；针对确定性夹具执行四种拟合；检查结果；编辑外观；保存 OPJU；导出四种格式；保存 OTPU+JSON；以 XLSX 复用模板；拒绝根目录之外路径；拒绝未明确覆盖的已有输出；检查源哈希不变；明确保存或放弃并关闭。

- [ ] **步骤 2：运行启用的集成测试，确认在首个生产适配器差异处 RED。**

- [ ] **步骤 3：每发现一个 Origin 差异，先添加聚焦的失败回归测试，再做最小适配器修正；保持固定命令、注册表定位、清理与错误映射。**

- [ ] **步骤 4：同时编写中英文分析模板指南并运行最终验证。**

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration -v -s
git diff --check
```

预期：零失败、无空白错误、全部验收产物非空、源哈希不变。

- [ ] **步骤 5：提交。**

```powershell
git add origin_mcp tests README-en.md README-zh.md docs/analysis-templates-en.md docs/analysis-templates-zh.md
git commit -m "test: verify complete Origin MCP phase one"
```
