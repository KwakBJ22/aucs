from aucs_rules.share import onbid_share


def test_onbid_share_1_2():
    assert onbid_share("경기도 가평군 청평면 청평리 616-8  (지분 2/3)", None)
    assert onbid_share(None, "김포시 대명리 375-18 (공유지분 2171분의 167.78)")
    assert not onbid_share("○○아파트 101동 (대지권 지분 23.1㎡)", "서울시 대지지분 포함")
    assert not onbid_share("○○아파트 101동 201호", None)
