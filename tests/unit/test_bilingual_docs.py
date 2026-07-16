from pathlib import Path


USER_DOCS = (
    Path("README-en.md"),
    Path("README-zh.md"),
    Path("docs/install-en.md"),
    Path("docs/install-zh.md"),
)
DEVELOPER_CHECKOUT = "D:/PhD/codex-project/balance-forece_person-reader"


def test_user_docs_exist_in_language_pairs() -> None:
    for base in (Path("README"), Path("docs/install")):
        assert base.with_name(base.name + "-en.md").exists()
        assert base.with_name(base.name + "-zh.md").exists()


def test_all_user_docs_pin_stable_mcp_v1_and_exclude_v2_prereleases() -> None:
    for path in USER_DOCS:
        text = path.read_text(encoding="utf-8")
        assert "mcp[cli]==1.28.1" in text
        assert "MCP v1" in text
        assert "MCP v2" in text
        if path.name.endswith("-en.md"):
            assert "prerelease" in text.lower()
        else:
            assert "预发布" in text


def test_example_and_install_docs_use_a_narrow_relative_workspace() -> None:
    example = Path("origin-mcp.example.toml").read_text(encoding="utf-8")
    assert 'allowed_roots = ["origin_workspace"]' in example
    assert 'directory = "origin_workspace/origin_templates"' in example
    assert DEVELOPER_CHECKOUT not in example

    for path in (Path("docs/install-en.md"), Path("docs/install-zh.md")):
        text = path.read_text(encoding="utf-8")
        assert 'allowed_roots = ["origin_workspace"]' in text
        assert 'directory = "origin_workspace/origin_templates"' in text
        assert DEVELOPER_CHECKOUT not in text


def test_user_docs_create_the_safe_workspace_and_do_not_suggest_reconnect() -> None:
    for path in USER_DOCS:
        text = path.read_text(encoding="utf-8")
        assert "origin_workspace/origin_templates" in text
        assert DEVELOPER_CHECKOUT not in text
        assert "reconnect" not in text.lower()
        assert "重新连接" not in text
