"""Device and entity definition served to the Home Assistant MCP integration."""

from __future__ import annotations

from typing import Any

SIDE_BOTH = {"side": "both"}


def _button(entity_id: str, name: str, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": entity_id,
        "name": name,
        "platform": "button",
        "actions": {"press": {"tool": tool, "arguments": arguments or dict(SIDE_BOTH)}},
    }


def _cover(entity_id: str, name: str, open_tool: str, close_tool: str) -> dict[str, Any]:
    return {
        "id": entity_id,
        "name": name,
        "platform": "cover",
        "assumed_state": True,
        "actions": {
            "open": {"tool": open_tool, "arguments": dict(SIDE_BOTH)},
            "close": {"tool": close_tool, "arguments": dict(SIDE_BOTH)},
            "stop": {"tool": "stop", "arguments": {}},
        },
    }


def device_schema() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "devices": [
            {
                "id": "saatva_bed",
                "name": "Saatva bed",
                "manufacturer": "Saatva",
                "model": "Adjustable Base",
                "entities": [
                    _cover("head", "Head", "start_head_up", "start_head_down"),
                    _cover("feet", "Feet", "start_feet_up", "start_feet_down"),
                    _button("head_up_short", "Head up short", "head_up"),
                    _button("head_down_short", "Head down short", "head_down"),
                    _button("feet_up_short", "Feet up short", "feet_up"),
                    _button("feet_down_short", "Feet down short", "feet_down"),
                    _button("stop", "Stop", "stop", {}),
                    _button("flat", "Flat", "flat"),
                    _button("zero_g", "Zero G", "zero_g"),
                    _button("anti_snore", "Anti-snore", "anti_snore"),
                    _button("memory_1", "Memory 1", "memory_1"),
                    _button("memory_2", "Memory 2", "memory_2"),
                    _button("tv", "TV", "tv"),
                    _button("light", "Light", "light"),
                    _button("massage", "Massage", "massage"),
                ],
            }
        ],
    }
