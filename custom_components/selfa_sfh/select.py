"""Operating modes and documented enumerated settings."""
from homeassistant.components.select import SelectEntity

from .control_entity import SelfaControlEntity
from .controls import CONTROLS
from .sfh_diag import source_na


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(SelfaSelect(entry.runtime_data, c) for c in CONTROLS if c.kind == "select")


class SelfaSelect(SelfaControlEntity, SelectEntity):
    def __init__(self, coordinator, control):
        super().__init__(coordinator, control)
        self._attr_options = [label for label, _ in control.choices]

    @property
    def _no_source(self):
        address = self.control.address
        return (self.key.startswith("period_") and self.key.endswith("_source")
                and source_na(self.coordinator.control_raw(address - 1),
                              self.coordinator.control_raw(address)))

    @property
    def options(self):
        return ["not_applicable"] if self._no_source else self._attr_options

    @property
    def current_option(self):
        if self._no_source:
            return "not_applicable"
        return self.control_value()

    async def async_select_option(self, option):
        if self._no_source or option == "not_applicable":
            raise ValueError("Charging source does not apply to this period")
        await self.write(option)
