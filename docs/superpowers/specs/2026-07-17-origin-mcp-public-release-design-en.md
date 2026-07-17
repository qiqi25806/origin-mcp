# Origin MCP Phase 1 Public Release Design

## 1. Goal

Publish the existing Phase 1 Origin MCP implementation as a public GitHub repository named `origin-mcp`. Preserve the current `main` branch and its complete Git history. The release must be installable with the repository's preferred Conda workflow and with a standard 64-bit Python 3.11 `venv` plus pip when Conda is unavailable.

This release adds community and packaging support without expanding the Phase 1 Origin automation surface.

## 2. Scope

The release keeps the existing Phase 1 tools and architecture unchanged: owned Origin sessions, CSV/XLSX import, two-dimensional plotting, graph inspection and styling, Origin-native smoothing, project and image export, and managed graph templates.

The release adds:

- a standard MIT `LICENSE`;
- paired `CONTRIBUTING-en.md` and `CONTRIBUTING-zh.md` guides;
- a Windows GitHub Actions workflow for tests and package builds;
- CI, license, Python, and package-version badges in both README files;
- `requirements.txt` for runtime dependencies;
- `requirements-dev.txt` for testing and package-build dependencies;
- paired Conda and pip installation instructions; and
- automated dependency-contract coverage to prevent the supported installation definitions from drifting apart.

The release does not add Phase 2 Origin features, attach to existing Origin sessions, publish to PyPI, create a GitHub Release, add issue templates, or introduce automated release management.

## 3. Installation Contracts

### 3.1 Origin installation and license prerequisite

Origin MCP does not include or grant an Origin/OriginPro license. Before configuring the MCP server, the user must install a compatible licensed 64-bit OriginPro release on the same Windows computer, start Origin manually once, complete the applicable OriginLab activation or network-license setup, finish first-run prompts including the User Files Folder, and confirm that Origin opens normally.

No Origin product key, license text, API token, or OriginLab account credential is stored in the MCP configuration. The server uses the locally registered Origin Automation COM interface through `originpro`; it does not install Origin, activate it, inspect or modify license material, bypass license enforcement, or take ownership of an already-open interactive Origin session.

### 3.2 Preferred Conda path

`environment.yml` remains the recommended environment definition. Repository automation uses the fixed Conda executable `E:\Anaconda\Scripts\conda.exe` and the `origin-mcp` environment as required by the repository operating instructions.

### 3.3 Pip fallback

Users without Conda can use a 64-bit Python 3.11 installation on Windows, create a local `.venv`, install the declared requirements, and install the current checkout. The runtime requirement file exposes the same direct dependencies as `pyproject.toml`:

- `mcp[cli]==1.28.1`;
- `originpro==1.1.15`;
- `pandas>=2.2,<3`;
- `openpyxl>=3.1,<4`; and
- `pydantic>=2.8,<3`.

The development requirement file includes the runtime requirements plus pytest, pytest-asyncio, and package-build tooling. Installing Python dependencies does not replace the requirement for a compatible, licensed, 64-bit OriginPro installation.

## 4. Community Files and Documentation

The root MIT license uses 2026 and the authenticated GitHub account name as the copyright holder. The paired contribution guides document the supported environment, Origin installation/license/first-run prerequisites, setup choices, branch and commit expectations, test tiers, local real-Origin verification, and the rule that user-facing documentation is maintained in English/Chinese pairs.

Both README files receive equivalent badges and links to the matching contribution and installation guides. The paired README and installation guides explicitly distinguish the MIT-licensed bridge from the separately installed and licensed Origin product, and provide a preflight checklist. English and Chinese user-facing changes remain paired in the same commit.

## 5. Continuous Integration

GitHub Actions runs on a Windows runner with Python 3.11 and minimum `contents: read` permissions. It installs through the pip fallback, runs unit and MCP protocol tests that use the fake adapter, builds both wheel and source distributions, and validates the built artifacts.

Real-Origin integration tests remain opt-in and local because hosted runners do not provide OriginPro or an Origin license. The workflow must not store local Origin configuration, datasets, credentials, or generated Origin projects.

## 6. Verification and Failure Handling

Before publication, the release candidate must pass:

1. fixed-path Conda availability and environment checks;
2. unit and MCP protocol tests;
3. wheel and source-distribution builds;
4. installed package metadata and CLI-entry-point checks; and
5. the opt-in real-Origin integration suite on the local licensed workstation.

Any failing check blocks publication. Fixes are limited to installation, packaging, documentation, CI, or failures directly preventing the existing Phase 1 contract from being released. New or changed behavior uses test-first development.

When Origin cannot start or its Automation interface is unavailable, the public MCP boundary returns a standard failure envelope using `SESSION_UNAVAILABLE` when no usable owned session can be established or `ORIGIN_ERROR` when Origin reports an automation failure. The message directs the user to verify installation, activation or network-license availability, first-run initialization, and compatible bitness. The service must not read, expose, change, emulate, or bypass Origin licensing state. Unit and MCP tests cover the stable error envelope; real license acquisition remains an Origin-controlled local preflight and integration concern.

The dependency-contract test compares the direct runtime requirements in `pyproject.toml`, `requirements.txt`, and `environment.yml` while allowing each format's syntax and the Conda file's test-only dependencies.

## 7. Git and GitHub Publication

Only files belonging to Origin MCP and this release are staged. The existing untracked force-anomaly labeling scripts, plans, requirements, and tests remain untouched and are not uploaded.

After fresh verification, release-preparation changes are committed directly to the existing `main` branch, as explicitly requested. A public repository named `origin-mcp` is created under the authenticated GitHub account, configured as `origin`, and the complete current history is pushed without rewriting or force-pushing.

If repository creation or push fails, the local commit is retained and history is not rewritten. Publication is complete only after the remote repository and pushed `main` branch are verified.
