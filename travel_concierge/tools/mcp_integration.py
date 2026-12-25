"""ADK McpToolset integration for the local synthetic travel MCP server."""

from __future__ import annotations

import sys

from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp.client.stdio import StdioServerParameters


def build_travel_mcp_toolset(timeout_seconds: float = 15.0) -> McpToolset:
    """Create an ADK McpToolset wired to the local synthetic travel MCP server."""
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=["-m", "travel_concierge.mcp_server.travel_mcp_server"],
            ),
            timeout=timeout_seconds,
        ),
        tool_name_prefix="mcp_",
    )
