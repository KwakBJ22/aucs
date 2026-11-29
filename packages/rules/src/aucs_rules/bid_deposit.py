"""입찰보증금 비율(BID-DEP, 11/29) — 법원 비고 · 명세서 글에 적힌 비율과 기일 목록의 대금 미납으로.

11/29 끝난 물건 거꾸로 채점: 비고에 「특별매각조건 매수신청보증금 최저매각가격의 20%」만 있고 「재매각」 글자가 없는
진행 물건 301건을 10%로 셈(손님이 10%만 가져가면 입찰 무효) · 30%인 14건을 20%로 셈. 앞 낙찰자가 대금을 안 낸
물건(기일 목록 03/010)은 재매각.
"""

from __future__ import annotations

import re
from typing import Any

_KOR = {"이": 2, "삼": 3, "사": 4, "2": 2, "3": 3, "4": 4}
# 「매수신청보증금은 최저매각가격의 20%」 · 「매수보증금은 최저매각가격의 10분의 2」 · 「입찰보증금 최저가의 30%」
_PCT = re.compile(
    r"(?:매수\s*(?:신청\s*)?보증금|입찰\s*보증금|보증금\s*은\s*최저)[^.。\n]{0,40}?"
    r"(?:(\d{2})\s*(?:%|퍼센트|프로)|10\s*분\s*의\s*([2-4이삼사]))"
)
_RESALE = re.compile(r"재\s*매각")


def deposit_pct_of(text: str | None) -> int | None:
    """글에 적힌 입찰보증금 비율(%) — 없거나 10% 이하 · 50% 넘으면 None."""
    m = _PCT.search(re.sub(r"\s+", " ", text or ""))
    if not m:
        return None
    pct = int(m.group(1)) if m.group(1) else _KOR[m.group(2)] * 10
    return pct if 10 < pct <= 50 else None


def unpaid_in(dxdy: list[dict[str, Any]] | None) -> bool:
    """물건상세 기일 목록에 대금 미납(종류 03 · 결과 010)이 있으면 True — 앞 낙찰자가 대금을 안 냄."""
    return any(
        (e.get("auctnDxdyKndCd"), e.get("auctnDxdyRsltCd")) == ("03", "010") for e in dxdy or []
    )


def bid_deposit(note: str | None, unpaid: bool = False) -> dict[str, Any]:
    """{pct, resale, unpaid, stated}. stated = 법원 글에 비율이 적혀 있음. 재매각인데 비율이 없으면 20%로 봄(보통 20~30%)."""
    stated = deposit_pct_of(note)
    resale = bool(_RESALE.search(note or "")) or unpaid
    pct = stated or (20 if resale else 10)
    return {"pct": pct, "resale": resale, "unpaid": unpaid, "stated": stated is not None}


def deposit_krw(min_price_krw: int | None, pct: int | None) -> int | None:
    """최저가 × 비율, 원 단위 올림."""
    if not min_price_krw:
        return None
    return -(-min_price_krw * int(pct or 10) // 100)
