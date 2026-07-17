# Origin MCP Phase 1
[![CI](https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE) [![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/) [![Version 0.1.0](https://img.shields.io/badge/version-0.1.0-blue.svg)](https://github.com/qiqi25806/origin-mcp/releases/tag/v0.1.0)

Origin MCP is a Windows stdio MCP server that controls one independent OriginPro session. Phase 1 supports safe data import, basic plotting and appearance editing, graph inspection, Origin-native smoothing, project/image export, and managed graph templates. It does not attach to an Origin instance that is already open, expose arbitrary Python or LabTalk, or provide fitting.

User guides:

- [Installation and configuration](docs/install-en.md)
- [Data, plotting, styling, inspection, save, and export](docs/plotting-en.md)
- [Smoothing and managed graph templates](docs/analysis-templates-en.md)
- [Contribution guide](CONTRIBUTING-en.md)

User-facing documentation is maintained in English and Chinese pairs in the same commit.

## Requirements and fixed Conda location

- Windows with a compatible, licensed 64-bit OriginPro installation.
- Anaconda is fixed at `E:\Anaconda`; the environment is `origin-mcp`.
- MCP v1 is pinned as `mcp[cli]==1.28.1`; MCP v2 prereleases are excluded.

## Origin preflight and licensing boundary

Before starting the bridge:

1. Install OriginPro separately, then launch OriginPro manually at least once.
2. Complete the license or network-license prompts and the User Files Folder prompt.
3. Confirm OriginPro opens normally for the Windows user that will run the bridge.
4. Use 64-bit Python 3.11 so Python and OriginPro have compatible bitness.

Python dependencies do not replace OriginPro or its license. The bridge does not store product keys or account credentials and does not inspect, modify, emulate, or bypass Origin licensing state. Origin startup automation failures return `ORIGIN_ERROR`; operations without a usable owned session return `SESSION_UNAVAILABLE`.

Interactive activation supplied by the user:

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

Automation must use the absolute executable and must not rely on activation or `PATH`. Before reporting that Conda is unavailable, run:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
```

## Install and configure

From the repository root, create the environment, or update the existing environment, then install this checkout:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

Run only one of the first two commands. Copy the example configuration and create its narrow workspace:

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_workspace\origin_templates
New-Item -ItemType Directory -Force .\origin_workspace\results
```

The example has `[origin]`, `[files]`, and `[templates]` sections. Relative paths resolve from the configuration file. Its safe defaults keep managed templates in `origin_workspace/origin_templates` and outputs in `origin_workspace/results`, both below the narrow `origin_workspace` allowed root. Keep `allowed_roots` narrow; adding a sensitive directory is an authorization decision, not a convenience setting.

### Pip fallback

Conda is recommended. If the fixed Conda workflow is not appropriate, use Windows 64-bit Python 3.11 with `requirements.txt`:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

This fallback installs Python dependencies only; it does not install OriginPro or provide an Origin license.

## Start the stdio server

```powershell
$env:ORIGIN_MCP_CONFIG = (Resolve-Path .\origin-mcp.toml).Path
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp python -m origin_mcp.server
```

`--no-capture-output` is required so Conda does not buffer the MCP protocol stream. Stdout is reserved for MCP traffic.

## Phase 1 tool surface

Session and registry:

- `origin_start_session`, `origin_get_status`, `origin_list_objects`, `origin_close_session`

Data and plotting:

- `origin_import_data`, `origin_create_plot`, `origin_inspect_graph`, `origin_edit_graph`

Analysis and output:

- `origin_smooth_plot`, `origin_export_graph`, `origin_save_project`

Managed templates:

- `origin_save_template`, `origin_list_templates`, `origin_create_from_template`

Object IDs are scoped to the session that created them. Always close explicitly with save or discard semantics before stopping the MCP client.

## Filesystem and overwrite safety

Inputs and outputs must resolve inside a configured allowed root. Existing project and export targets require explicit `overwrite: true`. Managed templates also require explicit per-call overwrite and are saved as a paired `.otpu` and `.template.json` inside the configured template directory. Unsafe template names and user-supplied template paths are rejected.

## Verify

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/unit tests/mcp -q
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/integration -v -s
```

Integration tests are opt-in because they launch visible, independent Origin instances. Each test closes only its owned instance in `finally` with discard semantics.

## Troubleshooting

First verify `E:\Anaconda\Scripts\conda.exe`. If imports fail, install this checkout into `origin-mcp`. If an MCP client hangs, confirm `--no-capture-output` and ensure logs are not written to stdout. If configuration fails, verify `ORIGIN_MCP_CONFIG`, all allowed roots, and the existing template directory.

The bridge cannot attach to or recover ownership from a previous server process. If a bridge-owned Origin instance remains after its stdio process is gone, identify and close only that independent instance; never terminate unrelated user sessions. Save needed work in that Origin UI before closing it.
