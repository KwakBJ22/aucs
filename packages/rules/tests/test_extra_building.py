from aucs_rules.risk import extra_building_title, signals


def test_things_excluded_without_the_word() -> None:
    note = "지상에 소유자 미상의 컨테이너 1동, 묘목 약50여주, 철파이프조 비닐하우스 골조 1동 각 매각 제외"
    assert extra_building_title(note) == "땅 위 물건은 매각에서 빠져요"
    assert (
        extra_building_title("컨테이너는 매각에서 제외하지 않음") != "땅 위 물건은 매각에서 빠져요"
    )


def test_signal_from_note_alone() -> None:
    got = signals({"note": "지상 컨테이너 3동 매각제외"})
    assert [s.title for s in got if s.rule_id == "risk.extra_building"] == [
        "땅 위 물건은 매각에서 빠져요"
    ]
    assert not [
        s for s in signals({"note": "제시외 건물 포함 매각"}) if s.rule_id == "risk.extra_building"
    ]
