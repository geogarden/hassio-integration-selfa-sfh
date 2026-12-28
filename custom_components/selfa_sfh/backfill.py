"""Read-only import of Recorder hourly sums; never spread a gap across hours."""
from datetime import datetime, timedelta, timezone

from .billing import METERS
from .chart_data import LOW, ZONE, rate


def increments(rows):
    points = {}
    for item in rows:
        stamp = item.get("start")
        if isinstance(stamp, datetime):
            stamp = stamp.timestamp()
        if not isinstance(stamp, (float, int)) or stamp % 3600:
            continue
        value = item.get("sum")
        if isinstance(value, (float, int)):
            points[int(stamp)] = value
    result = {}
    for hour, total in points.items():
        prev = hour - 3600
        if prev in points and 0 <= total - points[prev] <= 50.21:
            result[hour] = round(total - points[prev], 6)
    return result


def merge(db, now, series, prices):
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = int(now.timestamp()) // 3600 * 3600
    book = db["billing"]
    rows = book["rows"]
    imported = book.setdefault("from_ha", {})
    if book.get("month") == now.strftime("%Y-%m"):
        for ts in range(int(first.timestamp()), end, 3600):
            key = str(ts)
            if key in rows and rows[key][0] == 3600:
                continue
            if not all(ts in series[k] for k in METERS):
                continue
            buy, sell, home, pv = (series[k][ts] for k in METERS)
            price = prices[int(rate(datetime.fromtimestamp(ts, ZONE)) == LOW)]
            rows[key] = [3600, buy, sell, home, pv, [sell / 4] * 4, price]
            imported[key] = True
    if not db.get("learning", True):
        return
    history = db.setdefault("recorder_load", {})
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for k in list(history):
        if k < (midnight - timedelta(days=14)).date().isoformat():
            del history[k]
    for age in range(1, 15):
        day = midnight - timedelta(days=age)
        hours = range(int(day.timestamp()), int((day + timedelta(days=1)).timestamp()), 3600)
        if len(hours) != 24 or not all(t in series["total_load"] for t in hours):
            continue
        load = [series["total_load"][t] for t in hours]
        if sum(load) > 0:
            pv = series["total_pv_gen"]
            history[day.date().isoformat()] = [load, [pv[t] for t in hours] if all(t in pv for t in hours) else None]


def aligned_import(series, now):
    first = int(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    end = int(now.timestamp()) // 3600 * 3600
    grid, one, two = (series.get(k, {}) for k in ("total_purch_grid", "s1", "s2"))
    common = sorted(t for t in grid.keys() & one.keys() & two.keys() if first <= t < end)
    if not common:
        return {}
    operator = sum(one[t] + two[t] for t in common)
    inverter = sum(grid[t] for t in common)
    return dict(hours=len(common), missing=(end-first)//3600-len(common),
                start=datetime.fromtimestamp(common[0], ZONE).isoformat(),
                end_exclusive=datetime.fromtimestamp(common[-1]+3600, ZONE).isoformat(),
                energa_kwh=round(operator, 6), selfa_kwh=round(inverter, 6),
                difference=round(operator - inverter, 3))


async def restore(obs, now, prices):
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(obs.hass)
    groups = {}
    for entry in getattr(registry, "entities", {}).values():
        if entry.platform != "energa_mobile" or entry.disabled_by is not None:
            continue
        for n in ("1", "2"):
            suffix = f"_import_{n}_stats"
            if entry.unique_id.endswith(suffix):
                groups.setdefault(entry.unique_id[:-len(suffix)], {})["s" + n] = entry.entity_id
    ids = next(iter(groups.values())) if len(groups) == 1 else {}
    for key in METERS:
        source = "total_backup" if key == "total_load" and obs.backup else key
        unique = obs.coordinator.entry.entry_id + "_" + source
        entity = registry.async_get_entity_id("sensor", "selfa_sfh", unique)
        if entity:
            ids[key] = entity
    if "total_load" not in ids:
        return "Brak licznika domu w rejestrze HA"
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = min(midnight.replace(day=1), midnight - timedelta(days=14))
    end = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    data = await get_instance(obs.hass).async_add_executor_job(
        statistics_during_period, obs.hass, start.astimezone(timezone.utc) - timedelta(hours=1),
        end, set(ids.values()), "hour", {"energy": "kWh"}, {"sum"})
    series = {key: increments(data.get(ids.get(key), [])) for key in (*METERS, "s1", "s2")}
    obs.db["billing"]["aligned"] = aligned_import(series, now)
    merge(obs.db, now, series, prices)
    return "Godziny HA • " + " / ".join(str(len(series[k])) for k in METERS) + " (pobór, oddanie, dom, PV)"
