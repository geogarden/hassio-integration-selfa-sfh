"""Energa G12w. At 22:00 prepare for the following calendar day."""
from datetime import timedelta

from dateutil.easter import easter

FIXED = {(1,1),(1,6),(5,1),(5,3),(8,15),(11,1),(11,11),(12,25),(12,26)}


def target(now):
    day = now.date() + timedelta(days=int(now.hour >= 22))
    free = (day.weekday() >= 5 or (day.month, day.day) in FIXED
            or (day.year >= 2025 and (day.month, day.day) == (12,24))
            or (day - easter(day.year)).days in (1, 60))
    return "general" if free else "tou"


async def sync_mode(client, control, desired, enabled):
    """Called under coordinator lock. No write to unknown or protected modes."""
    address = control.address
    current = (await client.read_registers(address, 1))[0]
    if control.decode(current) not in ("general", "tou"):
        return current, "blocked"
    if desired not in ("general", "tou"):
        raise ValueError("Invalid G12w target")
    raw = control.encode(desired)
    if current == raw or not enabled():
        return current, "unchanged"
    result = await client.write_and_confirm(address, raw)
    if result != raw:
        raise ValueError("G12w readback mismatch")
    return result, "confirmed"
