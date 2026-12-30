"""Documented switches and individual schedule enable bits, with readback."""
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity

from .control_entity import SelfaControlEntity
from .controls import BY_KEY, CONTROLS
from .entity import SelfaEntity
from .g12w import sync_mode, target
from .modbus_client import SelfaConnectionError, SelfaRegisterError
from .observation import FLAGS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([G12wSwitch(entry.runtime_data), AutoClock(entry.runtime_data)])
    async_add_entities(PlanSwitch(entry.runtime_data, key) for key in FLAGS)
    async_add_entities(SelfaSwitch(entry.runtime_data, c.key) for c in CONTROLS if c.kind == "switch")


class SelfaSwitch(SelfaControlEntity, SwitchEntity):
    def __init__(self, coordinator, key):
        super().__init__(coordinator, BY_KEY[key])

    @property
    def is_on(self):
        return self.control_value()

    async def async_turn_on(self, **kwargs):
        await self.write(True)

    async def async_turn_off(self, **kwargs):
        await self.write(False)


MODE = BY_KEY["operating_mode"]
WARSAW = ZoneInfo("Europe/Warsaw")
_LOGGER = logging.getLogger(__name__)


class G12wSwitch(SelfaEntity, SwitchEntity, RestoreEntity):
    _attr_name = "Automatyka G12w"
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator):
        super().__init__(coordinator, "g12w_tou")
        self._attr_translation_key = None
        self._attr_is_on = False
        self._lock = asyncio.Lock()
        self.status = "off"
        self.live = False

    @property
    def available(self):
        # The user must be able to disable automation during a bus outage.
        return True

    @property
    def extra_state_attributes(self):
        raw = self.coordinator.control_raw(MODE.address)
        return {**super().extra_state_attributes,
                "register_50000": None if raw is None else f"0x{raw:04X}",
                "mode": MODE.decode(raw), "status": self.status,
                "target": target(datetime.now(WARSAW))}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        old = await self.async_get_last_state()
        self._attr_is_on = bool(old and old.state == "on")
        self.live = True
        self.async_on_remove(async_track_time_interval(
            self.hass, self._tick, timedelta(minutes=1)))
        await self._tick(None)

    async def async_will_remove_from_hass(self):
        self.live = False
        await super().async_will_remove_from_hass()

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        await self._tick(None)

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.status = "off"
        self.async_write_ha_state()

    async def _tick(self, now):
        if not self.live or not self._attr_is_on or self._lock.locked():
            return
        c = self.coordinator
        async with self._lock:
            try:
                async with c._bus:
                    if not self.live or not self._attr_is_on:
                        return
                    if not c.last_update_success or not c.control_available(MODE):
                        self.status = "waiting"
                    else:
                        desired = target(datetime.now(WARSAW))
                        raw, status = await sync_mode(
                            c.client, MODE, desired,
                            lambda: self.live and self._attr_is_on)
                        if self._attr_is_on:
                            self.status = status
                            if status == "blocked":
                                self._attr_is_on = False
                        if status == "confirmed" or c.control_raw(MODE.address) != raw:
                            reason = "Harmonogram G12w" if status == "confirmed" else "Odczyt przed decyzją G12w"
                            c._store_confirmed(MODE.address, raw, reason)
            except (SelfaConnectionError, SelfaRegisterError, ValueError, OSError) as exc:
                if self._attr_is_on and self.status != "error":
                    _LOGGER.warning("G12w: %s", exc)
                    self.status = "error"
            if self.live:
                self.async_write_ha_state()


class PlanSwitch(SelfaEntity, SwitchEntity):
    def __init__(self, coordinator, flag):
        super().__init__(coordinator, "plan_" + flag)
        self.flag = flag
        self._attr_translation_key = None
        self._attr_name = FLAGS[flag][0]

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.observation.db.get(self.flag, FLAGS[self.flag][1])

    async def async_turn_on(self, **kwargs):
        await self.coordinator.observation.set_flag(self.flag, True)

    async def async_turn_off(self, **kwargs):
        await self.coordinator.observation.set_flag(self.flag, False)


class AutoClock(SelfaEntity, SwitchEntity, RestoreEntity):
    _attr_name = "Automatyczna synchronizacja zegara"
    _attr_icon = "mdi:clock-check-outline"
    _attr_is_on = False

    def __init__(self, coordinator):
        super().__init__(coordinator, "auto_rtc")
        self._attr_translation_key = None
        self.previous = None
        self.busy = False

    @property
    def available(self):
        return True

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        old = await self.async_get_last_state()
        self._attr_is_on = bool(old and old.state == "on")
        self.async_on_remove(async_track_time_interval(
            self.hass, self._tick, timedelta(minutes=1)))

    async def async_will_remove_from_hass(self):
        self._attr_is_on = False
        await super().async_will_remove_from_hass()

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.previous = None
        self.async_write_ha_state()

    async def _tick(self, now):
        from homeassistant.exceptions import HomeAssistantError
        c = self.coordinator
        if self.busy or not self._attr_is_on or c._rtc_lock.locked():
            self.previous = None
            return
        drift = c.auto_drift()
        prior = self.previous
        self.previous = (c.rtc_sample, drift) if drift else None
        if not prior or not drift or prior[1] * drift <= 0 or prior[0] == c.rtc_sample:
            return
        self.previous = None
        self.busy = True
        try:
            await c.async_sync_clock(auto_guard=lambda: self._attr_is_on and c.auto_drift() * drift > 0)
        except HomeAssistantError as exc:
            _LOGGER.warning("Automatyczna synchronizacja RTC: %s", exc)
        finally:
            self.busy = False
