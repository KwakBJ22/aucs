"""감정평가 요항(물건상세 aeeWevlMnpntLst) → 화면 요점 · 위험 사실 (11/4 평가사 쪽 사용 허락).

법원 물건상세에 실린 「감정평가요항표」 요약 글을 읽어
1) 화면에 보일 요점(이름 붙인 짧은 글 — 법원 글 그대로, 11/12 대표님)과
2) 위험 신호 · 추천 점수가 읽는 사실(맹지 · 좁은 길 · 개발제한구역 · 교육환경보호구역 · 토지거래허가구역 · 과밀억제권역 · 역 가까움 …)
을 만든다. 순수 함수 — DB·네트워크를 쓰지 않음.
"""

import html
import re
from typing import Any

from aucs_rules.result import RuleResult, Status

RULE_ID = "APPRAISAL-01"

# 요항 코드 → 이름(화면 순서대로). 같은 이름 코드는 한 칸으로 합침.
LABELS: dict[str, str] = {
    "00083001": "위치·주변",
    "00083003": "교통",
    "00083004": "길",
    "00083005": "길",
    "00083006": "쓰는 모습",
    "00083008": "땅 모양",
    "00083009": "땅 모양",
    "00083011": "토지 이용 계획",
    "00083015": "건물 구조",
    "00083017": "설비",
    "00083013": "제시외 건물",
    "00083018": "제시외 건물",
    "00083014": "서류와 다른 점",
    "00083026": "임대관계·그 밖",
}
ORDER = list(dict.fromkeys(LABELS.values()))
MAX_CHARS = 600  # 임대관계 칸은 임차인 열 명분이 들어오기도 함 — 화면에는 앞부분만

_EMPTY = re.compile(r"^[\s\-.·:()○ㅡ]*((해당\s*사항\s*)?없\s*음|해당\s*없음|무)?[\s\-.·:()○ㅡ]*$")
# 「서류와 다른 점」이 차이가 없다는 글(11/23 — 「없습니다.」「공부와의 차이는 없습니다.」「특이사항은 없었습니다.」
# 「물적 동일성이 인정됨.」 등이 차이 있음(T10 확인 필요)으로 잡히던 것). 「…이나 …다름」처럼 차이를 적은 글은 남김.
_NO_DIFF = re.compile(r"(없\s*(음|습\s*니\s*다|었\s*습\s*니\s*다|다)|동일성이\s*인정\s*됨?)[\s.]*$")
_HAS_DIFF = re.compile(r"다름|다르|상이|차이가\s*있|불일치|이나\s|으나\s|이나,|으나,")
_ATTACH_ONLY = re.compile(r"^\s*(별첨|후면|첨부)[^.]*참조\.?\s*$")


def clean(text: str | None) -> str:
    """법원 글의 &amp;quot; 같은 겹친 기호 · <br> · 줄바꿈을 풀어 한 줄로."""
    t = str(text or "")
    for _ in range(3):  # &amp;apos; 처럼 두 번 감싼 것까지
        u = html.unescape(t)
        if u == t:
            break
        t = u
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"\s*\n\s*", " ", t.replace("\r", ""))
    return re.sub(r"\s{2,}", " ", t).strip().strip('"').strip()


def parse_points(lst: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    """요항 목록 → [{label, text}] (빈 칸 · 「없음」 · 「별첨 참조」만인 칸은 뺌, 11/12 — 다른 업체처럼 가리지 않음)."""
    by_label: dict[str, list[str]] = {}
    for e in sorted(
        lst or [],
        key=lambda x: (str(x.get("aeeWevlMnpntItmCd")), int(x.get("aeeWevlMnpntDtlSeq") or 0)),
    ):
        label = LABELS.get(str(e.get("aeeWevlMnpntItmCd") or ""))
        t = clean(e.get("aeeWevlMnpntCtt"))
        if not label or not t or _EMPTY.match(t) or _ATTACH_ONLY.match(t):
            continue
        if label == "서류와 다른 점" and _NO_DIFF.search(t) and not _HAS_DIFF.search(t):
            continue
        if t not in by_label.setdefault(label, []):
            by_label[label].append(t)
    out = []
    for k in ORDER:
        if k in by_label:
            t = " ".join(by_label[k])
            out.append(
                {
                    "label": k,
                    "text": t if len(t) <= MAX_CHARS else t[: MAX_CHARS - 1].rstrip() + "…",
                }
            )
    return out  # fmt: skip


_STATION = re.compile(r"['\"‘’“”]?([가-힣A-Za-z0-9]{1,12}역)(?![가-힣])")
_NOT_STATION = (
    "지역",
    "구역",
    "권역",
    "영역",
    "전역",
    "일역",
    "역세",
    "광역",
    "시역",
    "해역",
    "유역",
    "경역",
)
_ROAD_W = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[~\-]\s*(\d+(?:\.\d+)?))?\s*(?:m|M|미터|ｍ)")


def _station(t: str) -> str | None:
    """역 이름 하나(「사우역」). 「지역·구역」 같은 말은 뺌."""
    for m in _STATION.finditer(t):
        name = m.group(1)
        if name.endswith(("지하철역", "전철역", "기차역")):
            continue
        if (
            len(name) >= 2
            and not name.endswith(_NOT_STATION)
            and not any(w in name for w in _NOT_STATION)
        ):
            return name
    return None


def _max_road_m(t: str) -> float | None:
    """길 글에서 가장 넓은 길 폭(m). 「노폭 약 2~3m」 → 3."""
    ws = [float(b or a) for a, b in _ROAD_W.findall(t)]
    ws = [w for w in ws if 0 < w < 100]
    return max(ws) if ws else None


_ZONE = re.compile(
    r"(?<![가-힣])(?:주택재개발|주택재건축|도시환경|재개발|재건축)?정비구역(?:\(([^()]*)\))?(?=[<,.·;]|$|\(|임|[및과와])"
)


def plan_zone(plan: str | None) -> str | None:
    """토지 이용 계획 글(필지의 지역 · 지구 목록)에서 정비사업 지정을 읽음(11/14 — 「구역 안」 판정).

    'zone'     정비구역 · 재정비촉진구역 — 도시정비법 구역 안(조합원 자격을 따질 곳)
    'planned'  정비예정구역 · 정비구역(입안) — 아직 구역 지정 전
    'district' 재정비촉진지구만 — 지구 안이지만 촉진구역인지는 모름(존치구역일 수 있음)
    주거환경개선사업 정비구역(조합이 없음) · 해제된 구역 · 「정비구역의 지정이 있는 경우」 같은 설명 글은 뺌.
    """
    t = re.sub(r"\s", "", plan or "")
    if not t:
        return None
    out = None
    for m in _ZONE.finditer(t):
        note = m.group(1) or ""
        if "주거환경개선" in note or "해제" in note:
            continue
        if "입안" in note or "예정" in note:
            out = out or "planned"
            continue
        return "zone"
    if re.search(r"재정비촉진구역(?![가-힣]*해제)", t):
        return "zone"
    if out or "정비예정구역" in t:
        return "planned"
    if re.search(r"재정비촉진지구(?!기타)", t):
        return "district"
    return None


def plan_zone_of_parcel(uses: list[dict[str, Any]] | None) -> str | None:
    """브이월드 토지이용계획(필지에 걸린 지역 · 지구 목록)으로 같은 판정(11/14 — 감정평가서가 없는 물건).
    uses: [{'name': '정비구역', 'incl': '포함'}] — 「접함」(옆 필지)은 구역 안이 아님."""
    names = [str(u.get("name") or "") for u in uses or [] if u.get("incl") != "접함"]
    return plan_zone(", ".join(names))


_VAGUE_ZONE = {
    "도시지역",
    "도시지역기타",
    "도시지역미지정",
    "도시관리계획 입안중",
    "관리지역미분류",
}


def land_plan_of_parcel(uses: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """브이월드 토지이용계획에서 용도지역과 도시계획시설(11/15 — 이미 받아 둔 자료에서 꺼냄).
    uses: [{'code': 'UQA122', 'name': '제2종일반주거지역', 'incl': '포함'}] — 「접함」(옆 필지)은 뺌.
    → {'zones': ['제2종일반주거지역'], 'facilities': [{'name': '소로2류(폭 8m~10m)', 'incl': '저촉'}]} 또는 None.
    용도지역 = UQA(도시지역) · UQB(관리지역), 도시계획시설 = UQS(도로 · 철도 · 주차장) · UQT(공원 · 녹지 · 광장)."""
    zones: list[str] = []
    fac: dict[str, str] = {}
    for u in uses or []:
        code, name, incl = str(u.get("code") or ""), str(u.get("name") or ""), u.get("incl")
        if incl == "접함" or not name:
            continue
        if code[:3] in ("UQA", "UQB"):
            if name not in _VAGUE_ZONE and name not in zones:
                zones.append(name)
        elif code[:3] in ("UQS", "UQT") and fac.get(name) != "저촉":
            fac[name] = "저촉" if incl == "저촉" else "포함"
    if not zones and not fac:
        return None
    return {"zones": zones, "facilities": [{"name": k, "incl": v} for k, v in fac.items()]}


# 토지이용계획 코드 → 위험 신호가 읽는 사실(11/15) — 감정평가 요항 글에 없어도 필지 자료로 채움
_PARCEL_FACTS = {"UDV100": "greenbelt", "UQQ600": "land_permit_area", "UBA100": "overcrowded"}


def parcel_facts(uses: list[dict[str, Any]] | None) -> dict[str, bool]:
    """브이월드 토지이용계획에서 개발제한구역 · 토지거래허가구역 · 과밀억제권역(이 필지에 걸린 것만 — 「접함」은 뺌).
    → {'greenbelt': True, …} 있는 것만. 자료가 없으면 빈 묶음(「모름」)."""
    out: dict[str, bool] = {}
    for u in uses or []:
        k = _PARCEL_FACTS.get(str(u.get("code") or ""))
        if k and u.get("incl") != "접함":
            out[k] = True
    return out


def appraisal_facts(points: list[dict[str, str]]) -> RuleResult:
    """요점 글 → 위험 신호 · 추천이 읽는 사실 묶음. 글이 없으면 빈 묶음(「모름」 — 없다고 보지 않음)."""
    p = {x["label"]: x["text"] for x in points}
    plan, road = p.get("토지 이용 계획", ""), p.get("길", "")
    near, other = f"{p.get('위치·주변', '')} {p.get('교통', '')}", p.get("임대관계·그 밖", "")
    f: dict[str, Any] = {}
    ev: list[dict[str, Any]] = []
    if not points:
        return RuleResult(f, Status.UNKNOWN, RULE_ID, ev)
    if re.search(r"토지\s*거래\s*(계약에\s*관한\s*)?허가\s*구역", plan):
        f["land_permit_area"] = True
        ev.append({"land_permit_area": "토지 이용 계획"})
    if re.search(r"개발\s*제한\s*구역", plan) and not re.search(
        r"개발\s*제한\s*구역\s*(해제|밖)", plan
    ):
        f["greenbelt"] = True
    if re.search(
        r"교육\s*환경\s*보호|상대\s*보호\s*구역|절대\s*보호\s*구역|학교\s*환경\s*위생", plan
    ):
        f["edu_protect"] = True
    if "과밀억제권역" in plan:
        f["overcrowded"] = True
    if pz := plan_zone(plan):
        f["plan_zone"] = pz
        ev.append({"plan_zone": "토지 이용 계획"})
    blind = f"{road} {other}"
    if "맹지" in blind:
        # 「지적도상 맹지이나 현황 도로와 접함」은 확인 필요, 그냥 「맹지임」은 길 없음
        f["no_road"] = (
            "check" if re.search(r"맹지[^.]*(이나|이지만|나)[^.]*(현황|사실상)", blind) else "yes"
        )
    if (w := _max_road_m(road)) is not None:
        f["road_max_m"] = w
        if w < 4:
            f["narrow_road"] = True
    if p.get("제시외 건물"):
        f["extra_building_text"] = True
    if p.get("서류와 다른 점"):
        f["doc_diff_text"] = True
    if re.search(r"임대\s*관계[^.]*(미상|불명|조사하지\s*못|확인\s*불가)|폐문", other):
        f["lease_unknown_appraisal"] = True
    if st := _station(near):
        f["near_station"] = st
    if re.search(r"초등학교", p.get("위치·주변", "")):
        f["near_school"] = True
    # 위반건축물(11/18): 감정평가 요항에 「건축물대장상 위반건축물로 등재」가 자주 적힘(명세서 비고에는 없는 물건도) —
    # 「관련 없음 · 해당 없음 · 해제 · 해소 · 말소」가 같은 문장에 있으면 뺌
    for s in re.split(r"[.\n]", " ".join(p.values())):
        if re.search(r"위반\s*건축", s) and not re.search(
            r"관련\s*없|해당\s*없|아님|해제|해소|말소", s
        ):
            f["illegal_building"] = True
            ev.append({"illegal_building": "감정평가 요항"})
            break
    return RuleResult(f, Status.ESTIMATED, RULE_ID, ev)
