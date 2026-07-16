from __future__ import annotations

from enum import Enum
from typing import Any

from origin_mcp.models import ToolEnvelope


class ErrorCode(str, Enum):
    PATH_NOT_ALLOWED = "PATH_NOT_ALLOWED"
    FILE_EXISTS = "FILE_EXISTS"
    SESSION_UNAVAILABLE = "SESSION_UNAVAILABLE"
    SESSION_DIRTY = "SESSION_DIRTY"
    ORIGIN_ERROR = "ORIGIN_ERROR"
    OBJECT_NOT_FOUND = "OBJECT_NOT_FOUND"
    INVALID_PARAMETER = "INVALID_PARAMETER"
    OPERATION_TIMEOUT = "OPERATION_TIMEOUT"
    TEMPLATE_INCOMPATIBLE = "TEMPLATE_INCOMPATIBLE"


class OriginMCPError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def to_envelope(self) -> dict[str, Any]:
        return ToolEnvelope.failure(self.code, self.message).model_dump(mode="json")
