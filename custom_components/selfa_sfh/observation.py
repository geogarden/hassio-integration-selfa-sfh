"""Local observation only. No Modbus commands."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.core import callback
from homeassistant.helpers.storage import Store

from .billing import FINANCE
from .chart_data import house_data, update_cost
from .market import Market
from .planner import audit_night, energy, pv_archive, recommend, record, track_night

ZONE = ZoneInfo("Europe/Warsaw")
FORECASTS = {"today": "today", "tomorrow": "tomorrow", "remaining": "today_remaining"}
FLAGS = {"weather": ("Automatyka pogodowa", False),
         "learning": ("Samouczenie", True),
         "observation": ("Tryb obserwacji", True)}
METRICS = {
    **FINANCE,
    "today": ("Prognoza PV dzisiaj", "kWh"),
    "tomorrow": ("Prognoza PV jutro", "kWh"),
    "remaining": ("Prognoza PV pozostała", "kWh"),
    "adjusted": ("Skorygowana prognoza PV jutro", "kWh"),
    "correction": ("Korekta prognozy PV", "%"),
    "pairs": ("Kalibracja PV – dni z prognozą i pomiarem", "d"),
    "pv_error": ("PV – odchylenie wczoraj od prognozy", "%"),
    "night_cost": ("Dyness – szacowany koszt ponad zalecenie", "PLN"),
    "night_status": ("Dyness – pomiar nocny", None),
    "morning_soc": ("Dyness – SOC o 06:00", "%"),
    "night_target": ("Dyness – wieczorne zalecenie na 06:00", "%"),
    "night_delta": ("Dyness – SOC względem zalecenia", "p.p."),
    "night_energy": ("Dyness – ładowanie nocne", "kWh"),
    "days": ("Postęp samouczenia", "d"),
    "avg7": ("Średnie zużycie 7 dni", "kWh"),
    "avg14": ("Średnie zużycie 14 dni", "kWh"),
    "predicted": ("Przewidywane zużycie jutro", "kWh"),
    "night": ("Zalecany SOC nocny", "%"),
    "afternoon": ("Zalecany SOC popołudniowy", "%"),
    "reason": ("Decyzja automatyki pogodowej", None),
}


def forecast(hass, suffix, now):
    total = 0.0
    for extra in ("", "_2"):
        state = hass.states.get(f"sensor.energy_production_{suffix}{extra}")
        if state is None or state.attributes.get("unit_of_measurement") != "kWh":
            return None
        value = energy(state.state)
        if value is None or state.last_reported.astimezone(ZONE).date() != now.date():
            return None
        total += value
    return round(total, 3)


def cost_reason(row):
    if row.get("excess_pln") is not None:
        return "Obliczono"
    if "actual" not in row:
        return "Brak porannego pomiaru SOC"
    if "target" not in row:
        return "Brak wieczornego zalecenia"
    if "start_soc" not in row:
        return "Brak pomiaru początkowego SOC"
    if "low_pln_kwh" not in row:
        return "Brak zapisanej ceny nocnej"
    return "Brak wyceny w rekordzie nocnym"


class Observation:
    def __init__(self, hass, coordinator):
        self.hass = hass
        self.coordinator = coordinator
        self.backup = coordinator.entry.options.get("whole_house_backup", False)
        suffix = ".backup" if self.backup else ""
        self.store = Store(hass, 1, "selfa_sfh.planner." + coordinator.entry.entry_id + suffix)
        self.values = {}
        self.minute = None

    async def start(self):
        self.db = await self.store.async_load() or {}
        self.market = Market(self)
        self.refresh()
        self.market.start()
        self.coordinator.entry.async_on_unload(self.coordinator.async_add_listener(self.refresh))

    @callback
    def refresh(self):
        now = datetime.now(ZONE)
        minute = int(now.timestamp() // 60)
        c = self.coordinator
        if self.minute == minute and c.last_update_success:
            return
        self.minute = minute if c.last_update_success else None
        data = (c.data or {}) if c.last_update_success else {}
        data = house_data(data, self.backup)
        forecasts = {key: forecast(self.hass, suffix, now) for key, suffix in FORECASTS.items()}
        if now.minute < 5 or (now.hour == 21 and now.minute >= 55):
            record(self.db, now, data.get("total_load"), data.get("total_pv_gen"), forecasts["tomorrow"])
            self.store.async_delay_save(lambda: self.db, 5)
        self.values = recommend(now, self.db, forecasts, data.get("soc"),
                                data.get("setting_52503") if data.get("setting_52502") == 1 else None)

        self.archive = pv_archive(self.db, now.date())
        yesterday = (now.date() - timedelta(days=1)).isoformat()
        self.values["pv_error"] = self.archive.get(yesterday, {}).get("error_pct")
        prices, extra = self.market.refresh(now, data, self.values)
        if c.last_success and c.last_update_success:
            sample = c.last_success.astimezone(ZONE)
            if int(sample.timestamp() // 60) == minute:
                track_night(self.db, sample, data, self.values)
                audit_night(self.db, sample, data, c.periods, c.entry.options.get("audit_capacity", 10.65), prices[1])
        day = now.date()
        if now.hour < 6:
            day -= timedelta(days=1)
        row = self.db.get("nights", {}).get(day.isoformat(), {})
        status = "Brak pomiaru o 06:00"
        if "actual" in row:
            status = "Brak zalecenia" if "target" not in row else "Porównano SOC"
            if "charged_kwh" not in row:
                status += " • brak przyrostu licznika do porównania"
        self.values.update(night_status=status, morning_soc=row.get("actual"),
                           night_target=row.get("target"), night_delta=row.get("delta_pp"),
                           night_energy=row.get("charged_kwh"), night_date=day.isoformat())
        self.values["night_cost"] = row.get("excess_pln")
        self.values["night_cost_reason"] = cost_reason(row)
        self.values.update(extra)
        update_cost(self.db, now, data, prices)
        self.store.async_delay_save(lambda: self.db, 5)

    async def set_flag(self, key, value):
        self.db[key] = value
        await self.store.async_save(self.db)
        self.minute = None
        self.coordinator.async_update_listeners()
