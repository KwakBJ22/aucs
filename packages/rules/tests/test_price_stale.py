from datetime import date

from aucs_rules.pick import market_trust
from aucs_rules.price import Trade, market_price

AS_OF = date(2027, 1, 2)


def _t(d: date, price: int) -> Trade:
    return Trade(d, price, 40.0, 3, "a", None)


def test_recent_dropped_lowers_level():
    old = [_t(date(2025, m, 1), 165_000_000 + m) for m in (3, 5, 7)]
    got = market_price([*old, _t(date(2026, 11, 7), 100_000_000)], as_of=AS_OF, complex_name="a", area_m2=40).value
    assert got["level"] == 3 and got["dropped"][0]["date"] == "2026-11-07"
    assert market_trust(got) < 1
    # 최근 거래가 남아 있으면 지금처럼
    got = market_price([*old, _t(date(2026, 11, 7), 165_000_000)], as_of=AS_OF, complex_name="a", area_m2=40).value
    assert got["level"] == 2 and "dropped" not in got
