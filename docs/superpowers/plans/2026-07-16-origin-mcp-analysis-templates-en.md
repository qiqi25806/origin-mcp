# Origin MCP Analysis and Templates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Origin-native smoothing, managed OTPU templates, and a complete Phase 1 MCP verification workflow.

**Architecture:** The analysis service validates smoothing parameters and calls a narrowly scoped adapter method that generates a fixed Origin X-Function command. Template storage pairs OTPU files with versioned JSON metadata and validates column roles before graph creation.

**Tech Stack:** The completed foundation and plotting stacks, plus the Origin `smooth` X-Function and OTPU graph templates.

## Global Constraints

- Complete the foundation and plotting plans first.
- Origin performs smoothing; Python only validates, orchestrates, and structures results.
- Original data columns remain unchanged; smoothing results use new columns and Origin analysis relationships.
- Only fixed, internally constructed LabTalk commands are permitted.
- Templates consist of paired OTPU and JSON metadata under the configured template directory.
- Maintain paired English and Chinese docs in the same commit.

---

### Task 1: Smoothing request models and service

**Files:**
- Modify: `origin_mcp/models.py`
- Create: `origin_mcp/services/analysis.py`
- Modify: adapter protocol and fake adapter
- Create: `tests/unit/test_smoothing_service.py`

**Interfaces:**
- Produces: `SmoothMethod` enum `moving_average`, `savitzky_golay`, `lowess`; `SmoothRequest(plot_id, method, window=None, polynomial_order=None, fraction=None)`; `AnalysisService.smooth() -> SmoothResult`.

- [ ] **Step 1: Write failing method-specific validation tests**

Assert moving average requires a positive window; Savitzky-Golay requires an odd positive window and `order < window`; LOWESS requires `0 < fraction <= 1`; valid requests return a new result column ID and plot ID while preserving the original plot.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_smoothing_service.py -v`.

- [ ] **Step 3: Implement service and fixed adapter commands**

Resolve the plot binding, create a destination result column, then issue one of these internally constructed forms: `smooth iy:=<range> method:=aav npts:=<window> oy:=<dest>;`, `smooth iy:=<range> method:=sg npts:=<window> polyorder:=<order> oy:=<dest>;`, or `smooth iy:=<range> method:=lw prop:=prop span:=<fraction> oy:=<dest>;`. Add the result curve to the same graph, register the result column/report and plot, and return warnings from Origin.

- [ ] **Step 4: Verify GREEN and expose `origin_smooth_plot`**

Run unit and MCP tests.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests
git commit -m "feat: smooth Origin plots with native analysis"
```

### Task 2: Managed template metadata store

**Files:**
- Create: `origin_mcp/services/templates.py`
- Create: `origin_mcp/template_models.py`
- Modify: adapter protocol and fake adapter
- Create: `tests/unit/test_template_store.py`

**Interfaces:**
- Produces: `TemplateMetadata(schema_version=1, name, description, x_roles, y_roles, default_theme, created_at, origin_version)`; `save_template(graph_id, name, description, roles, overwrite=False)`; `list_templates()`; `create_from_template(template_name, sheet_id, bindings)`.

- [ ] **Step 1: Write failing metadata and safety tests**

Assert saving creates `name.otpu` and `name.template.json`; duplicate names fail without overwrite; listing ignores incomplete pairs and warns; path-like names such as `../escape` are rejected; missing column roles return `TEMPLATE_INCOMPATIBLE`; a failed adapter save removes any temporary metadata file.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_template_store.py -v`.

- [ ] **Step 3: Implement atomic paired storage**

Restrict names to `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`. Validate both targets with `PathPolicy`; write JSON to a same-directory temporary file using UTF-8 and `json.dumps(..., ensure_ascii=False, indent=2)`; ask the adapter to save OTPU; atomically replace JSON only after OTPU succeeds. On overwrite, replace only the exact same-stem pair. Validate schema version and bindings before loading a template.

- [ ] **Step 4: Verify GREEN**

Run unit tests.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/services/templates.py origin_mcp/template_models.py origin_mcp/adapters tests/unit/test_template_store.py
git commit -m "feat: manage Origin graph templates"
```

### Task 3: Template adapter and MCP tools

**Files:**
- Modify: `origin_mcp/adapters/originpro.py`
- Modify: `origin_mcp/app.py`
- Create: `tests/mcp/test_analysis_template_tools.py`

**Interfaces:**
- Produces the four analysis/template MCP tools `origin_smooth_plot`, `origin_save_template`, `origin_create_from_template`, and `origin_list_templates`.

- [ ] **Step 1: Write failing MCP schema and workflow tests**

List tools and assert all four analysis/template tool names. Through the fake adapter, smooth a plot, save a template, list it, and create a second graph from the template. Assert every response uses the standard envelope and all object IDs resolve through `origin_list_objects`.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/mcp/test_analysis_template_tools.py -v`.

- [ ] **Step 3: Implement handlers and Origin OTPU operations**

Handlers construct typed requests and delegate to services. In `OriginProAdapter`, activate the graph by its stored short name immediately before the fixed save-template command, verify the expected OTPU path exists afterward, and create a graph with `op.new_graph(template=str(otpu_path))` before binding validated source columns. Do not expose activation or LabTalk as public MCP tools.

- [ ] **Step 4: Verify GREEN**

Run all unit and MCP tests.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests/mcp/test_analysis_template_tools.py
git commit -m "feat: expose Origin analysis and template tools"
```

### Task 4: Complete reduced Phase 1 Origin integration acceptance workflow

**Files:**
- Create: `tests/integration/test_origin_phase1_acceptance.py`
- Create: `docs/analysis-templates-en.md`
- Create: `docs/analysis-templates-zh.md`
- Modify: `README-en.md`
- Modify: `README-zh.md`

**Interfaces:**
- Produces: one test covering every Phase 1 acceptance criterion and paired user guidance.

- [ ] **Step 1: Write the failing end-to-end acceptance test**

Start visible Origin; import the CSV fixture; create a line-symbol graph; run Savitzky-Golay smoothing; inspect results; edit appearance; save OPJU; export PNG, TIFF, PDF, and SVG; save OTPU plus JSON metadata; reuse the template with XLSX data; reject an outside-root path; reject an existing output without overwrite; assert source hashes unchanged; explicitly save or discard and close.

- [ ] **Step 2: Verify RED**

Run: `$env:ORIGIN_MCP_RUN_INTEGRATION='1'; & 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_phase1_acceptance.py -v -s`.

Expected: FAIL at the first production-adapter discrepancy.

- [ ] **Step 3: Correct adapter discrepancies with regression tests**

For each observed Origin error, first add a focused failing unit or integration regression test, then make the smallest adapter correction. Preserve fixed command construction, registry lookup, cleanup, and error mapping.

- [ ] **Step 4: Write paired guides and run final verification**

Both guides document all smoothing parameters, template metadata, failure behavior, and examples. Run:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration -v -s
git diff --check
```

Expected: zero test failures, no diff whitespace errors, all acceptance artifacts non-empty, and source hashes unchanged.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests README-en.md README-zh.md docs/analysis-templates-en.md docs/analysis-templates-zh.md
git commit -m "test: verify complete Origin MCP phase one"
```
