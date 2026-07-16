from __future__ import annotations

import os
from pathlib import Path

from origin_mcp.adapters.originpro import OriginProAdapter
from origin_mcp.app import create_app
from origin_mcp.config import Settings


def main() -> None:
    config_path = Path(os.environ.get("ORIGIN_MCP_CONFIG", "origin-mcp.toml"))
    settings = Settings.load(config_path)
    mcp = create_app(settings, OriginProAdapter())
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
