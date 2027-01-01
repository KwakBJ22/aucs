from datetime import date

from aucs_rules.distribution import Claim, distribute
from aucs_rules.fix_dictionary import guess_purpose, names_for, normalize_purpose
from aucs_rules.price import Trade, market_price
from aucs_rules.result import Status
from aucs_rules.risk import signals, top_signal
from aucs_rules.sale_rate import Sale, next_round_min_price, rate_range
from aucs_rules.tenants import Tenant, opposing_power, priority_date, small_lease_amount

D = date


def test_fix_dictionary() -> None:
    assert normalize_purpose("가암큐") == "가압류"
    assert normalize_purpose("근저당권설정") == "근저당권설정"
    assert normalize_purpose("알수없음") is None


def test_guess_purpose() -> None:
    # 2025타경55580 갑구 13번: 「ㅇㅇ르갑류」 · 용인시 → 압류(추정)
    assert guess_purpose("ㅇㅇ르갑류", "갑", "용인시") == "압류"
    assert guess_purpose("근저당권섣정", "을") == "근저당권설정"
    assert guess_purpose("근저당귄설정", "을") == "근저당권설정"
    assert guess_purpose("ㅁㄴㅇㄹ", "갑") is None
    assert guess_purpose("알수없음", "을") is None
    assert "압류" in names_for("갑") and "근저당권설정" not in names_for("갑")
    assert "근저당권설정" in names_for("을")


def test_opposing_power_same_day_is_none() -> None:
    assert opposing_power(Tenant(D(2021, 3, 31)), D(2021, 3, 31)).value is False
    assert opposing_power(Tenant(D(2021, 3, 30)), D(2021, 3, 31)).value is True
    assert opposing_power(Tenant(None), D(2021, 3, 31)).status == Status.UNKNOWN


def test_priority_date_is_later_of_two() -> None:
    assert priority_date(Tenant(D(2022, 1, 1), fixed_date=D(2021, 12, 1))).value == D(2022, 1, 2)


def test_small_lease_uses_first_security_date() -> None:
    table = [
        {"valid_from": D(2021, 5, 11), "valid_to": D(2023, 2, 20), "region_class": "seoul",
         "deposit_limit_krw": 150_000_000, "amount_krw": 50_000_000},
        {"valid_from": D(2023, 2, 21), "valid_to": None, "region_class": "seoul",
         "deposit_limit_krw": 165_000_000, "amount_krw": 55_000_000},
    ]  # fmt: skip
    t = Tenant(D(2023, 3, 1), deposit_krw=160_000_000)
    assert small_lease_amount(t, "seoul", D(2022, 1, 1), None, 600_000_000, table).value == 0
    assert (
        small_lease_amount(t, "seoul", D(2023, 3, 1), None, 600_000_000, table).value == 55_000_000
    )
    assert (
        small_lease_amount(t, "seoul", D(2023, 3, 1), None, 80_000_000, table).value == 40_000_000
    )


def test_distribution_order() -> None:
    claims = [
        Claim("비용", "cost", 5_000_000),
        Claim("소액", "top_priority", 50_000_000),
        Claim("근저당", "dated", 300_000_000, D(2021, 3, 31)),
        Claim("임차인", "dated", 200_000_000, D(2022, 1, 1)),
        Claim("가압류A", "general", 60_000_000),
        Claim("가압류B", "general", 40_000_000),
    ]
    r = distribute(500_000_000, claims)
    paid = r.value["paid"]
    assert paid["비용"] == 5_000_000 and paid["소액"] == 50_000_000
    assert paid["근저당"] == 300_000_000 and paid["임차인"] == 145_000_000
    assert paid.get("가압류A", 0) == 0
    assert distribute(1_000_000, [Claim("x", "dated", None)]).status == Status.NEEDS_CHECK


def test_sale_rate_falls_back_to_sido() -> None:
    sales = [Sale(D(2026, 9, 1), "경기도", "용인시", "아파트", 84.0, 1, 80 + i) for i in range(12)]
    sales += [Sale(D(2026, 9, 1), "경기도", "용인시", "아파트", 84.0, 1, 10, is_special_case=True)]
    r = rate_range(sales, as_of=D(2026, 10, 17), sido="경기도", sigungu="수원시",
                   usage_name="아파트", area_m2=84.9, failed_count=1)  # fmt: skip
    assert r.value["scope"] == "sido" and r.value["n"] == 12 and r.value["p50"] == 85.5
    assert next_round_min_price(100, None).status == Status.UNKNOWN
    assert next_round_min_price(710_500_000, 30).value == 497_350_000


def test_market_price_levels() -> None:
    trades = [
        Trade(D(2026, m, 1), 900_000_000 + m, 167.5, 5, "성복힐스테이트3차") for m in (3, 5, 7)
    ]
    r = market_price(
        trades, as_of=D(2026, 10, 17), complex_name="성복힐스테이트3차", area_m2=167.576
    )
    assert r.value["level"] == 1 and r.value["n"] == 3
    assert (
        market_price([], as_of=D(2026, 10, 17), complex_name=None, area_m2=84).status
        == Status.UNKNOWN
    )


def test_risk_fatal_first_and_villa() -> None:
    sig = signals(
        {"is_share": True, "family_tenant": True, "usage_code": "21101", "usage_text": "다세대주택"}
    )
    assert top_signal(sig).level == "fatal"
    assert any(s.rule_id == "risk.neighborhood_villa" for s in sig)
    assert signals({"tenants_checked": False})[0].status == Status.UNKNOWN


def test_small_lease_from_rule_table_rows() -> None:
    from aucs_rules.tenants import flatten_small_lease_table

    rows = [{"valid_from": D(2023, 2, 21), "valid_to": None,
             "value": {"seoul": {"deposit_limit_krw": 165_000_000, "amount_krw": 55_000_000}}}]  # fmt: skip
    t = Tenant(D(2024, 1, 1), deposit_krw=100_000_000)
    assert (
        small_lease_amount(
            t, "seoul", D(2024, 1, 1), None, None, flatten_small_lease_table(rows)
        ).value
        == 55_000_000
    )


def test_released_lease_hides_tax_first_and_doubt() -> None:
    """12/3 강서 2026타경4644: HUG 가 잔액 반환청구권 포기 · 말소 조건이면 세금 순위 · 가짜 임차인 신호를 안 냄."""
    from aucs_rules.risk import signals

    f = {
        "tax_before_tenant": "high",
        "tenant_doubt": {"level": "mid", "reasons": ["보증금이 집값의 90%를 넘어요"]},
    }
    ids = {s.rule_id for s in signals(f)}
    assert {"risk.tax_first", "risk.tenant_doubt"} <= ids
    ids = {s.rule_id for s in signals({**f, "lease_reg_released": ["주택도시보증공사 … 포기"]})}
    assert "risk.tax_first" not in ids and "risk.tenant_doubt" not in ids


def test_tenant_power_deposit_over_min_and_unknown() -> None:
    """12/3 부천 2025타경33015: 보증금 7,900만 > 최저가 5,810만 → 높음 · 보증금 모르는 세대는 그렇다고."""
    from aucs_rules.risk import signals

    tp = {"n": 2, "deposit_krw": 79_000_000, "unclaimed": False, "lease_known": True, "unknown_n": 1,
          "min_price_krw": 58_100_000}  # fmt: skip
    s = next(x for x in signals({"tenant_power": tp}) if x.rule_id == "risk.tenant_power")
    assert s.level == "high" and "1명은 보증금 모름" in s.title and "최저가보다 많아" in s.title
    s = next(x for x in signals({"tenant_power": {**tp, "min_price_krw": 90_000_000, "unknown_n": 0}})
             if x.rule_id == "risk.tenant_power")  # fmt: skip
    assert s.level == "mid" and "모름" not in s.title
