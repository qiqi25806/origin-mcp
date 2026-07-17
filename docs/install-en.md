# Install and operate Origin MCP

This guide installs the foundation server, configures its security boundary, launches it over stdio, verifies the real-Origin lifecycle, and explains explicit shutdown. The matching Chinese guide is [install-zh.md](install-zh.md). User-facing documentation is maintained in English and Chinese pairs in the same commit.

## 1. Prerequisites

Use Windows, a compatible, licensed 64-bit OriginPro installed separately, and the repository's fixed Anaconda installation at `E:\Anaconda`. The dedicated environment name is `origin-mcp`. This foundation pins stable MCP v1 as `mcp[cli]==1.28.1` and excludes MCP v2 prereleases.

Complete this preflight checklist before launching the bridge:

1. You must launch OriginPro manually at least once.
2. Complete the license or network-license prompts and the User Files Folder prompt.
3. Confirm OriginPro opens normally for the Windows user that will run the bridge.
4. Use 64-bit Python 3.11 so Python and OriginPro have compatible bitness.

Python dependencies do not replace OriginPro or its license. The bridge does not store product keys or account credentials and does not inspect, modify, emulate, or bypass Origin licensing state. Origin startup automation failures return `ORIGIN_ERROR`; operations without a usable owned session return `SESSION_UNAVAILABLE`.

For an interactive activated prompt, use exactly:

```text
%windir%\System32\cmd.exe "/K" E:\Anaconda\Scripts\activate.bat E:\Anaconda
```

Automation must call `E:\Anaconda\Scripts\conda.exe` directly instead of relying on activation or `PATH`. Verify that fixed executable before diagnosing Conda as missing:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
```

## 2. Create or update the environment

Open PowerShell in the repository root. For a new environment, run:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
```

If `origin-mcp` already exists, update it instead:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
```

Install the current checkout so both the `pytest.exe` entry point and MCP clients can import it:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

Conda remains the recommended setup.

## 3. Pip fallback with Python 3.11

If the fixed Conda workflow is not appropriate, use Windows 64-bit Python 3.11 and the runtime dependencies in `requirements.txt`:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

This fallback installs Python dependencies only. It does not install OriginPro or provide an Origin license.

## 4. Copy and edit the TOML configuration

```powershell
Copy-Item .\origin-mcp.example.toml .\origin-mcp.toml
New-Item -ItemType Directory -Force .\origin_workspace\origin_templates
```

Edit `origin-mcp.toml`. The foundation reads:

```toml
[origin]
visible = true
operation_timeout_seconds = 120

[files]
allowed_roots = ["origin_workspace"]
overwrite_by_default = false

[templates]
directory = "origin_workspace/origin_templates"
```

Both paths are relative to the configuration file's directory. The creation command makes `origin_workspace` and its `origin_workspace/origin_templates` child before the server loads the configuration. This narrow default exposes only that workspace, not the repository root or `.git`. If you intentionally relocate the workspace, keep the template directory inside an allowed root and create it before launch.

Security rules are fail-closed: at least one allowed root is required; normalized paths outside all roots return `PATH_NOT_ALLOWED`; and existing output targets return `FILE_EXISTS` while `overwrite_by_default = false`. The foundation `origin_close_session` schema has no per-request overwrite option, so save to a new filename or deliberately change the configured default. Keep `allowed_roots` narrow and never use it to grant access to unrelated sensitive data.

## 5. Launch over stdio

```powershell
$env:ORIGIN_MCP_CONFIG = (Resolve-Path .\origin-mcp.toml).Path
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp python -m origin_mcp.server
```

The transport is stdio. `--no-capture-output` is operationally required with `conda run`, because captured output can buffer initialization and later MCP messages. Do not redirect ordinary logs to stdout.

An MCP client should use:

- command: `E:\Anaconda\Scripts\conda.exe`
- arguments: `run`, `--no-capture-output`, `-n`, `origin-mcp`, `python`, `-m`, `origin_mcp.server`
- working directory: the repository root
- environment: `ORIGIN_MCP_CONFIG` set to the absolute `origin-mcp.toml` path

## 6. Use exactly four foundation tools

- `origin_start_session` starts one new, independent, server-owned Origin process. It never calls attach and never takes over an existing interactive instance. A server cannot start another session until its owned instance is explicitly closed or cleanup completes.
- `origin_get_status` probes the owned process and returns its version, visibility, project path, dirty state, ownership, and object counts.
- `origin_list_objects` returns session-scoped registered objects, optionally filtered by `book`, `sheet`, `graph`, `layer`, `plot`, or `report`. IDs from an ended session are invalid.
- `origin_close_session` performs the caller's explicit close choice.

Close behavior is intentionally distinct:

- `action=save`: `save_path` is mandatory, is checked against `allowed_roots` and overwrite policy, and is saved before a non-discard close.
- `action=discard`: closes the owned instance without saving; use this explicitly for test and cleanup sessions.
- `action=cancel`: never closes. It leaves a clean session open; for a dirty session it returns `SESSION_DIRTY` so the caller must choose save or discard.

Always issue an explicit close before terminating the client. If a start or operation times out, do not assume Origin was killed: the serialized worker may finish later, and the server may allow only discard cleanup until ownership is reconciled.

## 7. Run automated and real-Origin verification

Run the unit and MCP tests:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/unit tests/mcp -v
```

The real-Origin lifecycle test is opt-in. Enable it only on a machine where launching visible Origin is acceptable:

```powershell
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp pytest tests/integration/test_origin_lifecycle.py -v
```

The integration test creates a visible independent Origin instance, probes it, and explicitly executes `adapter.close(discard=True)` from `finally`. After the command, verify that neither an Origin process nor an `E:\Anaconda\envs\origin-mcp` Python process was left behind.

## 8. Troubleshooting

1. Run `& 'E:\Anaconda\Scripts\conda.exe' --version`. Do not report Conda unavailable before this exact absolute-path check.
2. If `origin_mcp` cannot be imported by `pytest.exe`, rerun `& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .` from the repository root.
3. If stdio initialization hangs, ensure the client arguments include `--no-capture-output`, the working directory is correct, and stdout contains only MCP messages.
4. If configuration fails, check the absolute `ORIGIN_MCP_CONFIG` value, ensure the TOML is valid, create the template directory, and keep it inside `allowed_roots`.
5. If saving returns `FILE_EXISTS`, choose a new target. Do not weaken overwrite policy merely to bypass an unexpected collision.
6. Phase 1 cannot attach to or recover ownership from a previous server process. If the server/stdio process is gone but its Origin instance remains, identify and manually close only the independent instance launched by this bridge; never close unrelated interactive Origin work. Manual close without saving discards unsaved changes, so first save any work that must be retained in that independent Origin UI.
