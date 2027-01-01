"""시세 기준 예상 낙찰 ① · ② · ③ (12/3 대표님)."""

from datetime import date, timedelta

from aucs_rules.market_rate import MarketSale, bucket, market_view, rates_from_view

D = date(2026, 12, 3)


def _sales(kind: str, n: int, ratio_min: float, ratio_win: float) -> list[MarketSale]:
    return [MarketSale(D - timedelta(days=10 + i), kind, int(1e8 * ratio_min), 100_000_000,
                       int(1e8 * (ratio_win + i * 0.002))) for i in range(n)]  # fmt: skip


def test_bucket_edges() -> None:
    assert [bucket(x) for x in (0.4, 0.5, 0.7, 0.8, 0.96)] == [0, 1, 2, 3, 4]


def test_tier1_same_building_with_guide() -> None:
    sales = _sales("apt", 12, 0.7, 0.85)
    v = market_view(appraisal_krw=110_000_000, min_price_krw=70_000_000,
                    market={"price_krw": 100_000_000, "level": 1, "n": 4}, near=None, kind="apt",
                    sales=sales, as_of=D)  # fmt: skip
    assert v["tier"] == 1 and v["appraisal_gap_pct"] == 10 and v["min_pct"] == 70
    assert v["guide"]["n"] == 12 and v["guide"]["bucket"] == "65~80%"
    r = rates_from_view(v, 110_000_000)
    assert r and r["scope"] == "market" and 75 < r["p50"] < 80  # 시세 86% ÷ 감정가 1.1


def test_tier2_when_few_or_weak() -> None:
    few = _sales("apt", 5, 0.7, 0.85)
    v = market_view(appraisal_krw=100_000_000, min_price_krw=70_000_000,
                    market={"price_krw": 100_000_000, "level": 1}, near=None, kind="apt", sales=few, as_of=D)  # fmt: skip
    assert v["tier"] == 2 and "guide" not in v and rates_from_view(v, 100_000_000) is None
    v = market_view(appraisal_krw=105_000_000, min_price_krw=70_000_000, market=None,
                    near={"p50_krw": 100_000_000}, kind="apt", sales=_sales("apt", 12, 0.7, 0.85), as_of=D)  # fmt: skip
    assert (
        v["tier"] == 2 and v["basis"] == "near" and "appraisal_gap_pct" not in v and v.get("guide")
    )


def test_tier3_no_market_or_share() -> None:
    assert market_view(
        appraisal_krw=1, min_price_krw=1, market=None, near=None, kind=None, sales=[], as_of=D
    ) == {"tier": 3}
    v = market_view(appraisal_krw=1, min_price_krw=1, market={"price_krw": 5, "level": 1}, near=None,
                    kind="apt", sales=[], as_of=D, is_share=True)  # fmt: skip
    assert v == {"tier": 3}
