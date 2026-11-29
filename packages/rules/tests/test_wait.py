"""기다리면 더 싸질까(WAIT-01) — 실제 유찰 비율·표본 모자랄 때."""

from aucs_rules.wait import fail_odds, round_bucket


def test_court_level_likely() -> None:
    stats = {("B000250", "apt", 0): (45, 50)}
    v = fail_odds(stats, "B000250", "apt", 0).value
    assert v == {"fail": 45, "n": 50, "pct": 90, "of10": 9, "likely": True, "scope": "court"}


def test_small_court_falls_back_to_all_courts() -> None:
    stats = {("B000250", "apt", 1): (5, 10), ("B000210", "apt", 1): (20, 40)}
    v = fail_odds(stats, "B000250", "apt", 1).value
    assert v["scope"] == "all" and v["n"] == 50 and v["pct"] == 50 and v["likely"] is False


def test_too_few_is_unknown() -> None:
    assert fail_odds({("B000250", "apt", 2): (3, 5)}, "B000250", "apt", 2).value is None


def test_round_bucket() -> None:
    assert [round_bucket(x) for x in (None, 0, 2, 7)] == [0, 0, 2, 3]


def test_interest_raises_sold_share() -> None:
    """법원 관심 배수(11/29): 관심 많은 묶음의 팔린 비율 ÷ 회차 전체 팔린 비율을 곱함."""
    from aucs_rules.wait import add_interest, fold_interest, interest_bucket

    assert [interest_bucket(n) for n in (0, 2, 3, 10, 11, 21)] == [0, 1, 2, 3, 4, 5]
    odds = fold_interest(
        [{"fc": 0, "g": 0, "f": 90, "n": 100}, {"fc": 0, "g": 25, "f": 60, "n": 100}]
    )
    assert odds == [(0, 0, 90, 100), (0, 5, 60, 100)]
    stats = add_interest({("B000250", "apt", 0): (45, 50)}, odds)
    base = fail_odds(stats, "B000250", "apt", 0).value
    assert base is not None and base["pct"] == 90 and "interest" not in base
    # 전체 팔림 25% · 21명+ 팔림 40% → 배수 1.6 → 팔림 10% × (1 + 1.6) / 2 = 13% → 유찰 87%
    v = fail_odds(stats, "B000250", "apt", 0, 30).value
    assert v is not None and v["pct"] == 87 and v["interest"] == 30 and v["n"] == 50
    # 관심 묶음 표본이 모자라면 그대로
    assert fail_odds(stats, "B000250", "apt", 0, 4).value["pct"] == 90  # type: ignore[index]
