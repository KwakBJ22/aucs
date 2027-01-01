"""보증기관이 넘겨받은 보증금 — 원래 임차인과 한 사람(11/27 수원 2025타경51173: 3명 · 2억 9,600만 → 2명 · 1억 4,800만)."""

from datetime import date

from aucs_rules.tenants import (
    Tenant,
    merge_guarantor,
    pledger_may_be,
    power_tenants,
    uncovered_tenants,
)


def test_guarantor_merged_into_tenant() -> None:
    rows = [
        {"name_raw": "정은나", "move_in_date": date(2022, 3, 7), "fixed_date": date(2022, 2, 17),
         "claim_date": None, "deposit_krw": 148_000_000, "monthly_rent_krw": None, "has_lease_registration": True},
        {"name_raw": "정형묵", "move_in_date": date(2024, 9, 13), "fixed_date": None,
         "claim_date": None, "deposit_krw": None, "monthly_rent_krw": None, "has_lease_registration": False},
        {"name_raw": "주택도시보증공사(정은나)", "move_in_date": date(2022, 3, 7), "fixed_date": date(2022, 2, 17),
         "claim_date": date(2025, 3, 14), "deposit_krw": 148_000_000, "monthly_rent_krw": None,
         "has_lease_registration": False},
    ]  # fmt: skip
    out = merge_guarantor(rows)
    assert len(out) == 2
    kim = out[0]
    assert kim["claim_date"] == date(2025, 3, 14) and kim["has_lease_registration"]
    ts = [Tenant(move_in_date=r["move_in_date"], claim_date=r["claim_date"], deposit_krw=r["deposit_krw"],
                 has_lease_registration=r["has_lease_registration"]) for r in out]  # fmt: skip
    tp = power_tenants(ts, date(2023, 1, 1))
    assert tp == {
        "n": 1,
        "deposit_krw": 148_000_000,
        "unclaimed": False,
        "lease_known": True,
        "unknown_n": 0,
    }


def test_guarantor_alone_kept() -> None:
    rows = [
        {
            "name_raw": "시보증공사(윤소연)",
            "move_in_date": date(2021, 8, 6),
            "deposit_krw": 270_000_000,
        }
    ]
    assert merge_guarantor(rows) == rows


def test_split_names_both_look_like_guarantor() -> None:
    # 서울동부 2025타경51965: 「유현성한국주택금융」 · 「공사(임차인:유현성)」 — 같은 1.25억 · 같은 전입
    d = date(2022, 12, 16)
    rows = [
        {"name_raw": "유현성한국주택금융", "move_in_date": d, "claim_date": None, "deposit_krw": 125_000_000,
         "has_lease_registration": True},
        {"name_raw": "공사(임차인:유현성)", "move_in_date": d, "claim_date": date(2025, 8, 22),
         "deposit_krw": 125_000_000, "has_lease_registration": False},
    ]  # fmt: skip
    out = merge_guarantor(rows)
    assert (
        len(out) == 1
        and out[0]["claim_date"] == date(2025, 8, 22)
        and out[0]["has_lease_registration"]
    )


def test_different_people_same_deposit_not_merged() -> None:
    d = date(2022, 1, 1)
    rows = [{"name_raw": "김가", "move_in_date": d, "deposit_krw": 10_000_000},
            {"name_raw": "이나", "move_in_date": d, "deposit_krw": 10_000_000}]  # fmt: skip
    assert len(merge_guarantor(rows)) == 2


def test_unknown_deposit_not_unclaimed() -> None:
    ts = [Tenant(move_in_date=date(2022, 3, 7), claim_date=date(2025, 3, 14), deposit_krw=148_000_000),
          Tenant(move_in_date=date(2022, 9, 13))]  # fmt: skip
    tp = power_tenants(ts, date(2023, 1, 1))
    assert tp and tp["n"] == 2 and tp["deposit_krw"] == 148_000_000 and tp["unclaimed"] is False


def test_lh_jeonse_rental_one_tenancy() -> None:
    # 2024타경144128(11/30): LH 전세임대 — 입주자 줄과 한국토지주택공사 줄(배당요구는 LH 쪽)이 같은 1.26억
    d = date(2023, 3, 30)
    rows = [
        {"name_raw": "김기정", "move_in_date": d, "claim_date": None, "deposit_krw": 126_000_000},
        {
            "name_raw": "한국토지주택공사",
            "move_in_date": d,
            "claim_date": date(2025, 2, 17),
            "deposit_krw": 126_000_000,
        },
    ]
    out = merge_guarantor(rows)
    assert (
        len(out) == 1
        and out[0]["name_raw"] == "김기정"
        and out[0]["claim_date"] == date(2025, 2, 17)
    )


def test_guarantor_part_of_deposit_and_bank() -> None:
    # 수원 2026타경50376: 임차인 2.7억 · 한국주택금융공사 2.5억(전입 · 확정 같음) → 한 사람 2.7억
    d, f = date(2021, 3, 16), date(2021, 2, 25)
    rows = [
        {"name_raw": "박용운", "move_in_date": d, "fixed_date": f, "claim_date": None, "deposit_krw": 270_000_000},
        {"name_raw": "한국주택금융공사", "move_in_date": d, "fixed_date": f, "claim_date": date(2026, 2, 20),
         "deposit_krw": 250_000_000},
    ]  # fmt: skip
    out = merge_guarantor(rows)
    assert (
        len(out) == 1
        and out[0]["deposit_krw"] == 270_000_000
        and out[0]["claim_date"] == date(2026, 2, 20)
    )
    # 수원 2025타경51419: 전세대출 은행이 넘겨받은 같은 2.1억
    rows = [
        {"name_raw": "김형원", "move_in_date": d, "deposit_krw": 210_000_000},
        {
            "name_raw": "주식회사우리은행",
            "move_in_date": d,
            "deposit_krw": 210_000_000,
            "claim_date": date(2025, 3, 11),
        },
    ]
    assert len(merge_guarantor(rows)) == 1
    # 확정일자가 다르면 다른 임대차(묶지 않음)
    rows = [
        {"name_raw": "박용운", "move_in_date": d, "fixed_date": f, "deposit_krw": 270_000_000},
        {
            "name_raw": "한국주택금융공사",
            "move_in_date": d,
            "fixed_date": date(2023, 1, 1),
            "deposit_krw": 250_000_000,
        },
    ]
    assert len(merge_guarantor(rows)) == 2


def test_uncovered_tenants_after_pledge() -> None:
    # 1/1 광주 2025타경53703: 확약한 임차권자 말고 먼저 전입한 세대가 남음
    text = "주택도시보증공사(양도전:임차인 유미진) … 대항력을 포기 … 확약서"
    you = {"name_raw": "유미진", "has_lease_registration": True}
    lee = {"name_raw": "이원두"}
    assert uncovered_tenants([you, lee], text) == [lee]
    assert uncovered_tenants([you], text) == []  # 확약 1명뿐
    assert uncovered_tenants([{"name_raw": "유미진"}, lee], text) == [lee]  # 이름만으로
    assert uncovered_tenants(merge_guarantor([
        {"name_raw": "유미진", "deposit_krw": 1}, {"name_raw": "주택도시보증공사", "deposit_krw": 1},
    ]), "") == []  # 보증기관 · 원래 임차인 두 줄  # fmt: skip
    assert uncovered_tenants([lee], text) is None  # 덮는 줄을 못 찾음
    # 수원 2026타경100088: 이름이 빈 같은 임대차 두 줄(임차권등기 줄 · 배당요구 줄)
    d = date(2022, 3, 4)
    two = [{"move_in_date": d, "deposit_krw": 160, "has_lease_registration": True},
           {"move_in_date": d, "deposit_krw": 160}]  # fmt: skip
    assert uncovered_tenants(two, "") == []
    # 1/2: 이름은 확약을 말하는 문장 안에서만 · 다른 이름이거나 보증금 · 확정일자를 모르면 확약한 사람으로 안 봄
    other = text + "\n - 가압류채권자인 이원두가 임차권자 지위를 겸유하고 있음"
    assert uncovered_tenants([you, lee], other) == [lee]
    said = "주택도시보증공사(양도전:임차인 우언제)로부터 말소에 동의한다는 확약서가 제출됨"
    assert not pledger_may_be({"name_raw": "김동석", "deposit_krw": 1}, said)
    assert pledger_may_be({"name_raw": "우언제", "deposit_krw": 1}, said)
    assert not pledger_may_be({"name_raw": "우언제"}, said)
    assert pledger_may_be(
        {"name_raw": "김율희", "deposit_krw": 1}, "신청채권자로부터 대항력을 포기한다는 확약서"
    )
