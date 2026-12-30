"""Experimental app addresses. No control logic uses these values."""
FIELDS = (
    (50012, 1, "relaxMinSoc", None),
    (50015, 1, "force_charge_A", 10),
    (50017, 1, "backup_soc_pct", 10),
    (50018, 1, "grid_charge_kW", 10),
)


def describe(words, divisor):
    result = {"raw": words}
    if divisor and 65535 not in words:
        result["app_estimate"] = sum(
            word << (16 * i) for i, word in enumerate(reversed(words))
        ) / divisor
    return result
