import tomllib
from pathlib import Path


RUNTIME_REQUIREMENTS = {
    "mcp[cli]==1.28.1",
    "originpro==1.1.15",
    "pandas>=2.2,<3",
    "openpyxl>=3.1,<4",
    "pydantic>=2.8,<3",
}

EXPECTED_CI_WORKFLOW = """name: CI

on:
  push:
  pull_request:

permissions:
  contents: read

jobs:
  test:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: pip
          cache-dependency-path: requirements-dev.txt
      - run: python -m pip install --upgrade pip
      - run: python -m pip install -r requirements-dev.txt
      - run: python -m pip install -e .
      - run: python -m pytest tests/unit tests/mcp -q
      - run: python -m build
      - run: python -m twine check dist/*
"""


def nonblank_noncomment_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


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


def test_project_metadata_uses_the_english_markdown_readme() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    assert project["project"]["readme"] == {
        "file": "README-en.md",
        "content-type": "text/markdown",
    }


def test_source_distribution_manifest_excludes_local_tests_and_artifacts() -> None:
    assert normalize_newlines(Path("MANIFEST.in").read_text(encoding="utf-8")) == (
        "global-exclude *.py\n"
        "recursive-include origin_mcp *.py\n"
        "include README-zh.md\n"
    )


def test_standard_readme_is_a_bilingual_language_selector() -> None:
    assert normalize_newlines(Path("README.md").read_text(encoding="utf-8")) == (
        "# Origin MCP\n\n"
        "- [English](README-en.md)\n"
        "- [中文](README-zh.md)\n"
    )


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

    assert normalize_newlines(workflow) == EXPECTED_CI_WORKFLOW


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
