from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from origin_mcp.errors import ErrorCode, OriginMCPError


class PathPolicy:
    def __init__(
        self,
        allowed_roots: Iterable[Path],
        overwrite_by_default: bool = False,
    ) -> None:
        self.allowed_roots = tuple(
            Path(root).resolve(strict=False) for root in allowed_roots
        )
        if not self.allowed_roots:
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                "必须至少配置一个允许访问的根目录",
            )
        self.overwrite_by_default = overwrite_by_default

    def require_input(self, path: Path) -> Path:
        candidate = self._require_allowed(path)
        if not candidate.exists():
            raise OriginMCPError(
                ErrorCode.INVALID_PARAMETER,
                f"输入路径不存在：{candidate}",
            )
        return candidate

    def require_output(self, path: Path, overwrite: bool = False) -> Path:
        candidate = self._require_allowed(path)
        effective_overwrite = overwrite or self.overwrite_by_default
        if candidate.exists() and not effective_overwrite:
            raise OriginMCPError(
                ErrorCode.FILE_EXISTS,
                f"输出路径已存在；如需覆盖请显式启用覆盖：{candidate}",
            )
        return candidate

    def _require_allowed(self, path: Path) -> Path:
        candidate = Path(path).resolve(strict=False)
        if not any(
            candidate == root or root in candidate.parents
            for root in self.allowed_roots
        ):
            raise OriginMCPError(
                ErrorCode.PATH_NOT_ALLOWED,
                f"路径不在允许访问的根目录内：{candidate}",
            )
        return candidate
