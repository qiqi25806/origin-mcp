from pathlib import Path


USER_DOCS = (
    Path("README-en.md"),
    Path("README-zh.md"),
    Path("docs/install-en.md"),
    Path("docs/install-zh.md"),
    Path("CONTRIBUTING-en.md"),
    Path("CONTRIBUTING-zh.md"),
)
DEVELOPER_CHECKOUT = "D:/PhD/codex-project/balance-forece_person-reader"
PIP_FALLBACK_COMMANDS = (
    "py -3.11 -m venv .venv",
    r".\.venv\Scripts\python.exe -m pip install --upgrade pip",
    r".\.venv\Scripts\python.exe -m pip install -r requirements.txt",
    r".\.venv\Scripts\python.exe -m pip install -e .",
)


def test_user_docs_exist_in_language_pairs() -> None:
    for base in (Path("README"), Path("docs/install"), Path("CONTRIBUTING")):
        assert base.with_name(base.name + "-en.md").exists()
        assert base.with_name(base.name + "-zh.md").exists()


def test_license_is_the_standard_mit_license_for_qiqi25806() -> None:
    text = Path("LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License\n\nCopyright (c) 2026 qiqi25806\n")
    assert "Permission is hereby granted, free of charge, to any person obtaining a copy" in text
    assert "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR" in text
    assert "LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE" in text


def test_user_docs_cover_origin_preflight_pip_fallback_and_failure_contract() -> None:
    for path in USER_DOCS:
        text = path.read_text(encoding="utf-8")
        if path.name.endswith("-en.md"):
            assert "compatible, licensed 64-bit OriginPro" in text
            assert "launch originpro manually" in text.lower()
            assert "license or network-license" in text
            assert "User Files Folder" in text
            assert "64-bit Python 3.11" in text
            assert "does not store product keys or account credentials" in text
            assert "inspect, modify, emulate, or bypass" in text
            assert "English and Chinese pairs" in text
        else:
            assert "兼容且已合法授权的 64 位 OriginPro" in text
            assert "手动启动 OriginPro" in text
            assert "许可证或网络许可证" in text
            assert "用户文件文件夹（User Files Folder）" in text
            assert "64 位 Python 3.11" in text
            assert "不会存储产品密钥或账户凭据" in text
            assert "检查、修改、模拟或绕过" in text
            assert "英文和中文成对" in text

        assert "requirements.txt" in text
        assert "ORIGIN_ERROR" in text
        assert "SESSION_UNAVAILABLE" in text
        for command in PIP_FALLBACK_COMMANDS:
            assert command in text


def test_contribution_guides_have_matching_section_order() -> None:
    expected_headings = {
        Path("CONTRIBUTING-en.md"): (
            "## Phase 1 scope",
            "## Origin prerequisite and non-bypass policy",
            "## Recommended fixed Conda setup",
            "## Pip fallback with Python 3.11",
            "## Fake-adapter unit and MCP tests",
            "## Local opt-in real-Origin tests",
            "## Focused branches and commits",
            "## Bilingual documentation",
        ),
        Path("CONTRIBUTING-zh.md"): (
            "## 第一阶段范围",
            "## Origin 前置条件与不绕过策略",
            "## 推荐的固定 Conda 配置",
            "## Python 3.11 pip 备用方案",
            "## 假适配器单元与 MCP 测试",
            "## 本地显式启用的真实 Origin 测试",
            "## 聚焦的分支与提交",
            "## 双语文档",
        ),
    }
    for path, headings in expected_headings.items():
        text = path.read_text(encoding="utf-8")
        positions = [text.index(heading) for heading in headings]
        assert positions == sorted(positions)


def test_readmes_link_to_matching_contribution_guides() -> None:
    assert "[Contribution guide](CONTRIBUTING-en.md)" in Path("README-en.md").read_text(
        encoding="utf-8"
    )
    assert "[贡献指南](CONTRIBUTING-zh.md)" in Path("README-zh.md").read_text(
        encoding="utf-8"
    )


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
