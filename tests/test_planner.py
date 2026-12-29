import json
from datetime import datetime, timedelta

from custom_components.selfa_sfh.planner import history, profile, recommend, record

NOW = datetime(2026, 12, 27, 21, 55)
PV = {"today": 10, "tomorrow": 0, "remaining": 1}


def test_learning_restart_and_correction():
    db = {"weather": True}
    load = 100
    for i in range(15):
        day = NOW - timedelta(days=14-i)
        for h in range(24):
            record(db, day.replace(hour=h, minute=0), load, load, 30)
            load += 1 if i < 7 else 2
        record(db, day, load, load, 30)
    db = json.loads(json.dumps(db))
    rows = history(db, NOW.date())
    assert len(rows) == 14
    assert profile(rows, True)[6] == 1.7
    result = recommend(NOW, db, PV, 20)
    assert result["avg7"] == 48
    assert result["avg14"] == 36
    assert result["pairs"] == 13
    assert result["correction"] == 123.1
    del db["days"]["2026-12-26"]["8"]
    db["days"]["2026-12-25"]["2"][0] = 0
    assert len(history(db, NOW.date())) == 12


def test_observation():
    db = {"weather": True}
    assert "night" not in recommend(NOW, {}, PV, 20)
    assert "night" not in recommend(NOW, db, dict(PV, tomorrow=None), 20)
    assert "night" not in recommend(NOW, db, PV, None)
    assert "night" not in recommend(NOW, dict(db, observation=False), PV, 20)
    assert recommend(NOW, db, PV, 20)["night"] == 78
    assert recommend(NOW + timedelta(hours=4), db, dict(PV, today=0), 20)["night"] == 78
    assert recommend(NOW - timedelta(days=1), db, PV, 20)["night"] == 20
    assert recommend(NOW + timedelta(hours=15), db, PV, 20)["afternoon"] == 74
    assert recommend(NOW, db, PV, 90)["night"] == 90


def test_night_across_restart():
    from custom_components.selfa_sfh.planner import track_night

    db = {}
    track_night(db, NOW, {"soc": 35}, {"night": 76})
    track_night(db, NOW.replace(hour=22, minute=1), {"soc": 34, "total_bat_chg": 100}, {"night": 80})
    db = json.loads(json.dumps(db))
    end = NOW.replace(hour=6, minute=0) + timedelta(days=1)
    track_night(db, end, {"soc": 91, "total_bat_chg": 106}, {})
    track_night(db, end + timedelta(minutes=1), {"soc": 90}, {})
    row = db["nights"]["2026-12-28"]
    assert row["delta_pp"] == 15 and row["actual"] == 91
    assert row["planned_gain_pp"] == 42 and row["charged_kwh"] == 6
    track_night(db, end + timedelta(days=1), {"soc": 61}, {})
    assert "charged_kwh" not in db["nights"]["2026-12-29"]
    assert "delta_pp" not in db["nights"]["2026-12-29"]


def test_afternoon_preview_date():
    for hour, day, preview in [(10, 28, True), (12, 28, False), (14, 28, False), (15, 29, True)]:
        at = NOW.replace(day=28, hour=hour)
        result = recommend(at, {"weather": True}, PV, 30)
        assert result["preliminary"] is preview and "afternoon" in result
        assert result["afternoon_date"] == f"2026-12-{day}"


def test_forecast_archive_and_zero():
    from custom_components.selfa_sfh.planner import pv_archive

    db = {}
    record(db, NOW, 20, 10, 1.847)
    key = "2026-12-28"
    db["recorder_load"] = {key: [[1] * 24, [1.4] + [0] * 23]}
    archive = pv_archive(json.loads(json.dumps(db)), NOW.date() + timedelta(days=2))
    assert archive[key]["error_pct"] == -24.2
    assert archive[key]["saved_at"] == NOW.isoformat()
    db["days"][key]["forecast"] = 0
    assert pv_archive(db, NOW.date() + timedelta(days=2))[key]["error_pct"] is None


def test_audit_windows():
    from custom_components.selfa_sfh.planner import audit_night, track_night

    db = {}
    for hour, soc, power in [(21, 34, 0), (22, 34, -1), (0, 51, -2), (6, 91, 0)]:
        at = NOW.replace(hour=hour, minute=59 if hour == 21 else 0) + timedelta(days=int(hour < 12))
        data = {"soc": soc, "battery_p": power}
        track_night(db, at, data, {"night": 76})
        periods = {53007: ("", dict(enabled=True, start="00:00", end="06:00", limit_percent=10))}
        audit_night(db, at, data, periods, 10.65, .649)
        db = json.loads(json.dumps(db))
    row = db["nights"]["2026-12-28"]
    assert row["excess_kwh"] == 1.5975
    assert row["excess_pln"] == 1.0368
    assert row["22-24"]["mean_kw"] == 1
    assert row["00-06"]["mean_kw"] == 2
    assert row["00-06"]["last_limit_pct"] == 10
    assert row["22-24"]["last_limit_pct"] is None


def test_bms_samples():
    from custom_components.selfa_sfh.sfh_diag import battery_check

    values = battery_check(dict(battery_v=296.7, battery_i=1.1, battery_p=.207,
                                bms_charge_imax=0, bms_discharge_imax=0))
    assert values["zero_limits"] is True
    assert values["delta_w"] == -119.37
    assert battery_check({})["zero_limits"] is None
    assert battery_check({})["delta_w"] is None
