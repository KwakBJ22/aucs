"""인터넷등기소 등기부 떼기 — 주소 바꾸기 · 줄 고르기(1/2 화면에서 본 실제 꼴)."""

from aucs_workers.collectors.iros import file_name, lot_form, pick_row, search_text

BANGHAK = "서울특별시 도봉구 방학로7길 16 성원아파트 제101동 제4층 제401호 [방학동 735 외 3필지]"
DANGSAN = "서울특별시 영등포구 영등포로 106 대우아파트 제102동 제2층 제222호 [당산동2가 16-1]"


def test_search_text() -> None:
    assert (
        search_text("서울특별시 도봉구 방학동 735 성원아파트 101동 4층401호")
        == "도봉구 방학동 735 성원아파트 101동 401호"
    )
    assert (
        search_text("서울특별시 강동구 천호대로 1121 9층911호 (길동,일성하이츠오피스텔)")
        == "강동구 천호대로 1121 911호"
    )
    assert (
        search_text("서울특별시 강서구 화곡동 396-23 화종아트빌라 제비층 제02호")
        == "강서구 화곡동 396-23 화종아트빌라 02호"
    )
    assert search_text(
        "서울특별시 영등포구 당산동2가 16-1 대우아파트 제102동 제2층 제222호"
    ).endswith("102동 222호")


def test_lot_form() -> None:
    assert lot_form(BANGHAK) == "서울특별시 도봉구 방학동 735 성원아파트 제101동 제4층 제401호"
    assert lot_form(
        "경기도 광주시 능평로 19-8 제디동 제4층 제402호 [능평동 346-16 매화낭]"
    ).startswith("경기도 광주시 능평동 346-16")


def test_pick_row() -> None:
    r1 = ("1160-1996-574944", "집합건물", BANGHAK)
    r2 = ("1161-1996-778496", "집합건물", DANGSAN)
    assert pick_row("서울특별시 도봉구 방학동 735 성원아파트 101동 4층401호", [r2, r1]) == (
        1,
        "주소",
    )
    assert (
        pick_row("서울특별시 도봉구 방학동 735 성원아파트 101동 4층402호", [r1])[0] is None
    )  # 호가 다르면 안 고름
    assert pick_row("아무 주소", [])[1] == "검색 결과 없음"


def test_file_name() -> None:
    assert (
        file_name("1160-1996-574944", {"case_no": "2025타경12977", "item_no": 1}, "x.pdf")
        == "2025타경12977-1_1160-1996-574944.pdf"
    )
    assert (
        file_name("1342-2017-018048", None, "1342-2017-018048_1_RIS.pdf")
        == "1342-2017-018048_1_RIS.pdf"
    )
