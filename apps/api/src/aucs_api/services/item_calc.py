"""「얼마가 드나」: 입찰가 계산·입찰표 검사·입찰일 아침"""

from datetime import date
from typing import Any

from aucs_api.cache import memo
from aucs_api.db import batch, connect
from aucs_api.services.item_complex import median
from aucs_api.services.item_worth import worth
from aucs_api.services.items import COURT_NAME
from aucs_api.services.picks import reduction_table


def _one(r: dict[str, Any] | None) -> dict[str, Any]:
    """꼭 있어야 하는 한 줄(기준표 등). 없으면 설정 오류라 바로 알림."""
    if r is None:
        raise LookupError("기준표가 비어 있어요")
    return r


_DEP_JOIN = (
    "left join lateral (select result -> 'bid_deposit' as bid_deposit from analysis.item_analysis x"
    " where x.item_id = i.item_id order by version desc limit 1) bd on true"
)


def deposit_of(r: dict[str, Any]) -> tuple[int, bool]:
    """(입찰보증금 비율 %, 재매각) — 분석 bid_deposit(법원 글의 비율 · 대금 미납, 11/29). 분석 전이면 비고 「재매각」으로."""
    bd = r.get("bid_deposit") or {}
    resale = bool(bd.get("resale")) or "재매각" in (r.get("note_masked") or "")
    return int(bd.get("pct") or (20 if resale else 10)), resale


def bid_check(item_id: str, bid_krw: int) -> dict[str, Any] | None:
    """입찰표 점검(BID-01). 재매각이면 보증금 20%로 봅니다(법원 공고로 확인)."""
    from aucs_rules.bid_form_check import check

    if item_id.startswith(
        "OB-"
    ):  # 공매: 온비드 입찰서 — 보증금 최저가 10%(공고에 따로 있으면 공고 값)
        with connect() as c:
            o = c.execute(
                "select min_price_krw from core.onbid_items where item_id = %s and display_policy = 'public'",
                (item_id,),
            ).fetchone()
        if not o or not o["min_price_krw"]:
            return None
        res = check(bid_krw, o["min_price_krw"])
        tips = ["온비드 입찰서의 금액을 한 번 더 소리 내 읽기", "물건관리번호가 맞는지 확인"]
        return {**res.value, "tips": tips, "status": str(res.status)}

    with connect() as c:
        r = c.execute(
            "select i.min_price_krw, i.note_masked, bd.bid_deposit from core.items i "
            + _DEP_JOIN
            + " where i.item_id = %s and i.display_policy = 'public'",
            (item_id,),
        ).fetchone()
    if not r or not r["min_price_krw"]:
        return None
    rate, resale = deposit_of(r)
    res = check(bid_krw, r["min_price_krw"], deposit_rate_pct=rate, resale=resale)
    return {**res.value, "status": str(res.status)}


_CALC_SQL = """
select i.item_id, i.sido, i.address, i.appraisal_krw, i.min_price_krw, i.building_area_m2, i.note_masked,
       i.usage_name, i.building_desc, i.sale_date, i.is_share, split_part(i.item_id, '-', 1) as court_code,
       a.result -> 'sale_rate' as sale_rate, a.result -> 'market_view' as market_view, a.result -> 'court_cell' as court_cell,
       a.result -> 'local_peers' as local_peers, a.result -> 'new_item' as new_item,
       a.result -> 'market' as market, a.result -> 'signals' as signals, a.result -> 'building' as building,
       a.result -> 'bid_deposit' as bid_deposit, a.result ->> 'code_usage' as code_usage
from core.items i
left join lateral (select result from analysis.item_analysis x where x.item_id = i.item_id order by version desc limit 1) a on true
where i.item_id = %s and i.display_policy = 'public'
"""


_LEASE_SQL = """
select t.deposit_krw, t.monthly_rent_krw, t.area_m2 from core.trades t
join core.items i on t.region_code = left(i.region_code, 8) || '00' and i.lot_no = t.lot_no
where i.item_id = %s and t.deal_kind = 'lease' and t.deal_date >= current_date - 366 and t.deposit_krw > 0
"""


_TABLE_KEYS = (
    "regulated_areas",
    "loan_ltv",
    "acquisition_tax",
    "dsr",
    "first_home_relief",
    "move_out_repair",
)
# 보유세 기준표(11/11) — 없어도 계산 상자는 돌아가게 따로 둠
_HOLD_KEYS = ("property_tax_home", "comprehensive_tax_home")
# 기준표 줄 전부 — 오늘이 아니라 잔금 낼 날로 고름(11/25, aucs_rules.rule_dates)
_RULES_SQL = "select rule_key, valid_from, value from ref.rule_tables where rule_key = any(%s)"
_OFFICIAL_SQL = """select kind, payload from raw.official_price_raw
                   where item_id = %s and kind in ('apt', 'house') order by fetched_at desc limit 1"""


def _holding(
    official: dict[str, Any] | None,
    homes: int,
    tables: dict[str, Any],
    area: float | None,
    appraisal_krw: int | None,
    address: str | None = None,
) -> dict[str, Any] | None:
    """해마다 내는 세금(재산세·종부세) 어림 — 공시가격이 있는 주택만(11/11). 이 집을 산 뒤 집 수로 셈."""
    from aucs_rules.holding_tax import comprehensive_tax_home, official_price, property_tax_home

    pt, ct = tables.get("property_tax_home"), tables.get("comprehensive_tax_home")
    op = (
        official_price(official["kind"], official["payload"], area, appraisal_krw, address)
        if official
        else None
    )
    if not op or not pt:
        return None
    one = homes == 0  # 지금 집이 없으면 산 뒤 1세대 1주택
    prop = property_tax_home(op["krw"], one, pt).value
    comp = comprehensive_tax_home(op["krw"], one, homes + 1, ct, prop).value if ct and one else None
    return {
        "official_krw": op["krw"], "year": op["year"], "one_home": one,
        "property_krw": prop["total_krw"] if prop else None,
        "comprehensive_krw": comp["total_krw"] if comp else None,  # 집이 더 있으면 다른 집과 합쳐야 해서 셈 안 함
    }  # fmt: skip


def _rent(
    sel: dict[str, Any],
    cls: str,
    leases: list[dict[str, Any]],
    area: float | None,
    tables: dict[str, Any],
    fn: Any,
) -> dict[str, Any] | None:
    """세놓으면: 같은 단지(전용 ±3㎡) 1년 전세·월세 가운데 값으로."""
    near = [
        x for x in leases if not area or (x["area_m2"] and abs(float(x["area_m2"]) - area) <= 3)
    ]
    jeonse = [x["deposit_krw"] for x in near if not x["monthly_rent_krw"]]
    wolse = [x for x in near if x["monthly_rent_krw"]]
    rate = float((tables.get("dsr") or {}).get("base_rate_pct") or 4.5)
    out = fn(
        sel["total_krw"], cls=cls, loan_krw=sel["loan_krw"], rate_pct=rate, jeonse_krw=median(jeonse),
        wolse_deposit_krw=median([x["deposit_krw"] for x in wolse]),
        wolse_rent_krw=median([x["monthly_rent_krw"] for x in wolse]),
    )  # fmt: skip
    res: dict[str, Any] | None = out
    if res:
        res.update(jeonse_n=len(jeonse), wolse_n=len(wolse), rate_pct=rate)
    return res


def assume_risk(signals: list[dict[str, Any]]) -> bool:
    """낙찰 뒤 떠안는 돈이 있을 수 있는 신호 — 추천·모아 보기와 같은 판단 한 곳(pick.assumes_debt, 11/9)."""
    from aucs_rules.pick import assumes_debt

    return assumes_debt(signals)


FLOOR_GAP = 5  # 같은 건물 거래가 모두 이 물건보다 이만큼 넘게 높은 층이면 한 줄


def cap_notes(r: dict[str, Any], b: dict[str, Any], cap: int) -> dict[str, Any]:
    """(순수 함수) 「여기까지」 손질(11/29 대표님 · 화성 2025타경59681).
    ① 이미 유찰된 물건: 지난 회차 최저가(아무도 쓰지 않은 값)보다 높게 말하지 않음 — 예상 낙찰가(11/8)와 같은 천장.
    ③ 비슷한 물건 낙찰가율 p75 × 감정가 위로도 올리지 않음(11/29, 수원 2026타경50572).
    ② 시세 거래가 모두 이 물건보다 FLOOR_GAP 층 넘게 높으면 그 층 범위를 알림(층 보정은 하지 않음)."""
    from aucs_rules.sale_rate import last_failed_price

    out: dict[str, Any] = {}
    # 공매는 회차마다 10%씩 내려 법원 저감률(모르면 30%)로 셈하면 천장이 너무 낮아짐 → 법원 물건만
    failed = None
    if not r.get("onbid"):
        failed = last_failed_price(r["appraisal_krw"], r["min_price_krw"], r.get("reduction_pct"))
    if failed and cap > failed:
        out["failed_krw"] = failed
    # ③ 이미 유찰된 물건: 비슷한 물건 낙찰가율 위쪽 1/4(p75) × 감정가보다 높게 말하지 않음(11/29 대표님 · 수원 2026타경50572 —
    #    4억에 아무도 안 쓴 아파트에 「여기까지 3억 8,636만」). 표본이 적으면 안 씀.
    sr = r.get("sale_rate") or {}
    p75 = sr.get("p75")
    if failed and p75 and not sr.get("small_sample"):
        rate = int(r["appraisal_krw"] * float(p75) / 100) // 10_000 * 10_000
        if cap > rate and rate < (out.get("failed_krw") or cap):
            out["rate_krw"] = rate
            out["rate_pct"] = round(float(p75), 1)
    floors = [x.get("floor") for x in (r.get("market") or {}).get("recent") or []]
    mine = b.get("unit_floor")
    if mine and floors and all(isinstance(f, int) and f > 0 for f in floors):
        if min(floors) - int(mine) > FLOOR_GAP:
            out["floors"] = {"lo": min(floors), "hi": max(floors), "mine": int(mine)}
    return out


def build_calc(
    r: dict[str, Any],
    tables: dict[str, Any],
    *,
    official: dict[str, Any] | None = None,
    extra_move_krw: int = 0,
    bid_krw: int | None,
    homes: int,
    first_time: bool,
    loan_krw: int | None,
    selling: bool = False,
    income_krw: int | None = None,
    other_monthly_krw: int = 0,
    leases: list[dict[str, Any]] | None = None,
    assume_krw: int | None = None,
) -> dict[str, Any]:
    """CALC-01 묶음(순수 함수): 세 경우·고른 입찰가의 필요한 현금·이 금액 넘으면 시세보다 비싸게 사는 선."""
    from aucs_rules.calc import area_class, bid_cases, cash_needed, tax_kind, usage_for_kind
    from aucs_rules.costs import move_out_cost, rent_returns, repair_cost

    app, mn = r["appraisal_krw"], r["min_price_krw"]
    # 11/30: 지분 물건은 단지 시세가 집 한 채 값 — 「여기까지」 · 대출 기준으로 쓰면 지분 값의 몇 배가 나옴(진행 28건)
    mkt = None if r.get("is_share") else (r.get("market") or {}).get("price_krw")
    cls = area_class(r.get("sido"), r.get("address"), tables["regulated_areas"])
    area = float(r["building_area_m2"]) if r.get("building_area_m2") else None
    dep_rate, resale = deposit_of(r)
    # 명도비·수리비 대략(10/27): 건축물대장의 층·승강기·연식으로. 표가 없으면 빼고 계산
    mr = tables.get("move_out_repair")
    b = r.get("building") or {}
    move = (
        move_out_cost(area, floor=b.get("unit_floor"), elevators=b.get("elevators"), table=mr)
        if mr
        else None
    )
    repair = repair_cost(area, age_years=b.get("age_years"), table=mr) if mr else None
    if move and extra_move_krw:  # 공매: 인도명령이 없어 명도소송 비용을 더함
        move = {**move, "low_krw": move["low_krw"] + extra_move_krw, "high_krw": move["high_krw"] + extra_move_krw,
                "mid_krw": move["mid_krw"] + extra_move_krw, "lawsuit_krw": extra_move_krw}  # fmt: skip
    common = {
        "min_price_krw": mn, "appraisal_krw": app, "market_krw": mkt, "area_m2": area, "cls": cls,
        "homes": homes, "first_time": first_time, "deposit_rate_pct": dep_rate, "tables": tables,
        "selling": selling, "income_krw": income_krw, "other_monthly_krw": other_monthly_krw,
        "move_out_krw": move["mid_krw"] if move else 0, "repair_krw": repair["mid_krw"] if repair else 0,
        # 취득세 · 대출 종류(11/17): 그 호 전유 용도 → 법원 용도 + 물건 설명 → 대장 주용도 순(usage_for_kind)
        "usage": usage_for_kind(r.get("usage_name"), r.get("building_desc"), b.get("unit_use"), b.get("main_use")) or r.get("code_usage") or "",
    }  # fmt: skip
    # 11/27: 상세와 같은 범위로 — 법원 저감률을 넘겨 「지난 회차 최저가(이미 유찰된 값)」 위로 안 올라가게.
    # 예전엔 계산 화면만 이 값을 안 넘겨, 많이 유찰된 물건(최저가 8%)에 감정가의 46%를 입찰가로 냈음(진행 98건)
    _, _, rate = worth(r, r.get("signals") or [], "", r.get("reduction_pct"))
    # 떠안는 권리(11/1): 선순위 전세권·대항력 임차인 등을 떠안으면 낙찰가 + 그 돈이 실제 값.
    # 금액을 모르면 추천 입찰가·「이 선을 넘으면 비싸다」를 내지 않음(예전엔 시세 기준으로 최저가의 8~11배를 추천했음)
    risk = assume_risk(r.get("signals") or [])
    extra = (assume_krw or 0) if risk else 0
    cases = []
    if rate and app and not r.get("new_item") and (not risk or assume_krw is not None):
        for c in bid_cases(app, mn, rate["p25"], rate["p50"], rate["p75"]):
            b2 = max(mn, c["bid_krw"] - extra)
            v = cash_needed(b2, loan_override_krw=loan_krw, **common).value
            cases.append({**c, "bid_krw": b2, "cash_krw": v["cash_krw"] + extra})
    bid = bid_krw or (cases[1]["bid_krw"] if cases else mn)
    sel = cash_needed(bid, loan_override_krw=loan_krw, **common).value
    if extra:
        sel = {**sel, "cash_krw": sel["cash_krw"] + extra, "assume_krw": extra}
    # 11/29 대표님: 계산 화면 맨 위 「최저가에 낙찰받으면 필요한 현금」 — 아래 「필요한 현금」과 같은 셈(입찰가만 최저가).
    # 떠안는 돈이 있는데 금액을 모르면 내지 않음(틀린 숫자보다 없는 게 나음)
    at_min = None
    if not risk or assume_krw is not None:
        at_min = cash_needed(mn, loan_override_krw=loan_krw, **common).value["cash_krw"] + extra
    cap = None
    cap_parts = None  # 상세 맨 앞 「손해 안 보는 선」 풀이(11/20) — 시세에서 뺀 것
    if mkt and (not risk or assume_krw is not None):
        at = cash_needed(mkt, **common).value
        cap_parts = {
            "market_krw": mkt,
            "tax_krw": at["tax"]["tax_krw"] + at["registration_krw"],
            "fix_krw": at["move_out_krw"] + at["repair_krw"],
            "assume_krw": extra,
        }
        cap = mkt - cap_parts["tax_krw"] - cap_parts["fix_krw"] - extra
        cap_parts.update(cap_notes(r, b, cap))
        cap = cap_parts.get("rate_krw") or cap_parts.get("failed_krw") or cap
    return {
        "cls": cls,
        "cases": cases,
        "selected": sel,
        "at_min_cash_krw": at_min,
        "notax": tax_kind(common["usage"]) == "unknown",  # 취득세가 빠진 금액(1/2)
        "rent": _rent(sel, cls, leases or [], area, tables, rent_returns),
        "move_out": move,
        "repair": repair,
        "cap_krw": cap,
        "cap_parts": cap_parts,
        "slider": {"min": mn, "max": max(int(mn * 1.6), int((cap or 0) * 1.1)), "step": 1_000_000},
        "resale": resale,
        "assume": {"risk": risk, "krw": assume_krw if risk else None},
        "holding": _holding(official, homes, tables, area, app, r.get("address")),
    }


_ONBID_CALC_SQL = """
select item_id, sido, address, title, usage_name, region_code, lot_no, appraisal_krw, min_price_krw,
       coalesce(building_m2, land_m2) as building_area_m2, failed_count
from core.onbid_items where item_id = %s and display_policy = 'public'
"""
ONBID_LAWSUIT_KRW = (
    3_000_000,
    7_000_000,
)  # 명도소송·집행 대략(기준표에 onbid_lawsuit_krw 가 있으면 그 값) [추정]


def onbid_calc(item_id: str, *, bid_krw: int | None, homes: int, first_time: bool, loan_krw: int | None,
               selling: bool = False, income_krw: int | None = None, other_monthly_krw: int = 0,
               ) -> dict[str, Any] | None:  # fmt: skip
    """공매 「얼마가 드나」: 경매와 같은 세금·대출 계산, 기본 입찰가는 「혼자면」 예상가, 명도는 소송 비용을 더함."""
    from aucs_api.services import onbid_detail

    today = date.today()
    with connect() as c:
        r = c.execute(_ONBID_CALC_SQL, (item_id,)).fetchone()
        if not r or not r["min_price_krw"]:
            return None
        tables = {}
        for k in _TABLE_KEYS:
            row = c.execute(
                "select value from ref.rule_tables where rule_key = %s and valid_from <= current_date "
                "order by valid_from desc limit 1",
                (k,),
            ).fetchone()
            tables[k] = _one(row)["value"]
        bldg = onbid_detail.building_summary(c, r, today)
    d = onbid_detail.detail(item_id, today) or {}
    solo = next((e for e in d.get("expected") or [] if e.get("bucket") == "혼자"), None)
    row = {**r, "note_masked": None, "sale_rate": None, "signals": [], "new_item": True, "onbid": True,
           "building": bldg, "market": d.get("market")}  # fmt: skip
    lo, hi = (tables.get("move_out_repair") or {}).get("onbid_lawsuit_krw") or ONBID_LAWSUIT_KRW
    out = build_calc(
        row, tables, bid_krw=bid_krw or (solo or {}).get("price_krw"), homes=homes, first_time=first_time,
        loan_krw=loan_krw, selling=selling, income_krw=income_krw, other_monthly_krw=other_monthly_krw,
        extra_move_krw=int((lo + hi) / 2),
    )  # fmt: skip
    return {**out, "onbid": True}


@memo()
def calc(
    item_id: str,
    *,
    bid_krw: int | None,
    homes: int,
    first_time: bool,
    loan_krw: int | None,
    selling: bool = False,
    income_krw: int | None = None,
    other_monthly_krw: int = 0,
    assume_krw: int | None = None,
) -> dict[str, Any] | None:
    if item_id.startswith("OB-"):
        return onbid_calc(
            item_id, bid_krw=bid_krw, homes=homes, first_time=first_time, loan_krw=loan_krw,
            selling=selling, income_krw=income_krw, other_monthly_krw=other_monthly_krw,
        )  # fmt: skip
    from aucs_rules.rule_dates import change_line, pick, plan

    with connect() as c:
        qs = batch(
            c,
            [(_CALC_SQL, (item_id,)), (_RULES_SQL, (list(_TABLE_KEYS + _HOLD_KEYS),)),
             (_LEASE_SQL, (item_id,)), (_OFFICIAL_SQL, (item_id,))],
        )  # fmt: skip
        r = qs[0].fetchone()
        if not r or not r["min_price_krw"]:
            return None
        red = reduction_table(date.today()).get(r["court_code"])
        r = {**r, "reduction_pct": red["pct"] if red else None}
        rows: dict[str, list[Any]] = {}
        for x in qs[1].fetchall():
            rows.setdefault(x["rule_key"], []).append((x["valid_from"], x["value"]))
        leases = qs[2].fetchall()
        official = qs[3].fetchone()
    p = plan(rows, _TABLE_KEYS, r.get("sale_date"), date.today())

    def tables_at(main: dict[str, Any] | None, day: date) -> dict[str, Any]:
        if main is None:
            raise LookupError("기준표가 비어 있어요")
        hold = {k: v for k in _HOLD_KEYS if (v := (pick(rows, (k,), day) or {}).get(k)) is not None}
        return {**main, **hold}

    kw: dict[str, Any] = dict(
        bid_krw=bid_krw, homes=homes, first_time=first_time, loan_krw=loan_krw, selling=selling,
        income_krw=income_krw, other_monthly_krw=other_monthly_krw, leases=leases, assume_krw=assume_krw,
        official=official,
    )  # fmt: skip
    out = build_calc(r, tables_at(p["tables"], p["day"]), **kw)
    # 잔금 기간에 세율 · 대출 기준이 바뀌면 한 줄(11/25) — 고른 조건에서 금액이 실제로 달라질 때만
    line = None
    if p["after"]:
        alt = build_calc(r, tables_at(p["after"]["tables"], p["after"]["day"]), **kw)
        line = change_line(p["after"]["keys"], p["after"]["from"], out["selected"]["cash_krw"],
                           alt["selected"]["cash_krw"], applied=False)  # fmt: skip
    elif p["applied"]:
        today = date.today()
        now = build_calc(r, tables_at(pick(rows, _TABLE_KEYS, today), today), **kw)
        line = change_line(p["applied"]["keys"], p["applied"]["from"], now["selected"]["cash_krw"],
                           out["selected"]["cash_krw"], applied=True)  # fmt: skip
    return {**out, "law_change": line}


def bid_day(item_id: str, today: date) -> dict[str, Any] | None:
    """입찰일 아침(BID-02): 법원·시각·장소·보증금·당일 바뀐 것. 시각·전화는 법원 목록 원본에서."""
    with connect() as c:
        r = c.execute(
            """select i.item_id, i.item_no, i.sale_date, i.sale_place, i.min_price_krw, i.note_masked,
                      i.status_code, i.checked_at, i.doc_key, c.court_code, c.case_no, c.dept_name,
                      bd.bid_deposit
               from core.items i join core.cases c using (case_id) """
            + _DEP_JOIN
            + " where i.item_id = %s and i.display_policy = 'public'",
            (item_id,),
        ).fetchone()
        if not r:
            return None
        raw = c.execute(
            """select payload ->> 'maeHh1' as hh, payload ->> 'tel' as tel, payload ->> 'jiwonNm' as court_full
               from raw.court_item_raw where court_code = %s and doc_key = %s
               order by fetched_at desc limit 1""",
            (r["court_code"], r["doc_key"]),
        ).fetchone()
    hh = (raw or {}).get("hh") or ""
    rate, resale = deposit_of(r)
    mn = r["min_price_krw"] or 0
    gone = r["status_code"] == "gone"
    sd = r["sale_date"]
    if gone:
        state, line = (
            "gone",
            "법원 목록에서 빠졌어요 · 오늘 진행하지 않을 수 있어요 · 법원에 확인하세요",
        )
    elif sd and sd > today:
        when = "내일" if (sd - today).days == 1 else f"{(sd - today).days}일 뒤"
        state, line = (
            "soon",
            f"입찰일은 {sd.month}/{sd.day}({when})이에요 · 법원 목록 기준 예정대로",
        )
    elif sd and sd < today:
        state, line = "moved", f"매각기일({sd.isoformat()})이 지났어요"
    else:
        state, line = "ok", "법원 목록 기준 오늘 진행 예정이에요"
    return {
        "item_id": r["item_id"],
        "court": COURT_NAME.get(r["court_code"], r["court_code"]),
        "court_full": (raw or {}).get("court_full")
        or COURT_NAME.get(r["court_code"], r["court_code"]),
        "dept": r["dept_name"],
        "tel": (raw or {}).get("tel"),
        "case_no": r["case_no"],
        "item_no": r["item_no"],
        "sale_date": sd.isoformat() if sd else None,
        "time": f"{hh[:2]}:{hh[2:]}" if len(hh) == 4 else None,
        "place": r["sale_place"],
        "min_price_krw": mn,
        "deposit_krw": -(-mn * rate // 100),
        "deposit_rate_pct": rate,
        "resale": resale,
        "state": state,
        "state_line": line,
        "checked_at": r["checked_at"].strftime("%m/%d %H:%M") if r["checked_at"] else None,
    }
