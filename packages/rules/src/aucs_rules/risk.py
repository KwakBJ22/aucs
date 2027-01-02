"""위험 신호 (04탭 6절·11절). 자료가 없어 검사 못 한 신호는 「없음」이 아니라 「모름」.

치명(fatal): 선순위 임차인 인수·유치권·법정지상권·지분 매각·대항력 있는 임차권등기 — 점수로 상쇄하지 않음.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from aucs_rules.calc import tax_kind
from aucs_rules.fmt import man_text
from aucs_rules.redev_member import member_transfer
from aucs_rules.result import Status


def is_land_or_house(usage_text: str | None) -> bool:
    """땅 · 단독 · 다가구 · 공장처럼 땅을 통째로 사는 물건인지(길 · 도시계획시설 신호가 뜻이 있는 물건)."""
    return bool(_LAND_OR_HOUSE.search(usage_text or ""))


LEVEL_ORDER = {"fatal": 0, "high": 1, "mid": 2, "low": 3, "info": 4}


@dataclass(frozen=True)
class Signal:
    rule_id: str
    level: str
    title: str
    status: Status
    evidence: list[dict[str, Any]] = field(default_factory=list)
    ftype: str | None = None  # 실패 유형 T1~T11 (아래 FAILURE_TYPES)


# 낙찰자가 실제로 손해를 본 길을 11가지로 묶은 것. 화면에는 걸린 유형만, PC 전문가 보기는 전체.
FAILURE_TYPES = {
    "T1": "선순위 임차인·전세권을 떠안음",
    "T2": "배당요구 기한을 넘긴 임차인",
    "T3": "상가 임차인 보증금 한도 초과",
    "T4": "세금이 먼저 배당됨",
    "T5": "낙찰 뒤 권리가 바뀜",
    "T6": "입찰표 금액 실수",
    "T7": "재개발·재건축 조합원 자격",
    "T8": "토지·건물 따로 · 대지권",
    "T9": "허가·자격이 필요한 물건",
    "T10": "숨은 비용(관리비·위반건축물 등)",
    "T11": "값어치·대출·자금",
}
RULE_TYPE = {
    "risk.senior_tenant": "T1", "risk.tenant_power": "T1", "risk.prior_rights": "T1", "risk.lease_reg": "T1", "risk.tenant_doubt": "T1", "risk.tenant_unlisted": "T1",
    "risk.tenants_unknown": "T1", "risk.family": "T1", "risk.lease_reg_released": "T1", "risk.superficies_released": "T1",
    "risk.late_claim": "T2", "risk.commercial_over": "T3", "risk.tax_first": "T4",
    "risk.small_base_mortgage": "T5", "risk.stop": "T5", "risk.resale": "T6",
    "risk.duplicate": "T5", "risk.plan_facility": "T11",  # 11/15 중복경매 · 도시계획시설
    "risk.redev_member": "T7", "risk.redev_note": "T7", "risk.redev_cash": "T7", "risk.redev_levy": "T7", "risk.redev_none": "T7", "risk.no_relocation": "T7", "risk.partial": "T8", "risk.land_right": "T8",
    "risk.superficies": "T8", "risk.share": "T8", "risk.farmland": "T9", "risk.special_corp": "T9",
    "risk.illegal": "T10", "risk.grave": "T8", "risk.neighborhood_villa": "T10", "risk.old": "T10", "risk.lien": "T10",
    "risk.over_cost": "T11", "risk.no_loan": "T11",
    # 감정평가 요항(11/4)
    "risk.greenbelt": "T9", "risk.edu_zone": "T9", "risk.permit_exempt": "T9",
    "risk.old_appraisal": "T11", "risk.no_road": "T11", "risk.narrow_road": "T11", "risk.extra_building": "T8", "risk.doc_diff": "T10",
}  # fmt: skip


_HOUSING_WORDS = re.compile(r"(다세대|연립|다가구|단독|주택|빌라|아파트)")
_LAND_OR_HOUSE = re.compile(r"(대지|임야|잡종지|토지|단독|다가구|공장|창고|^\s*전\b|^\s*답\b)")
_COMMERCIAL = re.compile(r"(근린|상가|판매|점포)")
_SPECIAL_CONDITION = re.compile(r"(대항력\s*[은을]?\s*포기|주택도시보증공사|HUG|일괄매각|제시외)")
_RELEASED_WORDS = re.compile(r"대항력\s*[은을]?\s*포기|주택도시보증공사|HUG")


# 1/1 제시외 — 비고가 「매각 제외」인지 「포함」인지(수목만 말한 것은 건물 이야기가 아님). 둘 다 · 둘 다 아니면 지금 글
_EXTRA_OUT = re.compile(
    r"제시\s*외(?!\s*수목)[^.。]{0,60}?매각\s*(?:에서\s*)?제외"
    r"|매각\s*(?:에서\s*)?제외(?:하는|되는|한)?\s*제시\s*외(?!\s*수목)"
)
_EXTRA_IN = re.compile(r"제시\s*외(?!\s*수목)[^.。]{0,60}?포함(?!\s*(?:되|하)지\s*(?:않|아니))")
# 1/2 「제시외」 말 없이 「컨테이너 1동, 묘목 … 각 매각 제외」로만 적는 곳(B000252-2025타경485-1)
_THING = r"(?:컨테이너|묘목|비닐\s*하우스|농막|적치물|창고|정자(?!동)|화장실)"
_THING_OUT = re.compile(
    _THING + r"[^.。]{0,80}?매각\s*(?:에서\s*)?제외(?!\s*(?:하|되)지)"
    r"|매각\s*(?:에서\s*)?제외(?:하는|되는|한)?[^.。]{0,40}?" + _THING
)
# 원상회복명령(농지법 제42조) — 「가능성 없음」은 아님
_RESTORE = re.compile(
    r"원상\s*(?:회복|복구)\s*(?:명령|이\s*발하여|을\s*명할)(?![^.。,]{0,15}?없(?!이|고))"
)


EXTRA_OUT_TITLE = "땅 위 물건은 매각에서 빠져요"


def extra_building_title(note: str) -> str:
    """제시외 건물 신호 글 — 비고에 빠지는지 들어가는지 적혀 있으면 그대로 말함."""
    out, inc = bool(_EXTRA_OUT.search(note)), bool(_EXTRA_IN.search(note))
    if not re.search(r"제시\s*외", note):
        out = bool(_THING_OUT.search(note))
    if out and not inc:
        return EXTRA_OUT_TITLE
    if inc and not out:
        return "제시외 건물도 매각에 들어가요"
    return "제시외 건물이 있어요 — 매각에 들어가는지 확인"


PRIOR_KINDS = ("전세권", "가등기", "가처분", "지상권", "지역권", "임차권", "근저당")


def prior_rights_title(texts: list[str]) -> str:
    """명세서 「소멸되지 않는 권리」 글에 실제로 나온 권리만(11/1 — 예전엔 넷을 다 늘어놓았음)."""
    t = " ".join(texts or [])
    kinds = [k for k in PRIOR_KINDS if k in t]
    if kinds == [
        "임차권"
    ]:  # 11/17 — 명세서 글이 「배당에서 전액 변제되지 아니하면 잔액을 매수인이 인수」
        return "선순위 임차권 — 배당에서 다 못 받은 보증금은 낙찰자가 떠안아요"
    title = f"선순위 {'·'.join(kinds)} 인수" if kinds else "매각으로 안 지워지는 권리 인수"
    if kinds == ["지상권"]:  # 1/1: 떠안는 것이 지상권뿐이면 쉬운 말로
        title = "낙찰자가 떠안는 지상권"
    # 11/26 대표님(한림타워 2025타경476): 지상권은 누가 · 어디까지 갖느냐(지하철 구분지상권 등)로 부담이 크게 다름
    # 12/3(성남 2024타경4973-6): 소유권이전청구권 가등기를 떠안으면 본등기 때 낙찰자가 소유권을 잃음 — 담보가등기는 아님
    if "가등기" in kinds and re.search(
        r"소유권\s*이전\s*(청구권)?\s*가등기|소유권\s*[을를]?\s*상실", t
    ):
        title += " — 가등기가 본등기되면 낙찰자가 소유권을 잃을 수 있어요"
    if "지상권" in kinds:
        title += " — 지상권자 · 범위는 등기부를 봐야 정확히 알 수 있어요"
    return title


def signals(f: dict[str, Any]) -> list[Signal]:
    """물건 사실(f)로 위험 신호 목록을 만듭니다. 키가 없으면 그 신호는 「모름」."""
    out: list[Signal] = []

    def add(
        rule_id: str, level: str, title: str, status: Status = Status.ESTIMATED, **ev: Any
    ) -> None:
        out.append(
            Signal(rule_id, level, title, status, [ev] if ev else [], RULE_TYPE.get(rule_id))
        )

    if f.get("senior_tenant_assumed"):
        add("risk.senior_tenant", "fatal", "선순위 임차인 보증금 인수")
    tp = f.get("tenant_power")
    # 확약(lease_reg_released)이 있으면 tenant_power 는 확약이 덮지 않는 세대만 셈해 들어옴(analyze)
    if tp and tp.get("check"):
        add("risk.tenant_power", "mid", "먼저 전입한 세대 1곳 — 임차인인지 · 보증금이 있는지 확인")
    elif tp and not (f.get("senior_tenant_assumed") or f.get("lease_registration_with_power")):
        # 11/25 점검: 전입일이 말소기준보다 앞선 임차인 — 비고에 「인수」가 없어도 대항력은 있음
        dep = f" · 보증금 {man_text(tp['deposit_krw'])}" if tp.get("deposit_krw") else ""
        if dep and tp.get("unknown_n"):  # 12/3: 아는 금액만 더한 것 — 모르는 세대가 있으면 그렇다고
            dep += f"(그 밖 {tp['unknown_n']}명은 보증금 모름)"
        # 12/3(부천 2025타경33015 — 보증금 7,900만 · 최저가 5,810만): 보증금이 최저가보다 많으면 어느 값에 사도
        # 보증금만큼은 들어감 → 떠안는 돈이 거의 확실해 「높음」(추천 · 가진 현금에서도 빠짐)
        over_min = bool(
            tp.get("deposit_krw")
            and tp.get("min_price_krw")
            and tp["deposit_krw"] >= tp["min_price_krw"]
        )
        if tp.get("multi_base"):
            title, lv = (f"목록마다 말소기준이 달라 먼저 전입했을 수 있는 임차인 {tp['n']}명{dep} — "
                         "매각물건명세서로 그 건물의 말소기준 확인"), "mid"  # fmt: skip
        elif not tp.get("lease_known", True):
            title, lv = (f"말소기준보다 먼저 전입한 세대 {tp['n']}곳 — 임차인인지 · 보증금이 있는지 "
                         "매각물건명세서 · 전입세대로 확인"), "mid"  # fmt: skip
        elif tp.get("unclaimed"):
            title, lv = (
                f"말소기준보다 먼저 전입한 임차인 {tp['n']}명{dep} — 배당요구가 없어 보증금을 떠안을 수 있어요 · 매각물건명세서 확인",
                "high",
            )
        else:
            title, lv = (
                f"말소기준보다 먼저 전입한 임차인 {tp['n']}명{dep} — 배당에서 다 못 받은 보증금은 떠안아요 · 매각물건명세서 확인",
                "mid",
            )
            if over_min:
                title, lv = (f"말소기준보다 먼저 전입한 임차인 {tp['n']}명{dep} — 보증금이 최저가보다 많아 낙찰가와 상관없이 "
                             "보증금만큼은 들어가요(모자란 돈은 낙찰자가 떠안음) · 매각물건명세서 확인"), "high"  # fmt: skip
        add("risk.tenant_power", lv, title, Status.NEEDS_CHECK, **tp)
    if f.get("lien_reported"):
        add("risk.lien", "fatal", "유치권 신고")
    if f.get("statutory_superficies"):
        add("risk.superficies", "fatal", "법정지상권 성립 여지")
    if f.get("is_share"):
        add("risk.share", "fatal", "지분 매각 — 공유자 우선매수")
    if lv := f.get("share_part"):  # 1/2: 일부 목록만 지분(법원 지분 칸)
        add("risk.share_part", lv, "일부 목록은 지분만 팔려요 — 매각물건명세서 확인", Status.NEEDS_CHECK)
    if f.get("share_unsure"):
        add("risk.share_unsure", "mid", "지분 매각일 수 있어요 — 매각물건명세서 확인", Status.NEEDS_CHECK)
    if f.get("fraud_first"):  # 전세사기피해자 지원 및 주거안정에 관한 특별법 제20조 · 제25조
        add("risk.fraud_first", "mid", "전세사기 피해자(또는 LH)가 같은 값에 먼저 살 수 있어요", Status.NEEDS_CHECK)
    if f.get("lease_registration_with_power"):
        add("risk.lease_reg", "fatal", "대항력 있는 임차권등기")
    if f.get("prior_assumed_rights"):
        add(
            "risk.prior_rights",
            "high",
            prior_rights_title(
                [f.get("prior_assumed_text") or ""] + list(f["prior_assumed_rights"])
            ),
            rights=f["prior_assumed_rights"],
        )
    if f.get("lease_reg_released"):  # 11/17 — 보증기관 말소동의: 떠안지 않음, 확인만
        add(
            "risk.lease_reg_released", "info",
            "선순위 임차권등기 — 임차인(채권자)이 대항력 포기 · 말소 동의를 확약해 떠안지 않아요 · 입찰 전 매각물건명세서 확인"
            if f.get("lease_reg_released_by") == "other"
            else "선순위 임차권등기 — 보증기관이 말소에 동의해 떠안지 않아요 · 입찰 전 매각물건명세서 확인",
            Status.CONFIRMED, text=f["lease_reg_released"],
        )  # fmt: skip
    if f.get("superficies_released"):  # 11/27 — 지상권자 말소 동의서: 떠안지 않음, 확인만
        add(
            "risk.superficies_released", "info",
            "선순위 지상권 — 지상권자가 말소에 동의해 떠안지 않아요 · 입찰 전 매각물건명세서 확인",
            Status.CONFIRMED, text=f["superficies_released"],
        )  # fmt: skip
    if f.get("land_or_building_only"):
        add("risk.partial", "high", "토지만 또는 건물만 매각")
    if f.get("unregistered_land_right"):
        add("risk.land_right", "mid", "대지권미등기·토지별도등기")
    if f.get("illegal_building"):
        add("risk.illegal", "mid", "위반건축물")
    if f.get("grave_right"):
        add("risk.grave", "mid", "무덤이 있는 땅 — 옮기지 못할 수 있어요")
    if f.get("farmland_permit"):
        add(
            "risk.farmland",
            "mid",
            "원상회복명령이 나올 수 있는 농지 — 농지취득자격증명이 나오는지 먼저 확인"
            if _RESTORE.search(f.get("note") or "")
            else "농지취득자격증명 필요",
        )
    # ── 감정평가 요항(11/4): 토지 이용 계획 · 길
    if f.get("greenbelt"):
        add("risk.greenbelt", "mid", "개발제한구역 — 새로 짓거나 용도를 바꾸기 어려워요")
    if f.get("edu_protect") and _COMMERCIAL.search(f.get("usage_text") or ""):
        # 교육환경 보호에 관한 법률 제9조 — 보호구역 안 금지 업종(유흥·숙박 등)
        add(
            "risk.edu_zone",
            "mid",
            "교육환경보호구역 — 들일 수 없는 업종이 있어요",
            Status.NEEDS_CHECK,
        )
    if f.get("land_permit_area"):
        # 부동산 거래신고 등에 관한 법률 제14조, 시행령 제11조 — 민사집행법에 따른 경매는 허가 예외
        add(
            "risk.permit_exempt", "info", "토지거래허가구역 — 경매로 사면 허가·실거주 의무가 없어요"
        )
    if f.get("no_road") == "yes":
        add("risk.no_road", "high", "맹지 — 길에 닿지 않아 집을 짓기 어려워요")
    elif f.get("no_road") == "check":
        add("risk.no_road", "mid", "지적도에는 맹지 — 실제로 드나드는 길 확인", Status.NEEDS_CHECK)
    if (pf := f.get("plan_facilities")) and is_land_or_house(f.get("usage_text")):
        # 토지이용계획의 도시계획시설(도로 · 공원 등)이 이 필지에 걸림(11/15) — 땅 · 단독만
        add(
            "risk.plan_facility",
            "mid",
            f"도시계획시설({' · '.join(pf[:2])})에 걸린 땅 — 그 부분은 건물을 못 지을 수 있어요",
            Status.NEEDS_CHECK,
            facilities=pf,
        )
    if f.get("narrow_road") and _LAND_OR_HOUSE.search(f.get("usage_text") or ""):
        # 건축법 제2조 제1항 제11호(도로 너비 4m) · 제44조(대지는 도로에 2m 이상 접해야)
        add("risk.narrow_road", "mid", "앞길이 4m보다 좁아요 — 새로 짓기 어려울 수 있어요",
            road_m=f.get("road_max_m"))  # fmt: skip
    if f.get("extra_building_text"):
        add(
            "risk.extra_building",
            "mid",
            extra_building_title(f.get("note") or ""),
            Status.NEEDS_CHECK,
        )
    # 1/2: 감정평가에 제시외 글이 없어도 비고에 「매각 제외」라 적혔으면 같은 글
    elif extra_building_title(f.get("note") or "") == EXTRA_OUT_TITLE:
        add("risk.extra_building", "mid", EXTRA_OUT_TITLE, Status.NEEDS_CHECK)
    if f.get("doc_diff_text"):
        add(
            "risk.doc_diff",
            "mid",
            "감정평가서에 서류와 실제가 다른 점이 있어요",
            Status.NEEDS_CHECK,
        )
    if (dt := f.get("doc_tenants")) and not (f.get("lease_reg_released") and dt.get("lease_only")):
        # 현황조사서에 임차인이 없는데(폐문 등) 법원 문건(송달 · 접수)에는 임차인 · 임차권자가 있음(11/24 —
        # 진행 물건 765건이 「임차인 없음」으로 보였음). 대항력은 모르니 확인 필요로만
        # 11/30 대표님: 현황조사서를 받기 전이면 「현황조사서에 없는」이라 하지 않음(서류가 없을 뿐)
        title = (
            f"법원 문건에 임차인 {dt['n']}명이 있어요 — 매각물건명세서 · 등기부로 확인"
            if dt.get("pre")
            else f"현황조사서에 없는 임차인 {dt['n']}명 — 법원 문건에 있어요 · 매각물건명세서 · 등기부로 확인"
        )
        add("risk.tenant_unlisted", "mid", title, Status.NEEDS_CHECK, n=dt["n"])
    # 12/3(강서 2026타경4644): 보증기관이 잔액 반환청구권을 포기 · 말소에 동의해 떠안지 않으면 가짜 임차인 · 세금 순위는
    # 낙찰자 몫이 아님(tenant_power 는 남은 세대로 따로 셈)(진행 수도권: 세금 1,389 · 가짜 의심 1,450물건이 함께 떴음)
    released = bool(f.get("lease_reg_released"))
    if (
        doubt := f.get("tenant_doubt")
    ) and not released:  # 가짜 임차인 의심(11/15) — 단정하지 않고 확인 필요로만
        add(
            "risk.tenant_doubt",
            doubt["level"],
            f"임차인이 진짜인지 확인 필요 — {doubt['reasons'][0]}",
            Status.NEEDS_CHECK,
            reasons=doubt["reasons"],
        )
    if f.get("family_tenant"):
        add("risk.family", "mid", "가족 임차인 의심 — 실제 임대차 확인")
    if f.get("claim_after_deadline"):
        add("risk.late_claim", "mid", "배당요구종기 뒤 권리신고")
    if f.get("rehab_or_bankrupt") and f.get("rehab_resumed"):
        # 11/24 수원 2025타경57005: 파산선고 뒤 속행 · 매각이 이미 열렸는데 맨 위에 「정지 가능」 — 떠안는 권리도 아님
        add("risk.rehab", "info", "회생·파산 문건 뒤에도 경매가 다시 진행됐어요 · 기일 바뀜만 확인")
    elif f.get("rehab_or_bankrupt"):
        add("risk.rehab", "mid", "회생·파산 — 정지 가능")
    if f.get("stop_attempts"):
        add("risk.stop", "mid", "정지·연기 신청 — 기일이 바뀔 수 있음")
    if f.get("duplicate_auction"):  # 문건에 「중복경매통지서」(11/15) — 민사집행법 §87
        add(
            "risk.duplicate",
            "info",
            "중복경매 — 다른 채권자도 경매를 신청했어요(앞 사건이 취하돼도 절차는 이어져요)",
        )
    bd = f.get("bid_deposit") or {}
    if f.get("resale") or bd.get("resale") or (bd.get("pct") or 10) > 10:
        # 11/29: 비율은 법원 글에 적힌 대로 · 앞 낙찰자 대금 미납(기일 목록)도 재매각
        head = (
            "재매각(앞 낙찰자가 대금을 안 냈어요)"
            if bd.get("unpaid")
            else ("재매각" if (f.get("resale") or bd.get("resale")) else "특별매각조건")
        )
        if bd.get("stated"):
            title = f"{head} — 입찰보증금이 최저가의 {bd['pct']}%예요 · 10%만 가져가면 무효"
            add("risk.resale", "mid", title, Status.CONFIRMED)
        else:
            add(
                "risk.resale",
                "mid",
                f"{head} — 입찰보증금은 보통 최저가의 20~30% · 매각공고로 비율 확인",
            )
    if f.get("creditor_changed"):
        add("risk.npl", "info", "채권자 바뀜")
    if f.get("claim_much_smaller_than_min"):
        add("risk.withdraw", "info", "취하 가능성")
    if f.get("documents_conflict"):
        add("risk.conflict", "high", "자료가 서로 다름", Status.NEEDS_CHECK)

    usage_code, usage_text = f.get("usage_code"), f.get("usage_text") or ""
    # 건축물대장(그 층 용도)이 있으면 그것으로, 없으면 용도 코드로 짐작(10/27)
    villa = f.get("villa_by_register")
    if villa == "confirmed":
        where = "이 호가" if f.get("villa_level") == "ho" else "이 층이"  # 11/16 전유부로 호까지
        add(
            "risk.neighborhood_villa", "high",
            f"근생빌라 — 건축물대장에 {where} 근린생활시설이에요(주택 대출·세금 확인)",
            Status.CONFIRMED, floor_uses=f.get("floor_uses"), unit_use=f.get("unit_use"),
        )  # fmt: skip
    elif villa == "mixed":
        add(
            "risk.neighborhood_villa", "mid",
            "이 층에 근린생활시설이 섞여 있어요 — 이 호의 용도 확인",
            Status.NEEDS_CHECK, floor_uses=f.get("floor_uses"),
        )  # fmt: skip
    elif villa != "clear" and usage_code == "21101" and _HOUSING_WORDS.search(usage_text):
        add("risk.neighborhood_villa", "mid", "근생빌라 의심 — 대출·위반건축물·세금 확인")
    # 0.19.5(11/17): 그 호 대장은 주택인데 법원 용도는 상가 · 오피스텔 등 — 취득세 · 대출은 주택 아닌 쪽으로 셈(calc.usage_for_kind)
    if (
        (uu := f.get("unit_use"))
        and tax_kind(uu) == "house"
        and tax_kind(usage_text) in ("other", "farm")
    ):
        add(
            "risk.use_mismatch", "mid",
            "건축물대장은 주택, 법원 용도는 주택 아님 — 실제 쓰임에 따라 취득세 · 대출이 달라요(주택 아닌 쪽으로 셈했어요)",
            Status.NEEDS_CHECK, unit_use=uu,
        )  # fmt: skip
    note = f.get("note") or ""
    # 보증기관 확약서는 위 신호가 풀어 말함 — 그 말만으로 「원문 확인」을 또 띄우지 않음(11/24)
    if f.get("lease_reg_released"):
        note = _RELEASED_WORDS.sub(" ", note)
    if m := _SPECIAL_CONDITION.search(note):
        add(
            "risk.special_condition",
            "high",
            "비고의 매각 조건 — 원문 확인",
            Status.NEEDS_CHECK,
            word=m.group(1),
        )
    if (approved := f.get("use_approval_date")) and (as_of := f.get("as_of")):
        if isinstance(approved, date) and (as_of - approved).days >= 365 * 30:
            add("risk.old", "mid", "사용승인 30년 이상 — 수선비·재건축 확인")
    # 감정가 저평가: 감정 1년 이상 지났고 감정가 < 실거래 시세 95% (경쟁이 붙어 낙찰가율이 높게 나옴)
    # 11/25: 지분 물건은 감정가가 지분 몫이라 단지 시세와 견주지 않음(진행 7건 — 시세의 7~30%로 「저평가」가 떴음)
    # 11/30 대표님(메인 검증 수원 2025타경57301): 같은 단지 실거래 1건(4,500만)으로 「더 높게 팔릴 수 있어요」를 냈는데
    #   3,900만 · 2,730만 회차에 아무도 안 씀 — 확실하지 않으면 내지 않음. 「시세보다 ○ 낮게」와 같은 기준(같은 단지 1년 3건+)
    if (
        (app := f.get("appraisal_krw"))
        and (mkt := f.get("market_price_krw"))
        and app < mkt * 0.95
        and not f.get("is_share")
        and f.get("market_trust", 1.0) >= 1.0
    ):
        ad, as_of0 = f.get("appraisal_date"), f.get("as_of")
        old = isinstance(ad, date) and isinstance(as_of0, date) and (as_of0 - ad).days >= 365
        if old or ad is None:
            add(
                "risk.low_appraisal", "info", "감정가가 추정 시세보다 낮아요 — 더 높게 팔릴 수 있어요",
                Status.ESTIMATED if old else Status.NEEDS_CHECK, ratio=round(app / mkt, 3),
            )  # fmt: skip
    # 오래된 감정(11/4): 가격시점에서 1년 넘게 지났으면 알림 — 저평가 신호가 이미 나왔으면 되풀이하지 않음
    ad1, as1 = f.get("appraisal_date"), f.get("as_of")
    if isinstance(ad1, date) and isinstance(as1, date) and (as1 - ad1).days >= 365:
        if not any(s.rule_id == "risk.low_appraisal" for s in out):
            years = (as1 - ad1).days // 365
            add("risk.old_appraisal", "info", f"감정한 지 {years}년 넘었어요 — 지금 값과 다를 수 있어요",
                Status.CONFIRMED, appraisal_date=str(ad1))  # fmt: skip
    if f.get("commercial_over_limit"):
        add(
            "risk.commercial_over",
            "high",
            "상가 임차인 보증금이 보호 한도를 넘어요 — 떠안을 수 있어요",
        )
    if (tb := f.get("tax_before_tenant")) and not f.get("lease_reg_released"):
        # "high"/"mid" — 법정기일 확인 전까지 세금이 먼저라고 봄(11/11). 보증기관이 포기 · 말소동의면 안 냄(12/3)
        add(
            "risk.tax_first",
            tb if tb in ("high", "mid") else "high",
            "세금이 임차인보다 먼저일 수 있어요 — 세금 법정기일을 확인하기 전엔 모자란 보증금을 떠안는다고 보세요",
            Status.NEEDS_CHECK,
        )
    if f.get("small_base_mortgage") and f.get("junior_tenant"):
        add(
            "risk.small_base_mortgage", "high",
            "말소기준 근저당이 작아요 — 낙찰 뒤 갚아 없어지면 임차인을 떠안을 수 있어요",
            Status.NEEDS_CHECK,
        )  # fmt: skip
    if f.get("redev_none"):
        add("risk.redev_none", "info", "법원 서류에 정비사업이 없다고 적혀 있어요")
    if (z := f.get("in_redev_zone")) and not f.get("redev_none"):
        kind = ""
        if isinstance(z, dict) and (z.get("biz_type") or z.get("stage")):
            kind = "(" + " · ".join(x for x in (z.get("biz_type"), z.get("stage")) if x) + ")"
        # 규제지역이면 낙찰자가 조합원이 되는지까지(REDEV-01, 11/13) — 아니거나 모르면 예전 한 줄
        mt = (
            member_transfer(
                z.get("biz_type"), z.get("stage"), f.get("regulated_area"), z.get("dates")
            )
            if isinstance(z, dict)
            else None
        )
        if isinstance(z, dict) and "가까운 구역" in (z.get("how") or ""):
            # 거리로 짐작해 이은 구역 — 그 구역의 단계로 조합원 자격을 가르지 않음(1/2)
            add(
                "risk.redev_member",
                "mid",
                "정비구역으로 나와요 — 어느 구역인지와 조합원 자격은 구청 · 조합에 확인",
                Status.NEEDS_CHECK,
                zone=z,
            )
        elif mt and mt.value:
            # 비고가 현금청산 · 여러 채 소유라고 하면 「조합원이 될 수 있어요」는 말하지 않음(1/2)
            if f.get("redev_cash") and "조합원이 될 수 있어요" in mt.value["title"]:
                mt.value["title"] = mt.value["title"].split(" — ")[0] + " — 조합원 자격은 조합에 확인"
            add(
                "risk.redev_member",
                "high" if mt.value["blocked"] else "mid",
                mt.value["title"],
                mt.status,
                zone=z,
                member=mt.value,
            )
        else:
            add(
                "risk.redev_member",
                "mid",
                # 토지 이용 계획에 정비구역으로만 나오고 어느 구역 · 단계인지 못 이은 물건(11/14)
                "정비구역 안 — 단계에 따라 낙찰받아도 조합원이 못 될 수 있어요(현금청산) · 조합에 확인"
                if isinstance(z, dict) and not kind
                else f"정비사업 구역{kind} — 조합원 자격·현금청산 확인",
                Status.NEEDS_CHECK,
                **({"zone": z} if isinstance(z, dict) else {}),
            )
    # 1/2: 현금청산 · 분담금 글은 정비구역 신호가 있어도 따로
    if f.get("redev_cash"):
        add("risk.redev_cash", "high", "낙찰받아도 조합원이 못 되거나 권리가 줄 수 있어요 — 조합에 확인", Status.NEEDS_CHECK)
    if f.get("redev_levy"):
        add("risk.redev_levy", "high", "분담금을 더 내야 할 수 있어요 — 금액은 매각물건명세서와 조합에 확인", Status.NEEDS_CHECK)
    # 그 밖의 정비사업 글 — 정비구역 신호나 위 두 글이 이미 있으면 두 번 내지 않음
    if (lv := f.get("redev_note")) and not f.get("redev_none") and not any(
        s.rule_id in ("risk.redev_member", "risk.redev_cash", "risk.redev_levy") for s in out
    ):
        add(
            "risk.redev_note",
            lv,
            "정비사업 구역 — 분담금과 조합원 자격을 조합에 확인하세요"
            if lv == "high"
            else "비고에 정비사업 글이 있어요 — 진행 단계를 구청 · 조합에 확인하세요",
            Status.NEEDS_CHECK,
        )
    if f.get("no_relocation"):
        add("risk.no_relocation", "high", "경매로 사면 이주 · 교환 대상에서 빠질 수 있어요", Status.NEEDS_CHECK)
    if f.get("special_corp_owner"):
        add(
            "risk.special_corp",
            "high",
            "학교·복지·의료법인 소유 — 관청 허가서를 못 내면 보증금을 잃을 수 있어요(특별매각조건 확인)",
        )
    if f.get("assumed_krw"):
        add("risk.no_loan", "mid", "떠안는 돈이 있어 대출이 어려워요 — 전액 현금 확인")
    if (cost := f.get("total_cost_krw")) and (mkt := f.get("market_price_krw")) and cost > mkt:
        add("risk.over_cost", "high", "총투입이 추정 시세보다 큼", gap_krw=cost - mkt)

    if "tenants_checked" in f and not f["tenants_checked"]:
        # 11/26 대표님: 손님 화면에 「미확인 · 모름」 금지 — 손님이 할 일로
        add(
            "risk.tenants_unknown",
            "info",
            "현황조사서가 법원에 올라오면 임차인을 정리해 드려요",
            Status.UNKNOWN,
        )
    # 1/2: 인수 경고만 나오는데 확약 글이 있으면 사실 한 줄 — 경고는 끄지도 낮추지도 않음
    if f.get("pledge_said") and not f.get("lease_reg_released") and any(
        s.rule_id in ("risk.senior_tenant", "risk.tenant_power", "risk.lease_reg")
        or (s.rule_id == "risk.prior_rights" and "임차" in s.title)
        for s in out
    ):
        add("risk.pledge_said", "info", "대항력을 포기한다는 글이 법원 서류에 있어요 — 이 임차인 것인지 명세서로 확인",
            Status.NEEDS_CHECK)  # fmt: skip
    return sorted(out, key=lambda s: LEVEL_ORDER[s.level])


def top_signal(sig: list[Signal]) -> Signal | None:
    """카드 신호등: 가장 높은 등급 하나."""
    return sig[0] if sig else None
