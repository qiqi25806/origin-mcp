# Origin MCP foundation

Origin MCP is a Windows stdio MCP server for controlling one independent OriginPro session. The foundation release deliberately exposes only four session tools; it does not attach to an Origin instance that the user already has open and it does not expose arbitrary Python or LabTalk execution.

For the complete setup and troubleshooting procedure, see [docs/install-en.md](docs/install-en.md).

## Requirements

- Windows with a compatible 64-bit OriginPro installation.
- The fixed Anaconda root is `E:\Anaconda`; the environment is named `origin-mcp`.
- The foundation pins stable MCP v1 as `mcp[cli]==1.28.1` and excludes MCP v2 prereleases.
- To open an interactive Anaconda prompt, use exactly:

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

Automation must not rely on activation or `PATH`. It must call `E:\Anaconda\Scripts\conda.exe` by absolute path. Before reporting that Conda is unavailable, run:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
```

## Install and configure

From the repository root, create the environment, or update it if it already exists, then install this checkout:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

Run only one of the first two environment commands. Copy the example configuration and edit its paths for this checkout:

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_workspace\origin_templates
```

The example contains `[origin]`, `[files]`, and `[templates]` sections. Its narrow defaults are `allowed_roots = ["origin_workspace"]` and `directory = "origin_workspace/origin_templates"`. Relative paths resolve from the configuration file's directory. The command above creates both the workspace and its template directory; the repository root and `.git` remain outside the allowed filesystem boundary.

## Start the stdio server

```powershell
$env:ORIGIN_MCP_CONFIG = (Resolve-Path .\origin-mcp.toml).Path
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp python -m origin_mcp.server
```

`--no-capture-output` is required when launching the stdio server through `conda run`; without it, Conda can buffer the MCP protocol stream. The server reserves stdout for MCP traffic. Configure an MCP client with the same absolute executable, arguments, working directory, and `ORIGIN_MCP_CONFIG` environment variable.

## Foundation tools

- `origin_start_session`: starts a new server-owned Origin process. `visible` overrides the configured visibility for this start. It never attaches to an existing Origin session and refuses a second start until the owned session is closed or cleaned up.
- `origin_get_status`: reports liveness, Origin version, visibility, project path, dirty state, ownership, and registered-object counts.
- `origin_list_objects`: lists registered objects from the current session, optionally filtered by `book`, `sheet`, `graph`, `layer`, `plot`, or `report`. Foundation starts with no import or graph tools, so the list is normally empty.
- `origin_close_session`: requires `action=save`, `action=discard`, or `action=cancel`. Save requires `save_path`, validates it, saves, then closes; discard closes without saving; cancel leaves a clean session open but returns `SESSION_DIRTY` for an unsaved dirty session.

Each server process owns its independent session and does not reuse the user's interactive Origin process. Object IDs are valid only for the session that created them. Always close explicitly before stopping the MCP client.

## Filesystem and overwrite safety

All configured and requested paths are normalized and must equal or be below a configured `allowed_roots` entry. Inputs outside those roots are rejected with `PATH_NOT_ALLOWED`. Existing output targets are rejected with `FILE_EXISTS` when `overwrite_by_default = false`. The foundation close tool has no per-call overwrite flag: use a new save path, or change the configuration only after consciously authorizing that broader default. These controls do not provide permission to expose sensitive directories as allowed roots.

## Verify

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v
```

The integration test is opt-in because it launches a visible, independent real Origin instance. Its `finally` block explicitly closes that instance with discard semantics.

## Troubleshooting

First run `& 'E:\Anaconda\Scripts\conda.exe' --version`; do not claim Conda is missing until this absolute path has been tested. If imports fail, install this checkout with the editable-install command above. If an MCP client hangs during initialization, confirm that `--no-capture-output` is present and that no logging is being sent to stdout. If configuration loading fails, verify `ORIGIN_MCP_CONFIG`, every `allowed_roots` path, and the existing template directory. Phase 1 cannot attach to or recover ownership from a previous server process. If the server/stdio process is gone and its Origin instance remains, identify and manually close only the independent Origin instance launched by this bridge; never close unrelated user sessions. Closing it without saving discards unsaved work, so save needed work manually in that independent Origin UI before closing it.
