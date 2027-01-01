"""「얼마짜리인가」: 감정가·시세 차이 이유, 낙찰 예상 범위"""

from typing import Any

from aucs_rules.fmt import won
from aucs_rules.sale_rate import adjusted_rates, effective_failed, restarted

# 감정가가 같은 단지 시세의 이 범위 밖이면 시세 비교를 빼고 이유를 한 줄로 (10/19 대표님)
APPRAISAL_SANE = (0.55, 1.6)


# 명세서에 적히면 감정가가 낮게 잡히는 사정
SPEC_WORDS = [
    "위반건축",
    "대지권",
    "토지별도등기",
    "별도등기",
    "유치권",
    "법정지상권",
    "제시외",
    "지분",
    "맹지",
]


def pct_range(lo: float, hi: float) -> str:
    """「73~73%」처럼 같은 수가 되면 하나만(11/1)."""
    a, b = round(lo), round(hi)
    return f"{a}%" if a == b else f"{a}~{b}%"


def appraisal_gap(
    r: dict[str, Any], signals: list[dict[str, Any]], spec_txt: str = ""
) -> tuple[str, str] | None:
    """감정가가 시세와 크게 다를 때 (이유 종류, 안내). 이유는 명세서 비고란·신호로 찾음.

    종류: share(지분) / special(특별조건) / note(비고란 있음) / none(이유 모름)."""
    mkt, app = r.get("market"), r.get("appraisal_krw")
    if not mkt or not app or not mkt.get("price_krw"):
        return None
    ratio = app / mkt["price_krw"]
    if APPRAISAL_SANE[0] <= ratio <= APPRAISAL_SANE[1]:
        return None
    ids = {s.get("rule_id") for s in signals if s.get("status") != "모름"}
    if ratio < 1 and (r.get("is_share") or "risk.share" in ids):
        return (
            "share",
            "지분만 파는 물건이라 감정가도 지분 몫이에요 · 단지 시세와 바로 비교하면 안 돼요",
        )
    if ratio > 1 and "risk.special_condition" in ids:
        return "special", "전세 피해 주택이라 감정가가 실제 거래보다 높게 잡혔을 수 있어요"
    found = next((w for w in SPEC_WORDS if w in spec_txt), None)
    if ratio < 1 and found:
        return (
            "spec",
            f"명세서에 「{found}」 내용이 있어요 · 감정가가 낮게 잡힌 이유일 수 있어요(명세서 원문 보기)",
        )
    deal = f"감정가가 같은 단지 거래({won(mkt['price_krw'])})와 크게 달라요"
    if (r.get("note_masked") or "").strip():
        return "note", f"{deal} · 비고란 조건을 먼저 보세요(「무엇을 사나」)"
    return "none", f"{deal} · 다른 평형 거래일 수도 있어요"


# 예상 가운데 값 > 시세 × 1.1 인 지난 낙찰(입찰 전 값, 지분 · 특수 뺌): (전체, 예상보다 낮게 팔린 것) — 11/26 셈
OVER_MARKET_BASIS = (41, 20)


def worth(
    r: dict[str, Any],
    signals: list[dict[str, Any]],
    spec_txt: str = "",
    reduction_pct: float | None = None,
) -> tuple[str, list[str], Any]:
    """「얼마짜리인가」 한 줄과 경고 줄. 관할 법원 칸이 기준을 바꾸면 범위를 그만큼 옮깁니다(입찰가 산정 1C~1E)."""
    rate, court, peers = r.get("sale_rate"), r.get("court_cell"), r.get("local_peers")
    notes: list[str] = []
    mkt, app, mn = r.get("market"), r.get("appraisal_krw"), r.get("min_price_krw")
    gap = appraisal_gap(r, signals, spec_txt)
    if gap:
        notes.append(gap[1])
        mkt = None
    # 12/3 대표님: 시세 기준 ① · ② · ③ (분석 market_view). 예상 범위는 ①만, ② 는 사실 + 기준 한 줄, ③ 은 예상 없음
    mv = r.get("market_view") or {}
    ref = "같은 건물 시세" if mv.get("basis") == "same" else "주변 비슷한 집 시세"
    if (
        mv
        and not gap
        and mv.get("appraisal_gap_pct") is not None
        and not (
            mv["appraisal_gap_pct"] < 0
            and any(s.get("rule_id") == "risk.low_appraisal" for s in signals)
        )
    ):
        g = mv["appraisal_gap_pct"]
        notes.append(
            f"감정가가 {ref}({won(mv['ref_krw'])})보다 {abs(g)}% {'높아요' if g > 0 else '낮아요'}"
        )
    guide = mv.get("guide")
    guide_line = (
        f"최저가가 시세의 {guide['bucket']}인 물건은 지난 1년 시세의 {pct_range(guide['lo'], guide['hi'])}에 "
        f"낙찰됐어요({guide['n']}건)"
        if guide
        else None
    )
    if mv and mv.get("tier") != 1 and not rate:
        # ② · ③: 예상 금액 없이 사실만
        if mv.get("tier") == 2 and mv.get("min_pct") and not gap:
            if guide_line:
                notes.append(guide_line)
            return f"최저가는 {ref}의 {mv['min_pct']}%예요", notes, None
        if app and mn:
            if mn >= app:
                return "처음 나온 물건이에요(최저가 = 감정가)", notes, None
            return f"최저가는 감정가의 {round(mn * 100 / app)}%예요", notes, None
    # 「처음 나온 물건」은 최저가가 감정가 그대로일 때만 (유찰 수 자료가 빠진 물건이 있음)
    fc, pr = r.get("failed_count"), r.get("price_round")
    if restarted(fc, app, mn, pr):
        eff = effective_failed(fc, app, mn, pr)
        notes.append(
            f"법원 유찰 {fc}회 — 매각조건이 바뀌어 감정가부터 다시 시작했어요(최저가=감정가)"
            if eff == 0
            else f"법원 유찰 {fc}회 — 매각조건이 바뀌어 감정가부터 다시 시작했고, 지금 최저가는 그 뒤 "
            f"{eff}번 내린 값이에요 · 유찰 {eff}회 물건들과 견줬어요"
        )
    if (
        r.get("new_item")
        and (not app or not mn or mn >= app)
        and not (rate and rate.get("scope") == "market")
    ):
        if gap:  # 감정가를 그대로 믿기 어려운 신건 → 「비싸게 팔려요」라고 하지 않음
            return (
                "처음 나온 물건이에요 · 감정가가 시세와 크게 달라 아래 안내를 먼저 보세요",
                notes,
                None,
            )
        if mkt and mkt["price_krw"] < app:
            return (
                f"처음 나온 물건이지만 시세({won(mkt['price_krw'])})가 감정가보다 낮아요",
                notes,
                None,
            )
        if restarted(fc, app, mn, pr):
            return "감정가부터 다시 시작한 물건이라 처음 나온 물건처럼 보면 돼요", notes, None
        return "처음 나온 물건이라 보통 감정가보다 비싸게 팔려요", notes, None
    if not rate:
        return "비교할 낙찰 사례가 부족해요", notes, None
    market_based = rate.get("scope") == "market"  # ① 시세 기준(12/3)
    # 범위 셈은 추천·모아 보기와 같은 규칙 한 곳(sale_rate.adjusted_rates, 11/8)
    adj = adjusted_rates(rate, court, app, mn, reduction_pct) or {}
    lo, mid, hi = (
        adj.get("lo", rate["p25"]),
        adj.get("mid", rate["p50"]),
        adj.get("hi", rate["p75"]),
    )
    shift, below = adj.get("shift", 0.0), bool(adj.get("below"))
    if shift:
        notes.append(
            f"이 법원은 같은 조건에서 {abs(round(shift))}%p {'높게' if shift > 0 else '낮게'} 팔려요"
        )
    if peers and peers.get("warn"):
        notes.append(
            f"같은 구 최근 {peers['n']}건은 {pct_range(peers['lo'], peers['hi'])}에 팔렸어요"
        )
    if not gap and any(s.get("rule_id") == "risk.low_appraisal" for s in signals):
        notes.append("감정가가 시세보다 낮아 더 높게 팔릴 수 있어요")
    # 11/26 대표님(타워팰리스): 예상 가운데 값이 시세보다 10% 넘게 높으면 한 줄 — 입찰 전 값으로 되짚으면(sale_snapshots)
    # 이런 물건 41건 중 20건이 예상보다 낮게 팔렸음(범위 안 32%, 나머지 물건 41%). 숫자는 바꾸지 않고 알리기만
    if not market_based and mkt and app and app * mid / 100 > mkt["price_krw"] * 1.1:
        notes.append(
            f"예상 가운데 값이 시세({won(mkt['price_krw'])})보다 높아요 — "
            f"이런 물건은 지난 낙찰 {OVER_MARKET_BASIS[0]}건 중 {OVER_MARKET_BASIS[1]}건이 예상보다 낮게 팔렸어요"
        )
    ans = f"비슷한 물건은 감정가의 {pct_range(lo, hi)}에 낙찰됐어요"
    if market_based and guide:  # ① 시세 기준(12/3) — 범위는 답에, 근거만 한 줄
        notes.append(f"최저가가 시세의 {guide['bucket']}인 지난 1년 낙찰 {guide['n']}건 기준이에요")
    if adj.get("capped"):  # 이미 유찰된 값보다 높게 말하지 않음(11/8)
        ans = (
            f"{won(adj['cap_krw'])}에도 아무도 사지 않은 물건이라 "
            "최저가와 그 사이에서 낙찰될 것 같아요"
        )
    elif below:
        ans = "비슷한 물건이 이번 최저가보다 싸게 팔려서 최저가 근처에서 낙찰될 것 같아요"
    elif mkt and app:
        a, b = app * lo / mkt["price_krw"], app * hi / mkt["price_krw"]
        ans = f"시세의 {pct_range(a, b)}쯤에 낙찰될 것 같아요"
    return ans, notes, {**rate, "p25": lo, "p50": mid, "p75": hi, "court_shift": shift}
