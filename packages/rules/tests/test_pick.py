"""추천 점수(PICK-01) — 걸러내기·목적별 비중·이유 한 줄."""

from aucs_rules.pick import PickInput, diversify, pick_score


def _x(**kw: object) -> PickInput:
    base: dict[str, object] = dict(
        usage="아파트", appraisal_krw=500_000_000, min_price_krw=350_000_000, failed_count=1,
        area_m2=84.0, is_share=False, is_special=False, d_day=20,
        analysis={"market": {"price_krw": 520_000_000, "level": 1, "n": 5}, "sale_rate": {"p50": 80},
                  "court_cell": {"p50": 85, "n": 40}, "signals": [], "tenant_count": 0},
    )  # fmt: skip
    base.update(kw)
    return PickInput(**base)  # type: ignore[arg-type]


def test_cheap_safe_apartment_scores_high_with_reasons() -> None:
    v = pick_score(_x(), "live").value
    assert v["excluded"] is None
    assert v["score"] >= 70
    assert v["reasons"][0].startswith("시세보다 1억 2천만 원")  # 예상 낙찰가 4억 vs 시세 5.2억
    assert "위험 신호 없음" in v["reasons"]


def test_guest_has_no_purpose_part() -> None:
    v = pick_score(_x(), None).value
    assert "fit" not in v["parts"] and "yield" not in v["parts"]


def test_purpose_changes_order() -> None:
    officetel = _x(
        usage="오피스텔", area_m2=25.0, rent={"monthly_krw": 2_000_000, "deposit_krw": 10_000_000}
    )
    apt = _x()
    assert pick_score(officetel, "rent").value["score"] > pick_score(apt, "rent").value["score"]
    assert pick_score(apt, "live").value["score"] > pick_score(officetel, "live").value["score"]
    assert pick_score(officetel, "rent").value["reasons"][0].startswith("월세 수익률")


def test_fatal_signal_is_excluded() -> None:
    v = pick_score(_x(analysis={"signals": [{"level": "fatal", "status": "추정"}]})).value
    assert v["excluded"] == "치명 신호" and v["score"] == 0


def test_share_only_for_invest() -> None:
    assert pick_score(_x(is_share=True)).value["excluded"] == "지분·특수매각"
    assert pick_score(_x(is_share=True), "resell").value["excluded"] is None


def test_diversify() -> None:
    rows = [{"place": "강남구", "building": "A"}, {"place": "강남구", "building": "A"},
            {"place": "강남구", "building": "B"}, {"place": "강남구", "building": "C"},
            {"place": "서초구", "building": "D"}]  # fmt: skip
    assert [r["building"] for r in diversify(rows, 5)] == ["A", "B", "D"]


def test_overvalued_without_market_not_picked() -> None:
    """11/9 수원 2024타경101239: 시세 없이 9번 유찰(감정가의 4%) — 「아주 싸다」가 아니라 감정가가 부풀려진 것."""
    no_mkt = {"sale_rate": {"p50": 60}, "signals": [], "tenant_count": 0}
    heavy = _x(usage="오피스텔", appraisal_krw=116_000_000, min_price_krw=4_681_000,
               failed_count=9, analysis=no_mkt)  # fmt: skip
    assert pick_score(heavy).value["excluded"] == "많이 유찰"
    low = _x(min_price_krw=120_000_000, failed_count=3, analysis=no_mkt)  # 감정가의 24%
    assert pick_score(low).value["excluded"] == "많이 유찰"
    one = pick_score(_x(failed_count=1, analysis=no_mkt)).value
    three = pick_score(_x(failed_count=3, min_price_krw=256_000_000, analysis=no_mkt)).value
    assert one["excluded"] is None and three["excluded"] is None
    assert three["parts"]["value"] < one["parts"]["value"]  # 유찰이 많으면 「싸다」 점수를 깎음
    # 11/26 서울남부 2024타경118082(18회 유찰 · 감정가의 2%): 시세가 있어도 뺌
    assert pick_score(_x(failed_count=9, min_price_krw=50_000_000)).value["excluded"] == "많이 유찰"


def test_assumed_debt_not_picked_and_unknown_not_safe() -> None:
    """11/9 강남 논현동: 선순위 임차권 인수 물건이 「시세보다 2억 싸게」로 추천 1위였음."""
    t1 = {"ftype": "T1", "level": "high", "status": "추정", "title": "선순위 임차권 인수"}
    a = {
        "market": {"price_krw": 520_000_000, "level": 1, "n": 5},
        "sale_rate": {"p50": 80},
        "signals": [t1],
    }
    assert pick_score(_x(analysis=a)).value["excluded"] == "떠안는 돈 있음"
    unk = {"level": "info", "status": "모름", "title": "임차인 자료 미확인"}
    b = {
        "market": {"price_krw": 520_000_000, "level": 1, "n": 5},
        "sale_rate": {"p50": 80},
        "signals": [unk],
    }
    assert "위험 신호 없음" not in pick_score(_x(analysis=b)).value["reasons"]


def test_diversify_one_per_case() -> None:
    rows = [
        {"item_id": f"B1-2025타경1839-{n}", "court": "수원", "case_no": "2025타경1839",
         "place": f"구{n}", "building": None}
        for n in (1, 2)
    ] + [{"item_id": "B1-2025타경1-1", "court": "수원", "case_no": "2025타경1", "place": "구9",
          "building": None}]  # fmt: skip
    got = diversify(rows, 5)
    assert [r["item_id"] for r in got] == ["B1-2025타경1839-1", "B1-2025타경1-1"]
    assert diversify(rows, 5, skip_cases={"수원|2025타경1839"})[0]["item_id"] == "B1-2025타경1-1"


def test_absurd_rent_yield_is_ignored() -> None:
    """많이 유찰돼 최저가가 아주 낮은 물건의 「수익률 수백 %」는 이유 · 점수에 넣지 않음(11/14)."""
    ok = pick_score(_x(rent={"monthly_krw": 2_000_000, "deposit_krw": 20_000_000}), "rent").value
    assert ok["reasons"][0].startswith("월세 수익률 약 6.3%")  # 2400만 ÷ (4억 − 2천만)
    cheap = _x(appraisal_krw=93_000_000, min_price_krw=5_361_000, failed_count=8,
               analysis={"signals": [], "market": {"price_krw": 90_000_000}},
               rent={"monthly_krw": 500_000, "deposit_krw": 0})  # fmt: skip
    v = pick_score(cheap, "rent").value
    assert not any("수익률" in r for r in v["reasons"])
    assert (
        v["parts"]["yield"] == pick_score(_x(), "rent").value["parts"]["yield"]
    )  # 모를 때와 같은 점수


def test_market_trust_and_possession_11_29() -> None:
    """11/29 대표님: 근거가 약한 시세는 「싸다」를 덜 믿고 이유로 안 냄 · 폐문부재는 임차인 있는 물건처럼 조금 깎음."""
    from aucs_rules.pick import market_trust

    assert market_trust({"price_krw": 1, "level": 1, "n": 3}) == 1.0
    assert market_trust({"price_krw": 1, "level": 1, "n": 5, "other_kind": "apt"}) == 0.6
    assert market_trust({"price_krw": 1, "level": 2, "n": 2}) == 0.6
    assert market_trust({"price_krw": 1, "level": 2, "n": 1}) == 0.5
    assert market_trust(None) == 0.0
    weak = {
        "market": {"price_krw": 520_000_000, "level": 2, "n": 2},
        "sale_rate": {"p50": 80},
        "signals": [],
    }
    strong = {**weak, "market": {"price_krw": 520_000_000, "level": 1, "n": 5}}
    w, s = pick_score(_x(analysis=weak)).value, pick_score(_x(analysis=strong)).value
    assert s["score"] > w["score"]
    assert not any(r.startswith("시세보다") for r in w["reasons"])
    pu = pick_score(_x(analysis={**strong, "possession_unknown": True})).value
    assert pu["score"] < s["score"]


def test_diversify_court_kind_11_29() -> None:
    rows = [{"court": "인천", "case_no": f"c{i}", "place": f"구{i}", "building": f"b{i}", "usage": "다세대"}
            for i in range(6)] + [{"court": "수원", "case_no": "s1", "place": "x", "building": "y", "usage": "아파트"}]  # fmt: skip
    got = diversify(rows, 8)
    assert sum(r["court"] == "인천" for r in got) == 3 and got[-1]["court"] == "수원"


def test_complex_key_same_complex_once_11_29() -> None:
    """11/29: 연천 백의리아느칸빌 204호 · 104호가 다른 단지로 셈돼 메인에 두 번 나왔음."""
    from aucs_rules.pick import complex_key

    assert complex_key("백의리아느칸빌아파트 104동 2층 204호") == complex_key(
        "백의리아느칸빌아파트 104동 1층 104호"
    )
    assert complex_key("송학레미안2차 다동 4층 403호") == "송학레미안2차"
    assert complex_key("제5층 제503호") == "" and complex_key("3층201호") == ""
    rows = [{"court": "의정부", "case_no": "a", "place": "연천군", "building": "백의리아느칸빌아파트 104동 2층 204호"},
            {"court": "의정부", "case_no": "b", "place": "연천군", "building": "백의리아느칸빌아파트 104동 1층 104호"}]  # fmt: skip
    assert len(diversify(rows, 8)) == 1


def test_prior_tenant_unknown_deposit_not_picked_11_29() -> None:
    """11/29 동작 2025타경104108: 먼저 전입한 세대(보증금 모름)가 있는데 「시세보다 5억 3천만 원 낮게」로 추천됐음."""
    base = {"market": {"price_krw": 520_000_000, "level": 1, "n": 5}, "sale_rate": {"p50": 80}}
    unk = {"ftype": "T1", "level": "mid", "status": "확인 필요", "rule_id": "risk.tenant_power",
           "title": "말소기준보다 먼저 전입한 세대 1곳 — 임차인인지 · 보증금이 있는지 매각물건명세서 · 전입세대로 확인"}  # fmt: skip
    assert (
        pick_score(_x(analysis={**base, "signals": [unk]})).value["excluded"]
        == "먼저 전입 세대 보증금 모름"
    )
    known = {**unk, "title": "말소기준보다 먼저 전입한 임차인 1명 · 보증금 5,000만 원 — 배당에서 다 못 받은 보증금은 떠안아요 · 매각물건명세서 확인"}  # fmt: skip
    assert pick_score(_x(analysis={**base, "signals": [known]})).value["excluded"] is None


def test_new_1_2_signals_block_safe_reason() -> None:
    # 1/2: 새 mid 이상 신호가 있으면 「위험 신호 없음」이 안 나옴
    from aucs_rules.risk import signals

    for fact in (
        {"share_part": "mid"}, {"share_unsure": True}, {"redev_note": "high"},
        {"fraud_first": True}, {"no_relocation": True},
    ):  # fmt: skip
        sig = [{"rule_id": s.rule_id, "level": s.level, "status": str(s.status), "title": s.title} for s in signals(fact)]
        assert sig and sig[0]["level"] in ("mid", "high"), fact
        a = {"market": {"price_krw": 520_000_000, "level": 1, "n": 5}, "sale_rate": {"p50": 80},
             "signals": sig, "tenant_count": 0}  # fmt: skip
        assert "위험 신호 없음" not in pick_score(_x(analysis=a), "live").value["reasons"], fact


def test_comp_needs_five_samples_1_2() -> None:
    def comp(cell: dict[str, object]) -> float:
        a = {**_x().analysis, "court_cell": cell}
        return float(pick_score(_x(analysis=a), "live").value["parts"]["comp"])

    none = comp({})
    assert comp({"p50": 70, "n": 4}) == none
    assert comp({"p50": 70, "n": 5}) > none
