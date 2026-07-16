from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ToolEnvelope


def test_error_serializes_stable_code_and_chinese_message() -> None:
    error = OriginMCPError(ErrorCode.SESSION_UNAVAILABLE, "Origin 会话不可用")
    assert error.to_envelope()["error"]["code"] == "SESSION_UNAVAILABLE"
    assert error.to_envelope()["error"]["message"] == "Origin 会话不可用"


def test_success_envelope_has_required_keys() -> None:
    body = ToolEnvelope.success({"session_id": "session-001"}).model_dump()
    assert body == {
        "ok": True,
        "data": {"session_id": "session-001"},
        "warnings": [],
        "origin_messages": [],
        "error": None,
    }
