# Origin MCP Phase 1 Public Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prepare Phase 1 for a public `qiqi25806/origin-mcp` release with Conda/pip installation, MIT licensing, bilingual community documentation, Windows CI, clear Origin startup diagnostics, and preserved Git history.

**Architecture:** Keep the MCP architecture unchanged. Add release artifacts around it, enforce dependency/documentation contracts with tests, improve only the existing adapter startup error, then publish verified `main` directly.

**Tech Stack:** Python 3.11, setuptools/PEP 517, MCP 1.28.1, originpro 1.1.15, pytest, PowerShell, GitHub Actions, GitHub CLI.

## Global Constraints

- Target Windows with licensed 64-bit OriginPro and 64-bit Python 3.11.
- Automated Conda commands use `E:\Anaconda\Scripts\conda.exe` and environment `origin-mcp`.
- Preserve `main` and complete history; never force-push.
- Never stage or modify unrelated untracked force-anomaly labeling files.
- Maintain user-facing docs in paired `-en.md` and `-zh.md` files in the same commit.
- Never install/activate Origin, inspect or modify license material, or bypass licensing.
- Hosted CI runs fake-adapter unit/MCP tests; real-Origin integration remains local and opt-in.

---

### Task 1: Pip manifests and dependency drift contract

**Files:**
- Create: `requirements.txt`
- Create: `requirements-dev.txt`
- Modify: `tests/unit/test_environment_contract.py`

**Interfaces:**
- Consumes: `pyproject.toml` project dependencies and `environment.yml`.
- Produces: runtime/development pip manifests and an equality contract for direct runtime requirements.

- [ ] **Step 1: Write failing tests**

Add `tomllib`, a helper that returns nonblank/noncomment lines, and these assertions:

```python
EXPECTED_RUNTIME_REQUIREMENTS = {
    "mcp[cli]==1.28.1", "originpro==1.1.15", "pandas>=2.2,<3",
    "openpyxl>=3.1,<4", "pydantic>=2.8,<3",
}

def test_runtime_requirement_files_stay_in_sync() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert set(project["project"]["dependencies"]) == EXPECTED_RUNTIME_REQUIREMENTS
    assert requirement_lines("requirements.txt") == EXPECTED_RUNTIME_REQUIREMENTS
    environment = Path("environment.yml").read_text(encoding="utf-8")
    assert all(item in environment for item in EXPECTED_RUNTIME_REQUIREMENTS)

def test_development_requirements_include_runtime_and_build_tools() -> None:
    assert requirement_lines("requirements-dev.txt") == {
        "-r requirements.txt", "pytest>=8,<9", "pytest-asyncio>=0.23,<1",
        "build>=1.2,<2", "twine>=5,<7",
    }
```

- [ ] **Step 2: Verify RED**

Run `& 'E:\Anaconda\Scripts\conda.exe' run --no-capture-output -n origin-mcp pytest tests/unit/test_environment_contract.py -v`.

Expected: new tests fail because both requirement files are absent.

- [ ] **Step 3: Add minimal manifests**

`requirements.txt` contains exactly the five runtime requirements above. `requirements-dev.txt` contains exactly:

```text
-r requirements.txt
pytest>=8,<9
pytest-asyncio>=0.23,<1
build>=1.2,<2
twine>=5,<7
```

- [ ] **Step 4: Verify GREEN and commit**

Rerun Step 2; expect all environment-contract tests to pass. Commit only the three files with `build: add pip installation manifests`.

### Task 2: Origin startup failure guidance

**Files:**
- Modify: `tests/unit/test_originpro_adapter.py`
- Modify: `tests/mcp/test_session_tools.py`
- Modify: `origin_mcp/adapters/originpro.py:148-175`

**Interfaces:**
- Consumes: `OriginProAdapter.start(visible: bool) -> AdapterSession`.
- Produces: unchanged `ORIGIN_ERROR` envelopes with actionable guidance; no-session operations remain `SESSION_UNAVAILABLE`.

- [ ] **Step 1: Write failing unit and MCP tests**

Make fake `set_show` raise `pywintypes.com_error`. Assert `ORIGIN_ERROR` and message fragments `installed`, `licensed`, `first-run`, and `64-bit`. At the MCP boundary, use a start-failing adapter and assert the same structured envelope. Retain the existing no-session `SESSION_UNAVAILABLE` assertion.

- [ ] **Step 2: Verify RED**

Run focused tests selected by `-k startup_failure_guidance`; expect the message assertion to fail.

- [ ] **Step 3: Implement the minimal message**

Append this suffix to both startup cleanup paths without detecting license state:

```python
guidance = (
    " Verify that compatible 64-bit OriginPro is installed and licensed, "
    "that first-run setup has completed, and that Python and Origin bitness match."
)
```

- [ ] **Step 4: Verify GREEN and regressions**

Run the focused tests, then `pytest tests/unit/test_originpro_adapter.py tests/unit/test_sessions.py tests/mcp/test_session_tools.py -q`; both must exit 0.

- [ ] **Step 5: Commit**

Commit only the three listed files with `fix: clarify Origin startup failures`.

### Task 3: MIT license and bilingual community/install docs

**Files:**
- Create: `LICENSE`, `CONTRIBUTING-en.md`, `CONTRIBUTING-zh.md`
- Modify: `README-en.md`, `README-zh.md`
- Modify: `docs/install-en.md`, `docs/install-zh.md`
- Modify: `tests/unit/test_bilingual_docs.py`

**Interfaces:**
- Consumes: Tasks 1-2 install and error contracts.
- Produces: paired public setup/contribution guidance and test-enforced preflight language.

- [ ] **Step 1: Write failing documentation tests**

Add both contribution guides to `USER_DOCS` and require their pair. Require English/Chinese equivalents of: licensed Origin, first manual launch, Python 3.11 pip fallback, `requirements.txt`, `SESSION_UNAVAILABLE`, `ORIGIN_ERROR`, and no license inspection/bypass. Require `LICENSE` to contain `MIT License`, `Copyright (c) 2026 qiqi25806`, and standard permission/disclaimer paragraphs.

- [ ] **Step 2: Verify RED**

Run `pytest tests/unit/test_bilingual_docs.py -v`; expect missing files and missing preflight/pip text.

- [ ] **Step 3: Create license and contribution guides**

Use unmodified MIT text. Give both guides matching sections for Phase 1 scope, Origin licensing prerequisite/non-bypass policy, fixed Conda setup, Python 3.11 venv/pip setup, fake tests, opt-in real-Origin tests, branch/commit rules, and bilingual-doc rules.

- [ ] **Step 4: Update paired README/install guides**

Add a preflight checklist: install/activate compatible 64-bit OriginPro, launch it once, finish license/network-license and User Files Folder prompts, and confirm it opens. State that no key/account credential is stored or inspected. Add:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

Document `ORIGIN_ERROR` for startup automation failure and `SESSION_UNAVAILABLE` without a usable owned session.

- [ ] **Step 5: Verify and commit**

Rerun bilingual-doc tests; expect all pass. Commit only listed files with `docs: add public contribution and license guidance`.

### Task 4: Windows CI and release badges

**Files:**
- Create: `.github/workflows/ci.yml`
- Modify: `tests/unit/test_environment_contract.py`
- Modify: `README-en.md`, `README-zh.md`

**Interfaces:**
- Consumes: development requirements, test paths, and PEP 517 metadata.
- Produces: least-privilege Windows CI and equivalent public badges.

- [ ] **Step 1: Write a failing CI contract test**

Require `windows-latest`, Python `3.11`, `permissions:`, `contents: read`, `requirements-dev.txt`, `pytest tests/unit tests/mcp`, `python -m build`, and `python -m twine check`; reject `ORIGIN_MCP_RUN_INTEGRATION`.

- [ ] **Step 2: Verify RED**

Run environment-contract tests; expect failure because the workflow is absent.

- [ ] **Step 3: Create workflow**

Use push/PR triggers, `permissions: contents: read`, `windows-latest`, `actions/checkout@v4`, `actions/setup-python@v5`, Python 3.11 with pip cache, then:

```yaml
- run: python -m pip install -r requirements-dev.txt
- run: python -m pip install -e .
- run: python -m pytest tests/unit tests/mcp -q
- run: python -m build
- run: python -m twine check dist/*
```

- [ ] **Step 4: Add identical badges**

Below both README titles add CI, MIT, Python 3.11, and version 0.1.0 badges. CI uses `https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml/badge.svg`.

- [ ] **Step 5: Verify and commit**

Run environment-contract plus bilingual-doc tests. Commit listed files with `ci: verify Windows package release`.

### Task 5: Fresh verification and public publication

**Files:**
- Verification only; no new tracked release file.

**Interfaces:**
- Consumes: all prior commits on `main`.
- Produces: public `https://github.com/qiqi25806/origin-mcp` whose remote `main` equals local HEAD.

- [ ] **Step 1: Confirm prerequisites**

Run fixed-path Conda version, `gh --version`, `gh auth status`, `git status -sb`, and `git remote -v`. GitHub CLI is currently absent; install the official CLI and authenticate as `qiqi25806` before this task. Confirm the name is unused and unrelated untracked files remain unstaged.

- [ ] **Step 2: Run complete fake suite**

Run `pytest tests/unit tests/mcp -q` through fixed Conda; require zero failures.

- [ ] **Step 3: Build and validate**

After verifying resolved `dist` and `build` are repository children, remove only those generated directories. Run `python -m build` and `python -m twine check dist/*`; require one wheel and one sdist, both `PASSED`.

- [ ] **Step 4: Verify installed artifact**

In a temporary Python 3.11 venv install the wheel, assert package version `0.1.0`, import `origin_mcp`, and confirm the `origin-mcp` console script exists without starting blocking stdio.

- [ ] **Step 5: Run real-Origin suite**

Set `ORIGIN_MCP_RUN_INTEGRATION=1`, run `pytest tests/integration -v -s` through fixed Conda, then remove the variable. Require all tests and owned-instance cleanup to pass.

- [ ] **Step 6: Create and push**

```powershell
gh repo create qiqi25806/origin-mcp --public --source . --remote origin --push
```

Do not initialize remote files and do not force-push.

- [ ] **Step 7: Verify remote**

Compare `git ls-remote --heads origin main` with `git rev-parse HEAD`; use `gh repo view` to confirm `PUBLIC`, default `main`, and canonical URL. Report URL and fresh test/build evidence.
