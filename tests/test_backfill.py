from datetime import datetime, timedelta

from custom_components.selfa_sfh.backfill import increments, merge
from custom_components.selfa_sfh.billing import METERS, parse_prices, summarize
from custom_components.selfa_sfh.chart_data import ZONE
from custom_components.selfa_sfh.planner import history, recommend


def test_import():
    now = datetime(2026, 12, 27, 22, 17, tzinfo=ZONE)
    book = {"month": "2026-12", "rows": {}}
    db = {"billing": book}
    first = int(datetime(2026, 12, 19, tzinfo=ZONE).timestamp())
    hours = range(first, first + 8 * 86400, 3600)
    series = {key: dict.fromkeys(hours, value) for key, value in zip(METERS, (1, 0, 1, 0))}
    saved = [3600, 2, 0, 2, 0, [0]*4, .6]
    book["rows"][str(first)] = saved
    for _ in range(2):
        merge(db, now, series, (1.299, .649))
    assert book["rows"][str(first)] == saved
    assert len(book["from_ha"]) == 191
    assert len(history(db, now.date())) == 8
    totals = summarize(book, now, {}, {})
    assert totals["hours"] == 192 and totals["missing"] == 454
    assert totals["estimate"] > 0
    assert totals["peak"] + totals["offpeak"] == 193
    plan = recommend(now, db, {"today": 1, "tomorrow": 1, "remaining": 0}, 35)
    assert plan["avg7"] == plan["avg14"] == 24
    assert plan["pairs"] == 0


def test_holes():
    assert increments([{"start": i*3600, "sum": v} for i, v in
                       [(0, 10), (1, 11), (3, 13), (4, 0), (5, 200)]]) == {3600: 1}
    now = datetime(2026, 12, 2, tzinfo=ZONE)
    end = int(now.timestamp())
    series = {key: {} for key in METERS}
    series["total_load"] = dict.fromkeys(range(end-86400, end, 3600), 1)
    db = {"billing": {"month": "2026-12", "rows": {}}}
    merge(db, now, series, (1, .5))
    assert len(history(db, now.date())) == 1
    assert not db["billing"]["rows"]
    del series["total_load"][end-3600]
    db.pop("recorder_load")
    merge(db, now, series, (1, .5))
    assert not history(db, now.date())


def test_prices_local():
    day = datetime(2026, 12, 1, tzinfo=ZONE)
    rows = [{"dtime": str((day + timedelta(minutes=15)).replace(tzinfo=None)), "rce_pln": "321,10"},
            {"dtime": None}, None, {"dtime_utc": "2026-12-01T00:15:00Z", "rce_pln": -1}]
    assert parse_prices(rows, day.date()) == {str(int(day.timestamp())): 321.1,
                                             str(int(day.timestamp())+3600): -1}


def test_pse_http():
    import asyncio
    import socket
    from unittest.mock import AsyncMock, MagicMock

    from aiohttp import ClientConnectorError

    from custom_components.selfa_sfh.market import read_day

    day = datetime(2026, 12, 1, tzinfo=ZONE)
    session = MagicMock()
    response = session.get.return_value.__aenter__.return_value
    response.status = 400
    assert asyncio.run(read_day(session, day.date())) == ({}, "HTTP 400")
    response.status = 200
    response.json = AsyncMock(return_value={"value": [
        {"dtime": (day + timedelta(minutes=i*15)).isoformat(), "rce_pln": i}
        for i in range(1, 97)]})
    prices, error = asyncio.run(read_day(session, day.date()))
    assert not error and len(prices) == 96
    assert "$top" not in session.get.call_args.kwargs["params"]
    session.get.side_effect = ClientConnectorError(None, socket.gaierror(-3, "DNS"))
    assert asyncio.run(read_day(session, day.date())) == ({}, "DNS")


def test_common_closed_hours_only():
    from custom_components.selfa_sfh.backfill import aligned_import

    now = datetime(2026, 12, 1, 2, tzinfo=ZONE)
    t = int(now.timestamp())
    data = {"total_purch_grid": {t-7200: 1, t-3600: 2, t: 4},
            "s1": {t-7200: 0, t-3600: 1, t: 4}, "s2": {t-7200: 1.2, t: 8}}
    result = aligned_import(data, now)
    assert result["hours"] == result["missing"] == 1
    assert result["difference"] == .2
    data.pop("s2")
    assert aligned_import(data, now) == {}
