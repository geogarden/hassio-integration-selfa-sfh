"""All documented values plus human-readable operating status."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.helpers.entity import EntityCategory
from homeassistant.util import dt as dt_util

from .billing import FINANCE
from .chart_data import house_data, readings
from .const import BATTERY_STATES, WORK_STATES
from .controls import CONTROLS
from .entity import SelfaEntity
from .faults import fault_attributes
from .observation import METRICS
from .sfh_diag import PERIOD_BASES, battery_check, hhmm, source_na


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities(
        [SelfaRegisterSensor(coordinator, reg) for reg in coordinator.registers]
        + [SfhDiagnostic(coordinator, key, label) for key, label in DIAGNOSTICS.items()]
        + [PlanSensor(coordinator, key) for key in METRICS]
        + [ChartSensor(coordinator, key) for key in CHARTS]
        + [
            SelfaStateSensor(coordinator, "working_status", "working_status_raw", WORK_STATES),
            SelfaStateSensor(coordinator, "battery_mode", "battery_mode_raw", BATTERY_STATES),
        ]
    )


class SelfaRegisterSensor(SelfaEntity, SensorEntity):
    """A typed, scaled register. Native Python integers preserve all flag bits."""

    def __init__(self, coordinator, register) -> None:
        super().__init__(coordinator, register.key)
        self.register = register
        self._attr_native_unit_of_measurement = register.unit
        self._attr_device_class = register.device_class
        self._attr_state_class = register.state_class
        if register.diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if register.data_type != "STR":
            self._attr_suggested_display_precision = {1: 0, 10: 1, 100: 2, 1000: 3}[
                register.divisor
            ]

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self.key)

    @property
    def extra_state_attributes(self):
        reg = self.register
        attrs = {
            **super().extra_state_attributes,
            "register": reg.address,
            "data_type": reg.data_type,
            "divisor": reg.divisor,
        }
        value = self.native_value
        if reg.data_type == "U32" and reg.unit is None and isinstance(value, int):
            attrs["hex"] = f"0x{value:08X}"
        if reg.key.startswith("rtc_") and isinstance(value, int):
            attrs.update(high_byte=value >> 8, low_byte=value & 255)
        if (
            53007 <= reg.address <= 53048
            and (reg.address - 53007) % 7 in (5, 6)
            and isinstance(value, int)
        ):
            attrs["time"] = hhmm(value)
        if reg.key in ("fault_flag1", "fault_flag2", "fault_flag3", "arm_fault_flag", "bms_error_code", "bms_warn_code"):
            attrs.update(fault_attributes(reg.key, value))
        for control in CONTROLS:
            if control.address == reg.address and reg.address in (50009, 50210):
                c = self.coordinator
                if not c.last_update_success or c.control_raw(reg.address) is None:
                    attrs["control_status"] = "Brak bieżącego odczytu"
                elif control.power and c.power_limit <= 0:
                    attrs["control_status"] = "Brak dodatniego limitu sterowania mocą"
                elif control.advanced and not c.service_controls:
                    attrs["control_status"] = "Sterowanie serwisowe wyłączone"
                else:
                    attrs["control_status"] = "Dozwolone przez integrację, sprawdź włączenie encji w HA"
            if control.address == reg.address and control.kind == "select" and isinstance(value, int):
                attrs["decoded_option"] = control.decode(value)
                if (control.key.startswith("period_") and control.key.endswith("_source")
                        and source_na(self.coordinator.control_raw(reg.address - 1), value)):
                    attrs["decoded_option"] = "not_applicable"
        return attrs


class SelfaStateSensor(SelfaEntity, SensorEntity):
    """Status comes from the explicit register, not an assumed current sign."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator, key, source, states) -> None:
        super().__init__(coordinator, key)
        self.source, self.states = source, states
        self._attr_options = [*states.values(), "other"]

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and (self.coordinator.data or {}).get(self.source) is not None
        )

    @property
    def native_value(self):
        value = (self.coordinator.data or {}).get(self.source)
        return self.states.get(value, "other") if value is not None else None


class PlanSensor(SelfaEntity, SensorEntity):
    def __init__(self, coordinator, metric):
        super().__init__(coordinator, "plan_" + metric)
        self.metric = metric
        self._attr_translation_key = None
        self._attr_name, self._attr_native_unit_of_measurement = METRICS[metric]
        if metric in FINANCE:
            self.entity_id = "sensor.selfa_fin_" + metric
            if self._attr_native_unit_of_measurement:
                self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return self.coordinator.observation.values.get(self.metric)

    @property
    def available(self):
        return self.native_value is not None

    @property
    def extra_state_attributes(self):
        attrs = super().extra_state_attributes
        if self.metric in ("credit", "unpriced", "compare", "history_status"):
            book = self.coordinator.observation.db.get("billing", {})
            if self.metric in ("compare", "history_status"):
                attrs["aligned_import"] = book.get("aligned", {})
            else:
                attrs.update(export_hours=book.get("export_hours"), valuation=book.get("valuation", [])[:24])
        if self.metric in ("pairs", "pv_error"):
            attrs["forecast_history"] = self.coordinator.observation.archive
        if self.metric == "pairs":
            attrs.update(required_days=3, window_days=14, minimum_forecast_kwh=1)
        if self.metric == "afternoon":
            values = self.coordinator.observation.values
            attrs.update(for_date=values.get("afternoon_date"), preliminary=values.get("preliminary"))
        if self.metric in ("night_status", "night_cost"):
            obs = self.coordinator.observation
            history = obs.db.get("nights", {})
            attrs.update(morning=obs.values.get("night_date"),
                         cost_reason=obs.values.get("night_cost_reason"),
                         audit_capacity_kwh=obs.coordinator.entry.options.get("audit_capacity", 10.65),
                         nights={k: dict(history[k]) for k in sorted(history)[-14:]})
        if self.metric == "estimate":
            coverage = self.coordinator.observation.values.get("coverage")
            attrs.update(coverage_pct=coverage, partial_month=coverage is not None and coverage < 90)
        if self.metric == "pse":
            market = self.coordinator.observation.market
            attrs.update(errors_by_day=market.errors, last_success=market.obs.db.get("last_pse"))
        if self.metric == "reason":
            values = self.coordinator.observation.values
            attrs.update(hourly_kwh_tomorrow=values["hourly"], calibration_days=values["pairs"],
                         observation_only=True)
        return attrs


CHARTS = {
    "pv": ("Wykres – moc PV", "kW"),
    "home": ("Wykres – moc domu", "kW"),
    "grid": ("Wykres – bilans sieci", "kW"),
    "battery": ("Wykres – moc baterii", "kW"),
    "soc": ("Wykres – poziom baterii", "%"),
    "base": ("Koszt bez instalacji od startu", "PLN"),
    "bill": ("Koszt poboru od startu", "PLN"),
    "saving": ("Oszczędność szacowana od startu", "PLN"),
}


class ChartSensor(SelfaEntity, SensorEntity):
    def __init__(self, coordinator, metric):
        super().__init__(coordinator, "chart_" + metric)
        self.metric = metric
        self.entity_id = "sensor.selfa_chart_" + metric
        self._attr_translation_key = None
        self._attr_name, self._attr_native_unit_of_measurement = CHARTS[metric]
        money = self._attr_native_unit_of_measurement == "PLN"
        self._attr_state_class = SensorStateClass.TOTAL if money else SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = 2 if money else (1 if metric == "soc" else 3)

    @property
    def native_value(self):
        obs = self.coordinator.observation
        return readings(house_data(self.coordinator.data or {}, obs.backup), obs.db).get(self.metric)

    @property
    def available(self):
        return self.coordinator.last_update_success and self.native_value is not None

    @property
    def extra_state_attributes(self):
        attrs = super().extra_state_attributes
        if self.metric == "saving":
            attrs["pominiete_okresy"] = self.coordinator.observation.db.get("chart_v1", {}).get("gaps", 0)
        return attrs


BUS_UNITS = {"quality": "%", "latency": "ms", "failures": None, "retries": None, "failed_reads": None}
DIAGNOSTICS = {
    "audit": "Diagnostyka limitów i ładowania TOU",
    "retries": "Modbus – ponowienia odczytu 24 h",
    "failed_reads": "Modbus – odczyty zakończone błędem 24 h",
    "battery_check": "Dyness – moc raportowana minus U × I",
    "quality": "Modbus – skuteczność odczytów 24 h",
    "latency": "Modbus – średni czas odpowiedzi 24 h",
    "failures": "Modbus – błędy odczytu 24 h",
    "modes": "Historia zmian General i ToU",
    "sync_status": "Status synchronizacji zegara",
    "sync_last": "Ostatnia udana synchronizacja zegara",
    "date": "Data falownika",
    "time": "Godzina falownika",
    "offset": "Odchylenie zegara falownika",
    "errors": "Rejestry z błędem odczytu",
    **{str(base): f"Diagnostyka okresu {i}" for i, base in enumerate(PERIOD_BASES, 1)},
}


class SfhDiagnostic(SelfaEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, item, label):
        super().__init__(coordinator, "diag_" + item)
        self._attr_translation_key = None
        self._attr_name = label
        self.item = item
        if item in BUS_UNITS:
            self._attr_native_unit_of_measurement = BUS_UNITS[item]
        if item == "sync_last":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        if item == "battery_check":
            self._attr_native_unit_of_measurement = "W"
        if item == "offset":
            self._attr_native_unit_of_measurement = "s"

    @property
    def native_value(self):
        c = self.coordinator
        if self.item in BUS_UNITS:
            return c.client.diagnostics()[self.item]
        if self.item == "battery_check":
            return battery_check(c.data or {})["delta_w"]
        if self.item == "modes":
            return c.last_mode or "Brak danych"
        if self.item == "audit":
            return len(c.tou_samples)
        if self.item == "sync_status":
            return c.sync_info.get("status", "Brak prób")
        if self.item == "sync_last":
            stamp = c.sync_info.get("last_success")
            return dt_util.parse_datetime(stamp) if stamp else None
        if self.item == "errors":
            return len(c.read_errors)
        if self.item.isdigit():
            return c.periods.get(int(self.item), (None, {}))[0]
        return c.clock.get(self.item)

    @property
    def available(self):
        if self.item in ("sync_last", "sync_status", *BUS_UNITS):
            return True
        return self.coordinator.last_update_success and self.native_value is not None

    @property
    def extra_state_attributes(self):
        attrs = super().extra_state_attributes
        c = self.coordinator
        if self.item == "sync_status":
            attrs.update(c.sync_info)
        if self.item == "audit":
            attrs.update(limit_probe=getattr(c, "limit_probe", None),
                         rtc_current=c.clock, clock_check=c.sync_info,
                         tou_samples=list(c.tou_samples)[-3:],
                         tou_blocks_cached={str(k): v[1] for k, v in c.periods.items()},
                         control_checks={"50210": {"raw": c.control_raw(50210),
                                                   "service_enabled": c.service_controls},
                                         "50009": {"raw": c.control_raw(50009),
                                                   "power_limit_configured": c.power_limit > 0}})
        if self.item == "modes":
            attrs["history"] = c.mode_history
            stats = c.client.diagnostics()
            attrs.update(last_50000=stats["last_50000"], mode_24h=stats["mode_50000"],
                         mode_since_start=stats["since_start"]["mode_50000"],
                         skipped_fresh=stats["skipped_fresh"])
        if self.item == "battery_check":
            attrs.update(battery_check(c.data or {}), raw_registers=c.battery_raw)
        if self.item == "failures":
            attrs.update(c.client.diagnostics())
        if self.item.isdigit():
            attrs.update(c.periods.get(int(self.item), (None, {}))[1])
        elif self.item == "errors":
            attrs["register_errors"] = dict(c.read_errors)
            attrs["block_errors"] = {str(k): v[1]["block_error"] for k, v in c.periods.items()
                                     if v[1]["block_error"] is not None}
        return attrs
