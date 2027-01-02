"""매각물건명세서 칸 → 위험 신호 규칙(risk.signals)이 읽는 사실 (순수 함수).

명세서 칸: keep = 매각으로 소멸되지 않는 권리, superficies = 법정지상권 개요, remark = 비고.
「해당사항없음」「없음」은 없는 것으로 봅니다. 개발 기준이며 3단계 법률 검토 대상입니다.
"""

import re
from typing import Any

_NONE = re.compile(r"^\s*(해당\s*사항\s*없음|해당\s*없음|없음|-|\.)?\s*$")
_LAND_RIGHT = re.compile(r"대지권\s*미등기|대지권\s*없음|토지\s*별도\s*등기|별도\s*등기")
_LIEN = re.compile(r"유치권")
_SUPERFICIES = re.compile(r"법정\s*지상권|지상권")


# 1/1: 「위반건축물 … 본건과 관련 없음」 · 「별도등기 있으나 효력 없음」 · 「말소됨」은 위험이 아님(같은 문장 안 80자)
_VOID = re.compile(
    r"(?:(?!(?<![\d\s])[.。]).){0,80}?(?:본건(?:과|과는)?\s*(?:관련\s*없|무관)|효력\s*(?:이\s*)?없"
    r"|말소(?:됨|되었|된\s*상태|하였)|매각으로\s*(?:인하여\s*)?소멸)"
)
_ILLEGAL_WORD = re.compile(r"위반\s*건축|무단\s*(?:증축|증\s*·?\s*개축|개축)")


def _stated(rx: re.Pattern[str], text: str) -> bool:
    """그 말이 「관련 없음 · 효력 없음」 없이 한 번이라도 적혀 있는지."""
    return any(not _VOID.match(text, m.end()) for m in rx.finditer(text))


# 1/1 분묘: 무덤이 있다고 적혀 있으면 분묘기지권 말이 없어도 경고. 불분명 · 확인 안 됨 · 없음 · 옆 땅의 무덤은 아님
_GRAVE_HERE = re.compile(
    r"(?:\d+\s*(?:여\s*)?기|수\s*기|수십\s*(?:여\s*)?기|다수)(?:의)?\s*(?:제시\s*외\s*)?(?:유연\s*)?(?:분묘|평장묘)"
    r"|(?:분묘|평장묘|봉안묘|납골묘)[^.。]{0,25}?(?:\d+\s*(?:여\s*)?기|수\s*기|수십\s*(?:여\s*)?기)"
    r"|(?:분묘|평장묘|봉안묘|납골묘)(?:\s*등|\s*및\s*시설물)?(?:\([^)]{0,20}\))?(?:[가이를의]|\([^)]{0,20}\))?\s*(?:다수\s*)?(?:일부\s*(?:가\s*)?)?(?:소재|설치)"
)
# 그 말이 든 마디(앞 30자, 쉼표 뒤부터) · 바로 뒤에 있으면 「있다」가 아님
_GRAVE_NOT = re.compile(
    r"없|않|못|발견|확인되지|여부|가능|할\s*수|있을|경우|인접|인근|처럼|보이|배제|단정"
)
_GRAVE_NOT_AFTER = re.compile(r"\s*(?:등\s*)?(?:불분명|미상|확인|재확인|할)")
# 「묘비 없는 분묘」 · 「연고를 알 수 없는」 · 「구애됨이 없이 평가」의 「없」은 무덤이 없다는 말이 아님
_GRAVE_NOISE = re.compile(r"묘비\s*없는|연고(?:자)?를?\s*(?:알\s*수\s*)?없는|구애(?:됨)?(?:이)?\s*없이|['‘’\"]")
_GRAVE_CLAIM = re.compile(
    r"분묘\s*기지\s*권(?:(?!(?<![\d\s])[.。]).){0,40}?(?:성립(?!하지|되지|\s*(?:여지\s*)?없)|불분명|불명)"
)
_GRAVE_DOUBT = re.compile(
    r"분묘(?:(?!(?<![\d\s])[.。]).){0,30}?(?:없|발견|확인되지|존부|소재\s*여부|존재\s*여부|소재\s*가능|소재할|있을|존재하는\s*경우)"
    r"|인접(?:(?!(?<![\d\s])[.。]).){0,20}?분묘"
)
_SENTENCE = re.compile(r"(?<![\d\s])[.。]\s*| - |\* | (?=\d{1,2}\.\s?[가-힣(])")


def _grave(text: str) -> bool:
    """이 땅에 무덤이 있다고 적힌 글인지."""
    text = _GRAVE_NOISE.sub("", text)
    for s in _SENTENCE.split(text):
        for m in _GRAVE_HERE.finditer(s):
            before = s[max(0, m.start() - 30) : m.start()].split(",")[-1]
            after = re.split(r"[(,]", s[m.end() : m.end() + 12])[0]
            if not _GRAVE_NOT.search(before + m.group() + after) and not _GRAVE_NOT_AFTER.match(after):
                return True
    return bool(_GRAVE_CLAIM.search(text)) and not _GRAVE_DOUBT.search(text)


def _has(text: str | None) -> bool:
    return bool(text) and not _NONE.match(text or "")


# 11/27: 「임차권등기말소에 동의」 · 「말소동의서」 · 「말소하는 데 동의」도(진행 64건이 「인수」로 떴음)
_RELEASE = re.compile(r"말소\s*에?\s*동의|말소\s*하는\s*(것|데)\s*에?\s*동의|말소를\s*동의")
# 비고에만 적힌 보증기관 확약서(11/24 서울동부 2024타경57221 — 「소멸되지 않는 권리」 칸은 비고
# 「주택도시보증공사 … 대항력은 포기하며 … 임차권등기를 말소하는 데 동의한다는 확약서가 제출됨」)
_GUARANTOR = re.compile(r"주택도시보증공사|보증공사|서울보증|HUG|주택금융공사")
_PLEDGE = re.compile(
    r"대항력\s*[은을]?\s*포기|말소\s*하는\s*(것|데)\s*에?\s*동의|말소\s*에?\s*동의"
    r"|반환\s*청구권\s*[을은]?\s*포기"  # 11/25: 「잔액에 대한 임차보증금반환청구권을 포기하고 … 조건으로 매각」
)
_OTHER_RIGHTS = re.compile(r"전세권|가등기|가처분|지상권|지역권|근저당|유치권")
# 지상권자(대개 담보 지상권을 함께 잡은 채권자)가 말소 동의서를 냈으면 떠안지 않음(11/27 수원 2024타경83584 등 19건)
_NOT_SUP_RIGHTS = re.compile(r"전세권|가등기|가처분|지역권|근저당(?!\s*권자\s*겸)|유치권")


def spec_facts(spec: dict[str, Any] | None) -> dict[str, Any]:
    """명세서 → {illegal_building, unregistered_land_right, lien_reported, statutory_superficies,
    prior_assumed_rights, lease_registration_with_power, spec_note}. 명세서가 없으면 빈 묶음(그 신호는 「모름」 그대로)."""
    if not spec:
        return {}
    keep, sup = spec.get("keep"), spec.get("superficies")
    remark = " ".join(x for x in (spec.get("remark"), spec.get("item_remark")) if x)
    text = " ".join(x for x in (keep, sup, remark) if x)
    out: dict[str, Any] = {"spec_note": remark}
    if _stated(_ILLEGAL_WORD, text):
        out["illegal_building"] = True
    if _stated(_LAND_RIGHT, text):
        out["unregistered_land_right"] = True
    if _grave(f"{sup or ''}. {remark}"):
        out["grave_right"] = True
    if _LIEN.search(text):
        out["lien_reported"] = True
    if (
        _has(sup)
        and _SUPERFICIES.search(sup or "")
        and not re.search(r"성립\s*(여지\s*)?없", sup or "")
    ):
        out["statutory_superficies"] = True
    # 「주택임차권등기(다만 주택도시보증공사의 말소동의 확약서가 제출됨)」 — 보증기관이 말소에 동의해
    # 매수인이 떠안지 않음(11/17: 진행 물건 714건이 「선순위 임차권 인수」로 잘못 떴음). 임차권 말고 다른
    # 권리(전세권 · 가등기 · 가처분 · 지상권 …)가 함께 적혀 있으면 지금처럼 인수 신호를 냄
    if _has(keep) and _RELEASE.search(keep or "") and not _OTHER_RIGHTS.search(keep or ""):
        out["lease_reg_released"] = [re.sub(r"\s+", " ", keep or "")[:120]]
    elif (
        _has(keep) and _RELEASE.search(keep or "") and re.search(r"지상권\s*자", keep or "")
        and not _NOT_SUP_RIGHTS.search(keep or "")
    ):  # fmt: skip
        out["superficies_released"] = [re.sub(r"\s+", " ", keep or "")[:120]]
        if re.search(r"임차권\s*등기", keep or ""):
            out["lease_reg_released"] = out["superficies_released"]
    elif (
        not _has(keep) and _GUARANTOR.search(remark) and _PLEDGE.search(remark) and "확약" in remark
    ):
        out["lease_reg_released"] = [re.sub(r"\s+", " ", remark)[:120]]
    elif _has(keep):
        out["prior_assumed_rights"] = [re.sub(r"\s+", " ", keep or "")[:80]]
        # 12/3: 권리 종류는 글 전체에서 — 80자 안에서만 찾아 둘째 문장의 가등기 · 전세권이 제목에서 빠졌음
        # (성남 2024타경4973-6 「소유권이전청구권가등기 … 소유권을 상실」, 진행 수도권 31물건)
        out["prior_assumed_text"] = re.sub(r"\s+", " ", keep or "")
        # 「주택임차권등기는 배당에서 전액 변제받지 않으면 잔액을 매수인이 인수」 → 대항력 있는 임차권등기
        if re.search(r"임차권\s*등기", keep or "") and re.search(
            r"인수|매수인|말소되지\s*않", keep or ""
        ):
            out["lease_registration_with_power"] = True
    return out


# ── 법원 목록 비고 · 명세서 비고 글(11/24 종류별 검증) ─────────────────────────────
# 신호 규칙(risk)에 농취증 · 재매각 · 선순위 임차인 인수 칸이 있었으나 채우는 곳이 없었고, 유치권 · 법정지상권은
# 문건 · 명세서 칸에서만 찾아 비고에만 적힌 것을 놓쳤음(진행 수도권: 농취증 240 · 유치권 19 · 법정지상권 35 ·
# 대항력 있는 임차인 인수 29). 보증기관 「대항력 포기조건 매각」은 「확약」 글이 없어 말소동의로 못 봄(312).
# 철회 · 취하만 「신고 없어짐」으로 봄 — 배제 신청 · 「점유 없었으나」는 아직 다툼(11/24 재분석 뒤 글 확인)
_N_LIEN_NO = re.compile(r"유치권[^.。\n]{0,15}(철회|취하)")
_N_LIEN_OPEN = re.compile(r"불분명|행사\s*중|알\s*수\s*없")
_N_SUP = re.compile(r"법정\s*지상권")
_N_SUP_NO = re.compile(
    r"법정\s*지상권\s*(은\s*)?없|법정\s*지상권[^.。\n]{0,10}성립\s*(여지\s*)?(없|하지\s*않)"
)
_N_FARM = re.compile(r"농지\s*취득\s*자격\s*증명|농취증")
# 그 말 바로 뒤(15자 안)의 부정 — 12/20: 글 전체가 아니라 말마다 봄(의정부 2025타경71972 「3. 농지취득자격증명원 제출요 …
#   4. … 해당될 경우 농지취득자격증명 불필요」 — 4번 때문에 3번까지 꺼져 신호가 없었음, 진행 약 10건)
_N_FARM_NO = re.compile(r"[^.。\n]{0,15}?(불요|불필요|필요\s*(하지\s*)?(없|않)|미발급\s*대상)")
_N_RESALE = re.compile(r"재\s*매각")
# 1/1: 「대항력과 우선변제권 있는 임차인 있음. 매각대금으로 … 전액 변제되지 않으면 매수인이 … 인수함」 — 말 사이에 다른 말이
#   끼고 마침표 뒤에 인수가 나옴(진행 수도권 광주 등)
_N_SENIOR = re.compile(r"대항력[^.。\n]{0,20}?있는\s*(?:주택\s*)?임차인|선순위\s*임차인")
_N_ASSUME = re.compile(r"인수(?!\s*(?:(?:하|되)지\s*(?:않|아니)|사항\s*없|할\s*\S{0,6}\s*없))")
_N_PLEDGE_KIND = re.compile(r"확약|포기\s*조건\s*매각|포기서|조건\s*으로\s*매각")
# 보증기관 말고 확약을 내는 쪽(11/25 수원 2025타경58164 「신청채권자로부터 … 대항력은 포기하며 … 말소해 주겠다는 확약서」)
_N_PLEDGER = re.compile(r"임차인|임차권자|신청채권자|채권자")
_N_WAIVE_SALE = re.compile(
    r"대항력\s*포기\s*조건"
)  # 「특별매각조건(대항력포기조건)」 · 「대항력 포기조건 매각」


def _senior_assumed(text: str) -> bool:
    """대항력 있는 임차인을 낙찰자가 떠안는다는 글인지 — 「인수하지 않음 · 인수되지 않음」은 아님."""
    for m in _N_SENIOR.finditer(text):
        rest = text[m.end() : m.end() + 150]
        if re.match(r"\s*(?:은|이)?\s*없", rest):
            continue
        if "인수" in rest:
            if _N_ASSUME.search(rest):
                return True
        elif "매수인" in re.split(r"[.。]", rest)[0][:80]:
            return True
    return False


# 1/2 비고의 정비사업 글 — 「사업 없음」 같은 마디는 빼고, 조합설립인가 뒤(분담금 · 조합원 자격)면 high, 그 전이면 info
_REDEV = re.compile(r"재개발|재건축|가로\s*주택|모아\s*(타운|주택)|정비\s*(사업|구역)|재정비")
_REDEV_NONE = re.compile(
    r"사업\)?\s*(이|은)?\s*없|진행\s*단계가\s*없|미\s*선정|해당(되|하)지\s*(않|아니)|존치\s*(관리\s*)?구역"
    r"|추진\s*사항\s*(은\s*)?없|이력이\s*없|진행과\s*(는\s*)?(관계|관련)\s*(가\s*)?없|정비\s*사업이\s*아"
)
_REDEV_PRE = re.compile(
    r"조합\s*설립\s*(인가\s*)?이?\s*전|조합\s*설립\s*단계\s*미도래|후보지|지정\s*전|추진\s*위원회|동의서\s*징구"
    r"|설립(\s*인가)?을?\s*(위한\s*)?준비|설립\s*인가가\s*진행되지|설립\s*인가\s*신청|조합은?\s*구성되지"
)
_REDEV_DONE = re.compile(
    r"조합\s*설립\s*인가일|조합\s*설립\s*인가\s*[를을]?\s*(득|받|마친|완료|후)|사업\s*시행\s*(계획\s*)?인가|관리\s*처분"
)
_REDEV_HIGH = re.compile(
    r"분담금|분양\s*신청|조합원의?\s*(지위[를의]?\s*)?승계|현금\s*청산|조합\s*설립\s*인가"
    r"|사업\s*시행\s*(계획\s*)?인가|관리\s*처분|이주\s*(완료|준비)"
)
# 정비사업이 아닌 교환 · 이주 사업(B000240-2025타경843-1)
_NO_MOVE = re.compile(r"이주\s*대상자?에서\s*제외")


# 1/2 전세사기 피해자 · LH 우선매수 — 공유자 우선매수와 섞지 않음(그 말이 사이에 끼면 안 봄)
_GAP = r"(?:(?!공유자).){0,150}?"
_FRAUD_FIRST = re.compile(
    rf"전세\s*사기{_GAP}우선\s*매수|우선\s*매수{_GAP}(?:전세\s*사기|토지\s*주택\s*공사)|(?:토지\s*주택\s*공사|LH){_GAP}우선\s*매수"
)


# 1/2 확약(대항력 포기 · 말소 동의)이 적혔는데 말소동의로는 못 본 글 — 경고는 그대로 두고 사실만 더함
_PLEDGE_ANY = re.compile(
    r"대항력\s*[은을]?\s*(포기|행사하지\s*(아니|않))|말소\s*에?\s*동의|말소\s*하는\s*(것|데)\s*에?\s*동의"
    r"|반환\s*(청구권|채권)\s*[을은]?\s*포기"
)
_PLEDGE_VOID = re.compile(r"허가하지\s*(아니|않)|불허|포기하지")


# 1/2 정비구역 신호가 있어도 따로 알릴 비고 글 — 「현금청산 여부 확인」처럼 묻기만 한 글은 아님
_REDEV_CASH = re.compile(
    r"현금\s*청산\s*(의\s*)?대상(?!\s*(자\s*)?(인지\s*)?(여부|인지))|다\s*물권(?!\S*\s*여부)"
    r"|다른\s*(부동산|주택|물건)\s*(도|을|를)\s*(함께\s*)?소유|\d+\s*(개|채)의?\s*(구분\s*건물|부동산|주택)을?\s*소유"
)
_REDEV_LEVY = re.compile(r"분담금(?!\s*(은|이)?\s*없)|조합원\s*분양\s*가")


# 1/2 법원 서류가 「정비사업 없음」이라고 한 글 — 토지이용계획으로 이은 구역보다 이것을 따름(B000215-2026타경50353-1)
_REDEV_NONE_SAID = re.compile(
    r"존치\s*(관리\s*)?구역|정비\s*사업\)?\s*(의\s*)?(시행\s*)?(이력|진행\s*단계)?\s*(이|은|가)?\s*없"
    r"|(정비|재개발|재건축)\s*(사업\s*)?(예정\s*)?구역(이|은)?\s*아(님|닙니|니)"
)


def redev_level(text: str) -> str | None:
    """비고 글의 정비사업 단계 → 'high' / 'info' / None(사업 없음 · 말 없음)."""
    text = re.sub(r"도로\s*정비\s*사업", "", text)
    live = [s for s in _SENTENCE.split(text) if not _REDEV_NONE.search(s)]
    if not any(_REDEV.search(s) for s in live):
        return None
    body = " ".join(live)
    if _REDEV_PRE.search(body) and not _REDEV_DONE.search(body):
        return "info"
    return "high" if _REDEV_HIGH.search(body) else "info"


def note_facts(note: str | None, have: dict[str, Any] | None = None) -> dict[str, Any]:
    """비고 글(법원 목록 비고 + 명세서 비고) → 신호 사실. have = 이미 모은 사실(겹침 판단용)."""
    text = re.sub(r"\s+", " ", note or "")
    have = have or {}
    out: dict[str, Any] = {}
    if not text.strip():
        return out
    if any(_PLEDGE_ANY.search(s) and not _PLEDGE_VOID.search(s) for s in _SENTENCE.split(text)):
        out["pledge_said"] = True
    if _FRAUD_FIRST.search(text):
        out["fraud_first"] = True
    if lv := redev_level(text):
        out["redev_note"] = lv
    if _REDEV_NONE_SAID.search(text):
        out["redev_none"] = True
    if _REDEV.search(text):
        if _REDEV_CASH.search(text):
            out["redev_cash"] = True
        if _REDEV_LEVY.search(text):
            out["redev_levy"] = True
    if _NO_MOVE.search(text):
        out["no_relocation"] = True
    released = bool(have.get("lease_reg_released"))
    if (
        not released
        and not have.get("prior_assumed_rights")
        and (_GUARANTOR.search(text) or _N_PLEDGER.search(text))
        and _PLEDGE.search(text)
        and (_N_PLEDGE_KIND.search(text) or _N_WAIVE_SALE.search(text))
    ):
        released = True
        out["lease_reg_released"] = [text[:120]]
        # 11/25 수원 2025타경58164: 임차인 본인 · 신청채권자가 낸 확약도 같음 — 화면 글만 「보증기관」이 아니게
        if not _GUARANTOR.search(text):
            out["lease_reg_released_by"] = "other"
    # 1/1: 법원 목록 비고에만 적힌 위반건축물 · 대지권 미등기 · 별도등기 · 분묘
    if _stated(_ILLEGAL_WORD, text):
        out["illegal_building"] = True
    if _stated(_LAND_RIGHT, text):
        out["unregistered_land_right"] = True
    if _grave(text):
        out["grave_right"] = True
    if _LIEN.search(text) and (_N_LIEN_OPEN.search(text) or not _N_LIEN_NO.search(text)):
        out["lien_reported"] = True
    if _N_SUP.search(text) and not _N_SUP_NO.search(text):
        out["statutory_superficies"] = True
    if any(
        not _N_FARM_NO.match(text, m.end()) for m in _N_FARM.finditer(text)
    ):  # 부정이 안 붙은 말이 하나라도
        out["farmland_permit"] = True
    if _N_RESALE.search(text):
        out["resale"] = True
    if not released and _senior_assumed(text):
        out["senior_tenant_assumed"] = True
    return out
