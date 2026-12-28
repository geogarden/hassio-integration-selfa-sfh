"""Read-only G12w model. Hour keys are UTC epoch seconds, including both October folds."""
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from math import ceil, isfinite

from .chart_data import HIGH, LOW, ZONE, rate
from .planner import energy, work

METERS = ("total_purch_grid", "total_inj", "total_load", "total_pv_gen")
FINANCE = {
    "history_status": ("Import historii HA", None),
    "imported": ("Odzyskane godziny w miesiącu", "h"),
    "before_start": ("Braki przed pierwszym pomiarem", "h"),
    "gaps": ("Braki od pierwszego pomiaru", "h"),
    "coverage": ("Pokrycie miesiąca", "%"),
    "fee": ("Opłaty stałe w prognozie", "PLN"),
    "learning_pct": ("Pokrycie nauki z 14 dni", "%"),
    "last_pse": ("Ostatni poprawny odczyt cen PSE", None),
    "rce": ("RCE PSE", "PLN/MWh"),
    "pse": ("Status cen PSE", None),
    "energa": ("Źródło cen G12w", None),
    "operator_in": ("Energa – pobór całkowity", "kWh"),
    "operator_out": ("Energa – oddanie całkowite", "kWh"),
    "compare": ("Energa – różnica przyrostu poboru względem SELFA", "kWh"),
    "peak": ("Pobór po bilansowaniu – szczyt", "kWh"),
    "offpeak": ("Pobór po bilansowaniu – poza szczytem", "kWh"),
    "export": ("Oddanie po bilansowaniu", "kWh"),
    "credit": ("Wartość oddania z mnożnikiem – miesiąc", "PLN"),
    "deposit": ("Depozyt po rozliczeniu – szacunek", "PLN"),
    "today_cost": ("Koszt zmienny dzisiaj przed depozytem", "PLN"),
    "month_cost": ("Koszt zmienny miesiąca przed depozytem", "PLN"),
    "estimate": ("Prognoza rachunku miesięcznego", "PLN"),
    "pv_saved": ("PV – uniknięty koszt poboru", "PLN"),
    "bat_saved": ("Magazyn – zmiana kosztu poboru", "PLN"),
    "hours": ("Pełne godziny pomiaru w miesiącu", "h"),
    "missing": ("Godziny bez pełnego pomiaru", "h"),
    "unpriced": ("Oddanie bez wyceny RCE", "kWh"),
    "advice": ("Rekomendacja RCE – obserwacja", None),
}


def parse_prices(rows, day):
    result = {}
    for row in rows:
        try:
            if not isinstance(row, dict):
                continue
            raw = row.get("dtime_utc") or row.get("dtime")
            end = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if end.tzinfo is None:
                if row.get("dtime_utc"):
                    end = end.replace(tzinfo=timezone.utc)
                else:
                    end = end.replace(tzinfo=ZONE)
                    if end.utcoffset() != end.replace(fold=1).utcoffset():
                        continue
            ts = int(end.timestamp()) - 900
            price = float(str(row["rce_pln"]).replace(",", "."))
            if ts % 900 == 0 and datetime.fromtimestamp(ts, ZONE).date() == day and isfinite(price):
                result[str(ts)] = price
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError, OSError):
            continue
    return result


def sample(book, now, data, prices):
    ts = int(now.timestamp())
    point = [energy(data.get(key)) for key in METERS]
    old = book.get("last")
    if None in point:
        return
    book["last"] = [ts, *point]
    if not old:
        return
    elapsed = ts - old[0]
    diff = [v - start for v, start in zip(point, old[1:])]
    if not 0 < elapsed <= 600 or min(diff) < 0 or max(diff) > 50 * elapsed / 3600 + .21:
        return
    start = old[0]
    while start < ts:
        h = start // 3600 * 3600
        at = datetime.fromtimestamp(h, ZONE)
        end = min(ts, (start // 900 + 1) * 900)
        if at.date().replace(day=1) == now.date().replace(day=1):
            row = book["rows"].setdefault(str(h), [0, 0., 0., 0., 0., [0.] * 4,
                                                    prices[int(rate(at) == LOW)]])
            row[0] += end - start
            for i, value in enumerate(diff, 1):
                row[i] += value * (end - start) / elapsed
            row[5][(start - h) // 900] += diff[1] * (end - start) / elapsed
        start = end


def summarize(book, now, rates, options):
    hour = int(now.timestamp()) // 3600 * 3600
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = first.replace(day=monthrange(now.year, now.month)[1]) + timedelta(days=1)
    elapsed = (hour - int(first.timestamp())) // 3600
    out = dict.fromkeys(("peak", "offpeak", "export", "pv_saved", "bat_saved",
                         "credit", "unpriced", "month_cost", "today_cost"), 0.)
    details = []
    count = 0
    active = 0.
    for key, (seconds, buy, sell, home, pv, quarters, price) in book["rows"].items():
        h = int(key)
        if h >= hour or seconds != 3600:
            continue
        count += 1
        at = datetime.fromtimestamp(h, ZONE)
        peak = rate(at) == HIGH
        net, sent = max(0., buy - sell), max(0., sell - buy)
        out["peak" if peak else "offpeak"] += net
        out["export"] += sent
        cost = net * price
        out["month_cost"] += cost
        active += net * min(price, options.get("active_high" if peak else "active_low",
                                                .751161 if peak else .49077))
        if at.date() == now.date():
            out["today_cost"] += cost
        without_battery = max(0., home - pv)
        out["pv_saved"] += (home - without_battery) * price
        out["bat_saved"] += (without_battery - net) * price
        if sent:
            value = missing = 0.
            for i, amount in enumerate(quarters):
                rce = rates.get(str(h + i * 900))
                share = sent * amount / sell
                if rce is None:
                    missing += share
                    out["unpriced"] += share
                else:
                    value += share * max(0., rce) * .00123
            out["credit"] += value
            details.append((h, dict(hour=at.isoformat(), net_kwh=round(sent, 6),
                estimated_split=key in book.get("from_ha", {}),
                effective_pln_mwh=None if missing else round(value / sent / .00123, 3),
                missing_kwh=round(missing, 6), credit_pln=None if missing else round(value, 6))))
    book["valuation"] = [row for _, row in sorted(details, reverse=True)[:24]]
    book["export_hours"] = len(details)
    out.update(hours=count, missing=max(0, elapsed - count))
    if not count:
        return {"hours": 0, "missing": elapsed}
    if out["unpriced"] > 1e-7:
        del out["credit"]
    else:
        opening = options.get("opening_credit", 0) if options.get("credit_month") == now.strftime("%Y-%m") else 0
        out["deposit"] = max(0, opening + out["credit"] - active)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week = midnight - timedelta(days=7)
        recent = week >= first and all(book["rows"].get(str(ts), [0])[0] == 3600
                                       for ts in range(int(week.timestamp()), int(midnight.timestamp()), 3600))
        if count >= 24 and (count >= .9 * elapsed or recent):
            scale = (end.timestamp() - first.timestamp()) / 3600 / count
            out["estimate"] = (out["month_cost"] * scale + options.get("fixed_fee", 0)
                               - min(active * scale, opening + out["credit"] * scale))
    return {k: round(v, 4) for k, v in out.items()}


def advice(now, plan, rates, prices):
    day = now.date() if now.hour < 6 else now.date() + timedelta(days=1)
    if not work(day):
        return "Dzień wolny – bez wymuszonego ładowania"
    target = plan.get("night")
    pv = plan.get("today") if now.hour < 6 else plan.get("adjusted")
    if target is None or pv is None:
        return "Brak zalecenia pogodowego"
    start = int(datetime.combine(day, datetime.min.time(), ZONE).timestamp())
    solar = [rates.get(str(start + i * 900)) for i in range(9 * 4, 15 * 4)]
    if None in solar:
        return "Brak pełnych cen PSE 09–15"
    if prices[1] >= .9 * prices[0]:
        return "Przy sprawności 90% brak korzyści z ładowania taryfowego"
    value = sum(max(0, x) for x in solar) * .00123 / len(solar)
    if value >= prices[1] and pv > 0:
        # Only replace the expected morning offset if buying now is cheaper.
        load = sum(plan.get("current_hourly" if now.hour < 6 else "hourly", plan.get("hourly", []))[9:13])
        extra = ceil(100 * min(load, pv * .45) / (10.66 * .95))
        goal = min(100, target + extra)
        return f"Wyższa wartość oddania – rozważ cel nocny {goal:g}%"
    return f"Zostaw miejsce na PV – cel nocny {target:g}%"
