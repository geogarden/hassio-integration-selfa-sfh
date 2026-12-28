from datetime import date, datetime

from custom_components.selfa_sfh.billing import METERS, advice, parse_prices, sample, summarize
from custom_components.selfa_sfh.chart_data import ZONE


def test_parse_and_folds():
    rows = [{"dtime_utc": f"2026-10-25 0{i}:15:00", "rce_pln": i} for i in range(2)]
    rates = parse_prices(rows + [{}, {"dtime_utc": "invalid"}], date(2026, 10, 25))
    assert len(rates) == 2
    assert [datetime.fromtimestamp(int(k), ZONE).fold for k in rates] == [0, 1]


def test_billing():
    now = datetime(2026, 12, 1, 1, tzinfo=ZONE)
    h = int(now.timestamp()) - 3600
    book = {"rows": {str(h): [3600, 1, 3, 1, 2, [1, 2, 0, 0], .65]}}
    result = summarize(book, now, {}, {})
    assert result["unpriced"] == 2 and "credit" not in result
    rates = {str(h): -100, str(h + 900): 500}
    result = summarize(book, now, rates, {})
    assert result["credit"] == .82 and result["deposit"] == .82
    assert book["valuation"][0]["credit_pln"] == .82
    assert book["valuation"][0]["effective_pln_mwh"] == 333.333
    assert result["month_cost"] == 0
    assert result["hours"] == 1 and result["missing"] == 0
    book["rows"][str(h)][0] = 3599
    assert summarize(book, now, rates, {}) == {"hours": 0, "missing": 1}


def test_boundary():
    book = {"rows": {}}
    start = int(datetime(2026, 12, 1, tzinfo=ZONE).timestamp())
    for delta, v in [(-30, 2), (30, 2.2), (700, 3), (760, 0)]:
        sample(book, datetime.fromtimestamp(start + delta, ZONE), dict.fromkeys(METERS, v), (1.3, .65))
    assert list(book["rows"]) == [str(start)]
    assert book["rows"][str(start)][0] == 30
    assert round(book["rows"][str(start)][1], 3) == .1


def test_projection_and_advice():
    now = datetime(2026, 12, 2, tzinfo=ZONE)
    base = int(now.timestamp())
    book = {"rows": {str(base - 3600 * i): [3600, 1, 0, 1, 0, [0]*4, 1] for i in range(1, 25)}}
    result = summarize(book, now, {}, {"fixed_fee": 30, "credit_month": "2026-12", "opening_credit": 10})
    assert result["estimate"] == 764
    assert result["peak"] == 14 and result["offpeak"] == 10
    plan = {"night": 55, "today": 10, "hourly": [1]*24}
    for rce, target in [(0, "55%"), (900, "95%")]:
        rates = {str(base + i * 900): rce for i in range(36, 60)}
        assert target in advice(now, plan, rates, (1.3, .65))


def test_energa_registry(monkeypatch):
    from types import SimpleNamespace

    from custom_components.selfa_sfh import market
    entries, states = {}, {}

    def add(key, value, device):
        uid = f"energa_{device}_{key}"
        entries[uid] = SimpleNamespace(platform="energa_mobile", disabled_by=None, unique_id=uid,
                                       device_id=device, entity_id=uid)
        unit = "kWh" if key.endswith("live") else "PLN/kWh"
        states[uid] = SimpleNamespace(state=value, attributes={"unit_of_measurement": unit})

    monkeypatch.setattr(market.er, "async_get", lambda _: SimpleNamespace(entities=entries))
    hass = SimpleNamespace(states=states)
    add("import_1_price", "1.25", "a")
    add("import_2_price", ".60", "a")
    add("total_plus_live", "900", "a")
    options = {"energa_prices": True}
    prices, values = market.operator(hass, options)
    assert prices == (1.25, .6) and values["operator_in"] == 900
    add("total_plus_live", "900", "b")
    assert market.operator(hass, options)[1]["operator_in"] is None


def test_month_diagnostics_not_truncated():
    now = datetime(2026, 12, 3, tzinfo=ZONE)
    hours = [int(now.timestamp()) - 3600*i for i in range(1, 49)]
    book = {"rows": {str(h): [3600, 0, 1, 1, 2, [1, 0, 0, 0], .65] for h in hours}}
    result = summarize(book, now, {str(h): 500 for h in hours}, {})
    assert len(book["valuation"]) == 48
    assert result["credit"] == round(sum(r["credit_pln"] for r in book["valuation"]), 4)
