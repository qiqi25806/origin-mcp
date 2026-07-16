import os

import pytest

from origin_mcp.adapters.originpro import OriginProAdapter


pytestmark = pytest.mark.origin


@pytest.mark.skipif(
    os.getenv("ORIGIN_MCP_RUN_INTEGRATION") != "1",
    reason="set ORIGIN_MCP_RUN_INTEGRATION=1",
)
def test_starts_visible_independent_origin_and_closes() -> None:
    adapter = OriginProAdapter()
    started = adapter.start(visible=True)
    try:
        assert started.version
        assert adapter.status().alive is True
    finally:
        adapter.close(discard=True)
