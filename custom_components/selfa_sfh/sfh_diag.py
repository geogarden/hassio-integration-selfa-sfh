"""Decode SFH clock and schedule snapshots without changing controls."""
from datetime import datetime

PERIOD_BASES = tuple(range(53007, 53048, 7))


def clock_snapshot(words, sampled):
    values = [words.get(a) for a in range(10100, 10103)]
    if None in values or sampled is None:
        return {}
    year, month, day, hour, minute, second = (
        part for value in values for part in divmod(value, 256)
    )
    if not 19 <= year <= 99:
        return {}
    try:
        rtc = datetime(2000 + year, month, day, hour, minute, second)
    except ValueError:
        return {}
    delta = rtc - sampled.replace(tzinfo=None, microsecond=0)
    return {"date": rtc.date().isoformat(), "time": rtc.time().isoformat(),
            "offset": int(delta.total_seconds())}


def hhmm(value):
    if value is None:
        return None
    h, m = divmod(value, 256)
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and m < 60 else None


def source_na(action, source):
    """Observed sentinel for a discharge period, never a writable value."""
    return action == 2 and source == 0xFFFF


def period_snapshot(base, words, error=None):
    raw = [words.get(base + i) for i in range(7)]
    start, stop = map(hhmm, raw[5:])
    valid_limit = raw[3] is not None and 0 <= raw[3] <= 1000
    mask = words.get(53006)
    enabled = None if mask is None else bool(mask & (1 << PERIOD_BASES.index(base)))
    issues = []
    for i, valid in ((0, raw[0] in (0, 1, 2)), (1, raw[1] in (0, 1) or source_na(raw[0], raw[1])),
                     (3, valid_limit), (5, start is not None), (6, stop is not None)):
        if not valid:
            issues.append(base + i)
    state = f"{start}–{stop}" if start and stop else "Brak poprawnych godzin"
    return state, {
        "start_address": base, "block_error": error, "enabled": enabled,
        "raw_hex": {str(base + i): f"0x{v:04X}" if v is not None else None
                    for i, v in enumerate(raw)},
        "invalid_or_missing": issues, "start": start, "end": stop,
        "limit_percent": raw[3] / 10 if valid_limit else None,
        "source_not_applicable": source_na(raw[0], raw[1]),
        "action_code": raw[0], "source_code": raw[1],
    }


def battery_check(data):
    """Compare values from a single poll, without assuming simultaneous sampling."""
    voltage, current, power = (data.get(k) for k in ("battery_v", "battery_i", "battery_p"))
    ui = round(voltage * current, 2) if voltage is not None and current is not None else None
    watts = round(power * 1000, 2) if power is not None else None
    limits = [data.get(k) for k in ("bms_charge_imax", "bms_discharge_imax")]
    return dict(ui_w=ui, reported_w=watts, charge_limit_a=limits[0], discharge_limit_a=limits[1],
                zero_limits=None if None in limits else limits == [0, 0],
                delta_w=round(watts - ui, 2) if ui is not None and watts is not None else None)
