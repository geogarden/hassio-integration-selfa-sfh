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
