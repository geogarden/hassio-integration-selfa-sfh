"""Redacted connection details and register support information."""

from homeassistant.components.diagnostics import async_redact_data


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    db = coordinator.observation.db
    book = db.get("billing", {})
    return {
        "rce_month": book.get("month"),
        "rce_export_hours": book.get("valuation", []),
        "forecast_history": coordinator.observation.archive,
        "battery_raw": coordinator.battery_raw,
        "audit_capacity_kwh": entry.options.get("audit_capacity", 10.65),
        "night_cost_reason": coordinator.observation.values.get("night_cost_reason"),
        "charging_history": db.get("nights", {}),
        "mode_history": coordinator.mode_history,
        "modbus": coordinator.client.diagnostics(),
        "clock_check": coordinator.sync_info,
        "entry": async_redact_data(entry.as_dict(), {"host", "serial_number", "unique_id"}),
        "connected": coordinator.client._client is not None
        and coordinator.client._client.connected,
        "last_success": coordinator.last_success.isoformat() if coordinator.last_success else None,
        "unsupported": sorted(coordinator.unsupported),
        "register_count": len(coordinator.registers),
    }
