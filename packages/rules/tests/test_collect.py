"""모아 보기(COLLECT-01) — 어느 모음에 드는지와 이유 한 줄."""

from aucs_rules.collect import CollectInput, collect


def _x(**kw: object) -> CollectInput:
    base: dict[str, object] = dict(
        appraisal_krw=500_000_000, min_price_krw=350_000_000, is_share=False, is_special=False,
        analysis={"market": {"price_krw": 600_000_000, "level": 1, "n": 5}, "sale_rate": {"p50": 80},
                  "signals": [], "tenant_count": 0},
    )  # fmt: skip
    base.update(kw)
    return CollectInput(**base)  # type: ignore[arg-type]


def test_cheap_rising_safe() -> None:
    v = collect(_x()).value
    assert v["cheap"]["reason"] == "시세보다 2억 원(33%) 낮게 살 여지"  # 예상 4억 vs 시세 6억
    assert v["rising"]["reason"] == "감정가보다 지금 시세가 20% 높아요"
    assert v["safe"]["reason"] == "위험 신호 없음 · 임차인 없음"
    assert "special" not in v and "station" not in v


def test_unknown_signal_is_not_safe() -> None:
    a = {"signals": [{"level": "info", "status": "모름", "title": "임차인 자료 미확인"}]}
    assert "safe" not in collect(_x(analysis=a)).value


def test_fatal_goes_only_to_special() -> None:
    a = {"market": {"price_krw": 900_000_000}, "sale_rate": {"p50": 80},
         "signals": [{"rule_id": "risk.prior_rights", "level": "fatal", "status": "확정", "title": "선순위 전세권 인수"}]}  # fmt: skip
    v = collect(_x(analysis=a, station=("공덕", 300))).value
    assert set(v) == {"special"}
    assert v["special"]["reason"] == "선순위 전세권 인수"


def test_station_name_and_limit() -> None:
    assert collect(_x(station=("공덕", 320))).value["station"]["reason"] == "공덕역 도보 약 7분"
    assert collect(_x(station=("서울역", 100))).value["station"]["reason"] == "서울역 도보 약 2분"
    assert "station" not in collect(_x(station=("공덕", 700))).value


def test_no_price_no_collection() -> None:
    assert collect(_x(min_price_krw=None)).value == {}


def test_prior_tenant_unknown_not_cheap_11_29() -> None:
    """11/29: 먼저 전입한 세대 보증금을 모르면 「싸게 살 여지」에도 넣지 않음(메인 추천과 같게)."""
    tp = {"rule_id": "risk.tenant_power", "ftype": "T1", "level": "mid", "status": "확인 필요",
          "title": "말소기준보다 먼저 전입한 세대 1곳 — 임차인인지 · 보증금이 있는지 확인"}  # fmt: skip
    a = {
        "market": {"price_krw": 600_000_000, "level": 1, "n": 5},
        "sale_rate": {"p50": 80},
        "signals": [tp],
    }
    assert "cheap" not in collect(_x(analysis=a)).value


def test_special_only_real_rights_11_30() -> None:
    """11/30: 임차인 보증금 · 「비고 원문 확인」만 있는 물건은 특수 권리가 아님(유치권 등만)."""
    lease = {
        "rule_id": "risk.lease_reg",
        "level": "fatal",
        "status": "확정",
        "title": "대항력 있는 임차권등기",
    }
    note = {
        "rule_id": "risk.special_condition",
        "level": "high",
        "status": "확인 필요",
        "title": "비고의 매각 조건",
    }
    lien = {"rule_id": "risk.lien", "level": "fatal", "status": "확정", "title": "유치권 신고"}
    a = {"market": {"price_krw": 600_000_000}, "signals": [lease, note]}
    assert "special" not in collect(_x(analysis=a)).value
    a = {"market": {"price_krw": 600_000_000}, "signals": [lease, lien]}
    assert collect(_x(analysis=a)).value["special"]["reason"] == "유치권 신고"


def test_no_spec_is_not_safe_1_2() -> None:
    assert "safe" not in collect(_x(analysis={"spec_missing": True, "signals": []})).value


def test_usage_by_code_1_2() -> None:
    from aucs_rules.calc import tax_kind, usage_by_code

    got = {c: tax_kind(usage_by_code(c, 1)) for c in ("10101", "10114", "21101", "22101", "20104", "40201")}
    assert got == {"10101": "farm", "10114": "other", "21101": "other", "22101": "other",
                   "20104": "unknown", "40201": "unknown"}  # fmt: skip
    assert usage_by_code("10114", 2) == ""
