"""주택 보유세 어림 (TAX-02)."""

from aucs_rules.holding_tax import (
    _progressive,
    comprehensive_tax_home,
    official_price,
    property_tax_home,
)

P = {"ratio": 60, "ratio_one_home": [[300000000, 43], [600000000, 44], [None, 45]],
     "rates": [[60000000, 0.1], [150000000, 0.15], [300000000, 0.25], [None, 0.4]],
     "rates_one_home": [[60000000, 0.05], [150000000, 0.1], [300000000, 0.2], [None, 0.35]],
     "one_home_rate_max_krw": 900000000, "urban_rate": 0.14, "edu_rate_of_tax": 20}  # fmt: skip
C = {"deduct_krw": 900000000, "deduct_one_home_krw": 1200000000, "ratio": 60,
     "rates": [[300000000, 0.5], [600000000, 0.7], [1200000000, 1.0], [2500000000, 1.3],
               [5000000000, 1.5], [9400000000, 2.0], [None, 2.7]],
     "rates_three_plus": [[300000000, 0.5], [600000000, 0.7], [1200000000, 1.0], [2500000000, 2.0],
                          [5000000000, 3.0], [9400000000, 4.0], [None, 5.0]],
     "farm_rate_of_tax": 20}  # fmt: skip


def test_progressive_matches_published_steps() -> None:
    # 일반 주택: 과세표준 3억 → 57만 원(법정 누진 공제 표와 같음)
    assert round(_progressive(300_000_000, P["rates"])) == 570_000
    # 1세대1주택 특례: 3억 → 42만 원
    assert round(_progressive(300_000_000, P["rates_one_home"])) == 420_000


def test_property_tax_one_home_vs_general() -> None:
    one = property_tax_home(500_000_000, True, P).value
    gen = property_tax_home(500_000_000, False, P).value
    assert one["ratio_pct"] == 44 and one["special_rate"] is True
    assert gen["ratio_pct"] == 60 and gen["special_rate"] is False
    assert one["total_krw"] < gen["total_krw"]


def test_comprehensive_only_over_deduct() -> None:
    assert comprehensive_tax_home(1_100_000_000, True, 1, C, None).value["total_krw"] == 0
    prop = property_tax_home(2_000_000_000, False, P).value
    r = comprehensive_tax_home(2_000_000_000, False, 2, C, prop).value
    assert r["base_krw"] == 660_000_000 and r["total_krw"] > 0


def test_official_price_reads_vworld() -> None:
    apt = {"items": [{"pblntfPc": "261000000", "stdrYear": "2026"}]}
    land = {"items": [{"pblntfPclnd": "8758000", "stdrYear": "2026"}]}
    assert official_price("apt", apt) == {"krw": 261000000, "year": 2026}
    assert official_price("land", land) == {"krw": 8758000, "year": 2026}
    assert official_price("apt", {"items": []}) is None


def test_official_price_drops_other_unit() -> None:
    """다른 동·상가동 같은 호수(면적 다름), 집 전체 값이 붙은 지분 물건은 쓰지 않음."""
    p = {"items": [{"pblntfPc": "148000000", "prvuseAr": "84.92", "stdrYear": "2026"}]}
    assert official_price("apt", p, area_m2=21.42) is None
    assert official_price("apt", p, area_m2=84.0, appraisal_krw=250000000) == {
        "krw": 148000000,
        "year": 2026,
    }
    h = {"items": [{"housePc": "300000000", "stdrYear": "2026"}]}
    assert official_price("house", h, appraisal_krw=140000000) is None  # 2.1배
    assert official_price("house", h, appraisal_krw=500000000) is not None


def test_official_price_drops_other_dong() -> None:
    p = {"items": [{"pblntfPc": "173000000", "prvuseAr": "53.02", "dongNm": "주건축물제2동"}]}
    assert (
        official_price("apt", p, 51.73, 314000000, "대화동 1474-2 주건축물제1동 3층301호") is None
    )
    assert (
        official_price("apt", p, 51.73, 314000000, "대화동 1474-2 주건축물제2동 3층301호")
        is not None
    )
    assert official_price("apt", p, 51.73, 314000000, "대화동 1474-2 3층301호") is not None


def test_official_years_home_first_then_land():
    from aucs_rules.holding_tax import official_years

    def apt(y, v):
        return {
            "kind": "apt",
            "std_year": y,
            "payload": {
                "year": y,
                "items": [
                    {"pblntfPc": str(v), "prvuseAr": "59.9", "dongNm": "", "stdrYear": str(y)}
                ],
            },
        }

    def land(y, v):
        return {
            "kind": "land",
            "std_year": y,
            "payload": {"year": y, "items": [{"pblntfPclnd": str(v)}]},
        }

    got = official_years(
        [apt(2021, 200_000_000), apt(2026, 250_000_000), land(2026, 5_000_000)], 59.9, 300_000_000
    )
    assert got == {
        "kind": "home",
        "years": [{"year": 2021, "krw": 200_000_000}, {"year": 2026, "krw": 250_000_000}],
        "change_pct": 25,
    }
    # 면적이 다른 해(다른 집 줄)는 빠지고, 집값이 한 해뿐이면 땅값으로
    bad = apt(2021, 200_000_000)
    bad["payload"]["items"][0]["prvuseAr"] = "84.9"
    got = official_years(
        [bad, apt(2026, 250_000_000), land(2025, 4_000_000), land(2026, 5_000_000)], 59.9
    )
    assert got["kind"] == "land" and got["change_pct"] == 25
    assert official_years([apt(2026, 250_000_000)], 59.9) is None
