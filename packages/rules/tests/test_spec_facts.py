from aucs_rules.risk import signals
from aucs_rules.spec_facts import note_facts, spec_facts


def test_none_values_mean_nothing():
    f = spec_facts({"keep": "해당사항없음", "superficies": "해당사항 없음", "remark": None})
    assert "prior_assumed_rights" not in f and "statutory_superficies" not in f


def test_spec_to_signals():
    f = spec_facts({
        "keep": "을구 순위번호 9번 주택임차권등기는 배당에서 보증금이 전액 변제되지 않으면 말소되지 않음",
        "superficies": None,
        "remark": "위반건축물 등재되어 있음. 대지권미등기",
    })  # fmt: skip
    ids = {s.rule_id for s in signals(f)}
    assert {"risk.prior_rights", "risk.illegal", "risk.land_right", "risk.lease_reg"} <= ids


def test_superficies_only_when_possible():
    assert spec_facts({"superficies": "법정지상권 성립 여지 있음"})["statutory_superficies"]
    assert "statutory_superficies" not in spec_facts({"superficies": "법정지상권 성립 여지 없음"})
    assert spec_facts(None) == {}


def test_subway_superficies_is_prior_right_not_lease():
    f = spec_facts({"keep": "1토지 을구 1번 구분지상권설정등기는 말소되지 않고 매수인에게 인수됨"})
    assert f["prior_assumed_rights"] and "lease_registration_with_power" not in f


def test_lease_reg_release_agreed():
    """보증기관 말소동의 확약서가 낸 임차권등기는 인수 신호가 아님(11/17)."""
    for keep in (
        "을구 순위 1번 주택임차권등기(다만 주택도시보증공사의 말소동의 확약서가 제출됨)",
        "매수인에게 대항할 수 있는 을구 3번 임차권등기(다만,서울보증보험주식회사의 말소동의 확약서가 제출됨)",
        "을구 순위번호 2번 주택임차권등기(다만 서울보증보험 주식회사로부터 주택임차권등기 말소 동의 확약서가 2026.03.02. 제출됨)",
    ):
        f = spec_facts({"keep": keep})
        ids = {s.rule_id for s in signals(f)}
        assert ids == {"risk.lease_reg_released"}, keep
    f = spec_facts(
        {
            "keep": "을구 1번 전세권, 을구 2번 주택임차권등기(다만 주택도시보증공사의 말소동의 확약서가 제출됨)"
        }
    )
    assert "risk.prior_rights" in {s.rule_id for s in signals(f)}


def test_guarantor_pledge_in_remark_only():
    """확약서가 비고에만 적힘(11/24 서울동부 2024타경57221) → 말소동의 신호, 「원문 확인」은 안 띄움."""
    remark = (
        "주택도시보증공사(양도전:임차인 이○○)로부터 2026.10.12.자에 '임차보증금에 대하여 우선변제권만 주장하고 "
        "대항력은 포기하며, 보증금 전액을 변제받지 못하더라도 임차권등기를 말소하는 데 동의한다'는 내용의 확약서가 제출됨."
    )
    f = spec_facts({"keep": None, "remark": remark, "item_remark": remark})
    assert f["lease_reg_released"]
    f["note"] = f.pop("spec_note")
    ids = {s.rule_id for s in signals(f)}
    assert ids == {"risk.lease_reg_released"}
    # 확약서 말고 다른 조건(일괄매각)이 같이 있으면 「원문 확인」은 그대로
    f["note"] += " 일괄매각"
    assert "risk.special_condition" in {s.rule_id for s in signals(f)}


def test_tenant_in_docs_only():
    """현황조사서엔 없는데 문건에 임차인이 있으면 확인 필요(11/24)."""
    ids = {s.rule_id for s in signals({"doc_tenants": {"n": 1, "lease_only": False}})}
    assert ids == {"risk.tenant_unlisted"}
    # 임차권자 하나뿐이고 보증기관 말소동의면 위 신호가 다 말함
    ids = {s.rule_id for s in signals({"doc_tenants": {"n": 1, "lease_only": True},
                                       "lease_reg_released": ["확약서"]})}  # fmt: skip
    assert ids == {"risk.lease_reg_released"}


# ── 비고 글(11/24 종류별 검증 — 법원 목록 비고 원문 그대로)


def test_note_farmland():
    f = note_facts(
        "1. 특별매각조건으로 농지취득자격증명 필요(미제출시 보증금 몰수) 2. 원상회복명령"
    )
    assert f.get("farmland_permit") is True
    assert not note_facts("농지취득자격증명 불요").get("farmland_permit")
    # 12/20 의정부 2025타경71972: 한 글에 「제출요」와 「(어떤 경우) 불필요」가 같이 — 제출요가 있으면 신호
    both = ("3.농지취득자격증명원 제출요(매각허가결정기일까지 미제출시 보증금은 반환하지 않음) "
            "4.농지법 제8조 제1항 제1호 내지 제3호에 해당될 경우 농지취득자격증명 불필요")  # fmt: skip
    assert note_facts(both).get("farmland_permit") is True


def test_note_lien_unclear_counts():
    f = note_facts(
        "2.양계성이 2025.5.30. 유치권신고(공사대금:176,000,000원)를 하였으나 그 성립여부는 불분명함."
    )
    assert f.get("lien_reported") is True
    assert not note_facts("유치권 신고가 있었으나 철회됨").get("lien_reported")


def test_note_senior_tenant():
    f = note_facts(
        "임차인 남○○ 대항력있는 임차인으로 배당에서 보증금이 전액 변제되지 아니하면 잔액을 매수인이 인수함."
    )
    assert f.get("senior_tenant_assumed") is True


def test_note_guarantor_waiver_condition_is_released():
    f = note_facts(
        "임차인 및 임차보증금반환채권승계인 주택도시보증공사의 매수인에 대한 대항력 포기조건 매각"
    )
    assert f.get("lease_reg_released")
    assert not f.get("senior_tenant_assumed")


def test_note_waiver_not_when_spec_keeps_rights():
    f = note_facts("주택도시보증공사의 대항력 포기조건 매각", {"prior_assumed_rights": ["전세권"]})
    assert not f.get("lease_reg_released")


def test_note_superficies_and_resale():
    assert note_facts("법정지상권 성립여부는 불분명").get("statutory_superficies") is True
    assert not note_facts("법정지상권 성립 여지 없음").get("statutory_superficies")
    assert note_facts("재매각. 매수보증금은 최저매각가격의 20%임").get("resale") is True


def test_note_negations_after_rerun():
    # 11/24 재분석 뒤 실제 비고 글
    assert not note_facts(
        "현황 밭으로 조사되었으나 농지취득자격증명이 필요하지 않다는 시흥시 사실조회 회신있음."
    ).get("farmland_permit")
    assert not note_facts("2. 건물만 매각, 법정지상권 없음 3. 제시외 건물 포함").get(
        "statutory_superficies"
    )
    assert note_facts("관습법상법정지상권 성립여부 알 수 없음.").get("statutory_superficies")
    assert note_facts(
        "유치권 점유 없었으나, 현황재조사시 1층 공동출입문에 유치권행사중으로 무단출입을 금한다 경고표시"
    ).get("lien_reported")
    assert note_facts("허위의 유치권행사 현수막 게시임을 이유로 유치권배제 신청서가 접수 됨.").get(
        "lien_reported"
    )
    assert not note_facts("유치권점유신고서 제출하였으나 유치권점유 취하서 제출함").get(
        "lien_reported"
    )


def test_note_pledge_by_tenant_or_creditor():
    # 11/25 수원 2025타경58164 비고 원문
    f = note_facts(
        "신청채권자로부터 2026.6.1.자에 '임차보증금에 대하여 우선변제권만 주장하고 대항력은 포기하며, "
        "전액을 변제받지 못하더라도 임차권등기를 말소해 주겠다.'는 내용의 확약서가 제출됨"
    )
    assert f.get("lease_reg_released") and f.get("lease_reg_released_by") == "other"
    assert note_facts(
        "특별매각조건(대항력포기조건) 있음 · 채권자의 매수인에 대한 대항력 포기조건 매각"
    ).get("lease_reg_released")
    g = note_facts(
        "한국주택금융공사로부터 대항력은 포기하며 임차권등기를 말소해 주겠다는 확약서가 제출됨"
    )
    assert g.get("lease_reg_released") and not g.get("lease_reg_released_by")


def test_release_wordings_11_27():
    from aucs_rules.spec_facts import spec_facts

    # 수원 2024타경83584: 지상권자 말소동의서 → 인수 아님
    f = spec_facts(
        {
            "keep": "목록2. 을구 순위 2번 지상권 설정등기(2017.5.31.접수번호 제49319호). 이에 대해 지상권자인 신청채권자의 말소동의서가 제출되어 있음."
        }
    )
    assert f.get("superficies_released") and not f.get("prior_assumed_rights")
    # 성남 2024타경70499: 「임차권등기말소에 동의」(띄어쓰기 없음) → 보증기관 말소 동의
    f = spec_facts(
        {
            "keep": "매수인에게 대항할 수 있는 을구 순위 3번 주택임차권등기 있음. 배당에서 임차보증금이 전액 배당되지 아니하면 잔액을 매수인이 인수함. 다만, 주택도시보증공사가 대항력은 포기하며 전액을 배당받지 못하더라도 임차권등기말소에 동의한다는 내용의 인수조건확약서를 제출함."
        }
    )
    assert (
        f.get("lease_reg_released")
        and not f.get("prior_assumed_rights")
        and not f.get("lease_registration_with_power")
    )
    # 근저당권자 겸 지상권자 → 지상권 말소 동의
    f = spec_facts(
        {
            "keep": "목록4. 을구 순위 1번 지상권설정등기에 대하여 근저당권자 겸 지상권자 양동신용협동조합의 말소동의서가 제출되어 있음"
        }
    )
    assert f.get("superficies_released")
    # 가등기는 인수 그대로
    f = spec_facts(
        {
            "keep": "갑구 6번 소유권이전청구권가등기는 매수인이 인수함. 을구 9번 주택임차권등기(다만, 서울보증보험의 말소동의 확약서가 제출됨)"
        }
    )
    assert f.get("prior_assumed_rights") and not f.get("superficies_released")


def test_doc_tenants_before_status_report_wording() -> None:
    """11/30: 현황조사서를 받기 전이면 「현황조사서에 없는」이라 하지 않음."""
    pre = [
        s
        for s in signals({"doc_tenants": {"n": 2, "lease_only": False, "pre": True}})
        if s.rule_id == "risk.tenant_unlisted"
    ]
    post = [
        s
        for s in signals({"doc_tenants": {"n": 2, "lease_only": False, "pre": False}})
        if s.rule_id == "risk.tenant_unlisted"
    ]
    assert (
        pre[0].title.startswith("법원 문건에 임차인 2명")
        and "현황조사서에 없는" not in pre[0].title
    )
    assert post[0].title.startswith("현황조사서에 없는 임차인 2명")


def test_prior_rights_kinds_from_whole_text() -> None:
    """12/3 성남 2024타경4973-6: 둘째 문장(80자 뒤)의 가등기도 제목에 — 소유권 상실 안내."""
    from aucs_rules.risk import signals

    keep = (
        "1. 갑구 순위 19번 대지소유권에 기한 지상건물철거청구권 가처분설정등기(2019.10.17.등기)는 말소되지 않고 매수인이 인수함. \n"
        "2. 갑구 순위 24번 소유권이전청구권가등기(2023.03.30.등기)는 말소되지 않고 매수인이 인수함. "
        "만약 가등기된 매매예약이 완결되는 경우에는 매수인이 소유권을 상실하게 됨."
    )
    f = spec_facts({"keep": keep})
    assert len(f["prior_assumed_rights"][0]) == 80
    title = next(s.title for s in signals(f) if s.rule_id == "risk.prior_rights")
    assert title.startswith("선순위 가등기·가처분 인수") and "소유권을 잃을 수" in title


def test_senior_tenant_note_across_sentences() -> None:
    # 1/1 B000250-2026타경50943-1
    t = "대항력과 우선변제권 있는 임차인 있음. 매각대금으로 임차인의 임차보증금이 전액 변제되지 않으면 매수인이 임차보증금 잔액을 인수함"
    assert note_facts(t).get("senior_tenant_assumed")
    for no in ("대항력 있는 임차인 있으나 매수인이 인수하지 않음", "선순위 임차인 있음. 보증금은 인수되지 않음",
               "대항력 있는 임차인 없음. 매수인이 지상권을 인수함"):  # fmt: skip
        assert not note_facts(no).get("senior_tenant_assumed"), no


def test_note_illegal_land_right_grave():
    f = note_facts("집합건축물대장상 무단증축 등재. 토지 별도등기 있음")
    assert f["illegal_building"] and f["unregistered_land_right"]
    for void in ("건축물대장상 위반건축물 기재 있으나 본건과 관련 없음.", "토지 별도등기(을구5번)있으나, 효력 없음."):  # fmt: skip
        assert not {"illegal_building", "unregistered_land_right"} & set(note_facts(void))
    assert note_facts("매수시 위반건축물 여부 재확인 요함")["illegal_building"]
    for void in (
                 "건축물대장상 위반건축물 등재되어 있으나 본건과 무관"):  # fmt: skip
        assert not {"illegal_building", "unregistered_land_right"} & set(note_facts(void))
    assert note_facts("지상에 분묘 2기 소재함. 분묘기지권 성립여부 불분명")["grave_right"]
    for none in ("분묘는 발견하지 못하였으나, 추후 발견되면 분묘기지권이 성립할 수도 있음",
                 "분묘의 존부 여부 불분명(분묘가 존재하는 경우 분묘기지권 성립여지 있음)",
                 "인접 필지에 분묘 1기가 소재함", "분묘 소재 여부는 별도 확인이 필요함"):  # fmt: skip
        assert "grave_right" not in note_facts(none)
    assert spec_facts({"superficies": "지상 분묘 3기 소재, 분묘기지권 성립여지 있음"})["grave_right"]


def test_wording_by_note():
    def title(f, r):
        return next(s.title for s in signals(f) if s.rule_id == r)

    assert title({"prior_assumed_rights": ["지상권"]}, "risk.prior_rights").startswith("낙찰자가 떠안는 지상권")
    x = {"extra_building_text": True}
    assert title({**x, "note": "제시외 창고 매각 제외"}, "risk.extra_building") == "땅 위 물건은 매각에서 빠져요"
    assert "들어가요" in title({**x, "note": "일괄매각. 제시외 건물 포함"}, "risk.extra_building")
    assert "확인" in title({**x, "note": "제시외 ㉠ 매각포함, 제시외 ㉡ 매각제외"}, "risk.extra_building")
    farm = {"farmland_permit": True}
    assert "원상회복" in title({**farm, "note": "원상회복명령이 발하여질 가능성 있음"}, "risk.farmland")
    assert "원상회복" not in title({**farm, "note": "원상회복명령이 발하여질 가능성 없음"}, "risk.farmland")

def test_grave_stated_without_right():
    for here in ("분묘 2기 소재함", "지상에 묘비없는 분묘1기가 소재함", "분묘 소재로 인하여 제한받는 가격임", "4~5기의 분묘가 관찰됨"):
        assert note_facts(here)["grave_right"], here
    for none in ("현재 분묘는 없는 것으로 보임", "지적경계 및 분묘소재 등 재확인 요망", "분묘가 소재할 경우 확인"):
        assert "grave_right" not in note_facts(none), none
