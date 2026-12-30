"""Confirmed writes against a local Modbus server; no physical inverter."""
import asyncio
from datetime import UTC, datetime, time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.selfa_sfh.controls import BY_KEY, CONTROLS, validate_period
from custom_components.selfa_sfh.coordinator import SelfahybridCoordinator
from custom_components.selfa_sfh.faults import fault_attributes
from custom_components.selfa_sfh.registers import load_registers
from tests.conftest import make_entry
from tests.test_selfa import client


def test_allowlist_and_physical_encoding():
    assert len(BY_KEY) == len(CONTROLS)
    addresses = {r.address for r in load_registers()}
    assert {c.address for c in CONTROLS} <= addresses
    assert not {c.address for c in CONTROLS} & set(range(53500, 53524))
    assert BY_KEY['operating_mode'].encode('economic') == 0x0102
    assert BY_KEY['on_grid_end_soc'].encode(25.5) == 255
    assert BY_KEY['on_grid_end_soc'].decode(255) == 25.5
    assert BY_KEY['battery_target'].encode(-1.23) == 65536 - 123
    assert BY_KEY['battery_target'].decode(65536 - 123) == -1.23
    assert BY_KEY['period_1_start'].encode(time(23, 59)) == 0x173B
    for value in (float('nan'), float('inf'), -0.1, 100.1, 22.55):
        with pytest.raises(ValueError):
            BY_KEY['on_grid_end_soc'].encode(value)
    with pytest.raises(ValueError):
        BY_KEY['power_factor'].encode(0)
    with pytest.raises(ValueError):
        BY_KEY['period_1_start'].encode(time(1, 2, 3))
    with pytest.raises(ValueError):
        validate_period(0x1800, 0x0100)
    validate_period(0x1700, 0x0100)  # Overnight periods are valid.


def test_diagnostics_preserve_unknown_flags():
    data = fault_attributes('fault_flag1', 1 | (1 << 31))
    assert data['active_faults'][0] == 'Brak sieci'
    assert data['unknown_bits'] == [31]
    assert fault_attributes('bms_error_code', 1)['unknown_bits'] == [0]


async def prepared(hass, gateway, options=None):
    regs = load_registers()
    for reg in regs:
        for a in range(reg.address, reg.address + reg.count):
            gateway.words.setdefault(a, 0)
    gateway.words[10105] = 2
    bus = client(gateway)
    coord = SelfahybridCoordinator(hass, make_entry(gateway, options=options), bus, regs)
    coord.async_set_updated_data(await coord._async_update_data())
    return coord, bus


@pytest.mark.asyncio
async def test_mode_and_numeric_confirmation(hass, gateway):
    coord, bus = await prepared(hass, gateway)
    try:
        assert all(r[0] == 3 for r in gateway.requests)  # Loading never writes.
        await coord.async_set_control('operating_mode', 'economic')
        assert gateway.words[50000] == 0x0102
        await coord.async_set_control('on_grid_end_soc', 25.5)
        assert gateway.words[52503] == 255
        gateway.reject_writes = True
        with pytest.raises(HomeAssistantError):
            await coord.async_set_control('on_grid_end_soc', 30)
        assert coord.control_raw(52503) == 255
        with pytest.raises(HomeAssistantError):
            await coord.async_set_control('anything', 1)
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
async def test_mask_is_fresh_and_concurrent_changes_preserve_bits(hass, gateway):
    coord, bus = await prepared(hass, gateway)
    for slot in range(6):
        gateway.words[53012 + slot*7] = 0x0100
        gateway.words[53013 + slot*7] = 0x0200
    gateway.words[53006] = 0x8000  # Reserved bit must survive.
    try:
        await asyncio.gather(coord.async_set_control('period_1_enabled', True),
                             coord.async_set_control('period_2_enabled', True))
        assert gateway.words[53006] == 0x8003
        with pytest.raises(HomeAssistantError, match='Disable this period'):
            await coord.async_set_control('period_1_start', time(3, 0))
        await coord.async_set_control('period_1_enabled', False)
        await coord.async_set_control('period_1_start', time(23, 59))
        assert gateway.words[53012] == 0x173B
        assert gateway.words[53006] == 0x8002
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
async def test_service_and_ems_gates_and_power_ceiling(hass, gateway):
    coord, bus = await prepared(hass, gateway)
    try:
        with pytest.raises(HomeAssistantError):
            await coord.async_set_control('operating_mode', 'ems_battery')
        with pytest.raises(HomeAssistantError):
            await coord.async_set_control('ac_target', 1)
        with pytest.raises(HomeAssistantError):
            await coord.async_wo_command('off_grid_on')
        coord.service_controls = coord.ems_controls = True
        coord.power_limit = 8
        await coord.async_set_control('battery_target', -2.65)
        assert gateway.words[50207] == 65536 - 265
        with pytest.raises(HomeAssistantError):
            await coord.async_set_control('battery_target', 8.01)
        await coord.async_set_control('operating_mode', 'ems_battery')
        assert gateway.words[50000] == 0x0303
        with patch.object(coord, 'async_request_refresh', new_callable=AsyncMock):
            gateway.requests.clear()
            await coord.async_wo_command('clear_off_grid_overload')
            assert gateway.requests == [(6, 50201, 1, 247)]
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["tcp", "rtu_over_tcp"])
async def test_clock_confirmed_and_no_automatic_sync(hass, gateway, protocol):
    gateway.protocol = protocol
    coord, bus = await prepared(hass, gateway)
    try:
        assert all(r[0] == 3 for r in gateway.requests)
        gateway.requests.clear()
        instant = datetime(2026, 12, 27, 19, 13, 0, tzinfo=UTC)
        previous = datetime(2026, 12, 27, 19, 12, 33, tzinfo=UTC)
        elapsed = 0.0

        async def advance(seconds):
            nonlocal elapsed
            assert not coord._bus.locked()
            elapsed += seconds

        async def sync():
            times = iter([previous, previous])
            with (
                patch("custom_components.selfa_sfh.coordinator.dt_util.now",
                      side_effect=lambda: next(times, instant)),
                patch("custom_components.selfa_sfh.coordinator.asyncio",
                      SimpleNamespace(sleep=advance)),
                patch("custom_components.selfa_sfh.coordinator.time",
                      SimpleNamespace(monotonic=lambda: elapsed)),
                patch("custom_components.selfa_sfh.modbus_client.time.time",
                      return_value=instant.timestamp() + 0.02),
            ):
                await coord.async_sync_clock()

        await sync()
        assert gateway.requests == [(16, 20000, 3, 247)] + [(3, 10100, 3, 247)] * 5
        assert [gateway.words[20000 + i] for i in range(3)] == [0x1A0C, 0x1B13, 0x0D00]
        assert coord.clock["offset"] == 0
        assert len(coord.sync_info["checks"]) == 5
        assert coord.sync_info["write_ack_ms"] >= 0
        assert coord.sync_info["checks"][0]["inverter_time"] == "19:13:00"
        assert coord.sync_info["status"] == "OK"
        assert coord.sync_info["verification"] == "confirmed"
        assert "before" in coord.sync_info
        gateway.reject_writes = True
        with pytest.raises(HomeAssistantError, match="FC16.*exception 2"):
            await sync()
        assert len(gateway.requests) == 7
        assert coord.sync_info["status"] == "Błąd"
        assert (await coord.sync_store.async_load())["last_success"] == instant.isoformat()
        gateway.reject_writes = False
        for words in ([0, 0, 0], [0x1301, 0x0100, 0]):
            with patch.object(bus, "read_registers", AsyncMock(return_value=words)):
                with pytest.raises(HomeAssistantError, match="FC03"):
                    await sync()
        assert coord.sync_info["last_success"] == instant.isoformat()
        assert not any(r[0] == 6 for r in gateway.requests)
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
async def test_invalid_period_never_enables_or_touches_reserved_bits(hass, gateway):
    coord, bus = await prepared(hass, gateway)
    gateway.words[53006] = 0xC000
    gateway.words[53012] = gateway.words[53013] = 0
    try:
        gateway.requests.clear()
        with pytest.raises(HomeAssistantError):
            await coord.async_set_control('period_1_enabled', True)
        assert gateway.words[53006] == 0xC000
        assert not any(req[0] == 6 for req in gateway.requests)
    finally:
        await bus.disconnect()


def test_all_controls_have_names_and_translated_enum_states():
    import json
    from pathlib import Path
    root = Path(__file__).parents[1] / 'custom_components/selfa_sfh'
    for path in ('strings.json', 'translations/en.json', 'translations/pl.json'):
        catalog = json.loads((root / path).read_text())
        for control in CONTROLS:
            item = catalog['entity'][control.kind][control.key]
            assert item['name'].strip()
            if control.kind == 'select':
                expected = {key for key, _ in control.choices}
                if control.key.startswith('period_') and control.key.endswith('_source'):
                    expected.add('not_applicable')
                    assert item['state']['not_applicable'].strip()
                    with pytest.raises(ValueError):
                        control.encode('not_applicable')
                assert set(item['state']) == expected


@pytest.mark.asyncio
async def test_read_retry_and_history(hass, gateway):
    from custom_components.selfa_sfh.modbus_client import SelfaConnectionError, SelfaRegisterError

    coord, bus = await prepared(hass, gateway)
    try:
        exchange = bus._exchange
        initial_failed = bus.diagnostics()["failed_reads"]

        async def flaky(method, **kwargs):
            if mock.await_count == 1:
                raise SelfaConnectionError("timeout")
            return await exchange(method, **kwargs)

        with patch.object(bus, "_exchange", side_effect=flaky) as mock:
            assert await bus.read_registers(10105, 1) == [2]
            assert mock.await_count == 2
        assert bus.diagnostics()["recovered"] == 1
        assert bus.diagnostics()["retries"] == 1
        assert bus.diagnostics()["block_errors"]["10105"]["recovered"] == 1
        with patch.object(bus, "_exchange", side_effect=SelfaConnectionError("timeout")) as mock:
            with pytest.raises(SelfaConnectionError):
                await bus.read_registers(30254, 6)
            assert mock.await_count == 2
        assert bus.diagnostics()["failed_reads"] == initial_failed + 1
        assert bus.diagnostics()["block_errors"]["30254-30259"]["exhausted"] == 1
        saved = bus.snapshot()
        before = bus.diagnostics()
        bus.restore(saved)
        assert before == bus.diagnostics()
        with patch.object(bus, "_exchange", side_effect=SelfaRegisterError(50000, 2)) as mock:
            with pytest.raises(SelfaRegisterError):
                await bus.read_registers(50000, 1)
            assert mock.await_count == 1
        with patch.object(bus, "_exchange", side_effect=SelfaConnectionError("timeout")) as mock:
            with pytest.raises(SelfaConnectionError):
                await bus.write_and_confirm(50000, 257)
            assert mock.await_count == 1
        coord.observe_mode(257)
        coord.observe_mode(1024, "G12w")
        coord.observe_mode(1024)
        assert coord.mode_history[-1]["reason"] == "G12w"
        assert bus.diagnostics()["quality"] < 100
        bus._trim(bus._minutes[-1][0] + 1440)
        assert bus.diagnostics()["attempts"] == 0
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
async def test_history_restart(hass, gateway):
    coord, bus = await prepared(hass, gateway)
    try:
        for i in range(55):
            coord.observe_mode(257 if i % 2 else 1024)
        snapshot = coord.history_snapshot()
        assert len(snapshot["history"]) == 50
        await coord.history_store.async_save(snapshot)
        coord.mode_history = []
        expected = bus.diagnostics()
        bus.restore([])
        await coord.restore_history()
        assert bus.diagnostics() == expected
        assert coord.mode_history == snapshot["history"]
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
async def test_mode_sources_and_restart(hass, gateway):
    from custom_components.selfa_sfh.modbus_client import SelfaConnectionError

    coord, bus = await prepared(hass, gateway)
    try:
        gateway.words[50000] = 257
        original = bus._exchange

        async def intermittent(method, **kwargs):
            if mock.await_count == 1:
                raise SelfaConnectionError("timeout")
            return await original(method, **kwargs)

        bus.last_mode_success = None
        with patch.object(bus, "_exchange", side_effect=intermittent) as mock:
            await coord.async_poll_mode(None)
        await bus.read_registers(50000, 1)
        stats = bus.diagnostics()
        assert stats["mode_50000"]["control"]["ok"] == 1
        extra = stats["mode_50000"]["extra"]
        assert extra["transport"] == extra["retry"] == extra["recovered"] == extra["ok"] == 1
        assert extra["failed_read"] == 0
        assert stats["last_50000"]["error_source"] == "extra"
        assert stats["last_50000"]["response_ms"] >= 0
        assert bus.skip_recent_mode(25)
        other = client(gateway)
        other.restore(bus.snapshot())
        assert other.diagnostics()["since_start"]["attempts"] == 0
        assert other.diagnostics()["mode_50000"] == stats["mode_50000"]
        assert not other.skip_recent_mode(25)
    finally:
        await bus.disconnect()


def test_overnight_cost_reason():
    from custom_components.selfa_sfh.observation import cost_reason

    assert "porannego" in cost_reason({})
    assert "ceny" in cost_reason({"start_soc": 30, "actual": 91, "target": 76})
    assert cost_reason({"excess_pln": 0}) == "Obliczono"
