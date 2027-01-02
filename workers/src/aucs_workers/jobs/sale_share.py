"""지난 낙찰 기록의 지분 가리기(1/2) → core.sale_results · analysis.sale_snapshots 의 is_share.

    uv run python -m aucs_workers.jobs.sale_share            # 아침 묶음(매각결과 바로 뒤)

- 예상 낙찰가율 표본은 is_share 를 빼는데 매각결과 목록은 비고의 「지분」 글자만 봤음 → 진행 물건과 같은 share.py 로.
- 지분 칸은 물건상세(내용 있는 가장 최근 것), 없으면 매각결과 · 물건 목록 원문의 maejibun. 법원에 묻지 않음.
- true 로만 바꿈(비고로 이미 지분인 줄은 그대로). 원문이 하나도 없는 줄은 손대지 않고 건수만.
"""

from datetime import date, timedelta
from typing import Any

from aucs_rules.share import share_state
from psycopg.rows import dict_row

from aucs_workers.db import connect
from aucs_workers.jobs.analyze import SHARE_SQL
from aucs_workers.jobs.runlog import run

LISTS_SQL = """select court_code, c, n, array_agg(j) as jibun from (
  select distinct on (doc_key) court_code, payload->>'srnSaNo' as c, payload->>'maemulSer' as n,
         coalesce(payload->>'maejibun', '') as j
    from raw.{table} order by doc_key, sale_date desc, fetched_at desc) r
 group by 1, 2, 3"""


def find_shares(conn: Any, since: date) -> tuple[list[tuple[str, str, int]], int, int]:
    """아직 지분이 아닌 지난 기록 중 모든 목록이 지분인 것 → ([(법원, 사건, 물건)], 본 수, 원문 없는 수)."""
    cur = conn.cursor(row_factory=dict_row)
    keys = [
        (r["court_code"], r["case_no"], r["item_no"])
        for r in cur.execute(
            "select distinct court_code, case_no, item_no from core.sale_results"
            " where not coalesce(is_share, false) and sale_date >= %s",
            (since,),
        ).fetchall()
    ]
    detail: dict[tuple[str, str], list[dict[str, Any]]] = {}
    cases = sorted({f"{court}-{case}" for court, case, _ in keys})
    for k in range(0, len(cases), 1000):
        for r in cur.execute(SHARE_SQL.format(where="case_id = any(%s)"), (cases[k : k + 1000],)):
            detail[(r["case_id"], r["doc_kind"])] = r["lst"]
    listed: dict[tuple[str, str, str], list[str]] = {}
    for table in ("court_item_raw", "court_result_raw"):  # 뒤(매각결과 원문)가 이김
        for r in cur.execute(LISTS_SQL.format(table=table)).fetchall():
            listed[(r["court_code"], r["c"], r["n"])] = r["jibun"]
    found, missing = [], 0
    for court, case, no in keys:
        if lst := detail.get((f"{court}-{case}", f"item_detail_{no}")):
            lists = [(o.get("dspslStkCtt"), o.get("auctnLstDvsCd")) for o in lst]
        elif jibun := listed.get((court, case, str(no))):
            lists = [(t, None) for t in jibun]
        else:
            missing += 1
            continue
        if share_state(lists) == "all":
            found.append((court, case, no))
    return found, len(keys), missing


def main() -> None:
    with connect() as conn, run(conn, "sale_share", "지난 낙찰 지분") as job:
        conn.execute("set statement_timeout = 0")
        found, seen, missing = find_shares(conn, date.today() - timedelta(days=366))
        with conn.cursor() as cur:
            cur.executemany(
                "update core.sale_results set is_share = true"
                " where court_code = %s and case_no = %s and item_no = %s",
                found,
            )
            cur.execute(
                "update analysis.sale_snapshots s set is_share = true from core.sale_results r"
                " where r.is_share and not coalesce(s.is_share, false)"
                " and r.item_id = s.item_id and r.sale_date = s.sale_date"
            )
        job.count = len(found)
        conn.commit()
    print(f"지난 낙찰 지분: {seen:,}건 중 {len(found):,}건 지분 · 원문 없음 {missing:,}건", flush=True)


if __name__ == "__main__":
    main()
