from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib
from typing import Any

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.security import PathPolicy


@dataclass(frozen=True, slots=True)
class Settings:
    visible: bool
    operation_timeout_seconds: int
    allowed_roots: tuple[Path, ...]
    overwrite_by_default: bool
    template_directory: Path

    @classmethod
    def load(cls, path: Path) -> Settings:
        config_path = Path(path).resolve(strict=False)
        try:
            with config_path.open("rb") as stream:
                document = tomllib.load(stream)
            origin = _section(document, "origin")
            files = _section(document, "files")
            templates = _section(document, "templates")
            visible = _boolean(origin, "visible")
            operation_timeout_seconds = _positive_integer(
                origin, "operation_timeout_seconds"
            )
            raw_roots = _string_list(files, "allowed_roots")
            overwrite_by_default = _boolean(files, "overwrite_by_default")
            raw_template_directory = _string(templates, "directory")
        except OriginMCPError:
            raise
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"无法加载配置文件：{config_path}（{exc}）",
            ) from exc

        if not raw_roots:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "files.allowed_roots 必须至少包含一个目录",
            )

        allowed_roots = tuple(
            _resolve_config_path(value, config_path.parent) for value in raw_roots
        )
        policy = PathPolicy(allowed_roots, overwrite_by_default)
        template_directory = policy.require_input(
            _resolve_config_path(raw_template_directory, config_path.parent)
        )
        return cls(
            visible=visible,
            operation_timeout_seconds=operation_timeout_seconds,
            allowed_roots=policy.allowed_roots,
            overwrite_by_default=overwrite_by_default,
            template_directory=template_directory,
        )


def _resolve_config_path(value: str, base_directory: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = base_directory / path
    return path.resolve(strict=False)


def _section(document: dict[str, Any], name: str) -> dict[str, Any]:
    value = document.get(name)
    if not isinstance(value, dict):
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"配置缺少 [{name}] 表",
        )
    return value


def _boolean(section: dict[str, Any], name: str) -> bool:
    value = section.get(name)
    if not isinstance(value, bool):
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"配置项 {name} 必须是布尔值",
        )
    return value


def _positive_integer(section: dict[str, Any], name: str) -> int:
    value = section.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"配置项 {name} 必须是正整数",
        )
    return value


def _string(section: dict[str, Any], name: str) -> str:
    value = section.get(name)
    if not isinstance(value, str) or not value:
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"配置项 {name} 必须是非空字符串",
        )
    return value


def _string_list(section: dict[str, Any], name: str) -> list[str]:
    value = section.get(name)
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise OriginMCPError(
            ErrorCode.INVALID_PARAMETER,
            f"配置项 {name} 必须是非空字符串列表",
        )
    return value
