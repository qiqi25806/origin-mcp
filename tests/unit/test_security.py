from pathlib import Path
import os
import subprocess

import pytest

from origin_mcp.config import Settings
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.security import PathPolicy


def test_rejects_path_outside_allowed_root(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    policy = PathPolicy([allowed], overwrite_by_default=False)

    with pytest.raises(OriginMCPError) as exc:
        policy.require_input(tmp_path / "outside.csv")

    assert exc.value.code is ErrorCode.PATH_NOT_ALLOWED


def test_existing_output_requires_explicit_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "plot.png"
    target.write_bytes(b"old")
    policy = PathPolicy([tmp_path], overwrite_by_default=False)

    with pytest.raises(OriginMCPError) as exc:
        policy.require_output(target)

    assert exc.value.code is ErrorCode.FILE_EXISTS
    assert policy.require_output(target, overwrite=True) == target.resolve()


def test_rejects_missing_input_inside_allowed_root(tmp_path: Path) -> None:
    policy = PathPolicy([tmp_path], overwrite_by_default=False)

    with pytest.raises(OriginMCPError) as exc:
        policy.require_input(tmp_path / "missing.csv")

    assert exc.value.code is ErrorCode.INVALID_PARAMETER


def test_relative_escape_is_rejected(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("x", encoding="utf-8")
    policy = PathPolicy([allowed], overwrite_by_default=False)

    with pytest.raises(OriginMCPError) as exc:
        policy.require_input(allowed / ".." / "outside.csv")

    assert exc.value.code is ErrorCode.PATH_NOT_ALLOWED


def test_symlink_escape_is_rejected_when_supported(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    source = outside / "source.csv"
    source.write_text("x", encoding="utf-8")
    link = allowed / "external"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("directory symlinks are unavailable")
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            check=False,
            text=True,
        )
        if result.returncode != 0:
            pytest.skip("directory links are unavailable")
    policy = PathPolicy([allowed], overwrite_by_default=False)

    with pytest.raises(OriginMCPError) as exc:
        policy.require_input(link / "source.csv")

    assert exc.value.code is ErrorCode.PATH_NOT_ALLOWED


def test_overwrite_permission_applies_only_to_exact_target(tmp_path: Path) -> None:
    existing = tmp_path / "existing.png"
    existing.write_bytes(b"old")
    new_target = tmp_path / "new.png"
    policy = PathPolicy([tmp_path], overwrite_by_default=False)

    assert policy.require_output(new_target, overwrite=True) == new_target.resolve()
    with pytest.raises(OriginMCPError) as exc:
        policy.require_output(existing)

    assert exc.value.code is ErrorCode.FILE_EXISTS


def test_settings_loads_and_normalizes_valid_configuration(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    templates = allowed / "templates"
    templates.mkdir(parents=True)
    config = tmp_path / "origin-mcp.toml"
    config.write_text(
        """
[origin]
visible = false
operation_timeout_seconds = 30

[files]
allowed_roots = ["allowed"]
overwrite_by_default = true

[templates]
directory = "allowed/templates"
""".strip(),
        encoding="utf-8",
    )

    settings = Settings.load(config)

    assert settings.visible is False
    assert settings.operation_timeout_seconds == 30
    assert settings.allowed_roots == (allowed.resolve(),)
    assert settings.overwrite_by_default is True
    assert settings.template_directory == templates.resolve()


def test_settings_requires_an_allowed_root(tmp_path: Path) -> None:
    config = tmp_path / "origin-mcp.toml"
    config.write_text(
        """
[origin]
visible = true
operation_timeout_seconds = 120

[files]
allowed_roots = []
overwrite_by_default = false

[templates]
directory = "templates"
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(OriginMCPError) as exc:
        Settings.load(config)

    assert exc.value.code is ErrorCode.INVALID_PARAMETER


def test_settings_rejects_template_directory_outside_allowed_roots(
    tmp_path: Path,
) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    config = tmp_path / "origin-mcp.toml"
    config.write_text(
        """
[origin]
visible = true
operation_timeout_seconds = 120

[files]
allowed_roots = ["allowed"]
overwrite_by_default = false

[templates]
directory = "outside"
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(OriginMCPError) as exc:
        Settings.load(config)

    assert exc.value.code is ErrorCode.PATH_NOT_ALLOWED
