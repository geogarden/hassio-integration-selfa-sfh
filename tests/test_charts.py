import json
from datetime import datetime
from pathlib import Path

import yaml

from custom_components.selfa_sfh.chart_data import ZONE, readings, update_cost


def test_charts():
    db = {}

    def step(day, hour, minute, home, grid):
        data = dict(total_load=home, total_purch_grid=grid, p_ac=2, pmeter_3ph=-1,
                    battery_mode_raw=1, battery_p=2, soc=60, total_pv_input=4)
        update_cost(db, datetime(2026, 12, day, hour, minute, tzinfo=ZONE), data)
        return readings(data, db)

    step(28, 5, 59, 100, 100)
    assert step(28, 6, 0, 100, 100.1)["saving"] == -0.0649
    db = json.loads(json.dumps(db))
    result = step(28, 6, 1, 100.1, 100.1)
    assert result["saving"] == 0.065
    assert result["home"] == 3 and result["battery"] == 2
    assert step(28, 6, 2, 1, 1)["saving"] == 0.065
    assert step(28, 7, 2, 2, 2)["saving"] == 0.065
    assert db["chart_v1"]["gaps"] == 2
    db = {}
    step(27, 8, 1, 20, 20)
    assert step(27, 8, 2, 20.1, 20)["saving"] == 0.0649
    card = yaml.safe_load(Path("Selfa-wykresy.yaml").read_text())
    ids = {e["entity"] for c in card["cards"] for e in c["entities"]}
    assert {i for i in ids if "chart_" in i} == {"sensor.selfa_chart_" + key for key in result}
    from custom_components.selfa_sfh.billing import FINANCE
    assert ids <= {"sensor.selfa_fin_" + k for k in FINANCE} | {"sensor.selfa_chart_" + k for k in result}
