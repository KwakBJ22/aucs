from aucs_workers.collectors.schools import to_rows


def test_to_rows_reads_both_key_styles_and_drops_bad_coords():
    rows = to_rows([
        {"schoolId": "B1", "schoolNm": "가람초등학교", "schoolSe": "초등학교", "operSttus": "운영",
         "rdnmadr": "경기도 성남시 …", "latitude": "37.39", "longitude": "127.11", "referenceDate": "2026-04-30"},
        {"학교ID": "B2", "학교명": "누리중학교", "학교급구분": "중학교", "위도": "37.5", "경도": "127.0"},
        {"schoolId": "B3", "schoolNm": "좌표없음고", "latitude": "", "longitude": ""},
        {"schoolId": "B4", "schoolNm": "바다고", "latitude": "0", "longitude": "0"},
    ])  # fmt: skip
    assert [r[0] for r in rows] == ["B1", "B2"]
    assert (
        rows[0][2] == "초등학교" and rows[0][7:9] == (127.11, 37.39) and rows[0][9] == "2026-04-30"
    )
    assert rows[1][2] == "중학교" and rows[1][6] is None
