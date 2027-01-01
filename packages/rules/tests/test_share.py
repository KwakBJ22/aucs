from aucs_rules.share import share_state, sold_part


def test_sold_part_forms():
    for text, want in [
        ("갑구 1번 김정미 지분 10분의 4 전부", 0.4),
        ("2분의1 지분 전부", 0.5),
        ("136분의70", 70 / 136),
        ("지분 120,000분의 94,782", 94782 / 120000),
        ("1.816분의 1.589", 1.589 / 1.816),
        ("지분 60/256 전부", 60 / 256),
        ("지분 501분의 139 중 일부 (501분의 30)", 30 / 501),
        ("지분 149085분의 16565 중 149085분의 6626(일부)", 6626 / 149085),
    ]:
        assert abs((sold_part(text) or 0) - want) < 1e-9, text
    assert sold_part("갑구 2번 2분의 1 박상준 지분 전부\n갑구 2번 2분의 1 김민선 지분 전부") == 1.0
    assert sold_part("공유자 지분 10분의 9 전부 및 공유자 지분 10분의 1 전부") == 1.0
    assert sold_part("2139분의2139.01") == 1.0
    assert sold_part("공유자 지분 전부") is None
    assert sold_part(None) == 1.0


def test_share_state():
    half = ("지분 2분의 1 전부", "01")
    assert share_state([half]) == "all"
    assert share_state([half, (None, "02")]) == "land"
    assert share_state([(half[0], "03"), (None, "01")]) == "some"
    assert share_state([("공유자 지분 전부", "03")]) == "unsure"
    assert share_state([(None, "03")]) is None
    assert share_state([]) is None
