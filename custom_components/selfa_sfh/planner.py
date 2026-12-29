"""Read-only energy model. All dates and tariff boundaries use Warsaw time."""
from datetime import datetime, time, timedelta
from math import ceil, isfinite
from statistics import mean

from .g12w import target

DAY = timedelta(days=1)


def work(day):
    return target(datetime.combine(day, time(12))) == "tou"


def energy(value):
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    return number if isfinite(number) and number >= 0 else None


def record(db, now, load, pv, tomorrow):
    """Keep only boundary readings, never interpolate a missing hour."""
    today = now.date()
    days = db.setdefault("days", {})
    for key in list(days):
        if key < (today - 14 * DAY).isoformat():
            del days[key]
    if not db.get("learning", True):
        return
    if now.hour == 21 and now.minute >= 55 and tomorrow is not None:
        days.setdefault((today + DAY).isoformat(), {}).update(forecast=tomorrow, forecast_at=now.isoformat())
    if now.minute >= 5 or energy(load) is None:
        return
    point = [energy(load), energy(pv)]
    days.setdefault(today.isoformat(), {}).setdefault(str(now.hour), point)
    if now.hour == 0:
        days.setdefault((today - DAY).isoformat(), {}).setdefault("24", point)


def history(db, today):
    rows = []
    for age in range(1, 15):
        day = today - age * DAY
        points = db.get("days", {}).get(day.isoformat(), {})
        cached = db.get("recorder_load", {}).get(day.isoformat())
        if cached:
            rows.append((age, work(day), cached[0], cached[1], points.get("forecast")))
            continue
        if any(str(i) not in points for i in range(25)):
            continue
        def deltas(index):
            series = [points[str(i)][index] for i in range(25)]
            if None in series or series[0] <= 0 or any(b < a for a, b in zip(series, series[1:])):
                return None
            return [round(b - a, 3) for a, b in zip(series, series[1:])]
        loads = deltas(0)
        if loads and sum(loads) > 0:
            rows.append((age, work(day), loads, deltas(1), points.get("forecast")))
    return rows


def profile(rows, working):
    pools = [[r[2] for r in rows if r[1] == working and (r[0] <= 7) == recent]
             for recent in (True, False)]
    groups = [(weight, pool) for weight, pool in zip((7, 3), pools) if pool]
    if not groups:
        return [20 / 24] * 24
    return [sum(w * mean(row[i] for row in pool) for w, pool in groups)
            / sum(w for w, _ in groups) for i in range(24)]


def recommend(now, db, forecasts, soc, reserve=0.20):
    today = now.date()
    rows = history(db, today)
    pairs = [(sum(pv), f) for _, _, _, pv, f in rows if pv and f and f >= 1]
    factor = 1.0
    if len(pairs) >= 3:
        factor = min(1.5, max(0.5, sum(p for p, _ in pairs) / sum(f for _, f in pairs)))
    tomorrow = today + DAY
    future = profile(rows, work(tomorrow))
    current = profile(rows, work(today))
    out = dict(forecasts, days=len(rows), correction=round(factor * 100, 1),
               predicted=round(sum(future), 2), pairs=len(pairs), current_hourly=current,
               hourly=[round(x, 3) for x in future])
    for n in (7, 14):
        values = [sum(row[2]) for row in rows if row[0] <= n]
        out[f"avg{n}"] = round(mean(values), 2) if values else None
    f = forecasts["tomorrow"]
    out["adjusted"] = None if f is None else round(f * factor, 2)
    if not db.get("observation", True):
        out["reason"] = "Obserwacja wyłączona"
        return out
    if not db.get("weather", False):
        out["reason"] = "Automatyka pogodowa wyłączona"
        return out
    if energy(soc) is None or float(soc) > 100:
        out["reason"] = "Brak aktualnego SOC"
        return out
    if energy(reserve) is None or float(reserve) > 1:
        out["reason"] = "Brak aktywnego progu ochrony SOC on-grid"
        return out
    floor = round(float(reserve) * 100, 1)
    soc = float(soc)
    def goal(demand, generation, working):
        need = max(0, demand - generation)
        minimum = min(100, floor + ceil(100 * need / (10.66 * 0.95)))
        return max(soc, minimum) if working else soc

    # Early demand cannot be covered by midday generation.
    morning = today if now.hour < 6 else tomorrow
    loads = current if morning == today else future
    solar = forecasts["today"] if morning == today else f
    if solar is not None:
        covered = min(sum(loads[9:13]), solar * factor * 0.45)
        out["night"] = goal(sum(loads[6:13]), covered, work(morning))
    remaining = forecasts["remaining"]
    day = tomorrow if now.hour >= 15 else today
    afternoon_loads = future if day == tomorrow else current
    available = f if day == tomorrow else remaining
    out["afternoon_date"] = day.isoformat()
    out["preliminary"] = not 12 <= now.hour < 15
    if available is not None:
        covered = min(sum(afternoon_loads[15:18]), available * factor * 0.4)
        out["afternoon"] = goal(sum(afternoon_loads[15:22]), covered, work(day))
    midday = 12 <= now.hour < 15
    key = "afternoon" if midday else "night"
    if key not in out:
        out["reason"] = "Brak pełnej prognozy obu stringów"
    elif not work(today if midday else morning):
        out["reason"] = "Dzień wolny – bez ładowania z sieci"
    elif out[key] <= soc:
        out["reason"] = "Wystarczający zapas energii"
    else:
        out["reason"] = f"Zalecane doładowanie do {out[key]}%"
    return out


def track_night(db, at, data, plan):
    """Match the evening recommendation to the next morning in local time."""
    nights = db.setdefault("nights", {})
    today = at.date()
    for key in list(nights):
        if key < (today - 30 * DAY).isoformat():
            del nights[key]
    soc = energy(data.get("soc"))
    if soc is None or soc > 100:
        return
    counter = energy(data.get("total_bat_chg"))
    stamp = at.isoformat(timespec="seconds")
    tomorrow = (today + DAY).isoformat()
    if at.hour == 21 and at.minute >= 55 and "night" in plan:
        nights.setdefault(tomorrow, {}).update(target=plan["night"], planned_at=stamp)
    if at.hour == 22 and at.minute < 5:
        row = nights.setdefault(tomorrow, {})
        if "start" not in row:
            row.update(start=stamp, start_soc=soc, initial_kwh=counter)
            if "target" not in row and "night" in plan:
                row.update(target=plan["night"], planned_at=stamp)
            if "target" in row:
                row["planned_gain_pp"] = max(0, round(row["target"] - soc, 2))
    if at.hour == 6 and at.minute < 5:
        row = nights.setdefault(today.isoformat(), {})
        if "end" in row:
            return
        row.update(end=stamp, actual=soc)
        if "target" in row:
            row["delta_pp"] = round(soc - row["target"], 2)
        if "start_soc" in row:
            row["gain_pp"] = round(soc - row["start_soc"], 2)
        initial = row.get("initial_kwh")
        if counter is not None and initial is not None and counter >= initial:
            row["charged_kwh"] = round(counter - initial, 3)


def pv_archive(db, today):
    """Forecast captured the preceding evening vs complete daily PV."""
    actual = {(today - age * DAY).isoformat(): round(sum(pv), 4)
              for age, _, _, pv, _ in history(db, today) if pv is not None and len(pv) == 24}
    archive = {}
    for age in range(14, -2, -1):
        key = (today - age * DAY).isoformat()
        source = db.get("days", {}).get(key, {})
        forecast = energy(source.get("forecast"))
        if forecast is None:
            continue
        measured = actual.get(key)
        archive[key] = dict(forecast_kwh=forecast, saved_at=source.get("forecast_at"),
                            actual_kwh=measured, error_pct=round(100 * (measured - forecast) / forecast, 2)
                            if forecast and measured is not None else None)
    return archive


def audit_night(db, at, data, periods, capacity, price):
    """One sample per minute. Compare local windows, never assume a power base."""
    key = (at.date() + (DAY if at.hour >= 22 else 0 * DAY)).isoformat()
    row = db.get("nights", {}).get(key)
    if not row:
        return
    if at.hour == 6 and "delta_pp" in row and "start_soc" in row and "excess_kwh" not in row:
        gain = max(0, row["actual"] - max(row["start_soc"], row["target"]))
        row["capacity_kwh"] = capacity
        row["excess_kwh"] = round(capacity * gain / 100, 4)
        rate = row.get("low_pln_kwh")
        if rate is not None:
            row["excess_pln"] = round(capacity * gain / 100 * rate, 4)
    if not (at.hour >= 22 or at.hour < 6):
        return
    if at.hour == 22 and at.minute < 5:
        row.setdefault("low_pln_kwh", price)
    power = data.get("battery_p")
    if power is None or power >= 0:
        return
    window = "22-24" if at.hour >= 22 else "00-06"
    clock = at.strftime("%H:%M")
    active = [(base, p) for base, (_, p) in periods.items()
              if p.get("enabled") and p.get("start") and p.get("end")
              and p["start"] <= clock <= p["end"] and not p.get("invalid_or_missing")]
    base, period = active[0] if len(active) == 1 else (None, {})
    limit = period.get("limit_percent")
    part = row.setdefault(window, {"samples": 0, "mean_kw": 0, "max_kw": 0,
                                  "first": clock, "first_limit_pct": limit})
    n = part["samples"]
    part.update(samples=n + 1, last=clock, mean_kw=round((part["mean_kw"] * n - power) / (n + 1), 6),
                max_kw=max(part["max_kw"], -power), last_limit_pct=limit,
                limit_register=base + 3 if base is not None else None)
    if limit != part["first_limit_pct"]:
        part["limit_changed"] = True
