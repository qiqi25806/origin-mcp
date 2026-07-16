from pathlib import Path


def test_environment_pins_supported_runtime() -> None:
    text = Path("environment.yml").read_text(encoding="utf-8")
    assert "name: origin-mcp" in text
    assert "python=3.11" in text
    assert "mcp[cli]==1.28.1" in text
    assert "originpro==1.1.15" in text
