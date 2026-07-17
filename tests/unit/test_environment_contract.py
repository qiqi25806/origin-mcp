import tomllib
from pathlib import Path


RUNTIME_REQUIREMENTS = {
    "mcp[cli]==1.28.1",
    "originpro==1.1.15",
    "pandas>=2.2,<3",
    "openpyxl>=3.1,<4",
    "pydantic>=2.8,<3",
}


def nonblank_noncomment_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_environment_pins_supported_runtime() -> None:
    text = Path("environment.yml").read_text(encoding="utf-8")
    assert "name: origin-mcp" in text
    assert "python=3.11" in text
    assert "mcp[cli]==1.28.1" in text
    assert "originpro==1.1.15" in text


def test_direct_runtime_requirements_remain_in_sync() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    requirements = set(nonblank_noncomment_lines(Path("requirements.txt")))
    environment = Path("environment.yml").read_text(encoding="utf-8")

    assert set(project["project"]["dependencies"]) == RUNTIME_REQUIREMENTS
    assert requirements == RUNTIME_REQUIREMENTS
    assert all(requirement in environment for requirement in RUNTIME_REQUIREMENTS)


def test_development_requirements_are_exact() -> None:
    assert nonblank_noncomment_lines(Path("requirements-dev.txt")) == [
        "-r requirements.txt",
        "pytest>=8,<9",
        "pytest-asyncio>=0.23,<1",
        "build>=1.2,<2",
        "twine>=5,<7",
    ]


def test_windows_ci_verifies_the_package_without_real_origin() -> None:
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")

    assert "push:" in workflow
    assert "pull_request:" in workflow
    assert "permissions:\n  contents: read" in workflow
    assert "windows-latest" in workflow
    assert "python-version: '3.11'" in workflow
    assert "actions/checkout@v4" in workflow
    assert "actions/setup-python@v5" in workflow
    assert "cache: pip" in workflow
    assert "cache-dependency-path: requirements-dev.txt" in workflow
    assert "python -m pip install --upgrade pip" in workflow
    assert "python -m pip install -r requirements-dev.txt" in workflow
    assert "python -m pip install -e ." in workflow
    assert "python -m pytest tests/unit tests/mcp -q" in workflow
    assert "python -m build" in workflow
    assert "python -m twine check dist/*" in workflow
    assert "ORIGIN_MCP_RUN_INTEGRATION" not in workflow
    assert "secrets" not in workflow.lower()
    assert "origin-mcp.toml" not in workflow
    assert "tests/integration" not in workflow


def test_readmes_publish_the_same_release_badge_block_below_the_title() -> None:
    badge_block = (
        "[![CI](https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml/badge.svg)]"
        "(https://github.com/qiqi25806/origin-mcp/actions/workflows/ci.yml) "
        "[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE) "
        "[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)]"
        "(https://www.python.org/downloads/release/python-3110/) "
        "[![Version 0.1.0](https://img.shields.io/badge/version-0.1.0-blue.svg)]"
        "(https://github.com/qiqi25806/origin-mcp/releases/tag/v0.1.0)"
    )

    for path in (Path("README-en.md"), Path("README-zh.md")):
        assert path.read_text(encoding="utf-8").splitlines()[1] == badge_block
