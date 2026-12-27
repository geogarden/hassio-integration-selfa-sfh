from datetime import datetime

from custom_components.selfa_sfh.chart_data import house_data, readings
from custom_components.selfa_sfh.planner import recommend


def test_backup():
    raw = dict(total_backup=12982.9, total_load=5518.3, backup_total_p=0.681,
               battery_mode_raw=0, battery_p=0.678, p_ac=0.670, pmeter_3ph=-0.003)
    data = house_data(raw, True)
    assert data["total_load"] == 12982.9
    assert raw["total_load"] == 5518.3
    assert readings(data, {})["battery"] == -0.678
    assert readings(data, {})["home"] == 0.681
    assert readings(house_data(raw, False), {})["home"] == 0.673
    assert house_data({"total_load": 1}, True)["total_load"] is None
    now = datetime(2026, 12, 27, 21, 55)
    args = (now, {"weather": True}, {"today": 1, "tomorrow": 1.847, "remaining": 0}, 64)
    assert recommend(*args, 0.35)["night"] == recommend(*args, 0.20)["night"] + 15
    assert "night" not in recommend(*args, None)
