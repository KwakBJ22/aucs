"""법원 지분 칸 글 → 온전한 매각인지 지분 매각인지 (순수 함수, 1/2).

지분 칸 = 물건상세 gdsDspslObjctLst[].dspslStkCtt, 없으면 목록의 maejibun. 목록(토지 · 건물 한 건)마다
분수를 더해 0.995 이상이면 온전한 매각(부부 1/2 + 1/2).
"""

import re

_NUM = r"\d[\d,]*(?:\.\s?\d+)?"
# 「10분의 4」 「120,000분의 94,782」 「1.816분의 1.589」 · 「60/256」
_FRAC = re.compile(rf"({_NUM})\s*분\s*의\s*({_NUM})|(?<![\d./])({_NUM})\s*/\s*({_NUM})(?![\d./])")
# 「501분의 139 중 일부 (501분의 30)」 — 「중」 앞 분수는 원래 가진 몫이라 뺌
_OF_WHICH = re.compile(r"\s*(?:지분)?\s*중(?!\S*동)")
WHOLE = 0.995


def _n(s: str) -> float:
    return float(s.replace(",", "").replace(" ", ""))


def sold_part(text: str | None) -> float | None:
    """목록 하나의 지분 글 → 팔리는 몫(1 = 온전). 지분이라는데 분수가 없으면 None(단정하지 않음)."""
    t = " ".join((text or "").split())
    found = list(_FRAC.finditer(t))
    total = 0.0
    used = False
    for k, m in enumerate(found):
        if k + 1 < len(found) and _OF_WHICH.match(t, m.end()):
            continue
        den, num = (m[1], m[2]) if m[1] else (m[4], m[3])
        if not _n(den):
            continue
        total += _n(num) / _n(den)
        used = True
    if used:
        return 1.0 if total >= WHOLE else total
    return None if "지분" in t else 1.0


def share_state(lists: list[tuple[str | None, str | None]]) -> str | None:
    """목록들 [(지분 글, 목록 구분 01 토지 · 02 건물 · 03 집합건물)] →
    'all'(모든 목록이 지분) · 'land'(일부 지분, 그 일부가 모두 토지) · 'some'(일부 지분) ·
    'unsure'(지분이라는데 분수가 없음) · None(온전)."""
    parts = [(sold_part(text), kind) for text, kind in lists]
    shared = [kind for p, kind in parts if p is not None and p < 1]
    if parts and len(shared) == len(parts):
        return "all"
    if shared:
        return "land" if all(k == "01" for k in shared) else "some"
    return "unsure" if any(p is None for p, _ in parts) else None


# 공매는 지분 칸이 없어 제목 · 주소 글로(1/2). 「대지지분 23㎡」 같은 아파트 대지 몫은 지분 매각이 아님
ONBID_SHARE_LINE = "지분만 팔려요 — 나머지 주인과 나눠 가져요"


def onbid_share(title: str | None, address: str | None) -> bool:
    text = re.sub(r"대지\s*(권\s*)?지분", "", f"{title or ''} {address or ''}")
    return "지분" in text
