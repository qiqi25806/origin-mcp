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
