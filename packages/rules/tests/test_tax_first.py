"""세금이 대항력 임차인보다 먼저일 수 있는가 (11/11 강사판 반영)."""

from datetime import date

from aucs_rules.risk import signals
from aucs_rules.tenants import Tenant, base_date_of, base_dates_of, tax_before_tenant

BASE = date(2022, 5, 4)  # 말소기준 근저당
T = Tenant(move_in_date=date(2021, 3, 2), fixed_date=date(2021, 3, 2), deposit_krw=200_000_000)


def test_base_date_of() -> None:
    assert base_date_of("2022.05.04. 근저당권") == BASE
    assert base_date_of("2023.6.2. 가압류") == date(2023, 6, 2)
    assert base_date_of("없음") is None


def test_tax_within_six_months_is_high() -> None:
    r = tax_before_tenant([T], BASE, [date(2021, 7, 1)])
    assert r.value == "high"


def test_tax_long_after_is_still_mid_not_safe() -> None:
    # 압류·교부청구가 몇 년 뒤라도 법정기일은 앞설 수 있음 → 「안전」이 아니라 「주의」
    assert tax_before_tenant([T], BASE, [date(2025, 9, 1)]).value == "mid"


def test_no_power_or_no_fixed_date_or_no_tax() -> None:
    late = Tenant(move_in_date=date(2023, 1, 1), fixed_date=date(2023, 1, 1), deposit_krw=1)
    assert tax_before_tenant([late], BASE, [date(2023, 2, 1)]).value is None  # 대항력 없음
    nofix = Tenant(move_in_date=date(2021, 3, 2), deposit_krw=1)
    assert tax_before_tenant([nofix], BASE, [date(2021, 4, 1)]).value is None  # 확정일자 없음
    assert tax_before_tenant([T], BASE, []).value is None  # 세금 교부청구 없음


def test_signal_level_follows_rule() -> None:
    s = [x for x in signals({"tax_before_tenant": "mid"}) if x.rule_id == "risk.tax_first"]
    assert s and s[0].level == "mid"


def test_base_date_other_forms() -> None:
    for text, want in [
        ("2021년8월13일 근저당권", date(2021, 8, 13)),
        ("2023 5. 19. 압류", date(2023, 5, 19)),
        ("2019. 8 6. 근저당권", date(2019, 8, 6)),
        ("2024.12..04. 가압류", date(2024, 12, 4)),
        ("22.04.12. 압류", date(2022, 4, 12)),
        ("25.06.04. 경매개시결정", date(2025, 6, 4)),
        ("01. 12. 5. 근저당권", date(2001, 12, 5)),
        ("목록1. 22.4.28. 근저당권", date(2022, 4, 28)),
        ("2025.6.4.경매개시결정", date(2025, 6, 4)),
    ]:
        assert base_date_of(text) == want, text
    # 오타라 날짜를 정할 수 없는 것은 읽지 않음
    for text in ("2025.117.27. 압류", "20241.25. 압류", "20239.27. 근저당"):
        assert base_date_of(text) is None, text
    # 목록 번호는 날짜가 아님
    assert base_date_of("1.2011.4.26.근저당권") == date(2011, 4, 26)
    assert base_dates_of("목록 10. 11. 12. 2015. 7. 9. 근저당권") == [date(2015, 7, 9)]
