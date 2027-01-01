from aucs_workers.collectors.kapt import jibun_key, rows_of


def test_jibun_key_from_kapt_address():
    assert jibun_key("경기도 용인수지구 풍덕천동 687-1 수지우성그린빌") == "0687-0001"
    assert jibun_key("서울특별시 강남구 대치동 316 은마아파트") == "0316-0000"
    assert jibun_key("인천광역시 서구 마전동 산12-3 ○○") == "산0012-0003"
    assert jibun_key("주소 없음") is None


def test_rows_of_both_shapes():
    one = {"response": {"header": {"resultCode": "00"}, "body": {"item": {"kaptCode": "A1"}}}}
    many = {
        "response": {"body": {"items": [{"kaptCode": "A1"}, {"kaptCode": "A2"}], "totalCount": 207}}
    }
    bare = {"header": {}, "body": {"items": {"item": [{"kaptCode": "A3"}]}, "totalCount": "1"}}
    assert rows_of(one) == ([{"kaptCode": "A1"}], 0)
    assert (
        rows_of({"response": {"body": {"items": "", "item": {"kaptCode": "A9", "kaptAddr": "x"}}}})[
            0
        ][0]["kaptCode"]
        == "A9"
    )
    assert rows_of(many)[1] == 207 and len(rows_of(many)[0]) == 2
    assert rows_of(bare) == ([{"kaptCode": "A3"}], 1)
