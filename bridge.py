"""MCP bridge from this PC to the Saatva bed Bluetooth receivers."""

from __future__ import annotations

import asyncio
import json
import secrets
from pathlib import Path
from typing import Any

from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP

from bed import BedLink
from protocol import HOLD_CODES, TAP_CODES
from schema import device_schema

CONFIG_PATH = Path(__file__).with_name("bridge-config.json")
SAVE_COMMANDS = {"save_memory_1", "save_memory_2"}
DEFAULT_RECEIVERS = {
    "QRRM153912": "57:4C:54:01:CF:0A",
    "QRRM147600": "57:4C:54:7A:25:A2",
}
PULSE_SECONDS = 0.4


def load_config() -> dict[str, Any]:
    if CONFIG_PATH.exists():
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        config = {}
    config.setdefault("host", "0.0.0.0")
    config.setdefault("port", 8952)
    config.setdefault("idle_seconds", 90)
    config.setdefault("max_move_seconds", 30)
    config.setdefault("pulse_seconds", PULSE_SECONDS)
    config.setdefault("receivers", DEFAULT_RECEIVERS)
    if not config.get("token"):
        config["token"] = secrets.token_urlsafe(24)
    CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return config


def resolve_side(side: str, receivers: dict[str, str]) -> list[str]:
    key = side.strip()
    if key == "both":
        return list(receivers.values())
    if key in receivers:
        return [receivers[key]]
    for name, address in receivers.items():
        if key.lower() in {name.lower(), address.lower()}:
            return [address]
    known = ", ".join(["both", *receivers])
    raise ValueError(f"side must be one of: {known}")


class StaticTokenVerifier:
    def __init__(self, token: str) -> None:
        self.token = token

    async def verify_token(self, token: str) -> AccessToken | None:
        if token != self.token:
            return None
        return AccessToken(token=token, client_id="saatva-bed", scopes=["bed"])


class BedBridge:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.link = BedLink()
        self.lock = asyncio.Lock()
        self.idle_task: asyncio.Task | None = None
        self.move_limit_task: asyncio.Task | None = None
        self.moving: str | None = None
        self.moving_side: str | None = None

    def status(self) -> dict[str, Any]:
        connected = self.link.connected_addresses
        names = [
            name
            for name, address in self.config["receivers"].items()
            if address in connected
        ]
        return {
            "ok": True,
            "connected": names,
            "moving": self.moving,
            "side": self.moving_side,
            "idle_seconds": self.config["idle_seconds"],
            "pulse_seconds": self.config["pulse_seconds"],
            "max_move_seconds": self.config["max_move_seconds"],
        }

    async def pulse(self, command: str, side: str) -> dict[str, Any]:
        if command not in HOLD_CODES:
            raise ValueError(f"{command} is not a move button")
        async with self.lock:
            await self._connect(side)
            try:
                await self._stop_move()
                await self.link.start_hold(command)
                self.moving = command
                self.moving_side = side
                await asyncio.sleep(float(self.config["pulse_seconds"]))
            finally:
                await self._stop_move()
            self._arm_idle()
            result = self.status()
            result["command"] = command
            result["side"] = side
            result["pulse"] = True
            return result

    async def start(self, command: str, side: str) -> dict[str, Any]:
        if command not in HOLD_CODES:
            raise ValueError(f"{command} is not a move button")
        async with self.lock:
            await self._connect(side)
            try:
                await self._stop_move()
                await self.link.start_hold(command)
            except Exception:
                await self._disconnect()
                raise
            self.moving = command
            self.moving_side = side
            self._arm_move_limit()
            if self.idle_task is not None:
                self.idle_task.cancel()
                self.idle_task = None
            result = self.status()
            result["command"] = command
            result["side"] = side
            return result

    async def tap(self, command: str, side: str, confirm: bool = False) -> dict[str, Any]:
        if command not in TAP_CODES:
            raise ValueError(f"unknown command {command}")
        if command in SAVE_COMMANDS and not confirm:
            raise ValueError(f"{command} requires confirm true")
        async with self.lock:
            await self._connect(side)
            try:
                await self._stop_move()
                await self.link.tap(command)
            except Exception:
                await self._disconnect()
                raise
            self._arm_idle()
            result = self.status()
            result["command"] = command
            result["side"] = side
            return result

    async def stop(self) -> dict[str, Any]:
        async with self.lock:
            await self._stop_move()
            if self.link.connected_addresses:
                self._arm_idle()
            result = self.status()
            result["command"] = "stop"
            return result

    async def disconnect(self) -> dict[str, Any]:
        async with self.lock:
            await self._disconnect()
            return self.status()

    async def _connect(self, side: str) -> None:
        addresses = resolve_side(side, self.config["receivers"])
        await self.link.ensure_connected(addresses)

    def _arm_idle(self) -> None:
        if self.idle_task is not None:
            self.idle_task.cancel()
        self.idle_task = asyncio.create_task(self._idle_disconnect())

    async def _idle_disconnect(self) -> None:
        try:
            await asyncio.sleep(float(self.config["idle_seconds"]))
        except asyncio.CancelledError:
            return
        async with self.lock:
            if self.moving:
                return
            await self.link.disconnect()

    def _arm_move_limit(self) -> None:
        if self.move_limit_task is not None:
            self.move_limit_task.cancel()
        self.move_limit_task = asyncio.create_task(self._stop_after_limit())

    async def _stop_after_limit(self) -> None:
        try:
            await asyncio.sleep(float(self.config["max_move_seconds"]))
        except asyncio.CancelledError:
            return
        async with self.lock:
            await self._stop_move()
            self._arm_idle()

    async def _stop_move(self) -> None:
        task = self.move_limit_task
        self.move_limit_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        self.moving = None
        self.moving_side = None
        await self.link.stop_hold()

    async def _disconnect(self) -> None:
        if self.idle_task is not None:
            self.idle_task.cancel()
            self.idle_task = None
        await self._stop_move()
        await self.link.disconnect()

    async def close(self) -> None:
        async with self.lock:
            await self._disconnect()


def build_mcp(bridge: BedBridge) -> FastMCP:
    config = bridge.config
    mcp = FastMCP(
        "saatva-bed",
        instructions=(
            "Controls the Saatva adjustable bed over Bluetooth. "
            "head_up, head_down, feet_up, and feet_down are short presses. "
            "start_head_up and the other start tools keep moving until stop. "
            "side is both, QRRM153912, or QRRM147600. "
            "A continuous move stops by itself after max_move_seconds if stop is not called. "
            "device_schema returns the devices and entities for a Home Assistant integration."
        ),
        host=config["host"],
        port=int(config["port"]),
        streamable_http_path="/mcp",
        stateless_http=True,
        token_verifier=StaticTokenVerifier(config["token"]),
        auth=AuthSettings(
            issuer_url=f"http://127.0.0.1:{config['port']}",
            resource_server_url=f"http://127.0.0.1:{config['port']}/mcp",
            required_scopes=["bed"],
        ),
    )

    @mcp.tool(name="device_schema")
    async def device_schema_tool() -> dict[str, Any]:
        """Return the devices and entities this MCP server provides."""
        return device_schema()

    @mcp.tool()
    async def bed_status() -> dict[str, Any]:
        """Report whether the bed is connected and whether a move is running."""
        return bridge.status()

    @mcp.tool()
    async def head_up(side: str = "both") -> dict[str, Any]:
        """Short press of Head Up, like a quick tap on the remote."""
        return await bridge.pulse("head_up", side)

    @mcp.tool()
    async def head_down(side: str = "both") -> dict[str, Any]:
        """Short press of Head Down, like a quick tap on the remote."""
        return await bridge.pulse("head_down", side)

    @mcp.tool()
    async def feet_up(side: str = "both") -> dict[str, Any]:
        """Short press of Feet Up, like a quick tap on the remote."""
        return await bridge.pulse("feet_up", side)

    @mcp.tool()
    async def feet_down(side: str = "both") -> dict[str, Any]:
        """Short press of Feet Down, like a quick tap on the remote."""
        return await bridge.pulse("feet_down", side)

    @mcp.tool()
    async def start_head_up(side: str = "both") -> dict[str, Any]:
        """Start raising the head. Keeps moving until stop."""
        return await bridge.start("head_up", side)

    @mcp.tool()
    async def start_head_down(side: str = "both") -> dict[str, Any]:
        """Start lowering the head. Keeps moving until stop."""
        return await bridge.start("head_down", side)

    @mcp.tool()
    async def start_feet_up(side: str = "both") -> dict[str, Any]:
        """Start raising the feet. Keeps moving until stop."""
        return await bridge.start("feet_up", side)

    @mcp.tool()
    async def start_feet_down(side: str = "both") -> dict[str, Any]:
        """Start lowering the feet. Keeps moving until stop."""
        return await bridge.start("feet_down", side)

    @mcp.tool()
    async def stop() -> dict[str, Any]:
        """Stop the current head or feet movement."""
        return await bridge.stop()

    @mcp.tool()
    async def flat(side: str = "both") -> dict[str, Any]:
        """Press Flat."""
        return await bridge.tap("flat", side)

    @mcp.tool()
    async def zero_g(side: str = "both") -> dict[str, Any]:
        """Press Zero G."""
        return await bridge.tap("zero_g", side)

    @mcp.tool()
    async def anti_snore(side: str = "both") -> dict[str, Any]:
        """Press Anti-snore."""
        return await bridge.tap("anti_snore", side)

    @mcp.tool()
    async def memory_1(side: str = "both") -> dict[str, Any]:
        """Recall memory position 1."""
        return await bridge.tap("memory_1", side)

    @mcp.tool()
    async def memory_2(side: str = "both") -> dict[str, Any]:
        """Recall memory position 2."""
        return await bridge.tap("memory_2", side)

    @mcp.tool()
    async def save_memory_1(side: str = "both", confirm: bool = False) -> dict[str, Any]:
        """Save the current position as memory 1. Requires confirm true."""
        return await bridge.tap("save_memory_1", side, confirm)

    @mcp.tool()
    async def save_memory_2(side: str = "both", confirm: bool = False) -> dict[str, Any]:
        """Save the current position as memory 2. Requires confirm true."""
        return await bridge.tap("save_memory_2", side, confirm)

    @mcp.tool()
    async def tv(side: str = "both") -> dict[str, Any]:
        """Press TV. Present on Adjustable Base Plus remotes."""
        return await bridge.tap("tv", side)

    @mcp.tool()
    async def light(side: str = "both") -> dict[str, Any]:
        """Toggle the under-bed light. Present on Adjustable Base Plus remotes."""
        return await bridge.tap("light", side)

    @mcp.tool()
    async def massage(side: str = "both") -> dict[str, Any]:
        """Toggle massage. Present on Adjustable Base Plus remotes."""
        return await bridge.tap("massage", side)

    @mcp.tool()
    async def disconnect() -> dict[str, Any]:
        """Stop any move and drop the Bluetooth connection now."""
        return await bridge.disconnect()

    return mcp


def main() -> None:
    config = load_config()
    bridge = BedBridge(config)
    build_mcp(bridge).run(transport="streamable-http")


if __name__ == "__main__":
    main()
