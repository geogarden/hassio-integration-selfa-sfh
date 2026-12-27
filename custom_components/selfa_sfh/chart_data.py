"""Read-only view for one SELFA SFH. Gross variable prices, PLN/kWh."""
from datetime import datetime
from math import isfinite
from zoneinfo import ZoneInfo

from .planner import work

HIGH = 1.299
LOW = 0.649
EXPORT_SIGN = 1
ZONE = ZoneInfo("Europe/Warsaw")


def rate(at):
    peak = 6 <= at.hour < 13 or 15 <= at.hour < 22
    return HIGH if peak and work(at.date()) else LOW


def update_cost(db, now, data, prices=(HIGH, LOW)):
    """Integrate actual counter differences, allowing negative savings."""
    home, grid = data.get("total_load"), data.get("total_purch_grid")
    if not all(isinstance(v, (int, float)) and isfinite(v) and v > 0 for v in (home, grid)):
        return False
    ts = int(now.timestamp())
    point = [ts, home, grid]
    ledger = db.setdefault("chart_v1", {})
    old = ledger.get("last")
    if not old:
        ledger.update(last=point, base=0.0, bill=0.0, gaps=0)
        return True
    age = ts - old[0]
    if 0 <= age < 45:
        return False
    ledger["last"] = point
    dh, dg = home - old[1], grid - old[2]
    if age <= 0 or age > 600 or min(dh, dg) < 0 or max(dh, dg) > 50 * age / 3600 + 0.21:
        ledger["gaps"] += 1
        return True
    price = prices[int(rate(datetime.fromtimestamp((ts + old[0]) / 2, ZONE)) == LOW)]
    ledger["base"] += dh * price
    ledger["bill"] += dg * price
    return True


def readings(data, db):
    ac, meter = data.get("p_ac"), data.get("pmeter_3ph")
    bat, mode = data.get("battery_p"), data.get("battery_mode_raw")
    out = {"pv": data.get("total_pv_input"), "soc": data.get("soc")}
    if meter is not None:
        out["grid"] = -EXPORT_SIGN * meter
        if ac is not None:
            out["home"] = max(0, round(ac + out["grid"], 3))
    if "home_backup" in data:
        out["home"] = data["home_backup"]
    if bat is not None and (mode in (0, 1) or bat == 0):
        out["battery"] = abs(bat) if mode == 1 else -abs(bat)
    ledger = db.get("chart_v1")
    if ledger and data.get("total_load") and data.get("total_purch_grid"):
        out["base"] = round(ledger["base"], 4)
        out["bill"] = round(ledger["bill"], 4)
        out["saving"] = round(ledger["base"] - ledger["bill"], 4)
    return out


def house_data(data, backup):
    """Provide model inputs without changing any raw sensors."""
    if not backup:
        return data
    return {**data, "total_load": data.get("total_backup"),
            "home_backup": data.get("backup_total_p")}
