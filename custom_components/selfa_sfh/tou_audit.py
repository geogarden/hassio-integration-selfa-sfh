"""Read-only, bounded sampling. Settings can be older than telemetry."""


def difference(data, high, low, factor):
    a, b = data.get(high), data.get(low)
    return None if a is None or b is None or a < b else round((a-b)*factor, 2)


def capture(rows, at, data, clock, age):
    stamp = at.isoformat(timespec="seconds")
    soc, floor = data.get("soc"), data.get("setting_52503")
    limit = round(floor * 100, 2) if floor is not None and 0 <= floor <= 1 else None
    below = soc < limit if limit is not None and soc is not None else None
    active = []
    for slot in range(6):
        base = 53007 + 7 * slot
        mask = data.get("setting_53006")
        if mask is None or not int(mask) & (1 << slot):
            continue
        start, stop = (data.get(f"setting_{base+i}") for i in (5, 6))
        if any(v is None or not 0 <= v // 256 < 24 or v % 256 >= 60 for v in (start, stop)):
            continue
        minute = at.hour * 256 + at.minute
        if (start <= minute <= stop if start <= stop else minute >= start or minute <= stop):
            raw = data.get(f"setting_{base+3}")
            active.append(dict(slot=slot+1, action=data.get(f"setting_{base}"),
                               source=data.get(f"setting_{base+1}"), address=base+3,
                               pct=round(raw*100, 2) if raw is not None and 0 <= raw <= 1 else None))
    row = dict(at=stamp, rtc_offset_s=clock.get("offset"), settings_age_s=round(age, 1),
               slots_by_ha_time=active, soc=soc, floor_pct=limit, below_floor=below,
               cell_delta_mv=difference(data, "max_cell_v", "min_cell_v", 1000),
               cell_delta_c=difference(data, "max_cell_temp", "min_cell_temp", 1))
    for key in ("peak_load_shifting", "battery_p", "battery_i", "battery_v", "battery_mode_raw", "bms_charge_imax",
                "bms_discharge_imax", "total_bat_chg", "working_status_raw", "max_cell_v_id",
                "min_cell_v_id", "max_cell_temp_id", "min_cell_temp_id"):
        row[key] = data.get(key)
    for address in (50000, 50009, 50207, 52502, 53006, 53010, 53038):
        key = f"setting_{address}"
        row[key] = data.get(key)
    rows.append(row)
    del rows[:-1500]
