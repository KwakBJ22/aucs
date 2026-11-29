"""관리자 모드 1단계(11/2): 오늘·작업·검수·회원·문의·공지·설정·감사 기록.

바꾸는 일은 모두 ops.audit_log 에 남김(누가·무엇을·전/후). 회원 메일은 가려서 보여 주고, 「보기」를 누르면 기록.
수집 원본(raw)은 고치지 않음. 고친 값은 따로(previous_value·signal_overrides) 저장.
"""

from datetime import date, timedelta
from typing import Any

from aucs_workers.ops_watch import DB_LIMIT, red_lights
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

from aucs_api.db import batch, connect

REQUESTABLE = {
    "daily": "아침 묶음 전체", "results": "법원 매각결과", "items": "법원 경매 물건", "docs": "사건 서류",
    "analyze": "물건 분석", "notify": "알림", "buildings": "건축물대장", "onbid": "공매(온비드)",
    "trades": "실거래가", "redev": "정비사업", "watched": "관심 바로 준비", "regions": "법정동 표",
    "station_fix": "역 좌표 바로잡기", "station_official": "역 좌표 공식 자료로 맞추기",
}  # fmt: skip
PLANS = ("basic", "pro")


def audit(c: Any, actor: str | None, action: str, target: str, before: Any = None,
          after: Any = None, note: str | None = None) -> None:  # fmt: skip
    """감사 기록 한 줄(고치거나 지울 수 없음)."""
    c.execute(
        "insert into ops.audit_log (actor_id, action, target, before_val, after_val, note) values (%s,%s,%s,%s,%s,%s)",
        (actor, action, target, Jsonb(before) if before is not None else None,
         Jsonb(after) if after is not None else None, note),
    )  # fmt: skip


def mask(email: str | None) -> str:
    if not email or "@" not in email:
        return "-"
    name, dom = email.split("@", 1)
    return f"{name[:3]}***@{dom}"


# ── 1 오늘 ────────────────────────────────────────────


# 아침 묶음 순서(화면용). 빨간 불의 「하루 넘게 안 돎」 판단(DAILY_JOBS)과는 따로 — 그쪽은 알림이 걸려 있음
MORNING = ("court_results", "court_items", "buildings", "official_prices", "land_use", "onbid",
           "analyze", "notify")  # fmt: skip
# 오늘 0시(한국). DB 는 UTC 라 current_date 로 자르면 아침 6시 묶음이 「어제」로 빠짐(11/14)
KST_DAY = "(date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul')"


VIEW_CAPPED_SQL = f"""select count(*) as n from (
    select user_id from app.detail_views where at >= {KST_DAY} group by user_id
    having count(*) >= coalesce((select (value->>'per_day')::int from ref.rule_tables
                                 where rule_key = 'access' order by valid_from desc limit 1), 500)) x"""


def _todo(red: list[dict[str, str]], n: dict[str, Any], tmp: list[str]) -> list[dict[str, Any]]:
    """하실 일: 대표님이 눌러야 끝나는 것만. 빨간 불(판단은 ops_watch 한 곳) + 기다리는 확인·답."""
    out: list[dict[str, Any]] = []
    for r in red:
        if r["key"] in ("reports_late", "inq_late"):  # 아래 건수 줄과 겹침
            continue
        t: dict[str, Any] = {"key": r["key"], "text": r["text"], "go": r["go"], "red": True}
        p = r["key"].split(":")
        if r["kind"] == "job" and len(p) == 3 and p[2] in ("failed", "stopped"):
            t["ack_job"] = p[1]  # 다시 돌릴 일이 아니면 「확인함」으로 넘김
        out.append(t)
    for key, text, go in (
        ("review_wait", "감정평가서 확인 {}건 · 기계가 못 가른 것", "review"),
        ("reports_open", "제보 {}건", "review"),
        ("inq_open", "답 안 한 문의 {}건", "members"),
        ("refunds_wait", "환불 요청 {}건", "members"),
        ("renew_failed", "매달 자동결제 실패 {}건 · 회원 카드 확인", "plans"),
        ("pay_waiting", "입금 기다리는 주문 {}건", "plans"),
        ("view_capped", "오늘 상세 열람 한도에 닿은 회원 {}명 · 자동 수집인지 확인", "members"),
    ):
        if n.get(key):
            out.append({"key": key, "text": text.format(n[key]), "go": go})
    if tmp:
        out.append({"key": "rule_tmp", "go": "settings",
                    "text": f"기준표 임시값 {len(tmp)}개 · {', '.join(tmp)}"})  # fmt: skip
    return out


def today() -> dict[str, Any]:
    with connect() as c:
        last = c.execute(
            """select distinct on (r.job_id) r.job_id, j.name_ko, r.started_at, r.finished_at, r.status,
                      r.item_count, left(r.message, 200) as message
               from ops.job_runs r join ops.jobs j using (job_id) order by r.job_id, r.started_at desc"""
        ).fetchall()
        n = (
            c.execute(
                f"""select
                (select count(*) from core.items where sale_date >= (now() at time zone 'Asia/Seoul')::date
                   and status_code is distinct from 'gone') as items,
                (select count(*) from auth.users where created_at >= {KST_DAY} - interval '1 day' and created_at < {KST_DAY}) as new_users,
                (select count(distinct anon_id) from app.events where at >= {KST_DAY} - interval '1 day' and at < {KST_DAY}) as devices,
                (select count(*) from app.events where kind = 'item_view' and at >= {KST_DAY} - interval '1 day' and at < {KST_DAY}) as views,
                (select count(*) from ops.errors where at >= {KST_DAY} - interval '1 day' and at < {KST_DAY}) as errors,
                (select count(*) from app.value_reports where status = 'open') as reports_open,
                (select count(*) from app.inquiries where answered_at is null) as inq_open,
                (select count(*) from app.refund_requests where status = 'waiting') as refunds_wait,
                (select count(*) from app.pay_orders where status = 'waiting') as pay_waiting,
                (select count(*) from app.payments where auto_renew and renew_fails > 0) as renew_failed,
                (select count(*) from app.contrib_uploads where kind = 'appraisal' and status = 'review'
                   and note in ('ocr_none', 'ocr_other')) as review_wait,
                (select count(distinct user_id) from app.academy_progress) as academy_users,
                (select count(*) from app.academy_progress where key not like 'task:%') as academy_lessons,
                (select max(computed_at) from analysis.pick_scores) as picks_at,
                (select max(computed_at) < now() - interval '36 hours' from analysis.pick_scores) as picks_stale,
                pg_database_size(current_database()) as db_bytes"""
            ).fetchone()
            or {}
        )
        tmp = [r["rule_key"] for r in c.execute(
            """select rule_key from ref.rule_tables
               where reviewed_at is null and valid_to is null and basis like '%임시값%' order by 1"""
        ).fetchall()]  # fmt: skip
        # 유료 전환 가늠(11/12 대표님): 회원이 관심 담은 진행 물건 중 서류가 찬 비율 — 80% 넘으면 전환
        fill = (
            c.execute(
                """with w as (select distinct i.item_id, i.case_id from app.watch_items w
                              join core.items i using (item_id) where i.sale_date >= current_date)
                select (select count(*) from auth.users) as members,
                  (select count(distinct user_id) from app.contrib_uploads where points > 0) as uploaders,
                  (select count(*) from app.contrib_uploads where points > 0 and created_at > now() - interval '7 days') as week,
                  count(*) as watched,
                  count(*) filter (where exists (select 1 from app.uploaded_registries r where r.item_id = w.item_id and r.shared)) as registry,
                  count(*) filter (where exists (select 1 from core.appraisal_files f where f.case_id = w.case_id)) as appraisal
                from w"""
            ).fetchone()
            or {}
        )
        steps = c.execute(
            f"""select r.job_id, j.name_ko, sum(r.item_count)::int as item_count,
                      (array_agg(r.status order by r.started_at desc))[1] as status,
                      min(r.started_at) as started_at, max(r.finished_at) as finished_at
               from ops.job_runs r join ops.jobs j using (job_id)
               where r.job_id = any(%s) and r.started_at >= {KST_DAY} group by r.job_id, j.name_ko""",
            (list(MORNING),),
        ).fetchall()
        red = red_lights(c)  # 빨간 불 판단은 한 곳(PC 휴대폰 알림과 같음, 11/12)
        # 상세 열람 한도(11/17, services/access) — 표가 없으면(0068 전) 넘어감
        if c.execute("select to_regclass('app.detail_views') is not null as ok").fetchone()["ok"]:
            n = {**n, "view_capped": c.execute(VIEW_CAPPED_SQL).fetchone()["n"]}
    by = {j["job_id"]: j for j in last}
    bk = by.get("backup")
    rt = by.get("restore_test")
    hourly = by.get("court_docs")
    return {
        "todo": _todo(red, n, tmp),
        "collect": {
            "morning": [s for k in MORNING for s in steps if s["job_id"] == k],
            "morning_total": len(MORNING),
            "hourly": hourly
            and {
                k: hourly[k] for k in ("job_id", "name_ko", "status", "started_at", "finished_at")
            },
            "picks": {"at": n.get("picks_at"), "stale": bool(n.get("picks_stale"))},
        },
        "service": {
            **{k: n.get(k, 0) for k in ("items", "new_users", "devices", "views", "errors")},
            "academy": {"users": n.get("academy_users", 0), "lessons": n.get("academy_lessons", 0)},
        },
        "fill": dict(fill),
        "db": {"used": n.get("db_bytes", 0), "limit": DB_LIMIT},
        "backup": bk
        and {
            "at": bk["finished_at"] or bk["started_at"],
            "status": bk["status"],
            "message": bk["message"],
        },
        "restore": rt and {"at": rt["finished_at"] or rt["started_at"], "status": rt["status"]},
    }


def ack_job(actor: str | None, job_id: str) -> bool | None:
    """실패·멈춤으로 끝난 마지막 실행을 「확인함」 — 빨간 불에서 빠짐(기록은 그대로). 칸이 없으면(이주 0055 전) None."""
    try:
        with connect() as c:
            row = c.execute(
                """update ops.job_runs set acked_at = now()
                   where run_id = (select run_id from ops.job_runs where job_id = %s order by started_at desc limit 1)
                     and status in ('failed', 'stopped') returning run_id""",
                (job_id,),
            ).fetchone()
            if row:
                audit(c, actor, "job_ack", job_id, None, {"run_id": row["run_id"]})
    except pg_errors.UndefinedColumn:
        return None
    return bool(row)


# 감정평가서 받기(11/14 대표님): 원본이 없는 사건을 홈에 뜨는 물건 → 역 가까운 물건 → 입찰일 순으로.
# 관리자는 법원에서 받아 PC 의 받은 폴더에 두기만 하면 5분 작업(appraisal_folder.inbox)이 올림.
_APPRAISAL_SQL = """
select i.case_id, c.court_code, c.case_no, min(i.sale_date) as sale_date,
       (array_agg(i.item_id order by i.sale_date, i.item_id))[1] as item_id,
       (array_agg(concat_ws(' ', i.sigungu, i.gu, coalesce(i.building_desc, i.usage_name))
                  order by i.sale_date, i.item_id))[1] as place,
       min(p.rank) is not null as home, bool_or(s.item_id is not null) as station,
       count(*) over () as total, count(min(p.rank)) over () as home_n,
       sum(bool_or(s.item_id is not null)::int) over () as station_n
from core.items i join core.cases c using (case_id)
left join (select item_id, min(rn) as rank
           from (select item_id, row_number() over (partition by purpose order by score desc) as rn
                 from analysis.pick_scores) x
           where rn <= 300 group by item_id) p on p.item_id = i.item_id
left join analysis.collection_items s on s.item_id = i.item_id and s.key = 'station'
where i.display_policy = 'public' and i.sale_date >= (now() at time zone 'Asia/Seoul')::date
  and i.status_code is distinct from 'gone' and coalesce(i.usage_name, '') !~ %(vehicles)s
  and not exists (select 1 from core.appraisal_files f where f.case_id = i.case_id)
  and (%(sg)s::text is null or concat_ws(' ', left(i.sido, 2), i.sigungu, i.gu) = %(sg)s)
  -- 11/27 대표님 「우선 받을 목록」: 법원이 지금 열어 둔 것(감정평가서는 매각기일 2주 전 ~ 매각기일)만
  and (not %(soon)s or i.sale_date <= (now() at time zone 'Asia/Seoul')::date + 14)
group by i.case_id, c.court_code, c.case_no
-- soon 이면 앞의 세 줄(입찰일 → 홈 → 역)이 순서를 정하고, soon 이 아니면 그 줄들은 모두 null(무시)
order by case when %(soon)s then min(i.sale_date) end,
         case when %(soon)s then min(p.rank) end nulls last,
         case when %(soon)s then not bool_or(s.item_id is not null) end,
         case when min(p.rank) is null then 2
              when min(i.sale_date) <= (now() at time zone 'Asia/Seoul')::date + 14 then 0 else 1 end,  -- 홈 추천은 입찰 14일 안
         min(p.rank), not bool_or(s.item_id is not null), min(i.sale_date), i.case_id
offset %(offset)s limit %(limit)s"""
APPRAISAL_PAGE = 30


# 11/25 대표님: 관리자 위에서 시군구로 골라 받기 — 남은 사건이 있는 시군구와 건수(사건 단위)
_APPRAISAL_AREAS_SQL = """
select concat_ws(' ', left(i.sido, 2), i.sigungu, i.gu) as area,  -- 「서울 중구」 · 「인천 중구」를 가름
       count(distinct i.case_id) as n  -- 11/26: 앞 줄 끝 주석에 묻혀 n 이 없어 「잠시 문제가 생겼어요」였음
from core.items i
where i.display_policy = 'public' and i.sale_date >= (now() at time zone 'Asia/Seoul')::date
  and i.status_code is distinct from 'gone' and coalesce(i.usage_name, '') !~ %(vehicles)s
  and not exists (select 1 from core.appraisal_files f where f.case_id = i.case_id)
  and coalesce(i.sigungu, '') <> ''
  -- 우선 받을 목록(soon)이면 건수도 그 목록 기준 — 목록과 시군구 건수가 같은 기준이어야 함(11/27)
  and (not %(soon)s or i.sale_date <= (now() at time zone 'Asia/Seoul')::date + 14)
group by 1 order by 1"""


def appraisal_targets(offset: int = 0, sigungu: str | None = None, soon: bool = False) -> dict[str, Any]:
    """감정평가서 원본이 없는 사건 30건씩(홈 노출 · 역 가까운 곳 먼저) + 받은 폴더의 마지막 결과.
    soon = 우선 받을 목록(법원이 지금 열어 둔 입찰 14일 안만 — 기일이 지나면 법원에서 닫힘)."""
    from aucs_rules.courts import COURTS
    from aucs_rules.find_filter import VEHICLES

    with connect() as c:
        rows = c.execute(
            _APPRAISAL_SQL,
            {"vehicles": VEHICLES, "offset": offset, "limit": APPRAISAL_PAGE, "sg": sigungu or None, "soon": soon},
        ).fetchall()
        areas = (
            c.execute(_APPRAISAL_AREAS_SQL, {"vehicles": VEHICLES, "soon": soon}).fetchall()
            if offset == 0
            else []
        )
        last = c.execute(
            """select started_at, status, item_count, left(message, 500) as message from ops.job_runs
               where job_id = 'appraisal_inbox' order by started_at desc limit 1"""
        ).fetchone()
    f = rows[0] if rows else {}
    return {
        "rows": [
            {
                "case_id": r["case_id"],
                "item_id": r["item_id"],
                "case_no": r["case_no"],
                "place": r["place"],
                "court": COURTS.get(r["court_code"], r["court_code"]),
                "home": r["home"],
                "station": r["station"],
                "sale_date": r["sale_date"].isoformat() if r["sale_date"] else None,
            }
            for r in rows
        ],  # fmt: skip
        "total": int(f.get("total") or 0),
        "home": int(f.get("home_n") or 0),
        "station": int(f.get("station_n") or 0),
        "next": offset + APPRAISAL_PAGE,
        "last": last,
        "areas": [{"area": a["area"], "n": int(a["n"])} for a in areas],
    }


def case_items(q: str) -> list[dict[str, Any]]:
    """서류 올리기(11/18 대표님): 사건번호(2025타경12345 · 25-12345 · 12345)로 물건 찾기 — 30건까지, 입찰 늦은 순."""
    from aucs_rules.courts import COURTS

    from aucs_api.services.items import parse_query

    pq = parse_query(q)
    if not pq or pq["kind"] == "text":
        return []
    v = pq["case_no"] if pq["kind"] == "case" else "%" + pq["suffix"]
    with connect() as c:
        rows = c.execute(
            """select i.item_id, c.court_code, c.case_no, i.item_no, i.address, i.usage_name, i.sale_date,
                      exists (select 1 from core.appraisal_files f where f.case_id = i.case_id) as has_appraisal
               from core.items i join core.cases c using (case_id)
               where c.case_no like %s
               order by i.sale_date desc nulls last, c.court_code, i.item_no limit 30""",
            (v,),
        ).fetchall()
    return [
        {
            "item_id": r["item_id"],
            "court": COURTS.get(r["court_code"], r["court_code"]),
            "case_no": r["case_no"],
            "item_no": r["item_no"],
            "address": r["address"],
            "usage": r["usage_name"],
            "sale_date": r["sale_date"].isoformat() if r["sale_date"] else None,
            "has_appraisal": r["has_appraisal"],
        }
        for r in rows
    ]


# ── 2 작업·수집 ───────────────────────────────────────


def jobs() -> dict[str, Any]:
    # 11/29 대표님: 「멈춤으로 정리」 단추는 늘 0건이라 없앰 — 화면을 열 때 6시간 넘은 「도는 중」을 저절로 정리
    try:
        mark_stale(None)
    except Exception:  # noqa: BLE001 — 정리를 못 해도 화면은 보여 줌
        pass
    with connect() as c:
        rows = c.execute(
            """with d as (select job_id, started_at::date as day,
                          bool_or(status = 'failed' or status = 'stopped') as bad, bool_or(status = 'ok') as ok
                          from ops.job_runs where started_at >= current_date - 13 group by 1, 2)
               select j.job_id, j.name_ko, l.started_at, l.finished_at, l.status, l.item_count, left(l.message, 300) as message,
                      coalesce((select json_agg(json_build_object('day', d.day, 's', case when d.bad then 'bad' when d.ok then 'ok' else 'run' end) order by d.day)
                                from d where d.job_id = j.job_id), '[]') as days
               from ops.jobs j
               left join lateral (select * from ops.job_runs r where r.job_id = j.job_id order by started_at desc limit 1) l on true
               order by l.started_at desc nulls last"""
        ).fetchall()
        reqs = c.execute(
            """select req_id, job_key, requested_at, status, started_at, finished_at, left(message, 200) as message
               from ops.job_requests order by req_id desc limit 20"""
        ).fetchall()
    first = date.today() - timedelta(days=13)
    return {
        "jobs": rows,
        "requests": reqs,
        "first_day": first.isoformat(),
        "requestable": REQUESTABLE,
    }


# 11/29 대표님: 작업 · 수집 화면 맨 위에 「밀린 자료」와 「PC 상태」 — 두 PC 가 잘 도는지 · 얼마나 남았는지를 한 화면에서.
#   밀린 양은 수집기의 후보 고르기(court_docs · court_spec)와 같은 기준(수도권 부동산), 「24시간」은 그동안 받은 양.
COLLECT_SQL = """
with base as (
  select c.case_id, c.docs_checked_at, i.item_no, i.sale_date
  from core.items i join core.cases c using (case_id)
  where i.sido in ('서울특별시', '경기도', '인천광역시') and coalesce(i.usage_name, '') !~ '자동차|중기|선박|항공기'
    and i.status_code is distinct from 'gone' and i.sale_date between current_date - 60 and current_date + 45),
k as (select distinct case_id, doc_kind, fetched_at > now() - interval '1 day' as fresh from raw.court_doc_raw),
det as (select distinct case_id from k where doc_kind like 'item_detail_%%'),
st as (select case_id, max(fetched_at)::date as d from raw.court_doc_raw where doc_kind = 'status_report' group by 1),
cs as (select b.case_id, min(b.sale_date) as sd, greatest(max(b.docs_checked_at)::date, max(st.d)) as last
       from base b left join st using (case_id) where b.sale_date between current_date - 7 and current_date + 21 group by 1)
select
 (select count(*) from base b where b.sale_date between current_date and current_date + 7 and b.item_no is not null
    and b.case_id in (select case_id from det)
    and not exists (select 1 from k where k.case_id = b.case_id and k.doc_kind = 'spec_' || b.item_no)) as spec_soon,
 (select count(*) from base b where b.sale_date between current_date - 60 and current_date - 1 and b.item_no is not null
    and b.case_id in (select case_id from det)
    and not exists (select 1 from k where k.case_id = b.case_id and k.doc_kind = 'spec_' || b.item_no)) as spec_old,
 (select count(*) from k where fresh and doc_kind like 'spec\\_%%') as got_spec,
 (select count(*) from cs where sd >= current_date and (last is null or (sd - current_date <= 7 and last < sd - 7))) as archive_before,
 (select count(*) from cs where sd < current_date and (last is null or last <= sd)) as archive_after,
 (select count(distinct case_id) from k where fresh and doc_kind in ('status_report', 'deliveries')) as got_archive,
 (select count(distinct b.case_id) from base b where b.sale_date between current_date and current_date + 45
    and b.case_id not in (select case_id from det)) as details,
 (select count(distinct case_id) from k where fresh and doc_kind like 'item_detail_%%') as got_details,
 (select count(distinct b.case_id) from base b where b.sale_date between current_date and current_date + 14
    and not exists (select 1 from core.item_photos p where p.case_id = b.case_id)) as photos,
 (select count(distinct case_id) from core.item_photos where created_at > now() - interval '1 day') as got_photos,
 (select max(started_at) from ops.job_runs where started_at > now() - interval '3 days'
    and job_id not in ('docs_pc', 'court_docs', 'court_spec')) as pc1_at,
 (select max(started_at) from ops.job_runs where started_at > now() - interval '3 days' and job_id = 'docs_pc') as pc2_at
"""
PC2_LATE_MIN = 90  # 이만큼 넘게 2번 PC 소식이 없으면 주황(court_hourly.DOCS_ALIVE_MIN 과 같게)


def reports() -> list[dict[str, Any]]:
    """수집 보고(11/29 대표님) — 1번 PC 가 매일 아침 · 밤에 쓰는 ops.collect_reports 최근 것(새것 먼저, 아침 · 밤 하나씩)."""
    try:
        with connect() as c:
            return c.execute(
                """select day, kind, body, created_at from ops.collect_reports
                   order by day desc, case kind when 'night' then 0 else 1 end limit 2"""
            ).fetchall()
    except Exception:  # noqa: BLE001
        return []


def collect() -> dict[str, Any] | None:
    """밀린 자료(남은 양 · 24시간 받은 양) · PC 상태 · 최근 법원 막힘 — 못 읽으면 None(화면의 다른 칸은 그대로)."""
    try:
        with connect() as c:
            r = c.execute(COLLECT_SQL).fetchone()
            block = c.execute(
                """select started_at, job_id, left(message, 160) as message from ops.job_runs
                   where started_at > now() - interval '7 days' and message like '%%비정상%%'
                   order by started_at desc limit 1"""
            ).fetchone()
    except Exception:  # noqa: BLE001
        return None
    if not r:
        return None
    return {
        "backlog": [
            {"key": "spec_soon", "left": r["spec_soon"], "got": r["got_spec"]},
            {"key": "spec_old", "left": r["spec_old"], "got": None},
            {"key": "archive_before", "left": r["archive_before"], "got": r["got_archive"]},
            {"key": "archive_after", "left": r["archive_after"], "got": None},
            {"key": "details", "left": r["details"], "got": r["got_details"]},
            {"key": "photos", "left": r["photos"], "got": r["got_photos"]},
        ],
        "pc1_at": r["pc1_at"],
        "pc2_at": r["pc2_at"],
        "pc2_late_min": PC2_LATE_MIN,
        "block": block,
    }


def mark_stale(actor: str | None) -> int:
    with connect() as c:
        rows = c.execute(
            """update ops.job_runs set status = 'stopped', finished_at = now(),
                      message = coalesce(message || ' · ', '') || '관리자가 멈춤으로 정리'
               where status = 'running' and started_at < now() - interval '6 hours' returning run_id"""
        ).fetchall()
        if rows:
            audit(
                c,
                actor,
                "jobs_mark_stale",
                "ops.job_runs",
                None,
                {"run_ids": [r["run_id"] for r in rows]},
            )
    return len(rows)


def request_job(actor: str | None, key: str) -> dict[str, Any] | None:
    ok = key in REQUESTABLE or (key.startswith("analyze_item:") and 3 < len(key) < 120)
    if not ok:
        return None
    with connect() as c:
        dup = c.execute(
            "select req_id from ops.job_requests where job_key = %s and status in ('waiting','running')",
            (key,),
        ).fetchone()
        if dup:
            return {"req_id": dup["req_id"], "dup": True}
        row = c.execute(
            "insert into ops.job_requests (job_key, requested_by) values (%s, %s) returning req_id",
            (key, actor),
        ).fetchone()
        audit(c, actor, "job_request", key)
    return {"req_id": row["req_id"] if row else None, "dup": False}


def errors(days: int = 7) -> list[dict[str, Any]]:
    """최근 오류(같은 내용끼리). 「고침」 누른 뒤 다시 안 난 것은 뺌."""
    with connect() as c:
        return c.execute(
            """with f as (select target, max(at) as fixed_at from ops.audit_log where action = 'error_fixed' group by 1)
               select e.side, e.message, count(*) as n, count(distinct e.anon_id) as devices, max(e.at) as last_at,
                      (array_agg(e.path order by e.at desc))[1] as path, (array_agg(e.stack order by e.at desc))[1] as stack
               from ops.errors e left join f on f.target = e.side || '|' || e.message
               where e.at > now() - make_interval(days => %s) and (f.fixed_at is null or e.at > f.fixed_at)
               group by e.side, e.message order by max(e.at) desc limit 50""",
            (days,),
        ).fetchall()


def error_fixed(actor: str | None, side: str, message: str) -> None:
    with connect() as c:
        audit(c, actor, "error_fixed", f"{side}|{message}")


# ── 3 자료 검수 ───────────────────────────────────────


def review(limit: int = 50) -> dict[str, Any]:
    with connect() as c:
        reports = c.execute(
            """select r.report_id, r.item_id, r.section, r.note, r.created_at, i.address, i.sale_date
               from app.value_reports r left join core.items i using (item_id)
               where r.status = 'open' order by r.created_at limit %s""",
            (limit,),
        ).fetchall()
        fields = c.execute(
            """select f.field_id, d.case_id, d.doc_kind, f.field, f.value, left(f.raw_text, 200) as raw_text, f.confidence,
                      (select min(sale_date) from core.items i where i.case_id = d.case_id and i.sale_date >= current_date) as sale_date
               from core.extracted_fields f join core.documents d using (doc_id)
               where f.check_status = 'needs_review' order by sale_date nulls last, f.field_id limit %s""",
            (limit,),
        ).fetchall()
        signals = c.execute(
            """select s.signal_id, s.item_id, s.rule_id, s.level, s.title, s.evidence, i.sale_date, i.address
               from analysis.risk_signals s join core.items i using (item_id)
               where s.status = '확인 필요' and i.sale_date >= current_date and s.level <> 'info'
                 and not exists (select 1 from analysis.signal_overrides o where o.item_id = s.item_id and o.rule_id = s.rule_id)
               order by s.rule_id = 'risk.special_condition',
                        array_position(array['fatal','high','mid','low'], s.level), i.sale_date, s.item_id
               limit %s""",
            (limit,),
        ).fetchall()
        total = c.execute(
            """select (select count(*) from app.value_reports where status = 'open') as reports,
                      (select count(*) from core.extracted_fields where check_status = 'needs_review') as fields,
                      (select count(*) from analysis.risk_signals s join core.items i using (item_id)
                        where s.status = '확인 필요' and i.sale_date >= current_date and s.level <> 'info'
                          and not exists (select 1 from analysis.signal_overrides o
                                          where o.item_id = s.item_id and o.rule_id = s.rule_id)) as signals"""
        ).fetchone()
    return {"reports": reports, "fields": fields, "signals": signals, "total": total}


def check_field(actor: str | None, field_id: int, value: Any | None) -> bool:
    """칸 검수: value 가 없으면 「맞음」, 있으면 고친 값(원래 값은 previous_value 에)."""
    with connect() as c:
        before = c.execute(
            "select value from core.extracted_fields where field_id = %s", (field_id,)
        ).fetchone()
        if not before:
            return False
        if value is None:
            c.execute(
                "update core.extracted_fields set check_status = 'confirmed', corrected_by = %s, corrected_at = now() where field_id = %s",
                (actor, field_id),
            )
        else:
            c.execute(
                """update core.extracted_fields set previous_value = value, value = %s, method = 'manual',
                          check_status = 'confirmed', corrected_by = %s, corrected_at = now() where field_id = %s""",
                (Jsonb(value), actor, field_id),
            )
        audit(c, actor, "field_check", str(field_id), before["value"], value)
    return True


def decide_signal(actor: str | None, item_id: str, rule_id: str, status: str) -> bool:
    """위험 신호 판단(확정/없음). 분석을 다시 돌려도 남도록 signal_overrides 에 저장."""
    with connect() as c:
        s = c.execute(
            "select status from analysis.risk_signals where item_id = %s and rule_id = %s limit 1",
            (item_id, rule_id),
        ).fetchone()
        if not s:
            return False
        c.execute(
            """insert into analysis.signal_overrides (item_id, rule_id, status, decided_by) values (%s,%s,%s,%s)
               on conflict (item_id, rule_id) do update set status = excluded.status, decided_by = excluded.decided_by, decided_at = now()""",
            (item_id, rule_id, status, actor),
        )
        c.execute(
            "update analysis.risk_signals set status = %s where item_id = %s and rule_id = %s",
            ("확정" if status == "확정" else "모름", item_id, rule_id),
        )
        if status == "없음":
            c.execute(
                "delete from analysis.risk_signals where item_id = %s and rule_id = %s",
                (item_id, rule_id),
            )
        audit(
            c,
            actor,
            "signal_decide",
            f"{item_id}|{rule_id}",
            {"status": s["status"]},
            {"status": status},
        )
    return True


# ── 4 회원 ────────────────────────────────────────────


# 회원 목록 거르기(11/23): 전체 · 유료 · 제한 · 관리자 · 30일 넘게 안 들어옴
MEMBER_FILTER = {
    "all": "true",
    "paid": "x.paid_until is not null",
    "limited": "x.limited",
    "admin": "x.admin_role is not null",
    "away": "coalesce(x.last_seen, x.last_sign_in_at, x.created_at) < now() - interval '30 days'",
}
MEMBER_SORT = {"joined": "x.created_at desc", "login": "x.last_sign_in_at desc nulls last"}
MEMBER_PAGE = 50
_MEMBER_COLS = """x.user_id, x.email, x.nickname, x.created_at, x.last_sign_in_at, x.last_seen, x.provider,
    x.confirmed, x.plan, x.paid_plan, x.paid_until, x.watch_n, x.limited, x.admin_role"""
_MEMBER_SQL = """select u.id as user_id, u.email, u.created_at, u.last_sign_in_at, p.nickname,
      coalesce(u.raw_app_meta_data->>'provider', 'email') as provider,
      u.email_confirmed_at is not null as confirmed,
      (select max(e.at) from app.events e where e.user_id = u.id) as last_seen,
      (select plan || ' · ' || max(until_date) from app.grants g where g.user_id = u.id and g.until_date >= current_date group by plan order by max(until_date) desc limit 1) as plan,
      (select pa.plan from app.payments pa where pa.user_id = u.id and pa.status in ('paid', 'part_refunded') and pa.valid_to >= current_date order by pa.valid_to desc limit 1) as paid_plan,
      (select max(pa.valid_to) from app.payments pa where pa.user_id = u.id and pa.status in ('paid', 'part_refunded') and pa.valid_to >= current_date) as paid_until,
      (select count(*) from app.watch_items w where w.user_id = u.id) as watch_n,
      exists (select 1 from app.user_limits l where l.user_id = u.id) as limited,
      (select role from app.admins a where a.user_id = u.id) as admin_role
   from auth.users u left join app.profiles p on p.user_id = u.id
   where %(q)s = '' or u.email ilike %(like)s or p.nickname ilike %(like)s"""


def users(q: str = "", f: str = "all", sort: str = "joined", offset: int = 0) -> dict[str, Any]:
    """회원 목록 한 쪽(50명) + 더 있는지. 메일은 가림."""
    where = MEMBER_FILTER.get(f, "true")
    order = MEMBER_SORT.get(sort, MEMBER_SORT["joined"])
    with connect() as c:
        rows = c.execute(
            f"select {_MEMBER_COLS} from ({_MEMBER_SQL}) x where {where} order by {order} "
            "limit %(n)s offset %(off)s",
            {"q": q.strip(), "like": f"%{q.strip()}%", "n": MEMBER_PAGE + 1, "off": offset},
        ).fetchall()
    for r in rows:
        r["email"] = mask(r["email"])
    return {"rows": rows[:MEMBER_PAGE], "more": len(rows) > MEMBER_PAGE}


def member_summary() -> dict[str, Any]:
    """회원 화면 맨 위 숫자(걸러 보기 단추와 같은 기준)."""
    with connect() as c:
        return c.execute(
            f"""select count(*) as total,
                  count(*) filter (where u.created_at >= {KST_DAY}) as today,
                  count(*) filter (where u.created_at >= now() - interval '7 days') as week_new,
                  count(*) filter (where u.last_sign_in_at >= now() - interval '7 days') as active7,
                  count(*) filter (where coalesce((select max(e.at) from app.events e where e.user_id = u.id),
                                                  u.last_sign_in_at, u.created_at) < now() - interval '30 days') as away,
                  (select count(distinct user_id) from app.payments where status in ('paid', 'part_refunded')
                     and valid_to >= current_date) as paid,
                  (select count(*) from app.user_limits) as limited,
                  (select count(*) from app.admins) as admin
               from auth.users u"""
        ).fetchone()  # fmt: skip


def user_detail(uid: str) -> dict[str, Any] | None:
    """회원 한 명: 등록 정보 · 접속 · 활동 수 · 이용권 · 결제 · 카드 · 포인트 · 최근 활동 · 문의(DB 왕복 1번)."""
    with connect() as c:
        q_u, q_pt, q_gr, q_inq, q_pay, q_led, q_ev = batch(c, [
            ("""select u.id as user_id, u.email, u.created_at, u.last_sign_in_at, u.email_confirmed_at,
                      coalesce(u.raw_app_meta_data->>'provider', 'email') as provider,
                      p.nickname, p.interest_regions, p.purpose, p.cash_krw, p.homes, p.first_time, p.updated_at as profile_at,
                      (select max(at) from app.events where user_id = u.id) as last_seen,
                      (select count(*) from app.events where user_id = u.id and kind = 'login') as login_n,
                      (select count(*) from app.detail_views where user_id = u.id) as view_n,
                      (select count(*) from app.watch_items where user_id = u.id) as watch_n,
                      (select count(*) from app.saved_searches where user_id = u.id) as search_n,
                      (select count(*) from app.notifications where user_id = u.id) as noti_n,
                      (select count(*) from app.bid_results where user_id = u.id) as bid_n,
                      (select count(*) from app.uploaded_registries where user_id = u.id) as registry_n,
                      (select count(*) from app.mock_bids where user_id = u.id) as mock_n,
                      (select count(*) from app.academy_progress where user_id = u.id and key not like 'task:%%') as academy_n,
                      (select count(*) from app.push_subscriptions where user_id = u.id) as push_n,
                      (select card_label from app.billing_cards where user_id = u.id) as card,
                      (select reason from app.user_limits where user_id = u.id) as limit_reason,
                      (select role from app.admins where user_id = u.id) as admin_role
               from auth.users u left join app.profiles p on p.user_id = u.id where u.id = %s""", (uid,)),
            ("""select coalesce(sum(delta) filter (where delta > 0 and (expires_at is null or expires_at > now())), 0)
                      + coalesce(sum(delta) filter (where delta < 0), 0) as b from app.point_ledger where user_id = %s""", (uid,)),
            ("select plan, until_date, reason, created_at from app.grants where user_id = %s order by created_at desc", (uid,)),
            ("select inquiry_id, body, answer, created_at, answered_at from app.inquiries where user_id = %s order by created_at desc limit 20", (uid,)),
            ("""select payment_id, plan, period, amount_krw, refunded_krw, points_used, status, auto_renew, renew_fails,
                      method_note, paid_at, valid_from, valid_to
               from app.payments where user_id = %s order by paid_at desc nulls last limit 20""", (uid,)),
            ("select delta, reason, item_id, created_at from app.point_ledger where user_id = %s order by created_at desc limit 20", (uid,)),
            ("select at, kind, path, item_id from app.events where user_id = %s order by at desc limit 20", (uid,)),
        ])  # fmt: skip
        u = q_u.fetchone()
        if not u:
            return None
        b = q_pt.fetchone()
        u["email"] = mask(u["email"])
        u["points"] = max(0, int(b["b"])) if b else 0
        u["grants"] = q_gr.fetchall()
        u["inquiries"] = q_inq.fetchall()
        u["payments"] = q_pay.fetchall()
        u["ledger"] = q_led.fetchall()
        u["events"] = q_ev.fetchall()
    return u


def reveal_email(actor: str | None, uid: str) -> str | None:
    with connect() as c:
        r = c.execute("select email from auth.users where id = %s", (uid,)).fetchone()
        if r:
            audit(c, actor, "email_view", uid)
    return r["email"] if r else None


def grant(actor: str | None, uid: str, plan: str, days: int, reason: str) -> dict[str, Any] | None:
    if plan not in PLANS:
        return None
    until = date.today() + timedelta(days=days)
    with connect() as c:
        if not c.execute("select 1 from auth.users where id = %s", (uid,)).fetchone():
            return None
        c.execute(
            "insert into app.grants (user_id, plan, until_date, reason, granted_by) values (%s,%s,%s,%s,%s)",
            (uid, plan, until, reason, actor),
        )
        c.execute(
            "insert into app.notifications (user_id, title, body, link) values (%s, %s, %s, '/plans')",
            (uid, "이용권을 받았어요", f"{until.month}월 {until.day}일까지 쓸 수 있어요"),
        )
        audit(c, actor, "grant", uid, None, {"plan": plan, "until": until.isoformat()}, reason)
    return {"plan": plan, "until_date": until.isoformat()}


def set_limit(actor: str | None, uid: str, reason: str | None) -> bool:
    """이용 제한 걸기(reason 있음)·풀기(None). 회원에게 알림."""
    with connect() as c:
        if not c.execute("select 1 from auth.users where id = %s", (uid,)).fetchone():
            return False
        if reason:
            c.execute(
                """insert into app.user_limits (user_id, reason, limited_by) values (%s,%s,%s)
                   on conflict (user_id) do update set reason = excluded.reason, limited_by = excluded.limited_by, created_at = now()""",
                (uid, reason, actor),
            )
            c.execute(
                "insert into app.notifications (user_id, title, body, link) values (%s,%s,%s,'/more')",
                (uid, "이용이 잠시 제한됐어요", f"이유: {reason} · 문의로 알려 주세요"),
            )
        else:
            c.execute("delete from app.user_limits where user_id = %s", (uid,))
        audit(c, actor, "limit" if reason else "unlimit", uid, None, None, reason)
    return True


def is_limited(uid: str) -> bool:
    with connect() as c:
        return (
            c.execute("select 1 from app.user_limits where user_id = %s", (uid,)).fetchone()
            is not None
        )


# ── 문의 ──────────────────────────────────────────────


def inquiries(only_open: bool = True) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            """select q.inquiry_id, q.user_id, u.email, q.body, q.answer, q.created_at, q.answered_at
               from app.inquiries q left join auth.users u on u.id = q.user_id
               where not %s or q.answered_at is null order by q.created_at limit 100""",
            (only_open,),
        ).fetchall()
    for r in rows:
        r["email"] = mask(r["email"])
    return rows


def answer(actor: str | None, inquiry_id: int, text: str) -> bool:
    with connect() as c:
        r = c.execute(
            """update app.inquiries set answer = %s, answered_by = %s, answered_at = now()
               where inquiry_id = %s returning user_id""",
            (text, actor, inquiry_id),
        ).fetchone()
        if not r:
            return False
        if r["user_id"]:
            c.execute(
                "insert into app.notifications (user_id, title, body, link) values (%s,%s,%s,'/more#ask')",
                (r["user_id"], "문의에 답했어요", text[:80]),
            )
        audit(c, actor, "inquiry_answer", str(inquiry_id))
    return True


def ask(uid: str, body: str) -> int:
    with connect() as c:
        r = c.execute(
            "insert into app.inquiries (user_id, body) values (%s,%s) returning inquiry_id",
            (uid, body),
        ).fetchone()
    return int(r["inquiry_id"]) if r else 0


GUEST_KINDS = {
    "privacy": "경매 정보 속 개인정보 삭제 · 가림 요청",
    "login": "로그인이 안 돼요",
    "left": "탈퇴한 뒤 문의",
    "rights": "권리 침해 신고",
    "other": "제휴 · 그 밖의 문의",
}
GUEST_PER_HOUR = 30  # 로그인 없이 받는 문의 — 한 시간에 이보다 많으면 잠깐 막음(자동 도배 막기)


def ask_guest(kind: str, name: str, contact: str, case_no: str, body: str) -> int | None:
    """로그인하지 않은 분의 문의(11/17). 회원 번호가 없어 알림함으로 답할 수 없으니 남긴 연락처로 답함.
    이름 · 연락처는 문의 글 안에 함께 적어 둠(개인정보처리방침 7번 — 처리 뒤 3년). 한 시간 한도를 넘으면 None."""
    with connect() as c:
        n = c.execute(
            "select count(*) as n from app.inquiries where user_id is null and created_at > now() - interval '1 hour'"
        ).fetchone()
        if n and n["n"] >= GUEST_PER_HOUR:
            return None
        text = (
            f"[로그인 없이 · {GUEST_KINDS[kind]}]\n이름: {name}\n연락처: {contact}"
            + (f"\n사건번호: {case_no}" if case_no else "")
            + f"\n\n{body}"
        )[:2000]
        r = c.execute(
            "insert into app.inquiries (user_id, body) values (null, %s) returning inquiry_id", (text,)
        ).fetchone()
    return int(r["inquiry_id"]) if r else 0


def my_inquiries(uid: str) -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            "select inquiry_id, body, answer, created_at, answered_at from app.inquiries where user_id = %s order by created_at desc limit 20",
            (uid,),
        ).fetchall()


# ── 6 공지 ────────────────────────────────────────────


def notices(active_only: bool) -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            """select notice_id, title, body, start_at, end_at, pinned, created_at from app.notices
               where not %s or (start_at <= now() and (end_at is null or end_at > now()))
               order by pinned desc, start_at desc limit 50""",
            (active_only,),
        ).fetchall()


def save_notice(actor: str | None, nid: int | None, d: dict[str, Any]) -> dict[str, Any] | None:
    with connect() as c:
        if nid is None:
            row = c.execute(
                """insert into app.notices (title, body, start_at, end_at, pinned, created_by)
                   values (%s,%s,coalesce(%s, now()),%s,%s,%s) returning *""",
                (
                    d["title"],
                    d.get("body", ""),
                    d.get("start_at"),
                    d.get("end_at"),
                    d.get("pinned", False),
                    actor,
                ),
            ).fetchone()
            audit(c, actor, "notice_add", str(row["notice_id"]) if row else "", None, d)
        else:
            before = c.execute(
                "select title, body, end_at, pinned from app.notices where notice_id = %s", (nid,)
            ).fetchone()
            if not before:
                return None
            row = c.execute(
                """update app.notices set title = %s, body = %s, start_at = coalesce(%s, start_at), end_at = %s, pinned = %s
                   where notice_id = %s returning *""",
                (
                    d["title"],
                    d.get("body", ""),
                    d.get("start_at"),
                    d.get("end_at"),
                    d.get("pinned", False),
                    nid,
                ),
            ).fetchone()
            audit(
                c,
                actor,
                "notice_edit",
                str(nid),
                {k: str(v) for k, v in before.items()},
                {k: str(v) for k, v in d.items()},
            )
    return row


def end_notice(actor: str | None, nid: int) -> bool:
    with connect() as c:
        r = c.execute(
            "update app.notices set end_at = now() where notice_id = %s returning notice_id", (nid,)
        ).fetchone()
        if r:
            audit(c, actor, "notice_end", str(nid))
    return r is not None


# ── 8 설정 ────────────────────────────────────────────


def rule_tables() -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            "select rule_key, valid_from, valid_to, value, basis, reviewed_at from ref.rule_tables order by rule_key, valid_from desc"
        ).fetchall()


def new_rule_version(actor: str | None, key: str, valid_from: date, value: Any, basis: str) -> bool:
    """기준표 새 버전: 지난 버전은 남기고 끝날을 (새 적용일 - 1)로 닫음. 새 버전은 「검토 전」."""
    with connect() as c:
        prev = c.execute(
            "select valid_from, value from ref.rule_tables where rule_key = %s and valid_from < %s order by valid_from desc limit 1",
            (key, valid_from),
        ).fetchone()
        if not prev:
            return False
        c.execute(
            "update ref.rule_tables set valid_to = %s where rule_key = %s and valid_from = %s",
            (valid_from - timedelta(days=1), key, prev["valid_from"]),
        )
        c.execute(
            """insert into ref.rule_tables (rule_key, valid_from, value, basis) values (%s,%s,%s,%s)
               on conflict (rule_key, valid_from) do update set value = excluded.value, basis = excluded.basis,
                 reviewed_at = null, reviewed_by = null""",
            (key, valid_from, Jsonb(value), basis),
        )
        audit(c, actor, "rule_version", f"{key}|{valid_from}", prev["value"], value, basis)
    return True


def rule_reviewed(actor: str | None, key: str, valid_from: date) -> bool:
    with connect() as c:
        r = c.execute(
            """update ref.rule_tables set reviewed_at = now(), reviewed_by = %s
               where rule_key = %s and valid_from = %s returning rule_key""",
            (actor, key, valid_from),
        ).fetchone()
        if r:
            audit(c, actor, "rule_reviewed", f"{key}|{valid_from}")
    return r is not None


def set_flag(actor: str | None, key: str, enabled: bool) -> dict[str, Any] | None:
    with connect() as c:
        b = c.execute(
            "select enabled from app.feature_flags where flag_key = %s", (key,)
        ).fetchone()
        if b is None:
            return None
        row = c.execute(
            "update app.feature_flags set enabled = %s, updated_at = now() where flag_key = %s returning flag_key, enabled, note, updated_at",
            (enabled, key),
        ).fetchone()
        audit(c, actor, "set_flag", key, {"enabled": b["enabled"]}, {"enabled": enabled})
    return row


def dong_alias() -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute("select * from ref.dong_alias order by sido, city, old_name").fetchall()


def add_dong_alias(actor: str | None, d: dict[str, Any]) -> None:
    with connect() as c:
        c.execute(
            """insert into ref.dong_alias (sido, city, old_name, new_name, changed_on) values (%s,%s,%s,%s,%s)
               on conflict do nothing""",
            (d["sido"], d["city"], d["old_name"], d["new_name"], d.get("changed_on")),
        )
        audit(
            c,
            actor,
            "dong_alias_add",
            f"{d['sido']} {d['city']} {d['old_name']}",
            None,
            {k: str(v) for k, v in d.items()},
        )


def admins() -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            """select a.user_id, u.email, a.role, a.added_at from app.admins a join auth.users u on u.id = a.user_id
               order by a.added_at"""
        ).fetchall()
    for r in rows:
        r["email"] = mask(r["email"])
    return rows


def add_admin(actor: str | None, email: str, role: str) -> str | None:
    """관리자 추가(이미 옥스에 가입한 이메일만)."""
    with connect() as c:
        u = c.execute(
            "select id from auth.users where lower(email) = lower(%s)", (email.strip(),)
        ).fetchone()
        if not u:
            return None
        c.execute(
            """insert into app.admins (user_id, role, added_by) values (%s,%s,%s)
               on conflict (user_id) do update set role = excluded.role""",
            (u["id"], role, actor),
        )
        audit(c, actor, "admin_add", str(u["id"]), None, {"role": role})
    return str(u["id"])


def remove_admin(actor: str | None, uid: str) -> str:
    """관리자 빼기. 대표(owner)가 한 명뿐이면 못 뺌."""
    with connect() as c:
        r = c.execute("select role from app.admins where user_id = %s", (uid,)).fetchone()
        if not r:
            return "none"
        if r["role"] == "owner":
            n = c.execute("select count(*) as n from app.admins where role = 'owner'").fetchone()
            if n and n["n"] <= 1:
                return "last_owner"
        c.execute("delete from app.admins where user_id = %s", (uid,))
        audit(c, actor, "admin_remove", uid, {"role": r["role"]})
    return "ok"


def audit_log(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            """select l.audit_id, l.at, l.action, l.target, l.before_val, l.after_val, l.note, u.email as actor
               from ops.audit_log l left join auth.users u on u.id = l.actor_id order by l.audit_id desc limit %s""",
            (limit,),
        ).fetchall()
    for r in rows:
        r["actor"] = mask(r["actor"]) if r["actor"] else "서버"
    return rows


# ── 7 통계(2단계 일부, 11/2) ─────────────────────────


def stats(days: int) -> dict[str, Any]:
    """주별 추이(최근 12주)와 많이 본 물건 10개(기간 안). 사용 기록은 이름 없이(anon_id)만."""
    with connect() as c:
        weeks = c.execute(
            """with w as (select generate_series(date_trunc('week', now()) - interval '11 weeks',
                                                 date_trunc('week', now()), interval '1 week')::date as wk)
               select w.wk,
                      count(distinct e.anon_id) as devices,
                      count(e.*) filter (where e.kind = 'item_view') as views,
                      count(distinct e.anon_id) filter (where e.kind = 'watch_add') as watched,
                      count(distinct e.anon_id) filter (where e.kind = 'calc') as calc,
                      (select count(*) from auth.users u
                        where u.created_at >= w.wk and u.created_at < w.wk + 7) as new_users
               from w left join app.events e on e.at >= w.wk and e.at < w.wk + 7
               group by w.wk order by w.wk"""
        ).fetchall()
        top = c.execute(
            """select e.item_id, count(*) as views, count(distinct e.anon_id) as devices,
                      coalesce(max(i.address), max(o.address), max(o.title)) as address, max(i.sale_date) as sale_date
               from app.events e left join core.items i using (item_id)
               left join core.onbid_items o on o.item_id = e.item_id
               where e.kind = 'item_view' and e.item_id is not null
                 and e.at > now() - make_interval(days => %s)
               group by e.item_id order by 2 desc limit 10""",
            (days,),
        ).fetchall()
    return {"weeks": weeks, "top": top}


# ── 물건 숨기기(11/2): display_policy 를 blocked 로(수집기는 이 칸을 다시 쓰지 않음) ──


def _item_table(item_id: str) -> str:
    return "core.onbid_items" if item_id.startswith("OB-") else "core.items"


def hide_item(actor: str | None, item_id: str, hidden: bool, reason: str | None) -> bool:
    tbl = _item_table(item_id)
    with connect() as c:
        b = c.execute(
            f"select display_policy::text as p from {tbl} where item_id = %s",  # noqa: S608 — 표 이름은 위 둘 중 하나
            (item_id,),
        ).fetchone()
        if not b:
            return False
        c.execute(
            f"update {tbl} set display_policy = %s where item_id = %s",  # noqa: S608
            ("blocked" if hidden else "public", item_id),
        )
        audit(
            c,
            actor,
            "item_hide" if hidden else "item_show",
            item_id,
            {"policy": b["p"]},
            None,
            reason,
        )
    return True


def hidden_items() -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            """select item_id, address, sale_date from core.items where display_policy = 'blocked'
               union all
               select item_id, null, null from core.onbid_items where display_policy = 'blocked'
               order by 1 limit 200"""
        ).fetchall()


# 11/27 대표님: 관리자에서 받은 감정평가서를 그 줄에서 바로 올림(폴더 말고도). 큰 PDF(수십 MB)는 Vercel 이 못 받아
# 화면이 보관함(appraisal-pdfs)에 바로 올리고(서명된 주소), 서버는 다 올라간 뒤 읽어 적기만 함.
def _storage() -> tuple[str, dict[str, str]] | None:
    from aucs_api import settings

    if not settings.SUPABASE_URL or not settings.SUPABASE_SECRET_KEY:
        return None
    k = settings.SUPABASE_SECRET_KEY
    return f"{settings.SUPABASE_URL}/storage/v1", {"apikey": k, "Authorization": f"Bearer {k}"}


def _appraisal_path(case_id: str) -> str:
    from aucs_workers.photos import safe_name

    return f"{safe_name(case_id)}.pdf"


def appraisal_upload_url(case_id: str) -> dict[str, Any]:
    """이 사건 감정평가서를 올릴 서명된 주소(2시간)."""
    import httpx

    st = _storage()
    if not st:
        raise RuntimeError("파일 보관함 설정이 없어요")
    with connect() as c:
        if not c.execute("select 1 from core.cases where case_id = %s", (case_id,)).fetchone():
            raise LookupError("사건을 찾지 못했어요")
    base, h = st
    r = httpx.post(f"{base}/object/upload/sign/appraisal-pdfs/{_appraisal_path(case_id)}",
                   headers={**h, "x-upsert": "true"}, json={}, timeout=15)  # fmt: skip
    if r.status_code >= 300:
        raise RuntimeError(f"올릴 주소를 못 받았어요({r.status_code})")
    return {"url": base + r.json()["url"]}


def appraisal_uploaded(case_id: str) -> dict[str, Any]:
    """보관함에 올라간 PDF 를 읽어 적음(감정평가서인지 · 이 사건인지 확인 — 아니면 지움)."""
    import httpx
    from aucs_workers.collectors.parse import checksum
    from aucs_workers.extract.appraisal_pdf import case_numbers, read_pdf

    st = _storage()
    if not st:
        raise RuntimeError("파일 보관함 설정이 없어요")
    base, h = st
    path = _appraisal_path(case_id)
    r = httpx.get(f"{base}/object/appraisal-pdfs/{path}", headers=h, timeout=120)
    if r.status_code != 200:
        raise LookupError("올린 파일을 찾지 못했어요 · 다시 올려 주세요")
    raw = r.content

    def drop(why: str) -> dict[str, Any]:
        httpx.request("DELETE", f"{base}/object/appraisal-pdfs", headers=h, json={"prefixes": [path]}, timeout=15)
        return {"ok": False, "why": why}

    if not raw.startswith(b"%PDF"):
        return drop("not_pdf")
    try:
        data = {"from": "admin", **read_pdf(raw)}
    except Exception:  # noqa: BLE001 — 깨진 PDF
        return drop("broken")
    head = str(data.get("head") or "")
    with connect() as c:
        if c.execute("select 1 from core.appraisal_files where case_id = %s", (case_id,)).fetchone():
            return {"ok": True, "already": True}
        case_no = case_id.split("-", 1)[-1]
        nums = case_numbers(head)
        if not data["scanned"] and ("감정평가" not in head or (nums and case_no not in nums)):
            return drop("other_doc")
        c.execute(
            "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'appraisal_pdf',%s,%s) on conflict do nothing",
            (case_id, Jsonb(data), checksum(data)),
        )
        c.execute(
            """insert into core.appraisal_files (case_id, appraisal_no, path, firm, pages, bytes)
               values (%s,%s,%s,%s,%s,%s) on conflict (case_id) do nothing""",
            (case_id, None, path, data.get("firm"), data.get("pages"), len(raw)),
        )
    return {"ok": True, "firm": data.get("firm"), "pages": data.get("pages"),
            "points": len(data.get("points") or []), "scanned": bool(data.get("scanned"))}  # fmt: skip
