from datetime import date, datetime

from aucs_api.services.item_detail import build_detail
from aucs_api.services.item_text import verdict
from aucs_rules.fmt import won
from test_items import TODAY, row


def full(**kw):
    kw.setdefault("computed_at", datetime(2026, 10, 17, 15, 30))
    kw.setdefault("sale_rate", {"p25": 78.0, "p50": 84.0, "p75": 90.0, "n": 40})
    return row(note_masked=None, sale_place="입찰법정", dept_name="경매5계", claim_deadline=date(2025, 12, 1),
               case_id="B000250-2025타경55580", **kw)  # fmt: skip


def test_detail_five_questions():
    d = build_detail(full(), [{"sale_date": date(2026, 9, 1), "min_price_krw": 1_015_000_000, "result": "failed"}],
                     [], [], {"pct": 30, "verified": False}, TODAY)  # fmt: skip
    assert [q["key"] for q in d["questions"]] == ["buy", "hold", "worth", "cost", "check"]
    assert d["next_round"] == {
        "min_price_krw": 497_350_000,
        "reduction_pct": 30,
        "verified": False,
        "fail_odds": None,  # 유찰 비율은 detail() 에서 채움(11/7)
    }
    assert d["questions"][2]["body"]["range_krw"] == [791_700_000, 913_500_000]
    assert d["rounds"][0]["result"] == "유찰" and d["tags"][0] == {
        "key": "status_report",
        "label": "현황조사",
        "ok": False,
    }


def test_verdict_order():
    fatal = {"level": "fatal", "status": "추정", "title": "지분 매각"}
    unk = {"level": "info", "status": "모름", "title": "임차인 미확인"}
    assert verdict([unk, fatal]).startswith("지분 매각")
    assert verdict([unk]) == "큰 문제 신호는 없어요. 확인할 것 1가지만 보면 돼요"
    assert verdict([]) == "큰 문제 신호는 없어요"


def test_won():
    assert won(497_350_000) == "4억 9,735만" and won(71_050_000) == "7,105만"


def test_worth_court_shift_and_schedule():
    d = build_detail(full(court_cell={"p50": 92.0, "diff": 8.0, "use_as_base": True, "n": 120},
                          local_peers=None, new_item=False),
                     [], [], [], None, TODAY, [])  # fmt: skip
    w = d["questions"][2]
    assert w["answer"] == "비슷한 물건은 감정가의 86~98%에 낙찰됐어요"
    assert w["body"]["notes"] == ["이 법원은 같은 조건에서 8%p 높게 팔려요"]
    assert d["questions"][3]["body"]["schedule_line"].startswith("낙찰되면 잔금")
    assert {x["key"] for x in d["schedule"]["rows"] if x["deadline"]} >= {"tax", "order_deadline"}


def test_worth_new_item():
    d = build_detail(
        full(new_item=True, failed_count=0, min_price_krw=1_015_000_000),
        [],
        [],
        [],
        None,
        TODAY,
        [],
    )
    assert d["questions"][2]["answer"] == "처음 나온 물건이라 보통 감정가보다 비싸게 팔려요"


def test_worth_restarted():
    d = build_detail(
        full(new_item=True, failed_count=12, min_price_krw=1_015_000_000),
        [],
        [],
        [],
        None,
        TODAY,
        [],
    )
    w = d["questions"][2]
    assert w["answer"] == "감정가부터 다시 시작한 물건이라 처음 나온 물건처럼 보면 돼요"
    assert w["body"]["notes"][0].startswith("법원 유찰 12회 — 매각조건이 바뀌어")


def test_worth_restarted_then_failed():
    """다시 시작한 뒤 한 번 더 유찰(11/24 서울동부 2024타경57221) — 지금 값이 몇 번 내린 것인지 밝힘."""
    d = build_detail(
        full(failed_count=12, price_round=1, appraisal_krw=379_000_000, min_price_krw=303_200_000),
        [], [], [], None, TODAY, [],
    )  # fmt: skip
    notes = d["questions"][2]["body"]["notes"]
    assert any("그 뒤 1번 내린 값" in n for n in notes), notes


def test_worth_checks_from_100_sample():
    # 시세가 감정가보다 낮은 신건 → 「비싸게 팔려요」라고 하지 않음
    m = {"price_krw": 850_000_000, "level": 1, "n": 3, "recent": []}
    d = build_detail(
        full(new_item=True, min_price_krw=1_015_000_000, market=m), [], [], [], None, TODAY, []
    )
    assert (
        d["questions"][2]["answer"] == "처음 나온 물건이지만 시세(8억 5,000만)가 감정가보다 낮아요"
    )
    # 유찰 수가 0으로 와도 최저가가 70%면 신건으로 보지 않음
    d = build_detail(full(new_item=True), [], [], [], None, TODAY, [])
    assert not d["questions"][2]["answer"].startswith("처음 나온")
    # 감정가가 시세의 절반 아래 → 시세 비교 빼고 이유 한 줄 (이유 모르면 체크리스트에도)
    m2 = {"price_krw": 2_100_000_000, "level": 1, "n": 3, "recent": []}
    d2 = build_detail(full(market=m2, new_item=False), [], [], [], None, TODAY, [])
    w = d2["questions"][2]
    assert w["answer"].startswith("비슷한 물건은 감정가의")
    assert w["body"]["notes"] == [
        "감정가가 같은 단지 거래(21억)와 크게 달라요 · 다른 평형 거래일 수도 있어요"
    ]
    assert any(x["key"] == "appraisal_gap" for x in d2["questions"][4]["body"]["checklist"])
    # 지분 매각이면 그 이유로, 체크리스트에는 안 올림
    sh = [{"rule_id": "risk.share", "level": "fatal", "status": "추정", "title": "지분 매각"}]
    d3 = build_detail(
        full(market=m2, new_item=False, is_share=True, signals=sh), [], [], [], None, TODAY, []
    )
    assert d3["questions"][2]["body"]["notes"][0].startswith("지분만 파는 물건이라")
    assert not any(x["key"] == "appraisal_gap" for x in d3["questions"][4]["body"]["checklist"])
    # 명세서에 위반건축 → 그 이유로, 명세서는 받은 것으로
    spec = {"written": "2026-09-18", "base": None, "keep": None, "superficies": None,
            "remark": "위반건축물 등재", "item_remark": None}  # fmt: skip
    d5 = build_detail(full(market=m2, new_item=False), [], [], [], None, TODAY, [], {}, spec)
    assert d5["questions"][2]["body"]["notes"][0].startswith("명세서에 「위반건축」 내용이 있어요")
    sp = next(x for x in d5["questions"][4]["body"]["checklist"] if x["key"] == "spec_sheet")
    assert sp["state"] == "확인 완료"
    # 신건인데 감정가가 시세의 1.6배 넘음 → 「비싸게 팔려요」 아님
    m3 = {"price_krw": 500_000_000, "level": 1, "n": 3, "recent": []}
    d4 = build_detail(
        full(market=m3, new_item=True, min_price_krw=1_015_000_000), [], [], [], None, TODAY, []
    )
    assert d4["questions"][2]["answer"].startswith(
        "처음 나온 물건이에요 · 감정가가 시세와 크게 달라"
    )
    # 법원 보정이 p50에도 들어감
    d = build_detail(full(court_cell={"p50": 92.0, "diff": 8.0, "use_as_base": True, "n": 120}, new_item=False),
                     [], [], [], None, TODAY, [])  # fmt: skip
    r = d["questions"][2]["body"]["rate"]
    assert r["p25"] <= r["p50"] <= r["p75"] and r["p50"] == 92.0
    # 맨 위 「확인할 것 N가지」와 체크리스트 수가 같음
    unk = [
        {
            "level": "info",
            "status": "모름",
            "title": "임차인 자료 미확인",
            "rule_id": "risk.tenants_unknown",
        }
    ]
    d = build_detail(full(signals=unk), [], [], [], None, TODAY, [])
    n = sum(1 for x in d["questions"][4]["body"]["checklist"] if x["state"] != "확인 완료")
    assert f"확인할 것 {n}가지" in d["verdict"] and d["questions"][4]["answer"].startswith(
        f"확인할 것 {n}가지"
    )


def test_worth_range_not_below_min():
    low = {"p25": 50.0, "p50": 55.0, "p75": 60.0, "n": 30}
    d = build_detail(full(sale_rate=low, new_item=False), [], [], [], None, TODAY, [])
    lo, hi = d["questions"][2]["body"]["range_krw"]
    assert lo >= 710_500_000 and hi >= lo
    assert d["questions"][2]["answer"].endswith("최저가 근처에서 낙찰될 것 같아요")


def test_worth_with_market():
    m = {"price_krw": 1_200_000_000, "level": 1, "n": 5, "recent": []}
    d = build_detail(full(market=m, new_item=False), [], [], [], None, TODAY, [])
    # 감정가 1,015,000,000 × 78~90% ÷ 시세 1,200,000,000 → 66~76%
    assert d["questions"][2]["answer"] == "시세의 66~76%쯤에 낙찰될 것 같아요"


def test_build_calc_cases_and_cap():
    from aucs_api.services.item_calc import build_calc

    tables = {
        "regulated_areas": {"seoul_all": True, "gyeonggi": []},
        "loan_ltv": {"regulated": {"none": 40, "first_time": 70, "owner": 0}, "metro": {"none": 70, "first_time": 70, "owner": 0},
                     "other": {"none": 70, "first_time": 80, "owner": 60},
                     "caps_regulated": [[1_500_000_000, 600_000_000], [None, 200_000_000]], "cap_metro_krw": 600_000_000},
        "acquisition_tax": {"heavy": {"regulated": {"2": 8.0, "3": 12.0}, "other": {"3": 8.0}}, "edu_rate_of_basic": 10,
                            "edu_heavy": 0.4, "farm_over85": {"basic": 0.2, "8": 0.6, "12": 1.0}},
    }  # fmt: skip
    r = full(sido="서울특별시", address="서울 관악구", building_area_m2=84,
             market={"price_krw": 1_200_000_000}, new_item=False)  # fmt: skip
    d = build_calc(r, tables, bid_krw=None, homes=0, first_time=False, loan_krw=None)
    assert d["cls"] == "regulated" and len(d["cases"]) == 3
    assert d["selected"]["bid_krw"] == d["cases"][1]["bid_krw"]
    # 맨 위 「최저가에 낙찰받으면」(11/29): 입찰가를 최저가로 둔 「필요한 현금」과 같음
    lo = build_calc(r, tables, bid_krw=r["min_price_krw"], homes=0, first_time=False, loan_krw=None)
    assert d["at_min_cash_krw"] == lo["selected"]["cash_krw"] > 0
    # 지분 물건(11/30): 단지 시세는 한 채 값이라 「여기까지」를 내지 않음
    sh = build_calc(
        {**r, "is_share": True}, tables, bid_krw=None, homes=0, first_time=False, loan_krw=None
    )
    assert sh["cap_krw"] is None and sh["cap_parts"] is None
    p = d["cap_parts"]
    assert p["market_krw"] - p["tax_krw"] - p["fix_krw"] == 1_200_000_000 - 39_600_000 - 2_400_000
    # 한 번 유찰(감정가 10억 1,500만 → 최저가 7억 1,050만): 「여기까지」는 지난 회차 최저가에서 멈춤(11/29)
    # 11/29 뒤: 비슷한 물건 낙찰가율 선(rate_krw)이 있으면 그것이 먼저
    assert p["failed_krw"] == 1_015_000_000 and d["cap_krw"] == (p.get("rate_krw") or 1_015_000_000)


def test_build_calc_onbid_lawsuit():
    from aucs_api.services.item_calc import build_calc

    tables = {
        "regulated_areas": {"seoul_all": True, "gyeonggi": []},
        "loan_ltv": {"regulated": {"none": 40, "first_time": 70, "owner": 0}, "metro": {"none": 70, "first_time": 70, "owner": 0},
                     "other": {"none": 70, "first_time": 80, "owner": 60},
                     "caps_regulated": [[1_500_000_000, 600_000_000], [None, 200_000_000]], "cap_metro_krw": 600_000_000},
        "acquisition_tax": {"heavy": {"regulated": {"2": 8.0, "3": 12.0}, "other": {"3": 8.0}}, "edu_rate_of_basic": 10,
                            "edu_heavy": 0.4, "farm_over85": {"basic": 0.2, "8": 0.6, "12": 1.0}},
        "move_out_repair": {"move_out": {"min_krw": [1_500_000, 3_000_000], "per_pyeong_krw": [50_000, 150_000],
                                         "no_elevator_add_pct": 30, "no_elevator_from_floor": 3},
                            "repair": {"bands": [[999, [600_000, 1_000_000]]], "unknown": [100_000, 600_000]}},
    }  # fmt: skip
    r = full(
        sido="서울특별시", address="서울 관악구", building_area_m2=30, sale_rate=None, new_item=True
    )
    base = build_calc(r, tables, bid_krw=None, homes=0, first_time=False, loan_krw=None)
    ob = build_calc(
        r, tables, bid_krw=None, homes=0, first_time=False, loan_krw=None, extra_move_krw=5_000_000
    )
    assert ob["move_out"]["mid_krw"] == base["move_out"]["mid_krw"] + 5_000_000
    assert ob["selected"]["cash_krw"] == base["selected"]["cash_krw"] + 5_000_000


def test_not_analyzed_says_pending():
    d = build_detail(full(computed_at=None), [], [], [], None, TODAY, [])
    assert d["analyzed"] is False and d["verdict"] == "오늘 오후 분석이 끝나면 보여요"
    assert d["questions"][2]["answer"] == "오늘 오후 분석이 끝나면 보여요"


def test_checklist_states_and_flow():
    from aucs_api.services.checklist import build_checklist

    sig = [
        {
            "rule_id": "risk.special_condition",
            "title": "비고의 매각 조건 — 원문 확인",
            "status": "확인 필요",
        }
    ]
    cl = build_checklist(
        {"status_report": "extracted"}, {"status_report": datetime(2026, 10, 17, 16, 37)}, sig
    )
    assert cl[0]["state"] == "전문가 확인 필요" and cl[-1]["state"] == "확인 완료"
    done = next(x for x in cl if x["key"] == "status_report")
    assert done["evidence"] == {"doc": "현황조사서", "fetched_at": "2026-10-17 16:37"}
    d = build_detail(
        full(),
        [{"sale_date": date(2026, 9, 1), "min_price_krw": 1, "result": "failed"}],
        [],
        [],
        None,
        TODAY,
        [],
    )
    q = d["questions"][4]
    assert q["answer"].startswith("확인할 것")
    flow = {f["key"]: f for f in q["body"]["flow"]}
    assert (
        flow["first"]["date"] == "2026-09-01" and flow["first"]["done"] and flow["pay"]["estimated"]
    )


def test_build_complex():
    from aucs_api.services.item_complex import build_complex

    t0 = date(2026, 10, 27)
    tr = [
        {"deal_kind": "sale", "deal_date": date(2026, 9, 1), "price_krw": 1_100_000_000, "deposit_krw": None, "monthly_rent_krw": None, "area_m2": 84.9},
        {"deal_kind": "sale", "deal_date": date(2026, 8, 1), "price_krw": 1_000_000_000, "deposit_krw": None, "monthly_rent_krw": None, "area_m2": 84.0},
        {"deal_kind": "sale", "deal_date": date(2026, 2, 1), "price_krw": 900_000_000, "deposit_krw": None, "monthly_rent_krw": None, "area_m2": 84.5},
        {"deal_kind": "sale", "deal_date": date(2026, 1, 5), "price_krw": 1_000_000_000, "deposit_krw": None, "monthly_rent_krw": None, "area_m2": 84.5},
        {"deal_kind": "sale", "deal_date": date(2026, 9, 9), "price_krw": 2_000_000_000, "deposit_krw": None, "monthly_rent_krw": None, "area_m2": 150.0},
        {"deal_kind": "lease", "deal_date": date(2026, 6, 1), "price_krw": None, "deposit_krw": 600_000_000, "monthly_rent_krw": 0, "area_m2": 84.0},
    ]  # fmt: skip
    cx = build_complex(tr, [], 84.0, t0)
    assert cx is not None
    assert cx["trend"]["recent_krw"] == 1_050_000_000 and cx["trend"]["prev_krw"] == 950_000_000
    assert cx["trend"]["change_pct"] == 10.5 and cx["trend"]["jeonse_krw"] == 600_000_000
    assert build_complex([], [], 84.0, t0) is None


def test_outcome_sold_within_expected() -> None:
    from datetime import date

    from aucs_api.services.item_detail import outcome

    rounds = [{"sale_date": date(2026, 10, 20), "min_price_krw": 710_500_000, "result": "sold"}]
    sale = {"result": "sold", "winning_bid_krw": 935_799_900, "sale_rate": 92.2}
    o = outcome(rounds, sale, date(2026, 11, 1), [900_300_000, 985_570_000])
    assert o and o["closed"] and o["within"] and o["text"] == "매각"
    assert (
        outcome(
            rounds + [{"sale_date": date(2026, 11, 20), "min_price_krw": 1, "result": "scheduled"}],
            None,
            date(2026, 11, 1),
            None,
        )
        is None
    )
    failed = outcome(
        [{"sale_date": date(2026, 10, 20), "min_price_krw": 1, "result": "failed"}],
        None,
        date(2026, 11, 1),
        None,
    )
    assert failed and not failed["closed"]


def test_restart_note():
    """최저가가 다시 올라간 회차의 까닭(11/24 서울동부 2024타경57221 10/19)."""
    from aucs_api.services.item_detail import restart_note

    assert restart_note({"restarted": False}) is None
    why = {"date": "2026-10-12", "text": "채권자 주OOOOOOO 대항력 포기 확약서 제출"}
    assert restart_note({"restarted": True, "reappraised": False, "why": why}) == (
        "10/12 대항력 포기 확약서 제출 — 매각조건이 바뀌어 감정가부터 다시 시작했어요"
    )
    assert restart_note({"restarted": True, "reappraised": True}).startswith("감정을 다시 해")
    none = {"restarted": True, "reappraised": False, "why": None}
    assert "까닭이 따로 적혀 있지 않아요" in restart_note(none)
    # 문건엔 없고 명세서 비고에만 확약서(날짜가 그 회차 사이) — 11/24
    from datetime import date as d

    x = {**none, "prev_date": d(2026, 9, 7), "sale_date": d(2026, 10, 19)}
    spec = (
        "주택도시보증공사로부터 2026.10.12.자에 '… 대항력은 포기하며 …'는 내용의 확약서가 제출됨."
    )
    assert restart_note(x, spec) == (
        "10/12 대항력 포기 확약서 제출(매각물건명세서) — 매각조건이 바뀌어 감정가부터 다시 시작했어요"
    )
    # 날짜가 그 회차 사이가 아니면 이 회차 까닭으로 잇지 않음
    old = {**x, "prev_date": d(2025, 1, 1), "sale_date": d(2025, 3, 1)}
    assert restart_note(old, spec) == (
        "감정가부터 다시 시작했어요 · 매각물건명세서 비고에 2026.10.12 대항력 포기 확약서 내용이 있어요"
    )
    assert restart_note(x, "말소에 동의하는 확약서가 제출됨").endswith("(날짜 없음)")


def test_cap_notes_failed_ceiling_and_high_floors():
    from aucs_api.services.item_calc import cap_notes

    # 화성 2025타경59681: 감정가 2억 1,200만 · 두 번 유찰 · 최저가 1억 388만(30%씩) · 거래는 15~25층, 이 물건 6층
    r = {"appraisal_krw": 212_000_000, "min_price_krw": 103_880_000, "reduction_pct": 30,
         "market": {"recent": [{"floor": 25}, {"floor": 20}, {"floor": 15}]}}  # fmt: skip
    n = cap_notes(r, {"unit_floor": 6}, 190_000_000)
    assert n["failed_krw"] == 148_400_000
    assert n["floors"] == {"lo": 15, "hi": 25, "mine": 6}
    # 신건(유찰 없음) · 비슷한 층이면 아무것도 없음
    assert cap_notes({**r, "min_price_krw": 212_000_000}, {"unit_floor": 14}, 190_000_000) == {}
    # 지난 유찰가보다 낮은 「여기까지」는 그대로
    assert "failed_krw" not in cap_notes(r, {}, 120_000_000)


def test_cap_notes_sale_rate_ceiling():
    from aucs_api.services.item_calc import cap_notes

    # 수원 2026타경50572: 감정가 4억 · 한 번 유찰(30%) · 최저가 2억 8,000만 · 시세로 셈한 「여기까지」 3억 8,636만
    r = {"appraisal_krw": 400_000_000, "min_price_krw": 280_000_000, "reduction_pct": 30,
         "sale_rate": {"n": 69, "p50": 83.1, "p75": 88.7, "small_sample": False}}  # fmt: skip
    n = cap_notes(r, {}, 386_360_000)
    assert n["rate_krw"] == 354_800_000 and n["rate_pct"] == 88.7
    # 표본이 적으면 안 씀 · 신건이면 안 씀 · 이미 낮으면 그대로
    assert "rate_krw" not in cap_notes(
        {**r, "sale_rate": {**r["sale_rate"], "small_sample": True}}, {}, 386_360_000
    )
    assert "rate_krw" not in cap_notes({**r, "min_price_krw": 400_000_000}, {}, 386_360_000)
    assert "rate_krw" not in cap_notes(r, {}, 340_000_000)
