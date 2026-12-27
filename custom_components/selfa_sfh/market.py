"""Optional public PSE prices and local Energa registry lookup."""
import asyncio
from datetime import datetime, timedelta

from aiohttp import ClientError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .billing import advice, parse_prices, sample, summarize
from .chart_data import HIGH, LOW, ZONE
from .planner import energy


def operator(hass, options):
    groups = {}
    for entry in getattr(er.async_get(hass), "entities", {}).values():
        if entry.platform != "energa_mobile" or entry.disabled_by is not None:
            continue
        for key in ("total_plus_live", "total_minus_live", "import_1_price", "import_2_price"):
            if entry.unique_id.endswith("_" + key):
                prefix = entry.device_id or entry.unique_id[:-(len(key) + 1)]
                state = hass.states.get(entry.entity_id)
                unit = "kWh" if key.endswith("live") else "PLN/kWh"
                group = groups.setdefault(prefix, {})
                if state and state.attributes.get("unit_of_measurement") == unit:
                    group[key] = energy(state.state)
    values = next(iter(groups.values())) if len(groups) == 1 else {}
    prices = (options.get("gross_high", HIGH), options.get("gross_low", LOW))
    status = "Własne stawki G12w"
    if len(groups) > 1:
        status += " – wiele liczników"
    elif options.get("energa_prices"):
        pair = (values.get("import_1_price"), values.get("import_2_price"))
        if all(v and v <= 10 for v in pair):
            prices, status = pair, "Energa My Meter"
        else:
            status += " – brak pary cen Energi"
    return prices, dict(energa=status, operator_in=values.get("total_plus_live"),
                        operator_out=values.get("total_minus_live"))


class Market:
    def __init__(self, observation):
        self.obs = observation
        self.options = observation.coordinator.entry.options
        self.rates = observation.db.setdefault("pse_prices", {})
        self.status = "Wyłączone"
        self.busy = False

    def start(self):
        if self.options.get("pse_enabled"):
            self.status = "Pobieranie"
            entry = self.obs.coordinator.entry
            entry.async_on_unload(async_track_time_interval(self.obs.hass, self.fetch, timedelta(hours=1)))
            entry.async_create_background_task(self.obs.hass, self.fetch(None), "SELFA RCE")

    async def fetch(self, _):
        if self.busy:
            return
        self.busy = True
        try:
            today = datetime.now(ZONE).date()
            session = async_get_clientsession(self.obs.hass)
            complete = []
            for shift in (0, 1, -1):
                day = today + timedelta(days=shift)
                try:
                    async with session.get("https://api.raporty.pse.pl/api/rce-pln",
                                           params={"$filter": f"business_date eq '{day}'", "$top": "100"},
                                           timeout=15, allow_redirects=False) as response:
                        response.raise_for_status()
                        payload = await response.json(content_type=None)
                        rows = parse_prices(payload["value"], day)
                        self.rates.update(rows)
                        if rows:
                            complete.append(day.isoformat())
                except (ClientError, asyncio.TimeoutError, ValueError, TypeError, KeyError):
                    continue
            self.status = "Dane PSE " + ", ".join(sorted(complete)) if complete else "Błąd lub brak cen PSE"
            self.obs.store.async_delay_save(lambda: self.obs.db, 5)
        finally:
            self.busy = False

    def refresh(self, now, data, plan):
        prices, out = operator(self.obs.hass, self.options)
        db = self.obs.db
        month = now.strftime("%Y-%m")
        book = db.setdefault("billing", {})
        if book.get("month") != month:
            last = book.get("last")
            db["billing"] = book = {"month": month, "rows": {}, "last": last}
            for k in list(self.rates):
                if int(k) < now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp():
                    del self.rates[k]
        sample(book, now, data, prices)
        grid = energy(data.get("total_purch_grid"))
        if out["operator_in"] is not None and grid is not None:
            pair = [out["operator_in"], grid]
            anchor = book.setdefault("anchor", pair)
            if any(x < y for x, y in zip(pair, anchor)):
                book["anchor"] = pair
            else:
                out["compare"] = round(pair[0] - anchor[0] - pair[1] + anchor[1], 3)
        out.update(summarize(book, now, self.rates, self.options))
        out["pse"] = self.status
        if self.options.get("pse_enabled"):
            out["rce"] = self.rates.get(str(int(now.timestamp()) // 900 * 900))
            out["advice"] = advice(now, plan, self.rates, prices)
        return prices, out
