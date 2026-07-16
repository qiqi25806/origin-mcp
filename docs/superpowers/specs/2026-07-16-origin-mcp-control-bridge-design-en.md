# Origin MCP Control Bridge Design

## 1. Goal

Build a local Python MCP server that controls OriginPro 2026 on Windows through the official `originpro` package and Origin's COM Automation interface. Phase 1 must make an independently launched Origin session reliable before a later phase adds attachment to an already-running interactive Origin instance.

The server must import experimental data, create common two-dimensional plots, inspect graph objects and their source data, run native Origin smoothing and fitting, edit graph appearance, save Origin projects, export figures, and save and reuse Origin graph templates.

## 2. Phase 1 Scope

### 2.1 Included capabilities

- Start, inspect, and close an independent Origin session.
- Import CSV and XLSX data, including worksheet selection, header handling, column ranges, and X/Y column roles.
- Create line, scatter, line-and-symbol, column, area, histogram, box, and multi-curve plots.
- Inspect graph pages, layers, plots, source columns, axis ranges, styles, missing values, and descriptive statistics.
- Smooth source data with moving average, Savitzky-Golay, and LOWESS methods.
- Fit source data with linear, polynomial order 2 through 6, single-exponential, and single-peak Gaussian models.
- Edit canvas size, axes, fonts, titles, legends, grids, line colors, line styles, line widths, and symbols.
- Save OPJU projects.
- Export PNG, TIFF, PDF, and SVG figures with explicit size, DPI, and background settings where the format supports them.
- Save Origin OTPU graph templates with MCP-managed metadata and create new graphs from those templates.
- Provide publication, presentation, minimal, and Origin-default built-in style themes.

### 2.2 Deferred capabilities

- Attaching to and editing an Origin instance that the user opened manually.
- Heatmaps, contour plots, three-dimensional surfaces, error bars, double-Y graphs, and peak analysis.
- Arbitrary LabTalk or arbitrary Python execution exposed as MCP tools.
- Pixel-based interpretation of exported graph images.
- Concurrent control of multiple Origin processes.

The internal session and adapter interfaces must allow the deferred attach mode and additional plot and analysis types to be added without changing the Phase 1 MCP object identifiers.

## 3. Chosen Architecture

Use a layered stdio MCP server with a single serialized Origin worker.

```text
Codex or another MCP client
          | MCP stdio
          v
Tool layer: schemas, validation, stable errors
          v
Service layer: data, plotting, analysis, styling, export, templates
          v
Origin adapter: originpro plus narrowly scoped LabTalk
          v
One independently launched OriginPro session
```

This architecture isolates COM-specific behavior behind a testable adapter. It avoids the maintenance problems of calling `originpro` directly from every MCP tool and avoids the installation and authentication complexity of a separate socket or HTTP daemon.

The server runs in a dedicated Anaconda environment created from the repository's `environment.yml`. The default environment name is `origin-mcp`. The environment contains the MCP SDK, `originpro`, data-reading dependencies, validation dependencies, and the test runner. It must use 64-bit Python because the installed OriginPro is 64-bit.

## 4. Package Structure

```text
origin_mcp/
  __init__.py
  server.py             # stdio entry point and MCP tool registration
  config.py             # TOML loading and normalized configuration
  models.py             # request, result, enum, and error models
  security.py           # allowed-root and overwrite enforcement
  sessions.py           # Origin lifecycle, dirty state, timeout, and lock
  registry.py           # MCP IDs mapped to Origin object names
  adapters/
    __init__.py
    base.py              # adapter protocol and adapter-level result types
    originpro.py         # originpro and narrowly scoped LabTalk implementation
  services/
    __init__.py
    data.py              # CSV and XLSX import workflows
    plotting.py          # common two-dimensional plot creation
    analysis.py          # inspection, smoothing, and fitting
    styling.py           # partial style updates and built-in themes
    export.py            # project and figure output
    templates.py         # OTPU plus metadata catalog
tests/
  unit/                  # tests using an in-memory fake adapter
  integration/           # tests requiring local OriginPro 2026
  mcp/                   # stdio protocol smoke tests
origin_templates/        # default managed template directory
environment.yml
origin-mcp.example.toml
```

Each service depends only on the adapter protocol, registry, and the configuration objects that it needs. Only `adapters/originpro.py` imports `originpro` directly.

## 5. Session and Object Model

Phase 1 supports one active independent Origin session per MCP server process. All Origin operations acquire one session lock and execute serially because COM and the Origin active-page model are not treated as concurrency-safe.

The server assigns stable process-local identifiers rather than asking callers to rely on the active Origin window:

```json
{
  "session_id": "session-001",
  "book_id": "book-001",
  "sheet_id": "sheet-001",
  "graph_id": "graph-001",
  "plot_ids": ["plot-001", "plot-002"]
}
```

The registry stores each MCP identifier's object type, session identifier, Origin short name, parent identifier, and creation metadata. IDs remain valid only for the lifetime of their Origin session. If Origin exits unexpectedly, all IDs for that session become invalid and are not reused after restart.

The session may be visible or hidden, with visible mode as the default during Phase 1 development and integration tests. Every operation has a configurable timeout. A timeout reports the responsiveness and dirty state of Origin; it does not automatically kill Origin or discard the project.

## 6. MCP Tools

### 6.1 Session tools

- `origin_start_session`: start an independent visible or hidden Origin process and return version and session information.
- `origin_get_status`: return Origin version, process responsiveness, current project path, dirty state, and registered object counts.
- `origin_close_session`: close only after the caller chooses to save or explicitly discard unsaved changes.

### 6.2 Data and object tools

- `origin_import_data`: import CSV or XLSX data and return book, sheet, columns, row count, and column-role information.
- `origin_list_objects`: list registered workbooks, worksheets, graph pages, layers, plots, and analysis reports.

### 6.3 Plot and analysis tools

- `origin_create_plot`: create one of the supported Phase 1 plot types from registered source columns.
- `origin_inspect_graph`: return graph structure, source bindings, style properties, axis ranges, missing-value counts, and descriptive source-data statistics.
- `origin_smooth_plot`: run an Origin-native smoothing method, preserve the original data, create result columns, and add a result curve.
- `origin_fit_plot`: run an Origin-native fit and return parameter estimates, standard errors, confidence intervals, R-squared, adjusted R-squared, residual statistics, report identifiers, and fitted-curve identifiers.

### 6.4 Style, output, and template tools

- `origin_edit_graph`: apply partial graph updates; omitted properties remain unchanged.
- `origin_export_graph`: export a registered graph to PNG, TIFF, PDF, or SVG.
- `origin_save_project`: save the active project as OPJU.
- `origin_save_template`: save a graph as OTPU plus MCP metadata.
- `origin_create_from_template`: validate column roles, load an OTPU template, and bind new source data.
- `origin_list_templates`: list managed templates, metadata, compatibility information, and required column roles.

Every tool returns a consistent envelope:

```json
{
  "ok": true,
  "data": {},
  "warnings": [],
  "origin_messages": []
}
```

Failures use stable codes including `PATH_NOT_ALLOWED`, `FILE_EXISTS`, `SESSION_UNAVAILABLE`, `SESSION_DIRTY`, `ORIGIN_ERROR`, `OBJECT_NOT_FOUND`, `INVALID_PARAMETER`, `OPERATION_TIMEOUT`, and `TEMPLATE_INCOMPATIBLE`, plus a readable Chinese message.

## 7. File Safety and Configuration

All filesystem inputs and outputs are resolved to absolute normalized paths before use. A path is permitted only when it is equal to or below a configured `allowed_roots` entry. Symlink and relative-path resolution must not allow a caller to escape an allowed root.

The initial configuration permits only this repository:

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

Save, export, and template tools reject an existing target unless the caller explicitly supplies `overwrite=true`. That flag applies only to the exact target named in the request. Tools return all paths actually written.

No import or analysis tool modifies the source CSV or XLSX file. Analysis outputs go to new Origin columns and report sheets. Logging records tool names, durations, messages, and object IDs, but not complete experimental datasets.

## 8. Plot, Analysis, and Styling Semantics

`origin_create_plot` accepts one X column and one or more Y columns where the plot type permits multiple curves. It creates a new graph unless a future extension explicitly adds a target layer. A caller can select a built-in theme or supply an initial partial style.

Smoothing methods have these Phase 1 parameters:

- Moving average: positive integer window size.
- Savitzky-Golay: odd positive window size and polynomial order smaller than the window size.
- LOWESS: local data fraction greater than zero and no greater than one.

The default behavior retains the original plot and adds the smoothed result. Origin-native result columns and analysis relationships remain in the OPJU project.

Fit methods have these Phase 1 parameters:

- Linear regression.
- Polynomial regression of order 2 through 6.
- Single-exponential regression.
- Single-peak Gaussian regression.

Origin performs the fit. The service converts its report into a stable structured result while retaining Origin report sheets and fitted curves.

Graph inspection is object- and source-data-based. It does not infer meaning from exported pixels. Graph editing changes only properties present in the request. Built-in themes are `publication`, `presentation`, `minimal`, and `origin_default`.

## 9. Template Model

Each managed template has an Origin OTPU file and a same-stem JSON metadata file:

```text
origin_templates/
  force_time.otpu
  force_time.template.json
```

Metadata contains a stable template name, description, required X/Y column roles, default theme, creation timestamp, Origin version, and MCP template-schema version. Template creation rejects duplicate names unless `overwrite=true` is explicit. Template reuse validates source column roles before creating a graph and reports missing or incompatible roles without partially registering a graph.

## 10. Failure Recovery

- Import failure leaves the source file unchanged and does not retain half-registered MCP objects.
- Plot or analysis failure removes temporary pages created solely by that failed operation when safe to do so, while preserving pre-existing objects.
- Unexpected Origin exit invalidates every object identifier in the affected session.
- MCP shutdown does not silently close an Origin session with unsaved changes.
- A timed-out operation does not trigger an automatic process kill.
- Phase 1 does not expose arbitrary LabTalk or Python execution, so callers cannot bypass path and overwrite controls through a general-purpose command tool.

## 11. Testing Strategy

### 11.1 Unit tests

An in-memory fake adapter verifies request validation, allowed-root enforcement, path traversal rejection, overwrite behavior, ID registration, invalidation after session loss, style merging, template metadata, tool result envelopes, and stable error mapping without starting Origin.

### 11.2 Origin integration tests

Tests marked as requiring OriginPro 2026 run on the local Windows machine and verify:

1. Start an independent Origin session.
2. Import small CSV and XLSX fixtures derived from repository data.
3. Create a basic multi-curve plot.
4. Run one moving or Savitzky-Golay smoothing operation.
5. Run one linear fit and inspect its structured results.
6. Modify title, font, color, and line width.
7. Save an OPJU project.
8. Export PNG, TIFF, PDF, and SVG.
9. Save an OTPU template and reuse it with a second fixture.
10. Close the session using an explicit save or discard choice.

### 11.3 MCP smoke test

A subprocess starts the stdio server, initializes MCP, lists the tools, executes a complete small workflow, checks the JSON envelopes and stable errors, and closes the server cleanly.

## 12. Phase 1 Acceptance Criteria

- All unit tests pass in the `origin-mcp` Anaconda environment.
- The Origin integration workflow produces an editable OPJU project, Origin-native smoothing and fitting results, an OTPU template, and PNG, TIFF, PDF, and SVG exports from one CSV fixture.
- The source fixture bytes remain unchanged.
- A path outside `allowed_roots` is rejected with `PATH_NOT_ALLOWED`.
- An existing output is rejected with `FILE_EXISTS` unless the request explicitly uses `overwrite=true`.
- Every returned object ID resolves to the intended Origin object without depending on the active window.
- Closing a dirty session requires an explicit save or discard choice.

## 13. Phase 2 Direction

Phase 2 adds explicit attachment to a manually opened Origin session through an `origin_attach_session` tool, with an import step that registers existing Origin objects into the MCP registry. It may then add heatmaps, contour plots, three-dimensional surfaces, error bars, double-Y plots, and peak analysis while preserving the Phase 1 identifiers, safety policy, result envelopes, and adapter boundary.

## 14. Documentation Language Policy

Project design specifications, implementation plans, README files, installation instructions, configuration references, and end-user guides must be maintained in paired Chinese and English versions. Paired files use the same base name followed by `-zh.md` and `-en.md`. The two versions must describe the same behavior, constraints, commands, and acceptance criteria. A change to either version is incomplete until the matching version is updated in the same commit.
