"""입찰보증금 비율(11/29 끝난 물건 거꾸로 채점 — 비고에 20%만 있고 「재매각」 글자가 없으면 10%로 셈)."""

from aucs_rules.bid_deposit import bid_deposit, deposit_krw, deposit_pct_of, unpaid_in
from aucs_rules.risk import signals


def test_pct_from_court_text() -> None:
    assert deposit_pct_of("특별매각조건으로 매수신청보증금은 최저매각가격의 20%임.") == 20
    assert (
        deposit_pct_of("1. 특별매각조건으로 매수보증금은 최저매각가격의 10분의 2를 납부하여야 함.")
        == 20
    )
    assert deposit_pct_of("특별매각조건 매수신청보증금 최저매각가격의 30%") == 30
    assert deposit_pct_of("임차인 보증금 20% 인상") is None  # 매수(입찰)보증금 아님
    assert deposit_pct_of("매수신청보증금은 최저매각가격의 10%") is None
    assert deposit_pct_of(None) is None


def test_unpaid_is_resale() -> None:
    lst = [
        {"auctnDxdyKndCd": "01", "auctnDxdyRsltCd": "001"},
        {"auctnDxdyKndCd": "03", "auctnDxdyRsltCd": "010"},
    ]
    assert unpaid_in(lst) and not unpaid_in(lst[:1]) and not unpaid_in(None)
    assert bid_deposit("", unpaid=True) == {
        "pct": 20,
        "resale": True,
        "unpaid": True,
        "stated": False,
    }
    assert bid_deposit("특별매각조건 매수신청보증금 최저매각가격의 30%", unpaid=True)["pct"] == 30
    assert bid_deposit(None) == {"pct": 10, "resale": False, "unpaid": False, "stated": False}
    assert deposit_krw(123_456_789, 20) == 24_691_358 and deposit_krw(None, 20) is None


def test_signal_titles() -> None:
    def titles(bd: dict, **f: object) -> list[str]:
        return [s.title for s in signals({"bid_deposit": bd, **f}) if s.rule_id == "risk.resale"]

    t = titles(bid_deposit("특별매각조건 매수신청보증금 최저매각가격의 20%"))
    assert t == ["특별매각조건 — 입찰보증금이 최저가의 20%예요 · 10%만 가져가면 무효"]
    t = titles(bid_deposit("매수신청보증금은 최저매각가격의 20%", unpaid=True))
    assert t[0].startswith("재매각(앞 낙찰자가 대금을 안 냈어요) — 입찰보증금이 최저가의 20%")
    assert "매각공고로 비율 확인" in titles(bid_deposit("", unpaid=True))[0]
    assert titles(bid_deposit("")) == []
