from aucs_rules.risk import signals
from aucs_rules.spec_facts import note_facts, redev_level


def test_redev_level():
    assert redev_level("가로주택정비사업 구역 내. 매수인은 조합원의 지위를 승계하며 분담금을 납입") == "high"
    assert redev_level("재개발 정비구역, 조합설립인가일은 2026. 2. 3.임") == "high"
    for pre in (
        "모아타운 가로주택정비사업 조합설립인가 준비 중임",
        "재개발 조합설립추진위원회, 조합설립인가가 진행되지 않아 조합원 지위 승계 여부 확인",
        "신속통합기획 재개발 후보지",
    ):
        assert redev_level(pre) == "info", pre
    for none in (
        "재정비촉진구역으로 결정되어 있지 않으므로 재건축, 재개발사업(정비사업)이 없음",
        "재개발사업 후보지로 미선정되었다",
        "개별 가로주택정비사업 등 사업시행구역에는 해당되지 않음",
        "상봉6존치관리구역에 해당하며 재정비촉진사업 없음",
        "재개발사업 추진사항 없음",
        "도로정비사업을 실시하여 보상평가",
    ):
        assert redev_level(none) is None, none


def test_redev_and_relocation_signals():
    f = note_facts("재개발 사업구역, 분양신청. 경매로 취득하면 이주대상자에서 제외될 것으로 판단")
    got = {s.rule_id: s.level for s in signals(f)}
    assert got["risk.redev_note"] == "high" and got["risk.no_relocation"] == "high"
    # 정비구역 신호가 이미 있으면 한 번만
    got = [s.rule_id for s in signals({**f, "in_redev_zone": True})]
    assert "risk.redev_member" in got and "risk.redev_note" not in got


def test_fraud_first():
    for yes in (
        "전세사기피해자의 우선매수권은 1회에 한함",
        "임차인으로부터 우선매수권리를 양도받은 한국토지주택공사가 우선매수신고서를 제출함",
    ):
        assert note_facts(yes).get("fraud_first"), yes
    for no in (
        "공유자의 우선매수신고는 1회에 한함",
        "한국토지주택공사가 전세사기 피해주택 매입요청 사실을 통보함",
    ):
        assert not note_facts(no).get("fraud_first"), no


def test_pledge_said_adds_line_only():
    note = "주택도시보증공사로부터 대항력은 포기하며 임차권등기를 말소하는 데 동의한다는 확약서가 제출됨"
    assert note_facts(note, {"prior_assumed_rights": ["x"]}).get("pledge_said")
    said = "대항력을 행사하지 아니할 의사임을 확인하며 말소에 필요한 절차에 협조한다는 확약서가 제출됨"
    assert note_facts(said).get("pledge_said")
    assert not note_facts("채권자의 조건부 대항력 포기서는 허가하지 아니함").get("pledge_said")
    sig = signals({"pledge_said": True, "lease_registration_with_power": True})
    assert [(s.rule_id, s.level) for s in sig] == [("risk.lease_reg", "fatal"), ("risk.pledge_said", "info")]
    assert signals({"pledge_said": True}) == []


def test_redev_cash_and_levy_beside_zone_signal():
    zone = {"biz_type": "재개발", "stage": "조합설립인가", "dates": {}}
    for note in (
        "감정평가는 현금청산 대상임을 전제로 함. 신림5구역 재개발사업구역, 소유자는 다물권자",
        "재개발사업 대상지이며 소유자는 구역 내 다른 부동산도 소유하고 있음",
    ):
        f = {**note_facts(note), "in_redev_zone": zone, "regulated_area": True}
        got = {s.rule_id: s for s in signals(f)}
        assert got["risk.redev_cash"].level == "high" and "risk.redev_note" not in got, note
        assert got["risk.redev_member"].title == "재개발 구역(조합설립인가) — 조합원 자격은 조합에 확인", note
    got = {s.rule_id for s in signals({**note_facts("재개발정비사업 예상 분담금은 413,261,855원"), "in_redev_zone": zone})}
    assert {"risk.redev_member", "risk.redev_levy"} <= got
    asked = note_facts("가로주택정비사업 구역. 조합원의 지위승계 및 현금청산 대상여부는 조합에 확인이 필요함")
    assert "redev_cash" not in asked and "redev_levy" not in asked


def test_redev_guess_zone_and_none_said():
    near = {"biz_type": "재개발(주택정비형)", "stage": "관리처분", "how": "토지 이용 계획 · 가까운 구역(약 228m)"}
    got = {s.rule_id: (s.level, s.title) for s in signals({"in_redev_zone": near, "regulated_area": True})}
    assert got["risk.redev_member"] == ("mid", "정비구역으로 나와요 — 어느 구역인지와 조합원 자격은 구청 · 조합에 확인")
    f = note_facts("이 사건 토지는 재정비 촉진지구 내 존치구역으로 정비사업 시행 이력이 없다고 함")
    assert f["redev_none"]
    ids = [s.rule_id for s in signals({**f, "in_redev_zone": near})]
    assert "risk.redev_none" in ids and "risk.redev_member" not in ids
    for other in ("재건축 정비사업 진행 중", "컨테이너 존치기간은 2028년까지", "분담금은 확인된 바 없음"):
        assert "redev_none" not in note_facts(other), other
