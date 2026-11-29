"""알림 만들기·보내기 (하루 한 번, 분석 뒤).

1) 저장한 조건: 조건을 저장한 뒤 처음 들어온 물건만 '새 물건'으로 모아 한 통.
2) 관심 물건: 매각기일·최저가·결과가 바뀌면 한 통씩. 처음 본 값은 기준으로만 적고 알리지 않음.
3) 입찰 전 확인(실패 예방 3단계): 기일 7일 전 「명세서가 나왔어요」, 입찰일 아침(--morning) 「오늘 다시 볼 것」.
5) 공매(온비드): 조건에 맞는 새 공매, 관심 공매의 최저가·목록·결과, 입찰 마감(전날 저녁·당일 아침).
4) 낙찰 받은 물건: 대금기한·취득세·인도명령 마감 3일 전에 한 통씩(일정은 aucs_rules.schedule).
같은 (사람, 물건, 종류, 새 값)은 app.alert_events 의 unique 로 한 번만.
"""

import argparse
import json
import os
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg
from aucs_rules.find_filter import (
    ANALYSIS_JOIN,
    COURT_VISIBLE,
    ONBID_VISIBLE,
    court_where,
    onbid_where,
)
from aucs_rules.fmt import won_unit as won
from aucs_rules.schedule import after_sale, short

from aucs_workers.db import connect
from aucs_workers.jobs.runlog import run

WATCH_KINDS = ("sale_date", "min_price", "result", "listing")
RESULT_KO = {
    "sold": "매각",
    "failed": "유찰",
    "changed": "변경",
    "withdrawn": "취하",
    "dismissed": "기각",
}


@dataclass(frozen=True)
class Change:
    kind: str
    prev: str | None
    new: str


def watch_changes(prev: dict[str, str], cur: dict[str, str | None]) -> list[Change]:
    """지난 값과 지금 값을 비교. 지난 값이 없으면 기준(prev=None)으로만 돌려줌."""
    out = []
    for k in WATCH_KINDS:
        v = cur.get(k)
        if v is None or prev.get(k) == v:
            continue
        out.append(Change(k, prev.get(k), v))
    return out


def change_text(place: str, ch: Change, *, onbid: bool = False) -> tuple[str, str]:
    if ch.kind == "sale_date":
        return f"{place} 매각기일이 바뀌었어요", f"{ch.prev} → {ch.new}"
    if ch.kind == "min_price":
        a, b = int(ch.prev or 0), int(ch.new)
        return f"{place} 최저가가 {'내렸' if b < a else '올랐'}어요", f"{won(a)} → {won(b)}"
    if ch.kind == "listing" and onbid:
        if ch.new == "gone":
            return (
                f"{place} 온비드 목록에서 빠졌어요",
                "취소·낙찰·수의계약 전환일 수 있어요 · 온비드에서 확인하세요",
            )
        return f"{place} 다시 온비드 목록에 올라왔어요", "입찰 기간과 최저가를 확인해 보세요"
    if ch.kind == "result" and onbid:
        return f"{place} 공매 {ch.new}", "입찰 결과를 확인해 보세요"
    if ch.kind == "listing":
        if ch.new == "gone":
            return (
                f"{place} 법원 목록에서 빠졌어요",
                "기일 변경이나 취하일 수 있어요 · 법원에서 확인하세요",
            )
        return f"{place} 다시 법원 목록에 올라왔어요", "매각기일과 최저가를 확인해 보세요"
    return f"{place} {RESULT_KO.get(ch.new, ch.new)}", "결과를 확인해 보세요"


def match_sql(filters: dict[str, Any], today: date) -> tuple[str, dict[str, Any]]:
    """저장한 조건 → 경매 물건 조건. 손님에게 보이는 물건(공개·부동산·목록에 있음·분석 끝)과 찾기 조건 모두
    규칙 FIND-03 한 곳(11/8 — 예전엔 API를 베껴 적어 공개·분석 끝 조건이 빠져 있었음). 별칭 i·c·a."""
    cond, p = court_where(filters, today)
    return COURT_VISIBLE + cond, p


def onbid_match_sql(filters: dict[str, Any], today: date) -> tuple[str, dict[str, Any]] | None:
    """저장한 조건 → 공매 물건 조건(FIND-03, 값 이름은 경매와 같음). 「경매만」 조건이면 None."""
    ow = onbid_where(filters)
    if ow is None:
        return None
    _, p = court_where(filters, today)
    return ONBID_VISIBLE + ow, p


def _event(
    conn: psycopg.Connection, uid: Any, item_id: str, kind: str, prev: str | None, new: str
) -> int | None:
    row = conn.execute(
        "insert into app.alert_events (user_id, item_id, kind, prev_value, new_value) values (%s,%s,%s,%s,%s) "
        "on conflict do nothing returning event_id",
        (uid, item_id, kind, prev, new),
    ).fetchone()
    return int(row[0]) if row else None


def _noti(
    conn: psycopg.Connection, uid: Any, event_id: int | None, title: str, body: str, link: str
) -> None:
    conn.execute(
        "insert into app.notifications (user_id, event_id, title, body, link) values (%s,%s,%s,%s,%s)",
        (uid, event_id, title, body, link),
    )


def make_search_alerts(conn: psycopg.Connection) -> int:
    n = 0
    for sid, uid, name, filters, since in conn.execute(
        "select search_id, user_id, name, filters, created_at from app.saved_searches where active"
    ).fetchall():
        cond, p = match_sql(filters, date.today())
        rows = conn.execute(
            f"""select i.item_id from core.items i join core.cases c using (case_id) {ANALYSIS_JOIN}
                where {cond} and (select min(fetched_at) from raw.court_item_raw r where r.doc_key = i.doc_key) > %(since)s""",
            {**p, "since": since},
        ).fetchall()
        fresh = [r[0] for r in rows if _event(conn, uid, r[0], "new_match", None, str(sid))]
        if fresh:
            _noti(
                conn,
                uid,
                None,
                f"{name}에 새 물건 {len(fresh)}건",
                "오늘 새로 올라온 물건이에요",
                "/home",
            )
            n += 1
    return n


def make_onbid_search_alerts(conn: psycopg.Connection) -> int:
    n = 0
    for sid, uid, name, filters, since in conn.execute(
        "select search_id, user_id, name, filters, created_at from app.saved_searches where active"
    ).fetchall():
        m = onbid_match_sql(filters, date.today())
        if m is None:
            continue
        cond, p = m
        rows = conn.execute(
            f"select o.item_id from core.onbid_items o where {cond} and o.first_seen_at > %(since)s",
            {**p, "since": since},
        ).fetchall()
        fresh = [r[0] for r in rows if _event(conn, uid, r[0], "new_match", None, str(sid))]
        if fresh:
            _noti(
                conn,
                uid,
                None,
                f"{name}에 새 공매 {len(fresh)}건",
                "온비드에 새로 올라온 물건이에요",
                "/find",
            )
            n += 1
    return n


_ONBID_PLACE = "coalesce(o.sigungu, '') || ' ' || coalesce(o.usage_name, '')"


def make_onbid_watch_alerts(conn: psycopg.Connection) -> int:
    n = 0
    rows = conn.execute(
        f"""select w.user_id, o.item_id, {_ONBID_PLACE}, o.min_price_krw::text,
                  (select r.result from core.onbid_results r where r.mng_no = o.mng_no
                   order by r.opened_at desc limit 1),
                  case when o.status_code = 'gone' then 'gone' else 'listed' end
           from app.watch_items w join core.onbid_items o using (item_id)"""
    ).fetchall()
    for uid, item_id, place, min_price, result, listing in rows:
        prev: dict[str, str] = dict(
            conn.execute(
                """select distinct on (kind) kind, new_value from app.alert_events
                   where user_id = %s and item_id = %s and kind = any(%s) order by kind, created_at desc""",
                (uid, item_id, list(WATCH_KINDS)),
            ).fetchall()
        )
        cur = {"min_price": min_price, "result": result, "listing": listing}
        for ch in watch_changes(prev, cur):
            eid = _event(conn, uid, item_id, ch.kind, ch.prev, ch.new)
            if eid and ch.prev is not None:
                title, body = change_text(place.strip(), ch, onbid=True)
                _noti(conn, uid, eid, title, body, f"/item/{item_id}")
                n += 1
    return n


def make_onbid_close_alerts(conn: psycopg.Connection, *, morning: bool) -> int:
    """관심 공매 입찰 마감. 저녁: 내일 마감 / 아침: 오늘 마감(온비드는 마감 시각까지 인터넷으로 냄)."""
    days = 0 if morning else 1
    n = 0
    for uid, item_id, place, end_hm, end_day in conn.execute(
        f"""select w.user_id, o.item_id, {_ONBID_PLACE},
                  to_char(o.bid_end at time zone 'Asia/Seoul', 'HH24:MI'),
                  (o.bid_end at time zone 'Asia/Seoul')::date::text
           from app.watch_items w join core.onbid_items o using (item_id)
           where o.status_code = 'active' and o.bid_end > now()
             and (o.bid_end at time zone 'Asia/Seoul')::date = (now() at time zone 'Asia/Seoul')::date + %s""",
        (days,),
    ).fetchall():
        eid = _event(
            conn, uid, item_id, "onbid_close_morning" if morning else "onbid_close", None, end_day
        )
        if not eid:
            continue
        when = "오늘" if morning else "내일"
        _noti(conn, uid, eid, f"공매 입찰 마감 {when} {end_hm} · {place.strip()}",
              "보증금은 마감 전에 가상계좌로 넣어야 입찰이 돼요", f"/item/{item_id}/onbid-bid")  # fmt: skip
        n += 1
    return n


def mock_text(
    place: str, bid: int | None, decision: str, result: str, win: int | None
) -> tuple[str, str] | None:
    """모의입찰 결과 알림 문구 (순수 함수). 결과가 매각·유찰일 때만."""
    if result == "failed":
        if decision == "bid" and bid:
            return f"{place} 유찰됐어요", f"내 금액 {won(bid)}이었다면 낙찰됐을 거예요"
        return None
    if result != "sold" or not win:
        return None
    if decision == "skip":
        return f"{place} {won(win)}에 팔렸어요", "안 들어간 판단을 내 분석 노트에서 돌아봐요"
    if bid and bid >= win:
        return f"{place} 내 금액이면 낙찰이었어요", f"낙찰가 {won(win)} · 내 금액 {won(bid)}"
    if bid:
        return (
            f"{place} {won(win - bid)} 모자랐어요",
            f"낙찰가 {won(win)} · 비슷한 물건을 내 분석 노트에 모아 뒀어요",
        )
    return None


def make_mock_alerts(conn: psycopg.Connection) -> int:
    """「내 모의입찰가라면 낙찰됐을까」 — 결과가 나온 다음 날 한 통(2주 안 결과만)."""
    n = 0
    for uid, item_id, sale_date, decision, bid, result, win, place in conn.execute(
        """select m.user_id, m.item_id, m.sale_date::text, m.decision, m.bid_krw, r.result, r.winning_bid_krw,
                  coalesce(i.gu, i.sigungu, '') || ' ' || coalesce(i.building_desc, i.usage_name, '')
           from app.mock_bids m
           join core.items i using (item_id)
           join lateral (select result, winning_bid_krw from core.sale_results s
                         where s.item_id = m.item_id and s.sale_date = m.sale_date
                         order by fetched_at desc limit 1) r on true
           where m.sale_date < current_date and m.sale_date >= current_date - 14"""
    ).fetchall():
        txt = mock_text(place.strip(), bid, decision, result, win)
        if not txt:
            continue
        eid = _event(conn, uid, item_id, "mock_result", None, sale_date)
        if eid:
            _noti(conn, uid, eid, txt[0], txt[1], "/me")
            n += 1
    return n


def make_watch_alerts(conn: psycopg.Connection) -> int:
    n = 0
    rows = conn.execute(
        """select w.user_id, i.item_id, coalesce(i.gu, i.sigungu, '') || ' ' || coalesce(i.building_desc, i.usage_name, ''),
                  i.sale_date::text, i.min_price_krw::text,
                  (select result from core.rounds r where r.item_id = i.item_id and r.result <> 'scheduled'
                   order by sale_date desc limit 1),
                  case when i.status_code = 'gone' then 'gone' else 'listed' end
           from app.watch_items w join core.items i using (item_id)"""
    ).fetchall()
    for uid, item_id, place, sale_date, min_price, result, listing in rows:
        prev: dict[str, str] = dict(
            conn.execute(
                """select distinct on (kind) kind, new_value from app.alert_events
                   where user_id = %s and item_id = %s and kind = any(%s) order by kind, created_at desc""",
                (uid, item_id, list(WATCH_KINDS)),
            ).fetchall()
        )
        cur = {
            "sale_date": sale_date,
            "min_price": min_price,
            "result": result,
            "listing": listing,
        }
        for ch in watch_changes(prev, cur):
            eid = _event(conn, uid, item_id, ch.kind, ch.prev, ch.new)
            if eid and ch.prev is not None:
                title, body = change_text(place.strip(), ch)
                _noti(conn, uid, eid, title, body, f"/item/{item_id}")
                n += 1
    return n


# 공고 전 사건(11/27): 담아 둔 예정물건이 매각공고(물건 목록)에 들어오면 한 통 + 그 물건들을 관심에 넣음.
#   관심에 넣은 물건은 다음부터 make_watch_alerts 가 기일 · 최저가 · 결과를 알림(처음 값은 기준으로만).
UPCOMING_SQL = """select w.user_id, w.court_code, w.case_no, i.item_id, i.sale_date, i.appraisal_krw,
       coalesce(i.gu, i.sigungu, '') || ' ' || coalesce(i.building_desc, i.usage_name, '') as place
  from app.upcoming_watches w
  join core.cases c on c.court_code = w.court_code and c.case_no = w.case_no
  join core.items i on i.case_id = c.case_id
 where w.notified_at is null
 order by w.user_id, w.court_code, w.case_no, i.item_no"""


def upcoming_text(
    case_no: str, place: str, sale_date: Any, appraisal: int | None
) -> tuple[str, str]:
    """(순수 함수) 공고 전 사건이 매각공고됐을 때 알림 글."""
    when = f"첫 매각기일 {sale_date:%m월 %d일}" if sale_date else "매각기일은 곧 나와요"
    worth = f" · 감정가 {won(appraisal)}" if appraisal else ""
    return f"{case_no} 매각공고됐어요", f"{place.strip()} · {when}{worth} · 관심 물건에 넣었어요"


def make_upcoming_alerts(conn: psycopg.Connection) -> int:
    n, done = 0, set()
    for uid, court, case_no, item_id, sale_date, appraisal, place in conn.execute(
        UPCOMING_SQL
    ).fetchall():
        conn.execute(
            "insert into app.watch_items (user_id, item_id) values (%s, %s) on conflict do nothing",
            (uid, item_id),
        )
        if (uid, court, case_no) in done:
            continue
        done.add((uid, court, case_no))
        eid = _event(conn, uid, item_id, "upcoming_listed", None, case_no)
        if eid:
            title, body = upcoming_text(case_no, place, sale_date, appraisal)
            _noti(conn, uid, eid, title, body, f"/item/{item_id}")
            n += 1
        conn.execute(
            "update app.upcoming_watches set notified_at = now() "
            "where user_id = %s and court_code = %s and case_no = %s",
            (uid, court, case_no),
        )
    return n


# ── 경매개시 알림(11/28, 예정물건 3단계) — 동네(시군구) · 단지(지역 코드 + 지번). 걸어 둔 뒤 처음 본 것만.
HOME_LINK, UP_LINK = "/more/home-watch", "/collections?key=upcoming"  # 내 집 · 단지 알림 누르면
UP_KINDS = ["01", "02", "03"]  # 토지 · 건물 · 집합건물(자동차 등은 주소 칸이 밀려 뺌)
AREA_SQL = """
select count(*)::int as n, max(u.first_seen_at) as last
  from core.upcoming_cases u
 where u.first_seen_at > %(since)s and u.list_kind = any(%(kinds)s)
   and not exists (select 1 from core.cases c where c.court_code = u.court_code and c.case_no = u.case_no)
   and (u.sigungu = any(%(sg)s) or split_part(u.sigungu, ' ', 1) = any(%(sg)s))"""
LOT_UP_SQL = """
select u.court_code, u.case_no, u.building_name, u.building_detail, u.first_seen_at
  from core.upcoming_cases u
 where u.region_code = %(rc)s and u.lot_no = %(lot)s and u.first_seen_at > %(since)s
   and u.list_kind = any(%(kinds)s)
   and not exists (select 1 from core.cases c where c.court_code = u.court_code and c.case_no = u.case_no)"""
LOT_ITEM_SQL = f"""
select i.item_id, c.case_no, i.sale_date, i.address
  from core.items i join core.cases c using (case_id) {ANALYSIS_JOIN}
 where {COURT_VISIBLE} and i.region_code = %(rc)s and i.lot_no = %(lot)s
   and (select min(fetched_at) from raw.court_item_raw r where r.doc_key = i.doc_key) > %(since)s"""


def unit_match(unit: str | None, text: str | None) -> bool:
    """(순수 함수) 내 집에 호를 적었으면 그 호가 적힌 사건 · 물건만(「4층401호」 · 「101동 401호」). 호가 없으면 모두."""
    if not unit:
        return True
    return bool(re.search(rf"(^|[^0-9]){re.escape(unit)}\s*호", text or ""))


def area_text(sigungu: list[str], n: int) -> tuple[str, str]:
    """(순수 함수) 동네 알림 글 — 하루 한 번 묶음."""
    place = sigungu[0] + (f" 외 {len(sigungu) - 1}곳" if len(sigungu) > 1 else "")
    return (
        f"{place}에 곧 나올 물건 {n}건",
        "경매가 막 시작된 사건이에요 · 매각 날짜가 잡히기 전에 미리 보세요",
    )


def lot_text(
    label: str, case_no: str, *, unit: str | None = None, sale_date: Any = None, home: bool = False
) -> tuple[str, str]:
    """(순수 함수) 단지 알림 글 — 공고 전 사건(sale_date 없음) · 매각공고 물건(sale_date 있음).
    home = 내 집 지키기(11/29) — 「내 집(…)」으로."""
    if home:
        label = f"내 집({label})"
    if sale_date:
        return f"{label}에 경매 물건이 나왔어요", f"{case_no} · 첫 매각기일 {sale_date:%m월 %d일}"
    return (
        f"{label}에 경매가 시작됐어요",
        f"{case_no}{f' · {unit}' if unit else ''} · 매각 날짜가 잡히기 전 사건이에요",
    )


def make_area_alerts(conn: psycopg.Connection) -> int:
    n = 0
    for uid, sg, since in conn.execute(
        "select user_id, sigungu, checked_at from app.upcoming_areas"
    ).fetchall():
        cnt, last = conn.execute(
            AREA_SQL, {"since": since, "kinds": UP_KINDS, "sg": list(sg)}
        ).fetchone()
        if not cnt:
            continue
        title, body = area_text(list(sg), cnt)
        _noti(conn, uid, None, title, body, "/collections?key=upcoming")
        conn.execute(
            "update app.upcoming_areas set checked_at = %s where user_id = %s", (last, uid)
        )
        n += 1
    return n


def make_lot_alerts(conn: psycopg.Connection) -> int:
    n = 0
    today = date.today()
    for uid, rc, lot, label, since, kind, my_unit in conn.execute(
        "select user_id, region_code, lot_no, label, created_at, kind, unit from app.lot_watches"
    ).fetchall():
        p = {"rc": rc, "lot": lot, "since": since, "kinds": UP_KINDS, "today": today}
        name = label or lot
        home = kind == "home"
        for court, case_no, bname, unit, _ in conn.execute(LOT_UP_SQL, p).fetchall():
            if not unit_match(my_unit, unit):
                continue
            eid = _event(conn, uid, f"up:{court}:{case_no}", "lot_upcoming", None, case_no)
            if eid:
                title, body = lot_text(
                    name, case_no, unit=" ".join(x for x in (bname, unit) if x) or None, home=home
                )
                _noti(conn, uid, eid, title, body, HOME_LINK if home else UP_LINK)
                n += 1
        for item_id, case_no, sale_date, address in conn.execute(LOT_ITEM_SQL, p).fetchall():
            if not unit_match(my_unit, address):
                continue
            eid = _event(conn, uid, item_id, "lot_listed", None, case_no)
            if eid:
                title, body = lot_text(name, case_no, sale_date=sale_date, home=home)
                _noti(conn, uid, eid, title, body, f"/item/{item_id}")
                n += 1
    return n  # 같은 사건 · 물건은 alert_events 가 한 번만 — 켠 때(created_at) 뒤 것을 늘 다시 봄


MORNING_BODY = "등기부·매각물건명세서가 어제와 같은지, 입찰표 금액을 한글로 읽어 보세요"
DEADLINE_KEYS = {"pay": "잔금", "tax": "취득세 신고", "order_deadline": "인도명령 신청"}


def make_bid_prep_alerts(conn: psycopg.Connection, *, morning: bool) -> int:
    """관심 물건 입찰 준비 알림. 아침: 오늘 입찰 / 저녁: 7일 뒤 입찰(명세서 공개)."""
    days, kind = (0, "bid_morning") if morning else (7, "spec_open")
    n = 0
    for uid, item_id, place, sale_date in conn.execute(
        """select w.user_id, i.item_id, coalesce(i.gu, i.sigungu, '') || ' ' || coalesce(i.building_desc, i.usage_name, ''),
                  i.sale_date::text
           from app.watch_items w join core.items i using (item_id)
           where i.sale_date = current_date + %s""",
        (days,),
    ).fetchall():
        eid = _event(conn, uid, item_id, kind, None, sale_date)
        if not eid:
            continue
        if morning:
            title, body = f"오늘 입찰일 · {place.strip()}", MORNING_BODY
        else:
            title, body = (
                f"{place.strip()} 명세서가 나왔어요",
                "입찰 전에 떠안는 권리가 바뀌지 않았는지 다시 보세요",
            )
        link = f"/item/{item_id}/bid-day" if morning else f"/item/{item_id}"
        _noti(conn, uid, eid, title, body, link)
        n += 1
    return n


def make_deadline_alerts(conn: psycopg.Connection) -> int:
    """낙찰 받은 물건의 마감 3일 전 알림."""
    hol = [
        r[0] for r in conn.execute("select holiday_date from ref.holidays where checked").fetchall()
    ]
    today = conn.execute("select current_date").fetchone()[0]  # type: ignore[index]
    n = 0
    for uid, item_id, sale_date, pay_date in conn.execute(
        "select user_id, item_id, sale_date, pay_date from app.bid_results where outcome = 'won'"
    ).fetchall():
        rows = after_sale(sale_date, hol, pay_date=pay_date).value["rows"]
        for r in rows:
            if r["key"] not in DEADLINE_KEYS or (r["key"] == "pay" and pay_date):
                continue
            end = r["end"]
            if (date_from(end) - today).days != 3:
                continue
            eid = _event(conn, uid, item_id, f"deadline_{r['key']}", None, end)
            if eid:
                _noti(conn, uid, eid, f"{DEADLINE_KEYS[r['key']]} 마감이 3일 남았어요",
                      f"{short(date_from(end))}까지", "/me")  # fmt: skip
                n += 1
    return n


def date_from(s: str) -> date:
    return date.fromisoformat(s)


# 11/27 10:04 대표님: 휴대폰 푸시 켬(09:31 에 껐다가 다시 켬). 끄려면 False — 그때는 앱 안 알림 목록만 쌓음
PUSH_ON = True


def send_pushes(conn: psycopg.Connection) -> int:
    if not PUSH_ON:
        return 0
    key, subject = (
        os.getenv("VAPID_PRIVATE_KEY", "").strip(),
        os.getenv("VAPID_SUBJECT", "").strip(),
    )
    if not key:
        return 0
    from pywebpush import WebPushException, webpush

    sent = 0
    for nid, uid, title, body, link in conn.execute(
        "select noti_id, user_id, title, body, link from app.notifications where pushed_at is null "
        "and created_at > now() - interval '2 days' order by noti_id"
    ).fetchall():
        for sub_id, endpoint, p256dh, auth in conn.execute(
            "select sub_id, endpoint, p256dh, auth from app.push_subscriptions where user_id = %s",
            (uid,),
        ).fetchall():
            try:
                webpush(
                    {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                    json.dumps({"title": title, "body": body, "link": link, "tag": str(nid)}),
                    vapid_private_key=key,
                    vapid_claims={"sub": subject},
                )
                sent += 1
            except WebPushException as e:
                if e.response is not None and e.response.status_code in (404, 410):
                    conn.execute("delete from app.push_subscriptions where sub_id = %s", (sub_id,))
        conn.execute("update app.notifications set pushed_at = now() where noti_id = %s", (nid,))
    return sent


def run_once(*, morning: bool, push: bool = True) -> str:
    """알림 한 번 돌리기. PC(명령 줄)와 Vercel 예약 실행(/cron/notify, 11/3)이 같이 씀."""
    if morning:
        with connect() as conn, run(conn, "notify_morning", "입찰일 아침 알림") as job:
            m = make_bid_prep_alerts(conn, morning=True) + make_onbid_close_alerts(
                conn, morning=True
            )
            conn.commit()
            p = send_pushes(conn) if push else 0
            job.count = m
            return f"입찰일 아침 {m} · 푸시 {p}"
    with connect() as conn, run(conn, "notify", "알림") as job:
        u = make_upcoming_alerts(
            conn
        )  # 먼저 — 관심에 넣은 물건의 처음 값을 아래 관심 알림이 기준으로 적음
        u += make_area_alerts(conn) + make_lot_alerts(conn)
        s, w = make_search_alerts(conn), make_watch_alerts(conn)
        b, d = make_bid_prep_alerts(conn, morning=False), make_deadline_alerts(conn)
        o = (
            make_mock_alerts(conn)
            + make_onbid_search_alerts(conn)
            + make_onbid_watch_alerts(conn)
            + make_onbid_close_alerts(conn, morning=False)
        )
        conn.commit()
        p = send_pushes(conn) if push else 0
        job.count = s + w + b + d + o + u
        return f"공고 전 {u} · 조건 알림 {s} · 관심 알림 {w} · 명세서 {b} · 마감 {d} · 공매 {o} · 푸시 {p}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--morning", action="store_true", help="입찰일 아침 알림만")
    a = ap.parse_args()
    print(run_once(morning=a.morning, push=not a.no_push))


if __name__ == "__main__":
    main()
