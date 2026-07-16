from pathlib import Path


def test_user_docs_exist_in_language_pairs() -> None:
    for base in (Path("README"), Path("docs/install")):
        assert base.with_name(base.name + "-en.md").exists()
        assert base.with_name(base.name + "-zh.md").exists()
