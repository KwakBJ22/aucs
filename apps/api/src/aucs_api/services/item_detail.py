"""물건 상세(ITEM-01 다섯 질문). DB에서 모으는 부분과 화면 묶음을 만드는 부분(순수 함수)을 나눴습니다."""

import re
from datetime import date, timedelta
from typing import Any

from aucs_rules.appraisal_parts import appraisal_parts
from aucs_rules.appraisal_points import parse_points
from aucs_rules.building import lot_key, parse_jibun, pick_title
from aucs_rules.find_filter import VEHICLES
from aucs_rules.fmt import won
from aucs_rules.holding_tax import official_years
from aucs_rules.location import (
    HUBS,
    ZONE_ADDRESS_SQL,
    ZONE_NEAR_M,
    ZONE_OURS_SQL,
    inside_zone,
    location,
)
from aucs_rules.risk import FAILURE_TYPES
from aucs_rules.sale_rate import next_round_min_price
from aucs_rules.schedule import after_sale
from aucs_workers.extract.mask import mask_names

from aucs_api import settings
from aucs_api.cache import memo
from aucs_api.db import connect
from aucs_api.services.checklist import DONE, build_checklist, build_flow
from aucs_api.services.court_stats import court_bidders
from aucs_api.services.docs import spec_sheet, spec_text
from aucs_api.services.fail_odds import odds_for
from aucs_api.services.interest import interest
from aucs_api.services.item_buy import RATIO_USES, building_lines, ratio_line
from aucs_api.services.item_complex import PEERS_SQL, build_complex, c_area
from aucs_api.services.item_links import same_building, same_house
from aucs_api.services.item_text import GONE_LINE, PENDING, RESULT_KO, TAGS, failure_table, verdict
from aucs_api.services.item_trades import (
    APPROVED_SQL,
    KIND_SQL,
    NEAR_MIN_LOTS,
    NEAR_MIN_N,
    OTHER_KIND_SQL,
)
from aucs_api.services.item_worth import appraisal_gap, worth
from aucs_api.services.items import card, photo_url
from aucs_api.services.onbid import KST
from aucs_api.services.picks import reduction_table

_ITEM_SQL = """
select i.*, c.court_code, c.case_no, c.claim_deadline, c.dept_name,
       st_y(i.geom::geometry) as lat, st_x(i.geom::geometry) as lon,
       a.result -> 'top' as top, a.result -> 'signals' as signals, a.result -> 'sale_rate' as sale_rate, a.result -> 'market_view' as market_view,
       a.result -> 'bid_deposit' as bid_deposit, a.result -> 'court_cell' as court_cell, a.result -> 'local_peers' as local_peers,
       a.result -> 'new_item' as new_item, a.result -> 'market' as market, a.result -> 'near_market' as near_market, a.result -> 'land_value' as land_value, a.result -> 'redev' as redev,
       a.result ->> 'plan_zone' as plan_zone, a.result -> 'spec_missing' as spec_missing, a.result -> 'land_plan' as land_plan,
       a.result -> 'area_stats' as area_stats, a.result -> 'nearby_stores' as nearby_stores,
       a.result -> 'land_trades' as land_trades,
       a.result -> 'building' as building, a.computed_at,
       coalesce((select json_object_agg(d.data_kind, d.status) from analysis.item_data_status d where d.item_id = i.item_id), '{}') as data_status
from core.items i
join core.cases c using (case_id)
left join lateral (select result, computed_at from analysis.item_analysis x where x.item_id = i.item_id order by version desc limit 1) a on true
where i.item_id = %(id)s and i.display_policy = 'public'
  and coalesce(i.usage_name, '') !~ %(vehicles)s  -- 차·배는 다루지 않음(목록처럼 상세도 막음, 11/1)
"""


def _pnu(region_code: str | None, lot_no: str | None) -> str | None:
    """법정동 10자리 + 첫 지번 → 필지 번호 19자리(토지이음 바로 가기, 11/20). 수집기 pnu_of 와 같은 셈."""
    p = parse_jibun(lot_no)
    if not p or not region_code or len(region_code) != 10:
        return None
    plat, bun, ji = p
    return f"{region_code}{'2' if plat == '1' else '1'}{bun}{ji}"


def build_detail(
    r: dict[str, Any],
    rounds: list[dict[str, Any]],
    events: list[dict[str, Any]],
    tenants: list[dict[str, Any]],
    reduction: dict[str, Any] | None,
    today: date,
    holidays: list[date] | None = None,
    doc_times: dict[str, Any] | None = None,
    spec: dict[str, Any] | None = None,
    sale: dict[str, Any] | None = None,
) -> dict[str, Any]:
    c = card(r, today)
    signals = r["signals"] or []
    stxt = spec_text(spec)
    rate_ans, rate_notes, rate = worth(r, signals, stxt, reduction["pct"] if reduction else None)
    analyzed = r.get("computed_at") is not None
    if not analyzed:
        rate_ans = PENDING
    app, mn = r["appraisal_krw"], r["min_price_krw"]
    nxt = next_round_min_price(mn, reduction["pct"] if reduction else None) if mn else None
    ds = dict(r["data_status"] or {})
    if spec:  # 물건상세에 명세서 내용이 들어와 있으면 받은 것으로
        ds["spec_sheet"] = "extracted"
    warn = [
        s
        for s in signals
        if s.get("level") in ("fatal", "high", "mid") and s.get("status") != "모름"
    ]

    def q(key: str, title: str, answer: str, tone: str, body: dict[str, Any]) -> dict[str, Any]:
        return {"key": key, "title": title, "answer": answer, "tone": tone, "body": body}

    area = f"{round(c['area_m2'])}㎡ · " if c["area_m2"] else ""
    flags = ["farmland"] if any(s.get("rule_id") == "risk.farmland" for s in signals) else []
    sched = after_sale(r["sale_date"] or today, holidays or [], flags=flags).value
    types = sorted({s["ftype"] for s in warn if s.get("ftype")})
    days_left = (r["sale_date"] - today).days if r["sale_date"] else None
    checklist = build_checklist(ds, doc_times or {}, signals, days_left)
    gap = appraisal_gap(r, signals, stxt)
    if gap and gap[0] in ("note", "none"):  # 지분·특별조건은 이미 위험 신호로 올라가 있음
        checklist = sorted(
            [*checklist, {"key": "appraisal_gap", "label": "감정가·시세 차이", "what": gap[1],
                          "state": "미확인", "hint": None, "evidence": None}],
            key=lambda x: {"자료 충돌": 0, "전문가 확인 필요": 1, "미확인": 2}.get(x["state"], 3),
        )  # fmt: skip
    todo = [x for x in checklist if x["state"] != DONE]
    check_ans = f"확인할 것 {len(todo)}가지 · {todo[0]['label']}부터" if todo else "다 확인했어요"
    check_tone = (
        "orange" if any(x["state"] in ("자료 충돌", "전문가 확인 필요") for x in todo) else "gray"
    )
    flow = build_flow(
        events=events, claim_deadline=r["claim_deadline"], rounds=rounds, sale_date=r["sale_date"],
        schedule_rows=sched["rows"], today=today, failed_count=r.get("failed_count"),
    )  # fmt: skip
    # 보증기관 말소동의 임차권등기(info)는 「임차인 없어요」보다 먼저 — 임차권자가 있는 물건이라(11/24)
    released = next((s for s in signals if s.get("rule_id") == "risk.lease_reg_released"), None)
    hold_ans = (
        warn[0]["title"] if warn
        else released["title"] if released
        else f"임차인 {len(tenants)}명 · 등기부는 아직 안 봤어요" if tenants
        else "현황조사서에 임차인이 없어요 · 등기부는 아직 안 봤어요" if ds.get("status_report") in ("extracted", "verified")
        else "임차인 자료가 없어요 · 등기부는 아직 안 봤어요"
    )  # fmt: skip
    questions = [
        q("buy", "무엇을 사나", f"{area}{r['usage_name'] or ''}".strip(" ·"), "gray",
          {"address": r["address"], "area_m2": c["area_m2"], "usage": r["usage_name"],
           "is_share": r["is_share"], "note": r["note_masked"], "redev": r.get("redev"),
           "land_plan": r.get("land_plan"), "area_stats": r.get("area_stats"),
           "stores": r.get("nearby_stores"), "land_trades": r.get("land_trades"),
           "building": building_lines(r.get("building"))}),
        q("hold", "무엇을 떠안나", hold_ans, "red" if any(s.get("level") == "fatal" for s in warn) else "orange" if warn else "gray",
          {"tenants": tenants, "signals": signals,
           "status_report": ds.get("status_report") in ("extracted", "verified"),
           # 11/27: 법원이 아직 안 올렸을 때만 「올라오면 보여 드려요」(2주 안인데 없으면 우리가 못 받은 것 — 글 안 냄)
           "status_pending": bool(r["sale_date"] and (r["sale_date"] - today).days > 14)}),
        q("worth", "얼마짜리인가", rate_ans, "gray" if not rate else "blue",
          {"appraisal_krw": app, "rate": rate, "notes": rate_notes, "market": r.get("market"),
           "near_market": r.get("near_market"),
           "land_value": None if r.get("market") else r.get("land_value"),
           "range_krw": [int(app * rate["p25"] / 100), int(app * rate["p75"] / 100)] if rate and app else None}),
        q("cost", "얼마가 드나", f"입찰보증금 {won(c['deposit_krw'])}원부터", "gray",
          {"deposit_krw": c["deposit_krw"], "min_price_krw": mn, "schedule_line": sched["summary"]["line"],
           "deadlines": [x for x in sched["rows"] if x["deadline"]]}),
        q("check", "무엇을 확인하나", check_ans, check_tone,
          {"checklist": checklist, "flow": flow, "events": events,
           "claim_deadline": r["claim_deadline"].isoformat() if r["claim_deadline"] else None}),
    ]  # fmt: skip
    out_come = outcome(rounds, sale, today, questions[2]["body"].get("range_krw"))
    if analyzed and any(
        x.get("ftype") == "T1" and x.get("level") in ("fatal", "high") for x in signals
    ):
        # 떠안는 돈이 있으면 시세 기준 예상 낙찰가는 그대로 믿으면 안 됨(11/1)
        questions[2]["answer"] = "떠안는 돈을 빼고 봐야 해요 · 아래 예상은 떠안는 돈이 없을 때 값"
        questions[2]["tone"] = "orange"
        questions[2]["body"]["assume_risk"] = True
    if out_come and out_come["closed"]:
        if out_come["code"] == "sold" and out_come["expected"]:
            lo, hi = out_come["expected"]
            bid = out_come["winning_bid_krw"]
            # 웹 금액(won)은 만 원 아래를 반올림 → 같은 숫자로 맞춤
            questions[2]["answer"] = f"예상 {won(_man(lo))}~{won(_man(hi))} · 실제 {won(_man(bid))}"
    return {
        **c,
        "outcome": out_come,
        "verdict": (CLOSED_LINE if out_come and out_come["closed"] else verdict(signals, len(todo), bool(r.get("spec_missing"))))
        if analyzed
        else PENDING,
        "analyzed": analyzed,
        "spec_missing": bool(r.get("spec_missing")),
        "fatal": GONE_LINE
        if r.get("status_code") == "gone"
        else next((s["title"] for s in signals if s.get("level") == "fatal"), None),
        "address": r["address"],
        "pnu": _pnu(r.get("region_code"), r.get("lot_no")),
        "sale_place": r["sale_place"],
        "dept_name": r["dept_name"],
        "next_round": {
            "min_price_krw": nxt.value if nxt else None,
            "reduction_pct": reduction["pct"] if reduction else None,
            "verified": bool(reduction and reduction.get("verified")),
            "fail_odds": None,  # 같은 법원·종류·회차 실제 유찰 비율(WAIT-01) — detail() 에서 채움
        },
        "rounds": [
            {
                "sale_date": x["sale_date"].isoformat(),
                "min_price_krw": x["min_price_krw"],
                "result": RESULT_KO.get(x["result"], x["result"]),
                "note": restart_note(x, stxt),
                # 까닭이 명세서에 따로 없을 때 명세서 원문을 바로 열 수 있게(11/24)
                "note_doc": "spec_sheet" if spec and x.get("restarted") else None,
            }
            for x in rounds
        ],  # fmt: skip
        "tags": [
            {"key": k, "label": label, "ok": ds.get(k) in ("extracted", "verified", "fetched")}
            for k, label in TAGS
        ],
        "questions": questions,
        "failure_types": [{"code": t, "title": FAILURE_TYPES[t]} for t in types],
        "failure_table": failure_table(
            signals,
            {
                "usage": r["usage_name"],
                "ds": ds,
                "redev": bool(r.get("redev")),
                "market": bool((r.get("market") or {}).get("price_krw")),
            },
        ),  # fmt: skip
        "schedule": sched,
        # 한국 시각으로(11/16) — 화면이 앞 16자를 잘라 써서 UTC 면 9시간 늦게 보였음
        "computed_at": r["computed_at"].astimezone(KST).isoformat() if r["computed_at"] else None,
    }


_CASE = "(select case_id from core.items where item_id = %s)"
# 11/25 대표님: 진행 중인 사건은 이름을 그대로(다른 업체·법원과 같음), 끝난 사건(모든 물건 매각기일 + 30일)만 가림
_ENDED = (
    "not exists (select 1 from core.items j where j.case_id = "
    + _CASE
    + " and (j.sale_date is null or j.sale_date >= current_date - 30))"
)

_PLEDGE_KIND = re.compile(r"(대항력\s*포기|인수조건\s*변경|말소\s*동의)?\s*확약서")
# 명세서 비고의 확약서 글(11/24 — 문건에 없던 476번 중 238번이 명세서에만 적혀 있었음)
_SPEC_PLEDGE = re.compile(r"확약|대항력.{0,10}포기|말소.{0,6}동의")
# 날짜 꼴이 여럿(「2026.10.12.자」 · 「2026. 9. 2. 주택도시…」 · 「(2026. 2. 25. 접수)」) — 확약 글 앞뒤 80자 안의 날짜만
_SPEC_DATE = re.compile(r"(20\d\d)\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})")
RESTARTED = "매각조건이 바뀌어 감정가부터 다시 시작했어요"


def _spec_pledge_kind(text: str) -> str:
    if re.search(r"대항력.{0,10}포기", text):
        return "대항력 포기 확약서"
    if re.search(r"말소.{0,6}동의", text):
        return "말소 동의 확약서"
    return "확약서"


# 법원 물건상세 기일 목록(gdsDspslDxdyLst)의 결과 코드 — 11/26 같은 날 기일내역 글과 맞대어 확인
# (매각 001 · 최고가매각허가결정 003 · 최고가매각불허가결정 005 · 최고가매각허가취소결정 017 · 대금지급기한 미납 010)
_AFTER_SALE = {
    ("02", "005"): "매각불허가",
    ("02", "017"): "매각허가 취소",
    ("03", "010"): "대금 미납",
}


def past_sales(payload: dict[str, Any], rounds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """회차 표(rounds)에 없는 지난 매각과, 매각 뒤 불허가 · 허가취소 · 미납을 법원 기일 목록 그대로 붙임(순수 함수).
    매각 금액 · 까닭은 목록에 없으면 적지 않음(지어내지 않음)."""
    lst = ((payload or {}).get("dma_result") or {}).get("gdsDspslDxdyLst") or []

    def day(e: dict[str, Any]) -> str | None:
        y = str(e.get("dxdyYmd") or "")
        return f"{y[:4]}-{y[4:6]}-{y[6:]}" if len(y) == 8 else None

    rows = sorted((e for e in lst if day(e)), key=lambda e: str(e.get("dxdyYmd")))
    have = {x["sale_date"]: x for x in rounds}
    out = list(rounds)
    for i, e in enumerate(rows):
        if (e.get("auctnDxdyKndCd"), e.get("auctnDxdyRsltCd")) != ("01", "001"):
            continue
        after = None
        for f in rows[i + 1 :]:
            if f.get("auctnDxdyKndCd") == "01":
                break  # 다음 매각기일까지만
            label = _AFTER_SALE.get((f.get("auctnDxdyKndCd"), f.get("auctnDxdyRsltCd")))
            if label:
                d = day(f) or ""
                after = f"{int(d[5:7])}/{int(d[8:10])} {label}"
        d = day(e) or ""
        if d in have:
            if after and not have[d].get("note"):
                have[d]["note"] = after
            continue
        out.append({"sale_date": d, "min_price_krw": e.get("tsLwsDspslPrc"), "result": "매각", "note": after,
                    "note_doc": None})  # fmt: skip
    return sorted(out, key=lambda x: x["sale_date"])


def restart_note(x: dict[str, Any], spec_txt: str = "") -> str | None:
    """최저가가 앞 회차보다 올라간 회차의 까닭(11/24 대표님 — 57221 10/19). 법원 문건 → 매각물건명세서 순.
    명세서는 가장 최근 것 하나뿐이라, 날짜가 그 회차 사이에 들 때만 그 회차 까닭으로 이음. 지어내지 않음."""
    if not x.get("restarted"):
        return None
    if x.get("reappraised"):
        return "감정을 다시 해 새 감정가부터 시작했어요"
    why = x.get("why")
    if why:
        m = _PLEDGE_KIND.search(why.get("text") or "")
        kind = re.sub(r"\s+", " ", m.group(0).strip()) if m else "확약서"
        day = str(why.get("date") or "")[5:].replace("-", "/")
        return f"{day} {kind} 제출 — {RESTARTED}"
    if spec_txt and _SPEC_PLEDGE.search(spec_txt):
        kind = _spec_pledge_kind(spec_txt)
        prev, cur = x.get("prev_date"), x.get("sale_date")
        seen: list[date] = []
        near = " ".join(
            spec_txt[max(0, p.start() - 80) : p.end() + 80] for p in _SPEC_PLEDGE.finditer(spec_txt)
        )
        for m in _SPEC_DATE.finditer(near):
            try:
                d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
            if prev and cur and prev < d <= cur:
                return f"{d.month:02d}/{d.day:02d} {kind} 제출(매각물건명세서) — {RESTARTED}"
            seen.append(d)
        if seen:  # 날짜가 이 회차 사이가 아니면 까닭으로 잇지 않고 적힌 대로만
            return f"감정가부터 다시 시작했어요 · 매각물건명세서 비고에 {seen[0]:%Y.%m.%d} {kind} 내용이 있어요"
        return f"감정가부터 다시 시작했어요 · 매각물건명세서 비고에 {kind} 내용이 있어요(날짜 없음)"
    return "감정가부터 다시 시작했어요 · 매각물건명세서에 까닭이 따로 적혀 있지 않아요"


def _man(v: int) -> int:
    """만 원 아래 반올림(웹 Math.round 와 같게 — 파이썬 round 는 5에서 짝수로 감)."""
    return int(v / 10_000 + 0.5) * 10_000


CLOSED_LINE = "끝난 물건이에요 · 아래는 매각 전에 한 분석이에요"


def outcome(
    rounds: list[dict[str, Any]],
    sale: dict[str, Any] | None,
    today: date,
    expected: list[int] | None,
) -> dict[str, Any] | None:
    """지난 기일 결과(11/1): 앞으로 잡힌 기일이 없고 마지막 기일이 지났으면 그 결과. 매각·취하면 끝(closed)."""
    if not rounds or any(x["sale_date"] >= today for x in rounds):
        return None
    last = rounds[-1]
    code = (sale or {}).get("result") or last["result"] or "unknown"
    if code == "scheduled":
        code = "unknown"  # 기일은 지났는데 결과를 아직 못 받음
    bid = (sale or {}).get("winning_bid_krw")
    return {
        "date": last["sale_date"].isoformat(),
        "code": code,
        "text": RESULT_KO.get(code, code),
        "closed": code in ("sold", "withdrawn"),
        "winning_bid_krw": bid,
        "rate": float(sale["sale_rate"]) if sale and sale.get("sale_rate") is not None else None,
        "expected": expected,
        "within": bool(bid and expected and expected[0] <= bid <= expected[1]),
    }


@memo()
def detail(item_id: str, today: date) -> dict[str, Any] | None:
    """여러 조회를 한 번에 묶어 보냄(pipeline) — DB 왕복이 8번에서 1번으로 줄어 빨라짐(10/20)."""
    item_no = int(str(item_id).rsplit("-", 1)[-1] or 1)
    with connect() as c:
        with c.pipeline():
            q_item = c.execute(_ITEM_SQL, {"id": item_id, "vehicles": VEHICLES})
            # 매각기일: 우리가 받은 회차 + 그 전 매각결과(11/1 — 유찰 12번 물건이 1줄만 보였음)
            # 최저가가 앞 회차보다 올라간 회차(감정가부터 다시 — 11/24 57221)는 그 사이 문건의 확약서 · 재감정을 같이
            q_rounds = c.execute(
                """with x as (
                     select sale_date, min_price_krw, appraisal_krw, result from core.rounds where item_id = %(id)s
                     union all
                     select s.sale_date, s.min_price_krw, s.appraisal_krw, s.result from core.sale_results s
                     where s.item_id = %(id)s and not exists (select 1 from core.rounds r
                           where r.item_id = s.item_id and r.sale_date = s.sale_date)
                     -- 다음 회차가 공고(preview)돼 물건에는 기일 · 최저가가 있는데 회차 줄이 아직 없을 때(11/24 수원 2025타경57005 —
                     -- 머리엔 12/14 인데 표에 없고 「다음 기일은 아직 안 잡혔어요」, preview 695건)
                     union all
                     select i.sale_date, i.min_price_krw, i.appraisal_krw, 'scheduled' from core.items i
                     where i.item_id = %(id)s and i.sale_date is not null
                       and not exists (select 1 from core.rounds r where r.item_id = i.item_id and r.sale_date = i.sale_date)
                       and not exists (select 1 from core.sale_results s where s.item_id = i.item_id
                                       and s.sale_date = i.sale_date)),
                   y as (select x.*, lag(min_price_krw) over w as prev_min, lag(sale_date) over w as prev_date,
                                lag(appraisal_krw) over w as prev_app
                         from x window w as (order by sale_date))
                   select sale_date, prev_date, min_price_krw, result,
                          min_price_krw > prev_min as restarted,
                          coalesce(appraisal_krw <> prev_app, false) as reappraised,
                          case when min_price_krw > prev_min then (
                            select jsonb_build_object('date', e.event_date, 'text', e.text_masked)
                            from core.case_events e
                            where e.case_id = (select case_id from core.items where item_id = %(id)s)
                              and e.event_date between prev_date and sale_date and e.text_masked ~ '확약서'
                            order by e.event_date desc limit 1) end as why
                   from y order by sale_date""",
                {"id": item_id},
            )
            q_events = c.execute(
                f"""select event_date::text as date, category, importance,
                          case when {_ENDED} then text_masked else coalesce(text_raw, text_masked) end as text,
                          after_deadline
                   from core.case_events where case_id = {_CASE} and importance in ('high', 'mid')
                   order by event_date desc nulls last limit 12""",
                (item_id, item_id),
            )
            q_tenants = c.execute(
                f"""select case when {_ENDED} then name_masked else coalesce(name_raw, name_masked) end as name,
                          occupied_part as part, move_in_date::text as move_in,
                          fixed_date::text as fixed, claim_date::text as claim, deposit_krw, monthly_rent_krw
                   from core.tenants where case_id = {_CASE} and (item_id is null or item_id = %s)
                   order by move_in_date nulls last""",
                (item_id, item_id, item_id),
            )
            q_end = c.execute(f"select {_ENDED} as ended", (item_id,))
            q_spec = c.execute(
                # 명세서는 작성일이 있는 가장 최근 판(spec_payload) — 11/26 128843: 다음 회차 명세서 전 판이 최신이면
                # 앞 회차의 인수 권리가 사라졌음. 기일 목록 · 요항은 그대로 가장 최근 판(payload)
                f"select payload, fetched_at, (select s.payload from raw.court_doc_raw s where s.case_id = {_CASE}"
                " and s.doc_kind = %s and s.payload->'dma_result'->'dspslGdsDxdyInfo'->>'gdsSpcfcWrtYmd' is not null"
                " order by s.fetched_at desc limit 1) as spec_payload,"
                f" (select s.fetched_at from raw.court_doc_raw s where s.case_id = {_CASE}"
                " and s.doc_kind = %s and s.payload->'dma_result'->'dspslGdsDxdyInfo'->>'gdsSpcfcWrtYmd' is not null"
                " order by s.fetched_at desc limit 1) as spec_at"
                f" from raw.court_doc_raw where case_id = {_CASE} "
                "and doc_kind = %s and jsonb_typeof(payload->'dma_result') = 'object' and payload->'dma_result' <> jsonb_build_object()"
                " order by fetched_at desc limit 1",
                (
                    item_id,
                    f"item_detail_{item_no}",
                    item_id,
                    f"item_detail_{item_no}",
                    item_id,
                    f"item_detail_{item_no}",
                ),
            )
            q_apr = c.execute(
                f"""select distinct on (doc_kind) doc_kind, payload from raw.court_doc_raw where case_id = {_CASE}
                    and doc_kind in ('appraisal', 'appraisal_pdf') order by doc_kind, fetched_at desc""",
                (item_id,),
            )
            q_file = c.execute(
                f"select path from core.appraisal_files where case_id = {_CASE}", (item_id,)
            )
            q_docs = c.execute(
                f"select doc_kind, max(fetched_at) as t from raw.court_doc_raw where case_id = {_CASE} group by 1",
                (item_id,),
            )
            q_hol = c.execute(
                "select holiday_date from ref.holidays where checked and holiday_date >= %s",
                (today,),
            )
            # 같은 단지(같은 법정동·지번) 실거래 2년 — 추이(10/27)
            q_trades = c.execute(
                """select t.deal_kind, t.deal_date, t.price_krw, t.deposit_krw, t.monthly_rent_krw, t.area_m2
                   from core.trades t join core.items i on t.region_code = left(i.region_code, 8) || '00' and i.lot_no = t.lot_no
                   where i.item_id = %s and t.deal_date >= %s""",
                (item_id, today - timedelta(days=730)),
            )
            # 같은 단지 지난 낙찰(같은 동 이름·지번이 주소에 있는 매각 결과, 이 사건은 빼고)
            q_peers = c.execute(PEERS_SQL, (item_id,))
            # 지난 실거래 요약(core.trade_yearly)이 있는 단지인지(11/21) — 있으면 「실거래 전체 보기」(옥스 안 화면)
            q_hist = c.execute(
                f"""select count(*) as n from core.trade_yearly m join core.items i
                     on m.region_code = left(i.region_code, 8) || '00' and m.lot_no = i.lot_no
                       and m.prop_type in ({KIND_SQL}, {OTHER_KIND_SQL})
                   where i.item_id = %s""",
                (item_id,),
            )
            # 이 건물 거래가 없을 때 같은 동네 비슷한 집이 있는지(11/21) — item_trades.NEAR_* 와 같은 조건
            q_near = c.execute(
                f"""select count(*) as n, count(distinct t.lot_no) as lots
                   from core.trades t join core.items i
                     on t.region_code = left(i.region_code, 8) || '00' and t.prop_type = {KIND_SQL}
                   where i.item_id = %s and t.deal_kind = 'sale' and t.price_krw > 0
                     and t.deal_date >= current_date - 730 and t.lot_no is distinct from i.lot_no
                     and t.area_m2 between i.building_area_m2 * 0.9 and i.building_area_m2 * 1.1
                     and abs(t.build_year - {APPROVED_SQL}) <= 5""",
                (item_id,),
            )
            # 가까운 역 세 곳(직선 3km 안 — 준역세권까지) — 상세 「역까지 걸어서」(11/12) · 입지 등급(11/13)
            q_stn = c.execute(
                """select st.name_ko as name, st.line_name as line,
                          st_y(st.geom::geometry) as lat, st_x(st.geom::geometry) as lon,
                          round(st_distance(st.geom, i.geom::geography))::int as straight_m
                   from core.items i join ref.stations st
                     on st.closed_date is null and i.geom is not null
                    and st_dwithin(st.geom, i.geom::geography, 3000)
                   where i.item_id = %s order by st.geom <-> i.geom::geography limit 10""",
                (item_id,),
            )
            # 입지(LOC-01, 11/13): 주요 업무지구 역까지 직선 · 1km 안 정비사업(대표지번 좌표)
            q_hubs = c.execute(
                """select h.name_ko as name, h.line_name as line,
                          round(st_distance(h.geom, i.geom::geography))::int as straight_m
                   from core.items i join ref.stations h
                     on h.closed_date is null and h.name_ko = any(%s) and i.geom is not null
                   where i.item_id = %s""",
                (list(HUBS), item_id),
            )
            q_zones = c.execute(
                f"""select p.address as key, z.name, z.biz_type, z.stage,
                           round(st_distance(p.geom, i.geom::geography))::int as straight_m
                    from core.items i
                    join ref.place_points p on p.geom is not null and i.geom is not null
                     and st_dwithin(p.geom, i.geom::geography, {ZONE_NEAR_M})
                    join ref.redev_zones z on {ZONE_ADDRESS_SQL} = p.address and {ZONE_OURS_SQL}
                    where i.item_id = %s
                    order by straight_m, z.zone_id limit 30""",
                (item_id,),
            )
            # K-apt 단지(11/30): 같은 법정동 단지 — 지번은 아래에서 맞춤(물건 지번 꼴이 여럿이라 파이썬에서)
            q_kapt = c.execute(
                """select k.jibun_key, k.units, k.heat, k.hall, k.parking_ground, k.parking_under
                   from core.items i join ref.kapt k on k.bjd_code = i.region_code and k.jibun_key is not null
                   where i.item_id = %s""",
                (item_id,),
            )
            # 가까운 초 · 중 · 고(11/30 대표님 — 탱크옥션보다 낫게): 학교급마다 직선 2km 안 가장 가까운 곳
            q_sch = c.execute(
                f"""select distinct on (s.level) s.level, s.name,
                          round(st_distance(s.geom, i.geom::geography))::int as straight_m
                   from core.items i join ref.schools s
                     on i.geom is not null and st_dwithin(s.geom, i.geom::geography, {SCHOOL_NEAR_M})
                    and s.level = any(%s) and coalesce(s.status, '운영') = '운영'
                   where i.item_id = %s
                   order by s.level, s.geom <-> i.geom::geography""",
                (list(SCHOOL_LEVELS), item_id),
            )
            # 해마다 공시가격(11/30 대표님 — 탱크옥션보다 낫게): 지난 5년 + 올해
            q_off = c.execute(
                "select kind, std_year, payload from raw.official_price_years where item_id = %s",
                (item_id,),
            )
            q_sale = c.execute(
                """select result, winning_bid_krw, sale_rate, sale_date from core.sale_results
                   where item_id = %s order by sale_date desc limit 1""",
                (item_id,),
            )
        r = q_item.fetchone()
        if not r:
            return None
        rounds = q_rounds.fetchall()
        events = q_events.fetchall()
        tenants = q_tenants.fetchall()
        sp = q_spec.fetchone()
        ended = bool(q_end.fetchone()["ended"])  # type: ignore[index]
        if ended and r and r.get("note_masked"):
            r = {**r, "note_masked": mask_names(r["note_masked"])}
        apr = {x["doc_kind"]: x["payload"] or {} for x in q_apr.fetchall()}
        pdf = q_file.fetchone()
        doc_times = {x["doc_kind"]: x["t"] for x in q_docs.fetchall()}
        hol = [x["holiday_date"] for x in q_hol.fetchall()]
        trades = q_trades.fetchall()
        peers = q_peers.fetchall()
        hist = q_hist.fetchone()["n"]  # type: ignore[index]
        near = q_near.fetchone()
        sale = q_sale.fetchone()
        stations = q_stn.fetchall()
        hubs = q_hubs.fetchall()
        zones = q_zones.fetchall()
        off = q_off.fetchall()
        sch = q_sch.fetchall()
        kapts = q_kapt.fetchall()
    spec, spec_at = (
        (spec_sheet(sp["spec_payload"], hide=ended), sp["spec_at"])
        if sp and sp.get("spec_payload")
        else (None, None)
    )
    if spec_at:
        doc_times["spec_sheet"] = spec_at
    out = build_detail(
        r,
        rounds,
        events,
        tenants,
        reduction_table(today).get(r["court_code"]),
        today,
        hol,
        doc_times,
        spec,
        sale,
    )
    out["next_round"]["fail_odds"] = odds_for(r, today)
    if sp:  # 우리 자료 전(9/30 전)의 매각 · 불허가 · 미납도 회차 표에(11/26 대표님 — 대치 2023타경113343)
        out["rounds"] = past_sales(sp["payload"], out["rounds"])
    cx = build_complex(trades, peers, c_area(r), today)
    for q in out["questions"]:
        if q["key"] == "worth":
            q["body"]["complex"] = cx
            q["body"]["history_n"] = hist
            q["body"]["official_years"] = official_years(
                off, c_area(r), r.get("appraisal_krw"), r.get("address")
            )
            q["body"]["nearby_ok"] = (
                not hist and near["n"] >= NEAR_MIN_N and near["lots"] >= NEAR_MIN_LOTS  # type: ignore[index]
            )
    out["same_house"] = same_house(item_id)
    out["same_building"] = same_building(item_id)
    add_ratio(out, r)
    out["interest"] = interest(item_id)
    # 법원 사이트 관심 등록 수(0073, 11/21) — 법원이 준 그대로 · 받은 날 함께
    if r.get("court_interest") is not None:
        at = r.get("court_interest_at")
        out["court_interest"] = {"n": r["court_interest"], "at": at.isoformat() if at else None}
    out["court_bidders"] = court_bidders(item_id)
    out["photos"] = photos(item_id)
    out["stations"] = walk_stations(stations)
    p = parse_jibun(r.get("lot_no"))
    lot = lot_key(*p) if p else None
    kapt = max(
        (k for k in kapts if k["jibun_key"] == lot), key=lambda k: k["units"] or 0, default=None
    )
    if kapt:  # 한 필지에 단지가 여럿이면 세대가 많은 것
        for q in out["questions"]:
            if q["key"] == "buy":
                q["body"]["building"] = {
                    **(q["body"].get("building") or {}),  # 건폐율 줄(add_ratio)은 지킴
                    **(building_lines(r.get("building"), kapt) or {}),
                }
    out["schools"] = walk_schools(sch) if _HOME.search(r.get("usage_name") or "") else []
    by_hub: dict[str, dict[str, Any]] = {}
    for h in hubs:  # 환승역은 노선마다 한 줄 → 이름으로 하나
        x = by_hub.setdefault(
            h["name"], {"name": h["name"], "lines": [], "straight_m": h["straight_m"]}
        )
        x["lines"].append(h["line"])
        x["straight_m"] = min(x["straight_m"], h["straight_m"])
    out["location"] = location(
        out["stations"],
        list(by_hub.values()),
        zones,
        inside_zone(r.get("redev"), r.get("plan_zone")),
    ).value
    out["appraisal"] = appraisal_section(
        sp["payload"] if sp else None,
        apr,
        # 11/25 대표님: 끝난 사건(매각 + 30일)은 감정평가서 원본을 보이지 않음 — 업계 공동 선언 · 약관 제6조의2
        None if ended else pdf_url(pdf["path"] if pdf else None),
    )
    return out


SCHOOL_LEVELS = ("초등학교", "중학교", "고등학교")
SCHOOL_NEAR_M = 2000  # 직선 2km 넘는 학교는 「가까운 학교」로 안 냄
_HOME = re.compile(r"아파트|연립|다세대|빌라|주택|오피스텔")


def walk_schools(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """학교급마다 가장 가까운 한 곳 — 초 · 중 · 고 차례(WALK-01 어림, 순수 함수)."""
    from aucs_rules.walk import walk_estimate

    order = {lv: n for n, lv in enumerate(SCHOOL_LEVELS)}
    out = []
    for r in sorted(rows, key=lambda x: order.get(x["level"], 9)):
        w = walk_estimate(r["straight_m"]).value or {}
        out.append({"level": r["level"], "name": r["name"], **w})
    return out


def walk_stations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """가까운 역 세 곳 — 같은 역 이름(환승역 노선 여럿)은 하나로 묶어 노선을 합침(WALK-01 어림)."""
    from aucs_rules.walk import station_name, walk_estimate

    by: dict[str, dict[str, Any]] = {}
    for r in rows:
        x = by.setdefault(
            r["name"],
            {
                "name": station_name(r["name"]),
                "lines": [],
                "straight_m": r["straight_m"],
                "lat": r["lat"],
                "lon": r["lon"],
            },
        )
        if r["line"] and r["line"] not in x["lines"]:
            x["lines"].append(r["line"])
    out = []
    for x in list(by.values())[:3]:
        w = walk_estimate(x["straight_m"]).value or {}
        out.append({**x, **w})
    return out


def pdf_url(path: str | None) -> str | None:
    """감정평가서 원본 저장소 경로 → 공개 주소(11/11 대표님 — 원본 그대로 보임)."""
    if not path or not settings.SUPABASE_URL:
        return None
    return f"{settings.SUPABASE_URL}/storage/v1/object/public/appraisal-pdfs/{path}"


def appraisal_section(
    payload: dict[str, Any] | None,
    apr: dict[str, dict[str, Any]] | None = None,
    pdf: str | None = None,
) -> dict[str, Any] | None:
    """「감정평가 요점」 칸(11/4 대표님 — 개인정보 가리고 쓰기 허락, 평가사 이름을 곁에 붙임).

    법원 물건상세의 감정평가요항표 요약 글. 회사 이름은 이 자료에 없어(문건송달에도 가려져 있음)
    감정평가서 원본(kapa_pdf)을 받으면 채움 — 그 전에는 None 이고 화면은 출처만 적음. 가격시점은 법원 감정평가서 정보.
    감정가 나눔(11/7): 토지·건물 금액 · 제시외 건물 · 대지권도 같은 물건상세에서."""
    dr = (payload or {}).get("dma_result") or {}
    a = apr or {}
    # 법원 요항을 아직 못 받았으면 받아 둔 감정평가서 원본의 요항표로(11/11)
    points = parse_points(dr.get("aeeWevlMnpntLst") or (a.get("appraisal_pdf") or {}).get("points"))
    ymd = str(((a.get("appraisal") or {}).get("info") or {}).get("dspslPrcCrtrYmd") or "")
    price_date = f"{ymd[:4]}.{ymd[4:6]}.{ymd[6:8]}" if len(ymd) == 8 else None
    firm = (a.get("appraisal_pdf") or {}).get("firm")
    parts = appraisal_parts(
        dr.get("gdsDspslObjctLst"), dr.get("gdsNotSugtBldLsstAll"), dr.get("rgltLandLstAll")
    ).value
    if not points and not price_date and not parts and not pdf:
        return None
    return {
        "points": points,
        "firm": firm,
        "price_date": price_date,
        "parts": parts or None,
        "pdf_url": pdf,  # 원본이 있으면 바로 열고, 없으면 화면이 법원으로 안내(11/11)
    }


def photos(item_id: str) -> list[str]:
    """법원 현장 사진(휴대폰 크기, Storage 공개 주소). 매각 뒤 30일 지나면 지워져 빈 목록(11/1)."""
    if not settings.SUPABASE_URL:
        return []
    with connect() as c:
        rows = c.execute(
            """select p.path from core.item_photos p join core.items i using (case_id)
               where i.item_id = %s order by p.seq""",
            (item_id,),
        ).fetchall()
    return [u for r in rows if (u := photo_url(r["path"]))]


def add_ratio(out: dict[str, Any], r: dict[str, Any]) -> None:
    """땅 · 단독 · 근린 등만: 「무엇을 사나」 건물 줄에 건폐율 · 용적률(표제부, 11/21)."""
    p = parse_jibun(r.get("lot_no"))
    if not p or not r.get("region_code") or not RATIO_USES.search(r.get("usage_name") or ""):
        return
    with connect() as c:
        rows = c.execute(
            "select data from core.building_register where region_code = %s and lot_no = %s"
            " and kind = 'title' order by seq",
            (r["region_code"], lot_key(*p)),
        ).fetchall()
    line = ratio_line(pick_title([x["data"] for x in rows], None))
    if not line:
        return
    for q in out["questions"]:
        if q["key"] == "buy" and q["body"].get("building"):
            q["body"]["building"]["ratio"] = line
