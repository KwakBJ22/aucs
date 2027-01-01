"""물건 목록·지역 (공개) · 물건 상세 (로그인 · 이용권 · 횟수 한도 — services/access, 11/17)."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from aucs_api.auth.user import current_user_id
from aucs_api.services import (
    academy_live,
    access,
    docs,
    item_calc,
    item_detail,
    items,
    onbid_detail,
)

router = APIRouter()


def viewer(item_id: str, authorization: str = Header(default="")) -> str:
    """상세를 볼 수 있는 회원인지(로그인 401 · 이용권 402)."""
    uid = current_user_id(authorization)
    access.allowed(uid, item_id)
    return uid


Viewer = Annotated[str, Depends(viewer)]


@router.get("/items")
def get_items(
    sigungu: Annotated[list[str] | None, Query()] = None,
    max_cash: Annotated[int | None, Query(ge=0)] = None,
    sort: Annotated[str, Query(pattern="^(deadline|rate)$")] = "deadline",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    q: Annotated[str | None, Query(max_length=40)] = None,
    status: Annotated[str, Query(pattern="^(active|sold|withdrawn|all)$")] = "active",
    usage: Annotated[list[str] | None, Query()] = None,
    exclude: Annotated[list[str] | None, Query()] = None,
    only: Annotated[list[str] | None, Query()] = None,  # 이런 물건만(11/29)
    failed_min: Annotated[int | None, Query(ge=0, le=30)] = None,
    rate_max: Annotated[int | None, Query(ge=1, le=100)] = None,
    days_max: Annotated[int | None, Query(ge=0, le=365)] = None,
    area_min: Annotated[float | None, Query(ge=0)] = None,
    area_max: Annotated[float | None, Query(ge=0)] = None,
    price_max: Annotated[int | None, Query(ge=0)] = None,
    source: Annotated[str, Query(pattern="^(all|court|onbid)$")] = "all",
    homes: Annotated[int, Query(ge=0, le=2)] = 0,  # 가진 집 수 — 「필요한 현금」 대출 셈(11/9)
) -> dict[str, Any]:
    """진행 중 물건(items)과 끝난 사건(results). status 에 따라 한쪽 또는 둘 다."""
    out: dict[str, Any] = {"total": 0, "items": [], "results": [], "exact_item_id": None}
    if status in ("active", "all"):
        out.update(items.list_items(
            sigungu=sigungu or [], max_cash=max_cash, sort=sort, limit=limit, today=date.today(), q=q,
            extra={"usage": usage, "exclude": exclude, "only": only, "failed_min": failed_min,
                   "rate_max": rate_max, "days_max": days_max, "area_min": area_min, "area_max": area_max,
                   "price_max": price_max, "homes": homes},
            source=source,
        ))  # fmt: skip
    if status != "active":
        out.update(items.search_results(q=q, status=status, sigungu=sigungu or [], limit=limit))
    return out


@router.get("/items/map")
def get_items_map(
    w: Annotated[float, Query(ge=124, le=132)],
    s: Annotated[float, Query(ge=33, le=39)],
    e: Annotated[float, Query(ge=124, le=132)],
    n: Annotated[float, Query(ge=33, le=39)],
    sigungu: Annotated[list[str] | None, Query()] = None,
    max_cash: Annotated[int | None, Query(ge=0)] = None,
    usage: Annotated[list[str] | None, Query()] = None,
    exclude: Annotated[list[str] | None, Query()] = None,
    only: Annotated[list[str] | None, Query()] = None,
    failed_min: Annotated[int | None, Query(ge=0, le=30)] = None,
    rate_max: Annotated[int | None, Query(ge=1, le=100)] = None,
    days_max: Annotated[int | None, Query(ge=0, le=365)] = None,
    area_min: Annotated[float | None, Query(ge=0)] = None,
    area_max: Annotated[float | None, Query(ge=0)] = None,
    price_max: Annotated[int | None, Query(ge=0)] = None,
    homes: Annotated[int, Query(ge=0, le=2)] = 0,
    walk: Annotated[
        int | None, Query(ge=1, le=15)
    ] = None,  # 역세권 보기: 역까지 걸어서 N분 안(11/13)
    sold: Annotated[bool, Query()] = False,  # 최근 낙찰 사례 겹쳐 보기(11/13)
) -> dict[str, Any]:
    """지도 분석(11/12): 보이는 범위 안의 진행 물건 — 찾기와 같은 조건."""
    return items.map_items(
        bbox=(w, s, e, n), sigungu=sigungu or [], max_cash=max_cash, today=date.today(), walk=walk, sold=sold,
        extra={"usage": usage, "exclude": exclude, "only": only, "failed_min": failed_min,
               "rate_max": rate_max, "days_max": days_max, "area_min": area_min, "area_max": area_max,
               "price_max": price_max, "homes": homes},
    )  # fmt: skip


@router.get("/collections")
def get_collections(
    sigungu: Annotated[list[str] | None, Query()] = None,
    max_cash: Annotated[int | None, Query(ge=0)] = None,
    key: Annotated[
        str | None, Query(pattern="^(cheap|safe|rising|next|station|special|preview)$")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 8,
    homes: Annotated[int, Query(ge=0, le=2)] = 0,  # 가진 집 수 — 「필요한 현금」 대출 셈(11/9)
) -> dict[str, Any]:
    """모아 보기(11/7): 모음마다 건수와 물건(key 를 주면 그 모음만 limit 건)."""
    from aucs_api.services.collections import collections

    return collections(
        sigungu=sigungu or [],
        max_cash=max_cash,
        key=key,
        limit=limit,
        today=date.today(),
        homes=homes,
    )


@router.get("/upcoming")
def get_upcoming(
    sigungu: Annotated[list[str] | None, Query()] = None,
    page: Annotated[int, Query(ge=1, le=200)] = 1,
) -> dict[str, Any]:
    """곧 나올 물건(예정물건, 11/27): 매각공고 전 사건 · 언제쯤 · 같은 단지 시세."""
    from aucs_api.services.upcoming import upcoming

    return upcoming(sigungu=sigungu or [], page=page, today=date.today())


@router.get("/notices")
def get_notices() -> list[dict[str, Any]]:
    """게시 중인 공지(공개) — 고객센터 화면(11/7)."""
    from aucs_api.services import admin_ops

    return [
        {
            "notice_id": n["notice_id"],
            "title": n["title"],
            "body": n["body"],
            "start_at": n["start_at"],
        }
        for n in admin_ops.notices(True)
    ]


@router.get("/home-feed")
def get_home_feed(
    sigungu: Annotated[list[str] | None, Query()] = None,
    max_cash: Annotated[int | None, Query(ge=0)] = None,
    market: bool = False,
    purpose: str | None = None,
    homes: Annotated[int, Query(ge=0, le=2)] = 0,  # 가진 집 수 — 「필요한 현금」 대출 셈(11/9)
) -> dict[str, Any]:
    """홈 화면 공개 자료를 한 번에(11/3 — 예전엔 내 조건 물건·이번 주 마감 공매·석 달 낙찰가율·공지를 4번 불렀음)."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from aucs_api.services import admin_ops, pro
    from aucs_api.services.picks import home_picks

    today = date.today()
    sg = sigungu or []
    with ThreadPoolExecutor(max_workers=5) as ex:
        mine = ex.submit(
            items.list_items,
            sigungu=sg,
            max_cash=max_cash,
            sort="deadline",
            limit=80,  # 같은 사건은 3건까지만 남기고 20건으로 자름(아래 per_case)
            today=today,
            extra={"homes": homes},
        )
        soon = ex.submit(items.list_items, sigungu=sg, max_cash=max_cash, sort="deadline", limit=5, today=today,
                         extra={"days_max": 3}, source="onbid")  # fmt: skip
        mk = ex.submit(pro.market, {"sido": None, "sigungu": None, "court": None, "usage": None,
                                    "since": today - timedelta(days=93)}, today, light=True) if market else None  # fmt: skip
        notes = ex.submit(admin_ops.notices, True)
        pk = ex.submit(
            home_picks, sigungu=sg, max_cash=max_cash, purpose=purpose, today=today, homes=homes
        )
        base = {"total": 0, "items": [], "results": [], "exact_item_id": None}
        try:
            onbid_soon: dict[str, Any] | None = {**base, **soon.result()}
        except Exception:  # noqa: BLE001 — 공매가 안 와도 홈은 그대로
            onbid_soon = None
        return {
            "mine": per_case({**base, **mine.result()}),
            "onbid_soon": onbid_soon,
            "market": mk.result() if mk else None,
            "notices": notes.result(),
            **pk.result(),  # 오늘의 추천 · 마감 임박 · 다음 달 더 싸지는 물건(11/4)
        }


def per_case(feed: dict[str, Any], keep: int = 3, limit: int = 20) -> dict[str, Any]:
    """「나에게 맞는 물건」(11/18 대표님): 같은 사건은 3건까지만(상가 한 사건 20칸이 칸을 다 채웠음),
    사진 있는 물건을 앞에 — 같은 쪽 안에서는 입찰일 가까운 순 그대로."""
    seen: dict[tuple[str, str], int] = {}
    kept = []
    for it in feed.get("items") or []:
        k = (it.get("court") or "", it.get("case_no") or "")
        seen[k] = seen.get(k, 0) + 1
        if seen[k] <= keep:
            kept.append(it)
    out = [it for it in kept if it.get("photo")] + [it for it in kept if not it.get("photo")]
    return {**feed, "items": out[:limit]}


class GuestAskIn(BaseModel):
    kind: str = Field(pattern="^(privacy|login|left|rights|other)$")
    name: str = Field(min_length=1, max_length=30)
    contact: str = Field(min_length=5, max_length=60)
    case_no: str = Field(default="", max_length=30)
    body: str = Field(min_length=2, max_length=1500)


@router.post("/guest/inquiries")
def post_guest_inquiry(body: GuestAskIn) -> dict[str, int]:
    """로그인 없이 남기는 문의(11/17) — 경매 정보 속 개인정보 삭제 요청 · 로그인 문제 등."""
    from aucs_api.services import admin_ops

    n = admin_ops.ask_guest(
        body.kind, body.name.strip(), body.contact.strip(), body.case_no.strip(), body.body.strip()
    )
    if n is None:
        raise HTTPException(429, "잠시 뒤 다시 해 주세요")
    return {"inquiry_id": n}


@router.get("/academy/judge")
def get_academy_judge(authorization: str = Header(default="")) -> dict[str, Any] | None:
    """레벨4 실제 물건 판정(11/17) — 명세서 원문을 보여 주므로 로그인한 회원만."""
    current_user_id(authorization)
    return academy_live.judge()


@router.get("/regions")
def get_regions() -> list[dict[str, Any]]:
    return items.regions()


@router.post("/items/{item_id}/docs-request")
def post_docs_request(item_id: str) -> dict[str, bool]:
    """물건을 연 손님 화면이 부름: 서류(현황조사·문건)가 없으면 받기를 줄 세움(11/4)."""
    return {"queued": items.request_docs(item_id)}


@router.get("/items/{item_id}")
def get_item(item_id: str, uid: Viewer) -> dict[str, Any]:
    access.count_view(uid, item_id)
    if item_id.startswith("OB-"):  # 공매(온비드) — 10/28
        d = onbid_detail.detail(item_id, date.today())
        if not d:
            raise HTTPException(404, "물건을 찾을 수 없어요")
        return d
    d = item_detail.detail(item_id, date.today())
    if d is None:
        raise HTTPException(404, "물건을 찾을 수 없어요")
    return d


@router.get("/items/{item_id}/docs")
def get_item_docs(item_id: str, _: Viewer) -> dict[str, Any]:
    """DOC-01 원문 보기 (현황조사서·문건송달내역)."""
    d = docs.item_docs(item_id)
    if d is None:
        raise HTTPException(404, "물건을 찾지 못했어요")
    return d


@router.get("/items/{item_id}/bid-check")
def get_bid_check(item_id: str, _: Viewer, bid: Annotated[int, Query(ge=1)]) -> dict[str, Any]:
    d = item_calc.bid_check(item_id, bid)
    if d is None:
        raise HTTPException(404, "물건을 찾을 수 없어요")
    return d


@router.get("/items/{item_id}/court-bidders")
def get_court_bidders(item_id: str, _: Viewer) -> dict[str, Any]:
    """관할 법원 평균 응찰자 수(회원 기록, 5건부터)."""
    from aucs_api.services.court_stats import court_bidders

    return court_bidders(item_id) or {"n": 0, "avg": None, "median": None, "min_n": 5}


@router.get("/items/{item_id}/trades")
def get_item_trades(
    item_id: str, _: Viewer, area: Annotated[int | None, Query(ge=1, le=100000)] = None
) -> dict[str, Any]:
    """실거래 전체 보기(11/21): 같은 단지 매매 2006년부터(해마다) + 최근 2년 한 건씩 + 같은 단지 낙찰."""
    from aucs_api.services.item_trades import item_trades

    d = item_trades(item_id, area, date.today())
    if d is None:
        raise HTTPException(404, "같은 단지 거래를 찾을 수 없어요")
    return d


@router.get("/items/{item_id}/notice")
def get_notice(item_id: str, _: Viewer) -> dict[str, Any]:
    """공매 공고문 보기(GM-01)."""
    from aucs_api.services.onbid_detail import notice_page

    d = notice_page(item_id) if item_id.startswith("OB-") else None
    if d is None:
        raise HTTPException(status_code=404, detail="없는 공매 물건")
    return d


@router.get("/items/{item_id}/bid-day")
def get_bid_day(item_id: str, _: Viewer) -> dict[str, Any]:
    d = item_calc.bid_day(item_id, date.today())
    if d is None:
        raise HTTPException(status_code=404, detail="없는 물건")
    return d


@router.get("/items/{item_id}/calc")
def get_calc(
    item_id: str,
    _: Viewer,
    bid: Annotated[int | None, Query(ge=1)] = None,
    homes: Annotated[int, Query(ge=0, le=5)] = 0,
    first: bool = False,
    loan: Annotated[int | None, Query(ge=0)] = None,
    selling: bool = False,
    income: Annotated[int | None, Query(ge=0)] = None,
    other_monthly: Annotated[int, Query(ge=0)] = 0,
    assume: Annotated[int | None, Query(ge=0)] = None,
) -> dict[str, Any]:
    d = item_calc.calc(
        item_id, bid_krw=bid, homes=homes, first_time=first, loan_krw=loan,
        selling=selling, income_krw=income, other_monthly_krw=other_monthly, assume_krw=assume,
    )  # fmt: skip
    if d is None:
        raise HTTPException(404, "물건을 찾을 수 없어요")
    # 입찰표 실수 막기 검사도 같이(10/27 — 예전엔 계산·검사를 따로 두 번 불렀음)
    sel = bid or (d.get("selected") or {}).get("bid_krw")
    return {**d, "check": item_calc.bid_check(item_id, sel) if sel else None}
