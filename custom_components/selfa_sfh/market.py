"""Optional public PSE prices and local Energa registry lookup."""
import asyncio
import logging
import socket
import ssl
from datetime import datetime, timedelta

from aiohttp import ClientConnectorError, ClientError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .backfill import restore
from .billing import advice, parse_prices, sample, summarize
from .chart_data import HIGH, LOW, ZONE
from .planner import energy

_LOGGER = logging.getLogger(__name__)


async def read_day(session, day):
    params = {"$first": "100", "$filter": f"business_date eq '{day}'"}
    try:
        async with session.get("https://api.raporty.pse.pl/api/rce-pln", params=params,
                               timeout=15, allow_redirects=False) as response:
            if response.status != 200:
                return {}, f"HTTP {response.status}"
            payload = await response.json(content_type=None)
        values = payload.get("value") if isinstance(payload, dict) else payload
        if not isinstance(values, list):
            return {}, "Format odpowiedzi"
        if not values:
            return {}, "Brak publikacji"
        rows = parse_prices(values, day)
        if not rows:
            return {}, "Nie rozpoznano pól czasu lub RCE"
        start = datetime.combine(day, datetime.min.time(), ZONE)
        expected = int(((start + timedelta(days=1)).timestamp() - start.timestamp()) / 900)
        return rows, None if len(rows) == expected else f"{len(rows)}/{expected} cen"
    except asyncio.TimeoutError:
        return {}, "Timeout"
    except ClientConnectorError as exc:
        if isinstance(exc.os_error, socket.gaierror):
            return {}, "DNS"
        if isinstance(exc.os_error, ssl.SSLError):
            return {}, "TLS"
        return {}, "Połączenie " + type(exc.os_error).__name__
    except ClientError as exc:
        return {}, "Połączenie " + type(exc).__name__
    except (ValueError, TypeError, UnicodeError):
        return {}, "Niepoprawny JSON"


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

        self.history_status = "Oczekiwanie na statystyki HA"
        self.last_import = None
        self.retry_at = 0
        self.errors = {}
        if self.options.get("pse_enabled"):
            self.status = "Pobieranie"

    def start(self):
        entry = self.obs.coordinator.entry
        entry.async_on_unload(async_track_time_interval(self.obs.hass, self.fetch, timedelta(minutes=10)))
        entry.async_create_background_task(self.obs.hass, self.fetch(None), "SELFA historia i RCE")

    async def fetch(self, _):
        if self.busy:
            return
        self.busy = True
        try:
            now = datetime.now(ZONE)
            if "recorder" in self.obs.hass.config.components and (
                    self.last_import is None or now.timestamp() - self.last_import >= 3600):
                try:
                    prices, _info = operator(self.obs.hass, self.options)
                    self.history_status = await restore(self.obs, now, prices)
                    if self.history_status.startswith("Godziny"):
                        self.last_import = now.timestamp()
                except Exception as exc:
                    self.history_status = "Błąd importu HA " + type(exc).__name__
                    _LOGGER.exception("SELFA: błąd importu statystyk HA")
            if self.options.get("pse_enabled") and now.timestamp() >= self.retry_at:
                await self.prices(now)
        finally:
            self.busy = False
            self.obs.store.async_delay_save(lambda: self.obs.db, 5)

    async def prices(self, now):
        today = now.date()
        session = async_get_clientsession(self.obs.hass)
        days = [today, today + timedelta(days=1), today - timedelta(days=1)]
        for stamp, row in self.obs.db.get("billing", {}).get("rows", {}).items():
            ts = int(stamp)
            day = datetime.fromtimestamp(ts, ZONE).date()
            if day not in days and row[2] > row[1] and any(
                    str(ts + i * 900) not in self.rates for i in range(4)):
                days.append(day)
        reports = []
        self.errors = {}
        for day in days[:6]:
            if reports:
                await asyncio.sleep(1)
            key = day.isoformat()
            rows, error = await read_day(session, day)
            if rows:
                self.rates.update(rows)
                self.obs.db["last_pse"] = datetime.now(ZONE).isoformat(timespec="seconds")
            if error:
                self.errors[key] = error
                _LOGGER.debug("RCE %s: %s", key, error)
            reports.append(f"{key}: {error or len(rows)}")
            if error and error.startswith(("DNS", "HTTP 429", "TLS", "Timeout", "Połączenie")):
                break
        self.status = " | ".join(reports[:3])[:250]
        self.retry_at = now.timestamp() + (590 if self.errors or len(days) > 6 else 3500)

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
        if "started" not in book:
            book["started"] = min([int(k) for k in book["rows"]] + [int(now.timestamp())])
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
        elapsed = out["hours"] + out["missing"]
        first = int(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
        before = sum(1 for h in range(first, min(book["started"], int(now.timestamp()) // 3600 * 3600), 3600)
                     if book["rows"].get(str(h), [0])[0] != 3600)
        out.update(pse=self.status, history_status=self.history_status,
                   imported=len(book.get("from_ha", {})), before_start=before,
                   gaps=max(0, out["missing"] - before), fee=self.options.get("fixed_fee", 0),
                   coverage=round(100 * out["hours"] / elapsed, 2) if elapsed else None,
                   learning_pct=round(100 * plan["days"] / 14, 1),
                   last_pse=db.get("last_pse", "Brak udanego pobrania"))
        if self.options.get("pse_enabled"):
            out["rce"] = self.rates.get(str(int(now.timestamp()) // 900 * 900))
            out["advice"] = advice(now, plan, self.rates, prices)
        return prices, out
