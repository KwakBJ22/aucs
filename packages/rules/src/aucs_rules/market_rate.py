"""시세 기준 예상 낙찰(12/3 대표님 「작업해」).

감정가는 시세보다 높게 잡히는 일이 많고(지난 1년 낙찰: 감정가/시세 가운데 아파트 1.03 · 빌라 1.04~1.10 · 오피스텔 1.12,
위 10%는 1.17~1.53배) 감정가 기준 낙찰가율은 흩어짐이 큼. 낙찰가는 「최저가가 시세의 몇 %인가」로 훨씬 잘 갈림
(아파트 최저가/시세 65~80% → 낙찰가/시세 82~92%, 357건). 그래서

  ① 같은 건물 시세가 믿을 만함(1년 3건 이상, 시세 1단계): 같은 종류 · 같은 「최저가/시세」 칸의 지난 1년 낙찰 → 시세의 몇 %
  ② 시세가 약함(1~2건) · 주변 비슷한 집만: 사실(감정가와 시세 차이 · 최저가/시세) + 기준 한 줄, 예상 금액은 안 냄
  ③ 시세 없음: 예상 칸 없음(감정가 · 최저가만) — 유찰 횟수를 빼서 섞어 세지 않음
"""

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import quantiles
from typing import Any

GUIDE_MIN = 10  # 칸 표본이 이보다 적으면 기준을 내지 않음
APPRAISAL_GAP_PCT = (
    10  # 감정가와 시세 차이가 이만큼 넘을 때만 「감정가가 시세보다 N% 높아요」(12/3 대표님)
)
EDGES = (0.5, 0.65, 0.8, 0.95)  # 최저가/시세 칸


@dataclass(frozen=True)
class MarketSale:
    """지난 낙찰 한 건 — 낙찰 순간 기록(sale_snapshots)의 그때 시세로."""

    sale_date: date
    kind: str  # apt · officetel · rowhouse
    min_krw: int
    market_krw: int
    win_krw: int


def bucket(ratio: float) -> int:
    """최저가/시세 → 칸 번호 0~4."""
    return sum(1 for e in EDGES if ratio >= e)


def bucket_label(b: int) -> str:
    lo = EDGES[b - 1] if b > 0 else None
    hi = EDGES[b] if b < len(EDGES) else None
    if lo is None:
        return f"{round(hi * 100)}% 아래"  # type: ignore[operator]
    if hi is None:
        return f"{round(lo * 100)}% 넘게"
    return f"{round(lo * 100)}~{round(hi * 100)}%"


def market_guide(
    sales: list[MarketSale],
    *,
    kind: str | None,
    min_krw: int | None,
    market_krw: int | None,
    as_of: date,
) -> dict[str, Any] | None:
    """같은 종류 · 같은 칸 지난 1년 낙찰가/시세의 25 · 50 · 75% 지점(%). 표본이 모자라면 None."""
    if not kind or not min_krw or not market_krw:
        return None
    b = bucket(min_krw / market_krw)
    since = as_of - timedelta(days=365)
    xs = sorted(
        s.win_krw / s.market_krw
        for s in sales
        if s.kind == kind and since <= s.sale_date <= as_of and s.market_krw > 0
        and bucket(s.min_krw / s.market_krw) == b
    )  # fmt: skip
    if len(xs) < GUIDE_MIN:
        return None
    q = quantiles(xs, n=4, method="inclusive")
    return {"lo": round(q[0] * 100, 1), "mid": round(q[1] * 100, 1), "hi": round(q[2] * 100, 1),
            "n": len(xs), "bucket": bucket_label(b)}  # fmt: skip


def market_view(
    *,
    appraisal_krw: int | None,
    min_price_krw: int | None,
    market: dict[str, Any] | None,
    near: dict[str, Any] | None,
    kind: str | None,
    sales: list[MarketSale],
    as_of: date,
    is_share: bool = False,
) -> dict[str, Any]:
    """① · ② · ③ 단계와 손님에게 보일 사실. 지분 물건은 단지 시세와 견주지 않음(③)."""
    ref, basis = None, None
    if not is_share and market and market.get("price_krw"):
        ref, basis = int(market["price_krw"]), "same"
    elif not is_share and near and near.get("p50_krw"):
        ref, basis = int(near["p50_krw"]), "near"
    if not ref:
        return {"tier": 3}
    tier = 1 if basis == "same" and str(market.get("level")) == "1" else 2  # type: ignore[union-attr]
    out: dict[str, Any] = {"tier": tier, "basis": basis, "ref_krw": ref}
    if appraisal_krw:
        gap = round((appraisal_krw / ref - 1) * 100)
        if abs(gap) >= APPRAISAL_GAP_PCT:
            out["appraisal_gap_pct"] = gap
    if min_price_krw:
        out["min_pct"] = round(min_price_krw * 100 / ref)
    g = market_guide(sales, kind=kind, min_krw=min_price_krw, market_krw=ref, as_of=as_of)
    if g:
        out["guide"] = g
    elif tier == 1:
        out["tier"] = 2  # 칸 표본이 모자라면 예상 금액은 내지 않음
    return out


def rates_from_view(view: dict[str, Any], appraisal_krw: int | None) -> dict[str, Any] | None:
    """① 물건만: 기준(시세의 %) → 예상 낙찰가율(감정가의 %) — 상세 · 계산 · 추천이 쓰는 sale_rate 모양 그대로."""
    g = view.get("guide")
    if view.get("tier") != 1 or not g or not appraisal_krw:
        return None
    ref = view["ref_krw"]

    def pct(x: float) -> float:
        r: float = round(ref * x / appraisal_krw, 1)
        return r

    return {"p25": pct(g["lo"]), "p50": pct(g["mid"]), "p75": pct(g["hi"]), "n": g["n"],
            "scope": "market", "relaxed": [], "small_sample": False}  # fmt: skip
