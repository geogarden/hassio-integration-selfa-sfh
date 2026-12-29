"""Serialized, paced Modbus exchanges over an Ethernet-to-RS485 gateway."""

from __future__ import annotations

import asyncio
import time
from collections import Counter, deque

from pymodbus.client import AsyncModbusTcpClient, AsyncModbusUdpClient
from pymodbus.exceptions import ModbusException
from pymodbus.framer import FramerType


class SelfaConnectionError(Exception):
    """Transport failure; retry without blacklisting register addresses."""


class SelfaRegisterError(Exception):
    """The inverter responded with a Modbus exception."""

    def __init__(self, address: int, code: int) -> None:
        super().__init__(f"Register {address}: Modbus exception {code}")
        self.address, self.code = address, code


class SelfahybridModbusClient:
    """One socket, one exchange in flight, real RTU framing where selected."""

    def __init__(
        self,
        host: str,
        port: int,
        slave_id: int = 247,
        protocol: str = "rtu_over_tcp",
        *,
        timeout: float = 3,
        request_delay: float = 0.2,
    ) -> None:
        self.host, self.port, self.slave_id = host, port, slave_id
        self.protocol, self.timeout = protocol, timeout
        self.request_delay = request_delay
        self._client = None
        self._lock = asyncio.Lock()
        self._last_request = 0.0
        self._minutes = deque()
        self._totals = Counter()
        self._cooldown = 0

    def _trim(self, minute):
        while self._minutes and self._minutes[0][0] <= minute - 1440:
            expired = self._minutes.popleft()[1]
            self._totals.subtract(expired)
            for key in expired:
                if not self._totals[key]:
                    del self._totals[key]

    def snapshot(self):
        self._trim(int(time.time() // 60))
        return [[minute, dict(bucket)] for minute, bucket in self._minutes]

    def restore(self, rows):
        now = int(time.time() // 60)
        self._minutes.clear()
        self._totals.clear()
        for minute, bucket in rows:
            if now - 1440 < minute <= now:
                self._minutes.append((minute, Counter(bucket)))
                self._totals.update(bucket)

    def _record(self, outcome):
        minute = int(time.time() // 60)
        self._trim(minute)
        if not self._minutes or self._minutes[-1][0] != minute:
            self._minutes.append((minute, Counter()))
        bucket = self._minutes[-1][1]
        bucket[outcome] += 1
        self._totals[outcome] += 1
        if outcome == "ok":
            ms = (time.monotonic() - self._sent_at) * 1000
            bucket["ms"] += ms
            self._totals["ms"] += ms

    def diagnostics(self):
        self._trim(int(time.time() // 60))
        counts = self._totals
        ok = counts["ok"]
        errors = counts["transport"] + counts["exception"]
        attempts = ok + errors
        blocks = {}
        for key, n in counts.items():
            if key.startswith("block/") and n:
                _, span, kind = key.split("/")
                blocks.setdefault(span, {})[kind] = n
        return dict(retries=counts["retry"], failed_reads=counts["failed_read"],
                    block_errors=blocks, delay_ms=round(self.request_delay * 1000),
                    quality=round(100 * ok / attempts, 3) if attempts else None,
                    latency=round(counts["ms"] / ok, 2) if ok else None,
                    failures=errors, attempts=attempts, transport=counts["transport"],
                    exceptions=counts["exception"], recovered=counts["recovered"])

    def _create_client(self):
        kwargs = {"host": self.host, "port": self.port, "timeout": self.timeout, "retries": 0}
        if self.protocol == "udp":
            return AsyncModbusUdpClient(**kwargs, framer=FramerType.SOCKET)
        framer = FramerType.RTU if self.protocol == "rtu_over_tcp" else FramerType.SOCKET
        return AsyncModbusTcpClient(**kwargs, framer=framer)

    def _close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    async def _connect(self) -> None:
        if self._client is not None and self._client.connected:
            return
        self._close()
        self._client = self._create_client()
        try:
            async with asyncio.timeout(self.timeout + 1):
                if not await self._client.connect():
                    raise SelfaConnectionError("Gateway did not accept the connection")
        except asyncio.CancelledError:
            self._close()
            raise
        except (TimeoutError, OSError, ModbusException, SelfaConnectionError) as err:
            self._close()
            raise SelfaConnectionError(str(err)) from err

    async def connect(self) -> None:
        """Open a socket; only a read verifies the protocol and unit ID."""
        async with self._lock:
            await self._connect()

    async def disconnect(self) -> None:
        """Always release the socket, including disconnected clients."""
        async with self._lock:
            self._close()

    async def _exchange(self, method: str, **kwargs):
        await self._connect()
        # Leave extra turnaround time on reads immediately after a transport error.
        quiet = self.request_delay
        if method == "read_holding_registers" and self._cooldown:
            quiet = max(quiet, 0.35)
            self._cooldown -= 1
        delay = quiet - (time.monotonic() - self._last_request)
        if delay > 0:
            await asyncio.sleep(delay)
        self._sent_at = time.monotonic()
        try:
            async with asyncio.timeout(self.timeout + 1):
                response = await getattr(self._client, method)(device_id=self.slave_id, **kwargs)
        except asyncio.CancelledError:
            self._close()
            raise
        except (TimeoutError, OSError, ModbusException) as err:
            self._close()
            raise SelfaConnectionError(str(err)) from err
        finally:
            self._last_request = time.monotonic()
        if response is None:
            self._close()
            raise SelfaConnectionError("Empty Modbus response")
        if response.isError():
            code = getattr(response, "exception_code", None)
            if code is None:
                raise SelfaConnectionError(str(response))
            raise SelfaRegisterError(kwargs["address"], code)
        return response

    async def _read(self, address, count):
        span = str(address) if count == 1 else f"{address}-{address + count - 1}"
        for attempt in range(2):
            if attempt:
                self._record("retry")
                self._record(f"block/{span}/retry")
            try:
                response = await self._exchange("read_holding_registers", address=address, count=count)
                if len(response.registers) != count:
                    raise SelfaConnectionError(f"Short response at {address}")
            except SelfaRegisterError as err:
                self._record("exception")
                self._record(f"block/{span}/exception_{err.code}")
                self._record("failed_read")
                raise
            except SelfaConnectionError as err:
                self._record("transport")
                cause = type(err.__cause__).__name__ if err.__cause__ else "transport"
                self._record(f"block/{span}/{cause}")
                self._cooldown = 3
                self._close()
                if attempt:
                    self._record("failed_read")
                    self._record(f"block/{span}/exhausted")
                    raise
                await asyncio.sleep(0.25)
            else:
                self._record("ok")
                if attempt:
                    self._record("recovered")
                    self._record(f"block/{span}/recovered")
                return list(response.registers)

    async def read_registers(self, address: int, count: int) -> list[int]:
        """One retry only for FC03 transport failures."""
        async with self._lock:
            return await self._read(address, count)

    async def write_and_confirm(self, address: int, value: int) -> int:
        """Write and confirm under one lock; caller enforces the allowlist."""
        async with self._lock:
            await self._exchange("write_register", address=address, value=value)
            confirmed = (await self._read(address, 1))[0]
            if confirmed != value:
                raise SelfaConnectionError("Inverter did not confirm the requested switch state")
            return confirmed


    async def write_command(self, address: int, value: int) -> None:
        """A WO command has a Modbus acknowledgement, not register readback."""
        async with self._lock:
            await self._exchange("write_register", address=address, value=value)

    async def write_clock(self, now):
        """One FC16 request restricted to the three RTC words. Never retry as FC06."""
        if not 2019 <= now.year <= 2099:
            raise ValueError("RTC supports years 2019–2099")
        values = [((now.year % 100) << 8) | now.month,
                  (now.day << 8) | now.hour, (now.minute << 8) | now.second]
        async with self._lock:
            ack = await self._exchange("write_registers", address=20000, values=values)
            if getattr(ack, "address", None) != 20000 or getattr(ack, "count", None) != 3:
                raise SelfaConnectionError("Unexpected FC16 acknowledgement")
