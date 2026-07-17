# Origin smoothing and graph templates

This guide covers the Phase 1 smoothing and managed-template workflow. It operates only on registered objects in one independent, serialized Origin session. Phase 1 does not provide fitting.

## Smooth a registered curve

Call `origin_smooth_plot` with a registered `plot_id` and exactly the parameters required by one method:

| Method | Required parameters | Validation |
| --- | --- | --- |
| `moving_average` | `window` | Strict positive integer; `polynomial_order` and `fraction` are forbidden. |
| `savitzky_golay` | `window`, `polynomial_order` | `window` is a strict positive odd integer; `polynomial_order` is a strict integer with `0 <= polynomial_order < window`; `fraction` is forbidden. |
| `lowess` | `fraction` | Strict finite integer or float with `0 < fraction <= 1`; `window` and `polynomial_order` are forbidden. |

Example:

```json
{
  "plot_id": "plot-001",
  "method": "savitzky_golay",
  "window": 5,
  "polynomial_order": 2
}
```

Smoothing preserves the source worksheet column and original curve. It creates a uniquely named result column in the same worksheet and adds a new result curve to the same graph layer. The result returns the source plot ID, result column ID, result plot ID, method, and an optional report ID. Use `origin_inspect_graph` to verify both curves, their source bindings, styles, and statistics.

## Save a managed graph template

`origin_save_template` saves the registered graph as a managed `.otpu` plus a UTF-8 `.template.json` metadata file. Callers provide a safe template name, not a filesystem path.

```json
{
  "graph_id": "graph-001",
  "name": "force-smoothed",
  "description": "Raw and smoothed force",
  "x_roles": ["time"],
  "y_roles": ["raw_force", "smoothed_force"],
  "default_theme": "publication",
  "overwrite": false
}
```

The graph must have exactly one registered layer and at least one registered plot. All plots must share one X binding. `x_roles` must therefore contain zero or one role, and `y_roles` must contain exactly one role per plot. Roles must be safe, unique identifiers and X/Y role sets cannot overlap.

The metadata contains `schema_version`, `name`, `description`, `x_roles`, `y_roles`, `default_theme`, timezone-aware `created_at`, and the exact `origin_version`. Template names are unique case-insensitively. An existing pair is rejected unless the call explicitly sets `overwrite: true`; the global overwrite default does not silently replace a managed template.

The configured template directory must be inside an allowed root and cannot be a link or reparse point. Names reject traversal, separators, unsafe characters, and Windows reserved path names. Temporary and backup files stay inside the managed directory, and save is committed as an OTPU/JSON pair.

## List and reuse templates

`origin_list_templates` takes an empty object:

```json
{}
```

It returns valid pairs and warnings. Incomplete pairs, empty or malformed files, metadata/filename mismatches, unsafe entries, and case-insensitive name conflicts are ignored with warnings rather than presented as usable templates. `compatible` is true only when the stored Origin version exactly matches the current session.

To reuse a template, import a worksheet first and bind every declared role exactly once:

```json
{
  "template_name": "force-smoothed",
  "sheet_id": "sheet-002",
  "bindings": {
    "time": "Time",
    "raw_force": "Force",
    "smoothed_force": "Aux"
  }
}
```

`origin_create_from_template` rejects missing or extra roles, duplicate target columns, absent worksheet columns, changed template pairs, plot-count mismatches, and Origin-version incompatibility. On success it creates and registers a new graph, layer, plots, and exact source bindings. It does not mutate the template or source data.

## Success and error envelopes

All four tools return the standard envelope. Success uses `{"ok": true, "data": ..., "warnings": [...], "origin_messages": [...], "error": null}`. Domain failures remain normal MCP results with `ok: false`, `data: null`, and a stable `error.code` and message. Typical codes include `INVALID_PARAMETER`, `OBJECT_NOT_FOUND`, `FILE_EXISTS`, `PATH_NOT_ALLOWED`, `TEMPLATE_INCOMPATIBLE`, `SESSION_UNAVAILABLE`, and `ORIGIN_ERROR`.

Unknown fields and wrong JSON types are rejected. The tools never accept arbitrary Python, LabTalk, template paths, or commands.

## Session lifecycle and Phase 1 boundary

The server starts and owns a new Origin process; it cannot connect to an Origin window that is already open. Operations are serialized. When finished, call `origin_close_session` explicitly with `action: "discard"`, or with `action: "save"` plus a validated `.opju` path. `action: "cancel"` keeps a clean session open and rejects a dirty one. Saving a project without closing does not end the session.

Phase 1 includes smoothing and managed templates, but no linear, polynomial, exponential, Gaussian, or other fitting tool.
