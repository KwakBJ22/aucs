"""수집 보고(11/29 대표님) — 관리자 「작업 · 수집」 맨 위에 하루 두 번.

- 아침(morning): 어제 받은 것 + 오늘 받을 것(남은 양 · 받는 길 · 며칠 걸릴지)
- 밤(night): 오늘 받은 것 + 남은 것
ops.collect_reports (day, kind) 에 body = {"title", "sections": [{"head", "lines": [..]}]} 로 덮어씀.
main PC 매시 작업(court_hourly)이 06시 첫 차례 · 23시 차례 끝에 부름. 그 PC(AUCS_PC 번호)의 법원 요청 수는 자기 장부(logs/court_budget*.json*),
2번 PC 는 살아 있음 기록(docs_pc item_count)에서.

    uv run python -m aucs_workers.jobs.collect_report --morning
    uv run python -m aucs_workers.jobs.collect_report --night
"""

import argparse
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from aucs_workers.collectors.polite import pc_no
from aucs_workers.db import connect
from aucs_workers.jobs import addr_pace

LOGS = Path(__file__).resolve().parents[4] / "logs"
# 11/30: 관리자 요청으로 돌면 PC 시간대가 UTC 로 잡혀 「오늘」이 09시부터 · 시각이 9시간 어긋났음 → 늘 한국 시간
KST = ZoneInfo("Asia/Seoul")

GOT_SQL = """
with sp as (
  select (r.payload->>'pdf') = 'true' as pdf, i.sale_date, abs(hashtext(r.case_id)) %% 2 as part
  from raw.court_doc_raw r join core.items i on i.case_id = r.case_id and r.doc_kind = 'spec_' || i.item_no
  where r.fetched_at >= %(t0)s and r.fetched_at < %(t1)s)
select
 (select count(*) from sp where sale_date >= %(d)s) as spec_soon,
 (select count(*) from sp where sale_date < %(d)s and part = 0) as spec_old1,
 (select count(*) from sp where sale_date < %(d)s and part = 1) as spec_old2,
 (select count(*) from sp where pdf) as spec_pdf,
 (select count(*) from core.appraisal_files where created_at >= %(t0)s and created_at < %(t1)s
    and abs(hashtext(case_id)) %% 2 = 0) as appr1,
 (select count(*) from core.appraisal_files where created_at >= %(t0)s and created_at < %(t1)s
    and abs(hashtext(case_id)) %% 2 = 1) as appr2,
 (select count(*) from raw.court_doc_raw where doc_kind = 'appraisal_miss' and payload->>'kind' = 'slow'
    and fetched_at >= %(t0)s and fetched_at < %(t1)s) as miss_slow,
 (select count(*) from raw.court_doc_raw where doc_kind = 'appraisal_miss' and payload->>'kind' = 'none'
    and fetched_at >= %(t0)s and fetched_at < %(t1)s) as miss_none,
 (select count(distinct case_id) from raw.court_doc_raw where doc_kind = 'status_report'
    and fetched_at >= %(t0)s and fetched_at < %(t1)s) as status,
 (select count(distinct case_id) from raw.court_doc_raw where doc_kind = 'deliveries'
    and fetched_at >= %(t0)s and fetched_at < %(t1)s) as deliv,
 (select count(distinct case_id) from raw.court_doc_raw where doc_kind like 'item\\_detail\\_%%'
    and fetched_at >= %(t0)s and fetched_at < %(t1)s) as detail,
 (select coalesce(sum(item_count), 0) from ops.job_runs where job_id = 'court_results'
    and started_at >= %(t0)s and started_at < %(t1)s) as results,
 (select coalesce(sum(item_count), 0) from ops.job_runs where job_id = 'court_items'
    and started_at >= %(t0)s and started_at < %(t1)s) as items,
 (select coalesce(sum(item_count), 0) from ops.job_runs where job_id = 'court_nationwide'
    and started_at >= %(t0)s and started_at < %(t1)s) as nation,
 (select max(item_count) from ops.job_runs where job_id = 'docs_pc'
    and started_at >= %(t0)s and started_at < %(t1)s) as pc2_req,
 (select max(started_at) from ops.job_runs where job_id = 'docs_pc'
    and started_at >= %(t0)s and started_at < %(t1)s) as pc2_at,
 (select message from ops.job_runs where job_id = 'docs_pc' and message is not null
    and (started_at at time zone 'Asia/Seoul')::date = %(d)s order by started_at desc limit 1) as pc2_note
"""

LEFT_SQL = """
with i as (select i.case_id, i.item_no, i.sale_date from core.items i
           where i.status_code is distinct from 'gone' and coalesce(i.usage_name, '') !~ '자동차|중기|선박|항공기'),
d as (select distinct on (r.case_id, r.doc_kind) r.case_id, r.doc_kind from raw.court_doc_raw r
      where r.doc_kind like 'item\\_detail\\_%%'
        and coalesce(r.payload->'dma_result'->'dspslGdsDxdyInfo'->>'dspslGdsSpcfcEcdocId', '') <> ''),
s as (select distinct case_id, doc_kind from raw.court_doc_raw where doc_kind like 'spec\\_%%' and (payload->>'pdf') = 'true')
select
 (select count(*) from i join d on d.case_id = i.case_id and d.doc_kind = 'item_detail_' || i.item_no
    where i.sale_date between %(d)s and %(d)s + 7 and (i.case_id, 'spec_' || i.item_no) not in (select * from s)) as spec_soon,
 (select count(*) from i join d on d.case_id = i.case_id and d.doc_kind = 'item_detail_' || i.item_no
    where i.sale_date between %(d)s - 60 and %(d)s - 1 and (i.case_id, 'spec_' || i.item_no) not in (select * from s)) as spec_old,
 (select count(distinct i.case_id) from i where i.sale_date between %(d)s + 1 and %(d)s + 14
    and not exists (select 1 from raw.court_doc_raw r where r.case_id = i.case_id and r.doc_kind = 'status_report')) as status_gap,
 (select count(distinct i.case_id) from i where i.sale_date between %(d)s and %(d)s + 21
    and i.case_id not in (select case_id from core.appraisal_files)) as appr
"""

TROUBLE_SQL = """
select to_char(started_at at time zone 'Asia/Seoul', 'HH24:MI') as at, job_id, status, left(coalesce(message, ''), 80) as msg
from ops.job_runs
where started_at >= %(t0)s and started_at < %(t1)s
  and (status in ('failed', 'stopped') or message like '%%비정상%%' or message like '%%차단%%')
  and job_id not in ('deploy')
order by started_at desc limit 8
"""


def ledger(day: date) -> dict[str, Any] | None:
    """이 PC 장부에서 그날 법원 장부(오늘 파일, 없으면 지난날 기록)."""
    try:
        b: dict[str, Any] = json.loads((LOGS / "court_budget.json").read_text(encoding="utf-8"))
        if str(b.get("date")) == day.isoformat():
            return b
    except Exception:  # noqa: BLE001
        pass
    try:
        for line in (
            (LOGS / "court_budget_history.jsonl").read_text(encoding="utf-8").splitlines()[::-1]
        ):
            try:
                b = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if str(b.get("date")) == day.isoformat():
                return b
    except Exception:  # noqa: BLE001
        pass
    return None


def pc1_requests(day: date) -> tuple[int | None, int | None]:
    """이 PC(보고를 쓰는 main) 장부에서 그날 법원 요청 수 · 한도."""
    b = ledger(day)
    return (int(b.get("count") or 0), int(b.get("cap") or 0)) if b else (None, None)


def peak_note(b: dict[str, Any] | None) -> str:
    """12/25 사흘 비교용: 그날 시간 최대 요청 수 · 막힘 횟수."""
    if not b:
        return "장부 없음"
    return f"시간 최대 {max((b.get('hours') or {}).values(), default=0):,}번 · 막힘 {int(b.get('blocks') or 0)}회"


def days_left(left: int, per_day: int) -> str:
    if left <= 0:
        return "다 받음"
    if per_day <= 0:
        return "속도를 아직 모름"
    n = math.ceil(left / per_day)
    return "오늘 안" if n <= 1 else f"약 {n}일"


def data_line(day: date) -> str | None:
    """12/24: 이 PC(보고를 쓰는 main) 감정평가서 데이터 합 — logs/kapa_budget.json 의 그날 받은 · 올린 MB."""
    try:
        b = json.loads((LOGS / "kapa_budget.json").read_text(encoding="utf-8"))
        if str(b.get("date")) != day.isoformat() or "data_down_mb" not in b:
            return None
        return f"감정평가서 데이터({pc_no()}번 PC): 받기 ↓ {float(b['data_down_mb']):,.0f}MB · 올리기 ↑ {float(b.get('data_up_mb') or 0):,.0f}MB"
    except Exception:  # noqa: BLE001
        return None


def ocr_line(cur: Any, day: date) -> str:
    """12/25: 감정평가서 글자 인식 — 지금 남은 수와 그날 읽은 수."""
    from aucs_workers.jobs.appraisal_reread import TARGETS_SQL

    left = cur.execute(
        f"select count(*) as n from ({TARGETS_SQL}) x", (datetime.now(KST).date(),)
    ).fetchone()
    read = cur.execute(
        "select coalesce(sum(item_count), 0) as n from ops.job_runs where job_id = 'appraisal_reread'"
        " and (started_at at time zone 'Asia/Seoul')::date = %s",
        (day,),
    ).fetchone()
    word = "오늘" if day == datetime.now(KST).date() else "어제"
    return f"글자 인식 남음 {left['n']:,}건 · {word} 읽음 {read['n']:,}건"


def got_lines(g: dict[str, Any], day: date) -> list[str]:
    n1, cap = pc1_requests(day)
    # 2번 PC 요청 수는 11/29 부터 적음(072cacb) — 그 전 날 · 옛 코드는 0 으로 남아 「기록 없음」
    pc2 = f"{g['pc2_req']:,}번" if g["pc2_req"] else "기록 없음"
    if g["pc2_req"] and g["pc2_at"] is not None:
        pc2 += f"({g['pc2_at'].astimezone(KST).strftime('%H:%M')} 기록)"
    req1 = f"{n1:,}번(한도 {cap:,})" if n1 is not None else "장부 없음"
    old = g["spec_old1"] + g["spec_old2"]
    data = data_line(day)
    return [
        f"법원 요청: {pc_no()}번 PC {req1} · 2번 PC {pc2}",
        f"{pc_no()}번 PC {peak_note(ledger(day))}",
        *([f"2번 PC {g.get('pc2_note') or '기록 없음'}"] if pc_no() != 2 else []),
        *([data] if data else []),
        f"매각결과 {g['results']:,}줄 · 물건 목록 {g['items']:,}줄(아침 묶음)",
        f"물건 상세 {g['detail']:,}사건",
        f"현황조사서 {g['status']:,}사건 · 문건송달 {g['deliv']:,}사건(두 PC)",
        f"명세서 급한 것 {g['spec_soon']:,}건(2번 PC) · 지난 것 {old:,}건(1번 {g['spec_old1']:,} · 2번 {g['spec_old2']:,})"
        f" · 원본 PDF {g['spec_pdf']:,}건",
        f"감정평가서 원본 {g['appr1'] + g['appr2']:,}건(1번 {g['appr1']:,} · 2번 {g['appr2']:,})",
        f"감정평가서 못 받음 · 시간 넘김 {g['miss_slow']:,}건 · 법원 「없음」 {g['miss_none']:,}건",
        f"전국 보관 {g['nation']:,}줄(2번 PC 조금씩)",
    ]


def trouble_lines(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return ["멈춤 · 막힘 없음"]
    return [
        f"{r['at']} {r['job_id']} {r['status']} {' '.join(str(r['msg']).split())}".strip()
        for r in rows
    ]


def plan_lines(left: dict[str, Any], g: dict[str, Any]) -> list[str]:
    old_rate = g["spec_old1"] + g["spec_old2"]
    appr_rate = g["appr1"] + g["appr2"]
    return [
        f"명세서 급한 것(입찰 7일 안) 남은 {left['spec_soon']:,}건 → 2번 PC 매시 먼저 · {days_left(left['spec_soon'], g['spec_soon'])}",
        f"명세서 지난 것(60일) 남은 {left['spec_old']:,}건 → {pc_no()}번 PC 남는 몫 + 2번 PC 남는 시간 · {days_left(left['spec_old'], old_rate)}",
        f"현황조사서 14일 안 빠진 {left['status_gap']:,}사건 → {pc_no()}번 PC(남는 몫) · 2번 PC(서류 보관)",
        f"감정평가서 21일 안 원본 없는 {left['appr']:,}사건 → 두 PC(창 · 매시) · {days_left(left['appr'], appr_rate)}",
        "전국 보관 → 2번 PC 매시 5분 · 30쪽(매각결과 먼저), 막히면 그날 멈춤",
    ]


def kst(d: date, h: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, h, tzinfo=KST)


def build(conn: psycopg.Connection, kind: str, today: date) -> dict[str, Any]:
    cur = conn.cursor(row_factory=dict_row)
    if kind == "morning":
        day = today - timedelta(days=1)
        t0, t1 = kst(day), kst(today, 6)  # 어제 06~24시 + 밤사이 마무리
        title = f"{today:%m/%d} 아침 보고 — 어제({day:%m/%d}) 받은 것 · 오늘 받을 것"
        head_got, head_plan = "어제 받은 것", "오늘 받을 것"
    else:
        day = today
        t0, t1 = kst(today), min(datetime.now(KST), kst(today + timedelta(days=1), 6))
        title = f"{today:%m/%d} 밤 보고 — 오늘 받은 것"
        head_got, head_plan = "오늘 받은 것", "남은 것 · 받는 길"
    g = cur.execute(GOT_SQL, {"t0": t0, "t1": t1, "d": day}).fetchone() or {}
    left = cur.execute(LEFT_SQL, {"d": today}).fetchone() or {}
    trouble = cur.execute(TROUBLE_SQL, {"t0": t0, "t1": t1}).fetchall()[
        ::-1
    ]  # 마지막 8개를 시각 순으로
    return {
        "title": title,
        "at": datetime.now(KST).strftime("%m/%d %H:%M"),
        "sections": [
            {"head": head_got, "lines": [*got_lines(g, day), ocr_line(cur, day)]},
            {"head": "멈춤 · 막힘", "lines": trouble_lines(trouble)},
            *(
                [{"head": "주소마다 속도(어제)", "lines": addr_pace.report_lines(conn, day)}]
                if kind == "morning"
                else []
            ),
            {"head": head_plan, "lines": plan_lines(left, g)},
        ],
    }


def save(kind: str, today: date | None = None) -> dict[str, Any]:
    today = today or datetime.now(KST).date()
    with connect() as conn:
        body = build(conn, kind, today)
        conn.execute(
            """insert into ops.collect_reports (day, kind, body) values (%s, %s, %s)
               on conflict (day, kind) do update set body = excluded.body, created_at = now()""",
            (today, kind, Jsonb(body)),
        )
        conn.commit()
    return body


def main() -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--morning", action="store_true")
    g.add_argument("--night", action="store_true")
    ap.add_argument(
        "--day",
        help="보고 날짜(YYYY-MM-DD) — 23시 차례가 자정을 넘겨 끝나도 그 날 밤 보고로(11/29)",
    )
    a = ap.parse_args()
    body = save("morning" if a.morning else "night", date.fromisoformat(a.day) if a.day else None)
    print(body["title"])
    for s in body["sections"]:
        print(f"── {s['head']}")
        for line in s["lines"]:
            print(f"   {line}")


if __name__ == "__main__":
    main()
