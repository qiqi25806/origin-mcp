# Origin MCP Data and Plotting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the foundation server with safe CSV/XLSX import, basic two-dimensional plotting, graph inspection and styling, project saving, and PNG/TIFF/PDF/SVG export.

**Architecture:** Focused services validate requests and use the adapter protocol; they never depend on the active Origin window. The production adapter maps registered names to `originpro` objects, while fake-adapter tests prove behavior without Origin.

**Tech Stack:** The approved foundation stack plus pandas and openpyxl from `environment.yml`.

## Global Constraints

- Complete the foundation plan first.
- Never modify source CSV/XLSX bytes.
- All paths pass through `PathPolicy`; outputs require explicit overwrite.
- Every created object is registered and returned by MCP ID.
- Graph edits are partial updates: omitted fields remain unchanged.
- Maintain paired English and Chinese docs in the same commit.

---

### Task 1: Data import service and adapter contract

**Files:**
- Create: `origin_mcp/services/__init__.py`
- Create: `origin_mcp/services/data.py`
- Modify: `origin_mcp/adapters/base.py`
- Modify: `origin_mcp/adapters/fake.py`
- Modify: `origin_mcp/adapters/originpro.py`
- Create: `tests/unit/test_data_service.py`

**Interfaces:**
- Produces: `ImportRequest(path, worksheet=None, header_row=0, columns=None, x=None, y=[])`; `DataService.import_data(request) -> ImportResult`; adapter `import_table(frame, book_name, sheet_name) -> ImportedSheet`.

- [ ] **Step 1: Write failing CSV/XLSX import tests**

Create temporary CSV and XLSX files, record their SHA-256 hashes, import through `DataService` with `FakeOriginAdapter`, and assert returned `book-001`, `sheet-001`, column names, row count, X/Y roles, and unchanged hashes. Add rejection tests for missing columns and unsupported extensions.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_data_service.py -v`.

Expected: FAIL because `DataService` is missing.

- [ ] **Step 3: Implement minimal import flow**

Validate the input path with `PathPolicy.require_input`; use `pandas.read_csv` or `pandas.read_excel(sheet_name=...)`; apply column selection; validate role names; send a copy to the adapter; register book and sheet only after adapter success. In `OriginProAdapter`, create a sheet with `op.new_sheet('w')`, call `wks.from_df(frame, addindex=False)`, and set column designations with `wks.cols_axis()` when roles are provided.

- [ ] **Step 4: Verify GREEN and add MCP handler**

Run unit tests, then register `origin_import_data` in `app.py` and extend the MCP tool-list test.

Expected: unit tests PASS and the tool returns a structured import result.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp/services origin_mcp/adapters origin_mcp/app.py tests
git commit -m "feat: import CSV and Excel data into Origin"
```

### Task 2: Basic plot creation

**Files:**
- Create: `origin_mcp/services/plotting.py`
- Modify: `origin_mcp/models.py`
- Modify: all adapter implementations
- Create: `tests/unit/test_plotting_service.py`

**Interfaces:**
- Produces: `PlotType` enum with `line`, `scatter`, `line_symbol`, `column`, `area`, `histogram`, `box`, `multi_curve`; `CreatePlotRequest(sheet_id, plot_type, x, y, title=None, theme='publication')`; `PlottingService.create_plot() -> GraphResult`.

- [ ] **Step 1: Write parameterized failing tests for all eight types**

For each `PlotType`, register a fake sheet, create a plot, and assert one graph plus the expected number of plot IDs. Assert multi-curve accepts multiple Y columns, while histogram and box do not require X. Assert missing source columns return `INVALID_PARAMETER`.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_plotting_service.py -v`.

Expected: FAIL because plot types and service are missing.

- [ ] **Step 3: Implement plotting service and Origin mapping**

Map plot types to Origin templates and plot codes in one constant owned by `OriginProAdapter`; create graphs with `op.new_graph(template=...)`; add plots with `graph[0].add_plot(wks, coly=..., colx=..., type=...)`; call `rescale()`; set the title only when provided; register graph, layer, and plots after success. Never locate the target through `%H` alone.

- [ ] **Step 4: Verify GREEN and MCP exposure**

Run unit tests and extend MCP tests for `origin_create_plot` using the fake adapter.

Expected: all eight types pass unit validation and appear in the generated tool schema.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests
git commit -m "feat: create basic Origin plots"
```

### Task 3: Graph inspection and descriptive statistics

**Files:**
- Create: `origin_mcp/services/inspection.py`
- Modify: adapter protocol and implementations
- Create: `tests/unit/test_inspection_service.py`

**Interfaces:**
- Produces: `GraphInspection` containing graph, layers, plots, bindings, axis ranges, styles, point counts, missing counts, min, max, mean, and standard deviation; MCP tool `origin_inspect_graph`.

- [ ] **Step 1: Write failing inspection tests**

Seed the fake adapter with X `[0, 1, 2]` and Y `[1, None, 5]`; assert point count 3, missing count 1, min 1, max 5, mean 3, source binding, and style fields. Assert an unknown graph ID raises `OBJECT_NOT_FOUND`.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_inspection_service.py -v`.

- [ ] **Step 3: Implement object-first inspection**

Resolve graph and plot IDs through the registry. Ask the adapter for structure and source data; compute descriptive statistics on finite values only; return no pixel-derived claims. Add the MCP handler.

- [ ] **Step 4: Verify GREEN**

Run unit and MCP tests.

Expected: inspection result matches the seeded source data.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests
git commit -m "feat: inspect Origin graphs and source data"
```

### Task 4: Partial graph styling and built-in themes

**Files:**
- Create: `origin_mcp/services/styling.py`
- Create: `origin_mcp/themes.py`
- Modify: adapter protocol and implementations
- Create: `tests/unit/test_styling_service.py`

**Interfaces:**
- Produces: `GraphStylePatch` with optional canvas, axis, font, title, legend, grid, line, and symbol fields; themes `publication`, `presentation`, `minimal`, `origin_default`; MCP tool `origin_edit_graph`.

- [ ] **Step 1: Write failing merge tests**

Assert applying `{"font_family": "Arial"}` changes only the font; assert a theme is applied before explicit patch fields; assert unknown fields are rejected by Pydantic and invalid color strings return `INVALID_PARAMETER`.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_styling_service.py -v`.

- [ ] **Step 3: Implement partial patches**

Use models whose fields default to `None` and `model_dump(exclude_none=True)`. Merge `theme -> explicit patch`; adapter updates graph page size, axis objects, label objects, and plot properties only for present keys. Preserve all omitted properties.

- [ ] **Step 4: Verify GREEN and expose tool**

Run unit and MCP tests.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests
git commit -m "feat: edit Origin graph appearance"
```

### Task 5: Project save and graph export

**Files:**
- Create: `origin_mcp/services/export.py`
- Modify: adapter protocol and implementations
- Create: `tests/unit/test_export_service.py`

**Interfaces:**
- Produces: `ExportFormat` enum `png`, `tiff`, `pdf`, `svg`; `ExportRequest(graph_id, path, format, dpi=None, width=None, height=None, transparent=False, overwrite=False)`; MCP tools `origin_export_graph` and `origin_save_project`.

- [ ] **Step 1: Write failing safety and format tests**

Assert all four formats call the fake adapter with normalized paths; existing targets fail without overwrite; format/extension mismatch fails; project save permits only `.opju`; adapter failure leaves no zero-byte destination registered as successful.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_export_service.py -v`.

- [ ] **Step 3: Implement output services**

Validate through `PathPolicy.require_output`. For raster formats call `GraphPage.save_fig`; for PDF/SVG use the documented Origin export X-Function through a private, fixed-command adapter method rather than accepting caller-supplied LabTalk. Return the exact written paths and settings. Call `op.save()` for OPJU.

- [ ] **Step 4: Verify GREEN and expose tools**

Run unit and MCP tests.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests
git commit -m "feat: save Origin projects and export graphs"
```

### Task 6: Origin plotting integration workflow and bilingual docs

**Files:**
- Create: `tests/fixtures/force-small.csv`
- Create: `tests/fixtures/force-small.xlsx`
- Create: `tests/integration/test_origin_plotting_workflow.py`
- Create: `docs/plotting-en.md`
- Create: `docs/plotting-zh.md`

**Interfaces:**
- Produces: one repeatable import-to-export workflow and paired user documentation.

- [ ] **Step 1: Write the integration test before completing adapter gaps**

The test hashes the CSV/XLSX fixtures, starts visible Origin, imports both, creates a multi-curve graph, inspects it, changes title/font/color/line width, saves OPJU, exports all four formats into a temporary allowed root, asserts every file exists and is non-empty, asserts source hashes are unchanged, then explicitly discards and closes.

- [ ] **Step 2: Verify RED**

Run with `ORIGIN_MCP_RUN_INTEGRATION=1`.

Expected: FAIL at the first unimplemented production-adapter operation.

- [ ] **Step 3: Complete only the adapter mappings required by the test**

Use exact Origin short names stored in the registry; add cleanup for pages created during a failed operation; map COM exceptions to `ORIGIN_ERROR` with Origin messages.

- [ ] **Step 4: Write paired docs and run full verification**

Both docs describe import schemas, plot types, inspection, style patches, save/export formats, and overwrite examples. Run `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v`, then the enabled integration workflow.

Expected: all tests PASS and all four exports are non-empty.

- [ ] **Step 5: Commit**

```powershell
git add origin_mcp tests docs/plotting-en.md docs/plotting-zh.md
git commit -m "test: verify Origin data and plotting workflow"
```
