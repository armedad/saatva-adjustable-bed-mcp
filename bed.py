"""Bluetooth connection to one or two Saatva bed receivers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from bleak import BleakClient, BleakScanner

from protocol import NOTIFY_UUID, REFRESH_SECONDS, SERVICE_UUID, WRITE_UUID, command_frame


@dataclass
class Receiver:
    name: str
    address: str
    rssi: int | None


class BedLink:
    def __init__(self) -> None:
        self.clients: dict[str, BleakClient] = {}
        self._hold_task: asyncio.Task | None = None
        self._hold_name: str | None = None

    @property
    def connected_addresses(self) -> list[str]:
        return [address for address, client in self.clients.items() if client.is_connected]

    async def scan(self, seconds: float = 8.0) -> list[Receiver]:
        found = await BleakScanner.discover(timeout=seconds, return_adv=True)
        receivers: list[Receiver] = []
        for address, (device, advertisement) in found.items():
            name = advertisement.local_name or device.name or ""
            uuids = {uuid.lower() for uuid in (advertisement.service_uuids or [])}
            if name.upper().startswith("QRRM") or SERVICE_UUID in uuids:
                receivers.append(Receiver(name=name or address, address=address, rssi=advertisement.rssi))
        receivers.sort(key=lambda item: item.name)
        return receivers

    async def ensure_connected(self, addresses: list[str]) -> None:
        wanted = list(dict.fromkeys(addresses))
        if wanted and set(wanted) == set(self.connected_addresses) and len(self.connected_addresses) == len(wanted):
            return
        await self.connect(wanted)

    async def connect(self, addresses: list[str]) -> None:
        await self.disconnect()
        errors: list[str] = []

        async def open_one(address: str) -> None:
            client = BleakClient(address, timeout=25.0)
            try:
                await client.connect()
                if not client.is_connected:
                    raise RuntimeError("not connected")
                self.clients[address] = client
            except Exception as exc:
                errors.append(f"{address}: {exc}")
                try:
                    await client.disconnect()
                except Exception:
                    pass

        await asyncio.gather(*(open_one(address) for address in addresses))
        if not self.clients:
            raise RuntimeError("; ".join(errors) or "no receivers connected")
        if errors:
            raise RuntimeError("connected some receivers, failed: " + "; ".join(errors))

    async def disconnect(self) -> None:
        await self.stop_hold()
        clients = list(self.clients.values())
        self.clients.clear()
        for client in clients:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def tap(self, name: str) -> None:
        await self.stop_hold()
        await self._write_all(command_frame(name))

    async def start_hold(self, name: str) -> None:
        await self.stop_hold()
        self._hold_name = name
        await self._write_all(command_frame(name))
        self._hold_task = asyncio.create_task(self._hold_loop(name))

    async def stop_hold(self) -> None:
        task = self._hold_task
        self._hold_task = None
        self._hold_name = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _hold_loop(self, name: str) -> None:
        payload = command_frame(name)
        while True:
            await asyncio.sleep(REFRESH_SECONDS)
            await self._write_all(payload)

    async def _write_all(self, payload: bytes) -> None:
        if not self.clients:
            raise RuntimeError("not connected")
        for address, client in list(self.clients.items()):
            if not client.is_connected:
                raise RuntimeError(f"{address} disconnected")
            await self._write(client, payload)

    async def _write(self, client: BleakClient, payload: bytes) -> None:
        characteristic = client.services.get_characteristic(WRITE_UUID)
        if characteristic is None:
            raise RuntimeError("bed write characteristic missing")
        # The official BedTech/Saatva apps write with a response. The receiver
        # also accepts write-without-response, which is the fallback.
        try:
            await client.write_gatt_char(characteristic, payload, response=True)
        except Exception:
            await client.write_gatt_char(characteristic, payload, response=False)


# Imported by the UI only to keep the notify UUID documented next to the link.
_ = NOTIFY_UUID
