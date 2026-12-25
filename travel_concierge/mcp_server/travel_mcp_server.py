"""Standalone Model Context Protocol (MCP) server for synthetic travel utilities.

Exposes read-only advisory and packing checklist tools over stdio transport so
ADK agents can discover and invoke them via McpToolset.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from travel_concierge.data.repository import list_destination_keys, resolve_destination

mcp = MCPServer(
    name="synthetic-travel-utilities",
    instructions=(
        "Provides synthetic travel advisories and season-aware packing checklists "
        "for demo destinations."
    ),
)


@mcp.tool()
def get_destination_advisory(destination: str) -> dict[str, Any]:
    """Return synthetic seasonal advisories and local tips for a destination."""
    resolved = resolve_destination(destination)
    if resolved is None:
        return {
            "status": "error",
            "error_code": "UNSUPPORTED_DESTINATION",
            "supported_destinations": list_destination_keys(),
        }
    _, info = resolved
    return {
        "status": "ok",
        "city": info["city"],
        "country": info["country"],
        "best_seasons": info["best_seasons"],
        "local_currency": info["local_currency"],
        "advisories": info.get("travel_advisories", []),
    }


@mcp.tool()
def generate_packing_checklist(
    destination: str,
    nights: int = 4,
    season: str = "autumn",
    traveling_with_kids: bool = False,
) -> dict[str, Any]:
    """Generate a deterministic, synthetic packing checklist tailored to destination and season."""
    resolved = resolve_destination(destination)
    city = resolved[1]["city"] if resolved else destination
    norm_season = season.strip().lower()

    essentials = [
        "Passport / travel ID (synthetic demo reminder)",
        "Universal power adapter & portable battery bank",
        f"{max(1, nights + 1)} days of breathable outfits",
        "Comfortable walking shoes",
        "Reusable water bottle",
    ]
    weather_gear = {
        "winter": ["Insulated jacket", "Thermal base layers", "Gloves & beanie"],
        "summer": ["Sunscreen SPF 50+", "Sunglasses", "Lightweight rain shell"],
        "spring": ["Light windbreaker", "Compact travel umbrella", "Layering sweater"],
        "autumn": ["Medium jacket", "Compact travel umbrella", "Scarf"],
    }.get(norm_season, ["Compact travel umbrella", "Light jacket"])

    family_items = (
        ["Kid-friendly snacks", "Compact travel first-aid kit", "Offline entertainment"]
        if traveling_with_kids
        else []
    )

    return {
        "status": "ok",
        "destination": city,
        "season": norm_season,
        "nights": nights,
        "checklist": {
            "essentials": essentials,
            "weather_gear": weather_gear,
            "family_items": family_items,
        },
    }


def main() -> None:
    """Run the MCP server on stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
