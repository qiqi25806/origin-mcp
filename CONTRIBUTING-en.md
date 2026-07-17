# Contributing to Origin MCP

Thank you for contributing. This guide is maintained with the matching Chinese guide, [CONTRIBUTING-zh.md](CONTRIBUTING-zh.md).

## Phase 1 scope

Keep contributions within the existing Phase 1 boundary: owned independent Origin sessions, safe CSV/XLSX import, two-dimensional plotting, graph inspection and styling, Origin-native smoothing, project and image export, and managed graph templates. Phase 1 does not attach to an Origin instance that is already open, expose arbitrary Python or LabTalk, or add fitting.

The project uses stable MCP v1, pinned as `mcp[cli]==1.28.1`; MCP v2 prereleases are not supported.

## Origin prerequisite and non-bypass policy

Before running Origin-backed code, complete this preflight checklist:

1. Install a compatible, licensed 64-bit OriginPro separately from this project.
2. Launch OriginPro manually at least once and complete the license or network-license prompts and the User Files Folder prompt.
3. Confirm OriginPro opens normally for the same Windows user that will run the tests.
4. Use 64-bit Python 3.11 so Python and OriginPro have compatible bitness.

Python dependencies do not replace OriginPro or its license. This bridge does not store product keys or account credentials and does not inspect, modify, emulate, or bypass Origin licensing state. Origin remains responsible for installation, activation, and license acquisition.

Origin startup automation failures use `ORIGIN_ERROR`. Operations without a usable server-owned session use `SESSION_UNAVAILABLE`. These codes diagnose the bridge boundary; they do not inspect license status.

## Recommended fixed Conda setup

The recommended development path uses Anaconda at `E:\Anaconda` and the `origin-mcp` environment. Automated commands must call the fixed executable directly:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' --version
& 'E:\Anaconda\Scripts\conda.exe' env create -f environment.yml
& 'E:\Anaconda\Scripts\conda.exe' env update -n origin-mcp -f environment.yml --prune
& 'E:\Anaconda\Scripts\conda.exe' run -n origin-mcp python -m pip install -e .
```

Run either the create or update command, not both. Copy `origin-mcp.example.toml`, and keep the managed template directory at the narrow relative path `origin_workspace/origin_templates`.

## Pip fallback with Python 3.11

When the fixed Conda installation is not the appropriate local workflow, use Windows 64-bit Python 3.11 and `requirements.txt`:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

This pip fallback installs only Python dependencies; it does not install OriginPro or provide an Origin license.

## Fake-adapter unit and MCP tests

Unit and MCP protocol tests use fake adapters and do not require OriginPro:

```powershell
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/unit tests/mcp -v
```

Keep fake-adapter tests deterministic. Cover public success and failure envelopes, including `ORIGIN_ERROR` and `SESSION_UNAVAILABLE`, without reading local license state.

## Local opt-in real-Origin tests

Run real-Origin tests only on a local workstation that passes the Origin preflight and where launching a visible independent instance is acceptable:

```powershell
$env:ORIGIN_MCP_RUN_INTEGRATION='1'
& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/integration -v -s
```

These tests are opt-in. Each test must close only the Origin instance it owns, using `finally` and explicit discard semantics where appropriate.

## Focused branches and commits

Use a focused `codex/` branch unless the maintainer explicitly authorizes work on another branch. Keep changes within the agreed scope, preserve unrelated working-tree changes, write clear commit subjects, and never rewrite shared history or force-push.

## Bilingual documentation

Maintain user-facing documentation in English and Chinese pairs in the same commit. Keep matching files in the same section order and semantically equivalent; when one public guide changes, update its partner. This rule covers specifications, plans, README files, installation guides, configuration references, contribution guides, and user guides.
