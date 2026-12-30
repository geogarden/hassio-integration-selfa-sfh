"""Share all documented readings and handle unsupported optional registers."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from decimal import Decimal

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SETTINGS_INTERVAL,
    CONTROL_REGISTERS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SETTINGS_INTERVAL,
    DOMAIN,
)
from .controls import BY_KEY, validate_period
from .modbus_client import (
    SelfaConnectionError,
    SelfahybridModbusClient,
    SelfaRegisterError,
)
from .probe import FIELDS, describe
from .registers import Register, decode_value, read_blocks
from .sfh_diag import PERIOD_BASES, clock_snapshot, period_snapshot
from .tou_audit import capture

_LOGGER = logging.getLogger(__name__)


class SelfahybridCoordinator(DataUpdateCoordinator[dict]):
    """Serialise polls and intentional writes on the same RS485 bus."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SelfahybridModbusClient,
        registers: tuple[Register, ...],
    ) -> None:
        self.entry = entry
        options = {**entry.data, **entry.options}
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client, self.registers = client, registers
        self.settings_interval = options.get(CONF_SETTINGS_INTERVAL, DEFAULT_SETTINGS_INTERVAL)
        self.unsupported: set[str] = set()
        self._slow_values: dict = {}
        self._slow_at = 0.0
        self._bus = asyncio.Lock()
        self._rtc_lock = asyncio.Lock()
        self.last_success = None
        self.battery_raw = {}
        self.rtc_sample = None
        self.clock = {}
        self.mode_history = []
        self.history_store = Store(hass, 1, f"{DOMAIN}.communication.{entry.entry_id}")
        self.tou_samples = []
        self.history_minute = None
        self.last_mode = None
        self.sync_store = Store(hass, 1, f"{DOMAIN}.clock.{entry.entry_id}")
        self.sync_info = {}
        self.periods = {}
        self.read_errors = {}
        self.active_polling = True
        self._register_by_address = {reg.address: reg for reg in registers}
        self.power_limit = float(options.get("control_power_limit_kw", 0))
        self.service_controls = bool(options.get("service_controls", False))
        self.ems_controls = bool(options.get("ems_controls", False))

    def history_snapshot(self):
        return {"tou_samples": list(self.tou_samples), "minutes": self.client.snapshot(), "history": self.mode_history,
                "mode_events": dict(self.client.mode_events)}

    async def restore_history(self):
        saved = await self.history_store.async_load() or {}
        self.tou_samples = saved.get("tou_samples", [])[-1500:]
        self.mode_history = saved.get("history", [])[-50:]
        self.client.restore(saved.get("minutes", []))
        self.client.mode_events = dict(saved.get("mode_events", {}))

    async def _read_group(self, group: list[Register], words: dict[int, int]) -> None:
        first, last = group[0], group[-1]
        try:
            values = await self.client.read_registers(
                first.address, last.address + last.count - first.address, source="regular"
            )
        except SelfaRegisterError as err:
            if err.code not in (2, 3):
                raise
            if len(group) == 1:
                if first.key == "working_status_raw":
                    raise
                self.read_errors[str(first.address)] = err.code
                self.unsupported.add(first.key)
                _LOGGER.debug("Unsupported register: %s (%s)", first.address, first.key)
            else:
                for register in group:
                    await self._read_group([register], words)
            return
        if first.address <= 10100 and first.address + len(values) >= 10103:
            self.rtc_sample = dt_util.now()
        words.update({first.address + i: word for i, word in enumerate(values)})

    async def async_poll_mode(self, now):
        """Refresh only 50000. Do not reset the ordinary polling timer."""
        if not self.active_polling or self._bus.locked() or not self.last_update_success:
            return
        async with self._bus:
            try:
                if self.client.skip_recent_mode(25):
                    return
                raw = (await self.client.read_registers(50000, 1, source="extra"))[0]
            except (SelfaConnectionError, SelfaRegisterError, OSError) as exc:
                self.read_errors["50000"] = getattr(exc, "code", "transport")
                self.async_update_listeners()
                return
            if not self.active_polling:
                return
            self.observe_mode(raw)
            recovered = self.read_errors.pop("50000", None)
            key = self._register_by_address[50000].key
            self.unsupported.discard(key)
            self._slow_values[key] = raw
            if recovered is None and (self.data or {}).get(key) == raw:
                return
            self.data = {**(self.data or {}), key: raw}
            self.async_update_listeners()

    async def _sample_periods(self, words, periods):
        """One FC03 per period. Only fall back when a block is rejected."""
        snapshots = {}
        offline = False
        for base in PERIOD_BASES:
            registers = [reg for reg in periods if base <= reg.address < base + 7]
            if not registers:
                continue
            error = None
            if offline:
                error = "skipped"
            else:
                try:
                    try:
                        block = await self.client.read_registers(base, 7)
                    except SelfaRegisterError as exc:
                        error = exc.code
                        if exc.code in (2, 3):
                            fallback = [r for r in registers if r.key not in self.unsupported]
                            for group in read_blocks(fallback):
                                await self._read_group(group, words)
                    else:
                        words.update({base + i: word for i, word in enumerate(block)})
                        for reg in registers:
                            self.unsupported.discard(reg.key)
                            self.read_errors.pop(str(reg.address), None)
                except SelfaRegisterError as exc:
                    error = exc.code
                except (SelfaConnectionError, OSError):
                    error = "transport"
                    offline = True
            snapshots[base] = period_snapshot(base, words, error)
        self.periods = snapshots

    async def _async_update_data(self) -> dict:
        async with self._bus:
            slow_due = (
                not self._slow_at or time.monotonic() - self._slow_at >= self.settings_interval
            )
            selected = [
                reg
                for reg in self.registers
                if (reg.key not in self.unsupported or 53007 <= reg.address <= 53048)
                and (slow_due if 53007 <= reg.address <= 53048 else not reg.slow or slow_due)
            ]
            words: dict[int, int] = {}
            self.rtc_sample = None
            try:
                ordinary = [r for r in selected if not 53007 <= r.address <= 53048]
                for group in read_blocks(ordinary):
                    await self._read_group(group, words)
            except (SelfaConnectionError, SelfaRegisterError) as err:
                await self.client.disconnect()
                raise UpdateFailed(f"Selfa Modbus: {err}") from err
            if slow_due:
                await self._sample_periods(words, [r for r in selected if 53007 <= r.address <= 53048])
            values = {register.key: decode_value(register, words) for register in selected}
            if values.get("working_status_raw") is None:
                raise UpdateFailed("No working status returned by the inverter (10105)")
            if 50000 in words:
                self.observe_mode(words[50000])
            self.clock = clock_snapshot(words, self.rtc_sample)
            if slow_due:
                self._slow_values = {
                    reg.key: values.get(reg.key) for reg in self.registers if reg.slow
                }
                self._slow_at = time.monotonic()
            result = {**self._slow_values, **values}
            for key in self.unsupported:
                result[key] = None
            self.battery_raw = {str(a): words.get(a) for a in (30254, 30255, 30258, 30259, 32005, 32006)}
            self.last_success = dt_util.utcnow()
            minute = int(self.last_success.timestamp() // 60)
            if minute != self.history_minute:
                capture(self.tou_samples, dt_util.now(), result, self.clock, time.monotonic() - self._slow_at)
                self.history_minute = minute
                self.history_store.async_delay_save(self.history_snapshot, 5)
            return result

    async def async_set_switch(self, key: str, enabled: bool) -> None:
        """Only two documented 0/1 switches can be written."""
        if key not in CONTROL_REGISTERS:
            raise HomeAssistantError("Arbitrary Modbus writes are not exposed")
        async with self._bus:
            try:
                value = await self.client.write_and_confirm(CONTROL_REGISTERS[key], int(enabled))
            except (SelfaConnectionError, SelfaRegisterError) as err:
                raise HomeAssistantError(f"Selfa did not confirm the change: {err}") from err
            self._slow_values[key] = value
            if self.data is not None:
                self.async_set_updated_data({**self.data, key: value})

    async def async_retry_registers(self) -> None:
        """Retry unsupported optional readings on demand."""
        async with self._bus:
            self.unsupported.clear()
            self.read_errors.clear()
            self._slow_at = 0.0
        await self.async_request_refresh()


    def control_raw(self, address):
        reg = self._register_by_address.get(address)
        value = (self.data or {}).get(reg.key) if reg else None
        if value is None:
            return None
        return int(Decimal(str(value)) * reg.divisor) & 65535

    def control_available(self, control):
        return (self.control_raw(control.address) is not None
                and (not control.advanced or self.service_controls)
                and (not control.power or self.power_limit > 0)
                and (control.key != "battery_protocol_control" or self.control_raw(52500) == 1))

    def observe_mode(self, raw, reason="Odczyt Modbus, przyczyna nieznana"):
        mode = BY_KEY["operating_mode"].decode(raw)
        if mode != self.last_mode and self.last_mode in ("general", "tou") and mode in ("general", "tou"):
            self.mode_history = [*self.mode_history[-49:], {
                "at": dt_util.now().isoformat(), "from": self.last_mode, "to": mode, "reason": reason}]
            self.history_store.async_delay_save(self.history_snapshot, 2)
        self.last_mode = mode

    def _store_confirmed(self, address, raw, reason="Sterowanie HA"):
        if address == 50000:
            self.observe_mode(raw, reason)
        reg = self._register_by_address[address]
        value = raw - 65536 if reg.data_type == "I16" and raw & 32768 else raw
        value = value / reg.divisor if reg.divisor != 1 else value
        self._slow_values[reg.key] = value
        self.async_set_updated_data({**(self.data or {}), reg.key: value})

    async def async_set_control(self, key, value):
        if key not in BY_KEY:
            raise HomeAssistantError("Unknown control")
        control = BY_KEY[key]
        if not self.last_update_success or not self.control_available(control):
            raise HomeAssistantError("Control is unavailable or disabled in integration options")
        try:
            raw = control.encode(value)
            if control.power and abs(float(value)) > self.power_limit:
                raise ValueError("Power exceeds the commissioned installation limit")
            if key == "operating_mode" and str(value).startswith("ems_") and not self.ems_controls:
                raise ValueError("Enable expert EMS mode selection in integration options first")
            async with self._bus:
                # Always use live values for read-modify-write operations.
                if control.bit is not None:
                    current = (await self.client.read_registers(control.address, 1))[0]
                    if value:
                        base = 53007 + control.bit * 7
                        start, end = await self.client.read_registers(base + 5, 2)
                        validate_period(start, end)
                    raw = current | (1 << control.bit) if value else current & ~(1 << control.bit)
                elif key.startswith("period_") and control.kind == "time":
                    slot = int(key.split("_")[1]) - 1
                    mask = (await self.client.read_registers(53006, 1))[0]
                    if mask & (1 << slot):
                        raise ValueError("Disable this period before editing its times")
                if key in ("ac_upper_limit", "ac_lower_limit"):
                    other = 50209 if key == "ac_upper_limit" else 50208
                    other_raw = (await self.client.read_registers(other, 1))[0]
                    other_value = BY_KEY["ac_lower_limit" if other == 50209 else "ac_upper_limit"].decode(other_raw)
                    if (key == "ac_upper_limit" and value < other_value) or (key == "ac_lower_limit" and value > other_value):
                        raise ValueError("Lower AC limit must not exceed upper AC limit")
                result = await self.client.write_and_confirm(control.address, raw)
                self._store_confirmed(control.address, result)
        except (ValueError, SelfaConnectionError, SelfaRegisterError) as err:
            raise HomeAssistantError(f"Selfa setting was not confirmed: {err}") from err

    async def async_probe_limits(self):
        if not self.last_update_success or getattr(self, "_probing", False):
            raise HomeAssistantError("Odczyt trwa lub falownik niedostępny")
        self._probing = True
        report = {"started": dt_util.now().isoformat(), "verified": False}
        self.limit_probe = report
        try:
            for address, count, label, divisor in FIELDS:
                item = report[str(address)] = {"candidate": label}
                try:
                    async with self._bus:
                        words = await self.client.read_registers(address, count)
                    if len(words) != count:
                        item["error"] = "short_read"
                        break
                    item.update(describe(words, divisor))
                except SelfaRegisterError:
                    item["error"] = "register_rejected"
                except (SelfaConnectionError, OSError):
                    item["error"] = "transport"
                    break
                await asyncio.sleep(0.2)
            report["finished"] = dt_util.now().isoformat()
        finally:
            self._probing = False
            self.async_update_listeners()

    def auto_drift(self):
        if not self.active_polling or not self.last_update_success or not self.rtc_sample:
            return 0
        stamp = time.time()
        if not 0 <= stamp - self.rtc_sample.timestamp() <= 90:
            return 0
        if stamp - self.sync_info.get("auto_epoch", 0) < 86400:
            return 0
        offset = (self.clock or {}).get("offset") or 0
        return offset if abs(offset) > 10 else 0

    async def async_sync_clock(self, auto_guard=None):
        if self._rtc_lock.locked():
            raise HomeAssistantError("Synchronizacja już trwa")
        async with self._rtc_lock:
            info = {"last_success": self.sync_info.get("last_success"),
                    "auto_epoch": self.sync_info.get("auto_epoch", 0),
                    "trigger": "auto" if auto_guard else "manual"}
            try:
                info.update(stage="Oczekiwanie RTC", requested=dt_util.now().isoformat(),
                            missed_minutes=0)
                for _ in range(3):
                    stamp = dt_util.now().timestamp()
                    target = (int(stamp) // 60 + 1) * 60
                    await asyncio.sleep(target - stamp + 0.02)
                    async with self._bus:
                        if not self.active_polling or (auto_guard and not auto_guard()):
                            info.update(status="Anulowano", verification="cancelled")
                            return
                        now = dt_util.now()
                        if not self.last_update_success or not 2019 <= now.year <= 2099:
                            raise HomeAssistantError("Falownik niedostępny lub błędny rok HA")
                        if now.second or int(now.timestamp()) != target:
                            info["missed_minutes"] += 1
                            continue
                        info.update(attempt=now.isoformat(), before=dict(self.clock or {}),
                                    before_sample=self.rtc_sample.isoformat() if self.rtc_sample else None)
                        info["stage"] = "FC16 20000–20002"
                        sent = time.monotonic()
                        if auto_guard:
                            info["auto_epoch"] = now.timestamp()
                        await self.client.write_clock(now, info, auto_guard)
                        break
                else:
                    info["verification"] = "missed_window"
                    raise HomeAssistantError("Magistrala zajęta na początku minuty. Bez zapisu.")
                info["write_ack_ms"] = round((time.monotonic() - sent) * 1000, 1)
                info["tolerance_s"] = 3
                info["stage"] = "FC03 10100–10102"
                info["checks"] = []
                ack = time.monotonic()
                deadlines = (0, 1, 5, 15, 30)
                last_read = None
                for index, delay in enumerate(deadlines):
                    due = ack + delay
                    if last_read is not None and delay == 30:
                        due = max(due, last_read + 1)
                    await asyncio.sleep(max(0, due - time.monotonic()))
                    if not self.active_polling:
                        info.update(status="Przerwano", verification="unloaded")
                        return
                    try:
                        async with self._bus:
                            started = time.monotonic()
                            if delay != 30 and (
                                started >= ack + deadlines[index + 1] or
                                (last_read is not None and started - last_read < 0.8)
                            ):
                                info["checks"].append(dict(planned_s=delay, skipped=True,
                                    actual_s=round(started - ack, 3)))
                                continue
                            last_read = started
                            values = await self.client.read_registers(10100, 3)
                    except (SelfaConnectionError, SelfaRegisterError, OSError) as exc:
                        info["checks"].append(dict(at=dt_util.now().isoformat(),
                            planned_s=delay, error=type(exc).__name__))
                        if delay == 30 or isinstance(exc, SelfaRegisterError):
                            info["verification"] = "register_error" if isinstance(
                                exc, SelfaRegisterError) else "transport_error"
                            raise
                        continue
                    received = time.monotonic()
                    sampled = dt_util.now()
                    words = dict(enumerate(values, 10100))
                    snapshot = clock_snapshot(words, sampled)
                    info["checks"].append(dict(at=sampled.isoformat(), planned_s=delay,
                        actual_s=round(started - ack, 3),
                        elapsed_s=round(sampled.timestamp() - now.timestamp(), 3),
                        read_ms=round((received - started) * 1000, 1),
                        since_write_ms=round((received - sent) * 1000, 1),
                        raw_words=values, inverter_date=snapshot.get("date"),
                        inverter_time=snapshot.get("time"),
                        offset_s=snapshot.get("offset") if snapshot else None))
                info["verification"] = "invalid_clock" if not snapshot else (
                    "confirmed" if abs(snapshot["offset"]) <= 3 else "outside_tolerance")
                if not snapshot:
                    raise HomeAssistantError("Nieprawidłowa data w odczycie kontrolnym")
                self.rtc_sample = sampled
                self.clock = snapshot
                data = dict(self.data or {})
                for address, raw in words.items():
                    data[self._register_by_address[address].key] = raw
                self.data = data
                info["offset_s"] = snapshot["offset"]
                prior = info["before"].get("offset")
                if prior is not None:
                    info["offset_change_s"] = snapshot["offset"] - prior
                if abs(snapshot["offset"]) > 3:
                    raise HomeAssistantError(f"Odchylenie po kontroli: {snapshot['offset']} s")
                info.update(status="OK", last_success=sampled.isoformat())
            except (SelfaConnectionError, SelfaRegisterError, OSError, HomeAssistantError) as err:
                stage = info.get("stage", "Przed zapisem")
                prefix = "Zapis przyjęty, błąd kontroli" if stage.startswith("FC03") else "Brak potwierdzenia"
                msg = f"{prefix} RTC ({stage}): {err}"
                info.update(status="Błąd", error=msg)
                raise HomeAssistantError(msg) from err
            finally:
                self.sync_info = info
                self.async_update_listeners()
                try:
                    await self.sync_store.async_save(info)
                except (OSError, HomeAssistantError) as err:
                    _LOGGER.warning("RTC status could not be saved: %s", err)

    async def async_wo_command(self, command):
        commands = {"off_grid_on": (50200, 1), "off_grid_off": (50200, 0), "clear_off_grid_overload": (50201, 1)}
        if not self.service_controls or not self.last_update_success or command not in commands:
            raise HomeAssistantError("Service command disabled or inverter unavailable")
        async with self._bus:
            try:
                await self.client.write_command(*commands[command])
            except (SelfaConnectionError, SelfaRegisterError) as err:
                raise HomeAssistantError(f"Command not acknowledged: {err}") from err
        await self.async_request_refresh()
