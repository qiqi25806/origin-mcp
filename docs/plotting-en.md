# Origin data and plotting workflow

This guide covers the supported CSV/XLSX import-to-export workflow. It uses one independent, serialized Origin session and only registered MCP object IDs.

## Start and import

Start a visible or hidden independent session with `origin_start_session`. Only one server-owned session may be active at a time.

`origin_import_data` accepts these fields:

| Field | CSV | XLSX |
| --- | --- | --- |
| `path` | Required `.csv` path | Required `.xlsx` path |
| `worksheet` | Optional target Origin sheet name | Sheet name or zero-based sheet index to read; defaults to the first sheet |
| `header_row` | Zero-based header row; default `0` | Zero-based header row; default `0` |
| `columns` | Optional ordered subset of column names | Optional ordered subset of column names |
| `x` | Optional X-role column | Optional X-role column |
| `y` | Zero or more Y-role columns | Zero or more Y-role columns |

Selected columns and role names must exist. A column cannot be both X and Y, and Y roles cannot contain duplicates. Import reads the source and creates a new Origin workbook and worksheet; it never modifies the CSV or XLSX bytes. The result returns registered `book_id` and `sheet_id` values plus the imported schema.

Example:

```json
{
  "path": "origin_workspace/force-small.xlsx",
  "worksheet": "XlsxData",
  "header_row": 0,
  "columns": ["Time", "Force", "Aux"],
  "x": "Time",
  "y": ["Force", "Aux"]
}
```

## Create one of eight plot types

Call `origin_create_plot` with a registered `sheet_id`, a plot type, column names, and an optional title and theme.

| Plot type | X requirement | Y requirement |
| --- | --- | --- |
| `line` | Exactly one X | Exactly one Y |
| `scatter` | Exactly one X | Exactly one Y |
| `line_symbol` | Exactly one X | Exactly one Y |
| `column` | Exactly one X | Exactly one Y |
| `area` | Exactly one X | Exactly one Y |
| `histogram` | No X | Exactly one Y |
| `box` | No X | Exactly one Y |
| `multi_curve` | Exactly one X | One or more Y columns |

The result registers and returns a graph ID, layer ID, plot IDs, and source bindings. Keep using these IDs; do not substitute Origin names.

```json
{
  "sheet_id": "sheet-001",
  "plot_type": "multi_curve",
  "x": "Time",
  "y": ["Force", "Aux"],
  "title": "Force workflow",
  "theme": "origin_default"
}
```

## Inspect source bindings and statistics

`origin_inspect_graph(graph_id)` resolves the registered graph and reads its live layers, plots, axes, and plot styles. Each plot includes its registered source `sheet_id`, X/Y column binding, and descriptive statistics computed from the source Y values: point count, missing count, minimum, maximum, mean, and sample standard deviation. Only finite numeric values contribute to numeric statistics; missing, non-numeric, NaN, and infinite values count as missing. Inspection does not infer values from exported pixels.

## Themes and partial style patches

`origin_edit_graph` supports the built-in themes `publication`, `presentation`, `minimal`, and `origin_default`. When both `theme` and `patch` are supplied, the complete theme is applied first and explicit patch fields override it. A patch is partial: every omitted field remains unchanged.

The following example changes only the title, font, plot color, and line width:

```json
{
  "graph_id": "graph-001",
  "patch": {
    "title": "Styled force workflow",
    "font_family": "Times New Roman",
    "line_color": "#3366CC",
    "line_width": 2.5
  }
}
```

## Save and export safely

All input and output paths must resolve inside a configured allowed root. Output parent directories must already exist. Saving and exporting require registered graph identities where applicable and never select a graph only because it is active.

`origin_save_project` writes a non-empty `.opju` without closing the session. `origin_export_graph` writes the exact registered graph as PNG (`.png`), TIFF (`.tif` or `.tiff`), PDF (`.pdf`), or SVG (`.svg`). The format and extension must match.

Existing outputs are rejected unless that call explicitly supplies `"overwrite": true`, even when a configuration default permits overwrite:

```json
{"path": "origin_workspace/results/force.opju", "overwrite": true}
```

```json
{
  "graph_id": "graph-001",
  "path": "origin_workspace/results/force.png",
  "format": "png",
  "width": 1200,
  "overwrite": true
}
```

Raster `width` is an optional pixel width for PNG/TIFF. The installed `originpro 1.1.15` path rejects `dpi`, `height`, and `transparent=true`; it does not silently ignore them. PDF/SVG additionally reject `width` because vector output has no supported pixel-width mapping.

## Close the independent session explicitly

Use `origin_close_session` when finished:

- `{"action": "discard"}` closes the server-owned Origin process and discards unsaved changes.
- `{"action": "save", "save_path": "origin_workspace/results/final.opju"}` saves to a validated path and then closes.
- `{"action": "cancel"}` leaves the session open and succeeds only when it is clean.

Calling `origin_save_project` alone saves but does not close. A close operation may terminate only the independent Origin process owned by this server session.
