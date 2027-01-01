"""분석 옛 판 정리(11/30 대표님 「분석 옛판은 정리」) — 아침 묶음 「분석(전체)」 · 「자료 점검」 뒤.

analysis.item_analysis 는 분석을 다시 할 때마다 판을 남겨 6주 만에 94만 줄 · 1.3GB(물건 2.5만, 평균 38판)가 됐음.
남김 — 물건마다 ① 최신 두 판(자료 점검이 앞 판과 견줌) ② 10일 안의 날마다 마지막 판(한국 날짜)
  (낙찰 순간 기록 sale_snapshot 이 입찰일 0시 전 마지막 판을 얼려 두는데, 매각결과는 다음 날부터 7일 안에 들어옴).
  하루에 몇 번씩 다시 분석해(11/24~27 물건마다 하루 약 6판) 같은 날 앞 판들이 대부분 — 11/30 처음 94만 줄 중 약 76.6만 지움.
  끝난 물건은 다시 분석하지 않으므로 입찰일 전 마지막 판 = 최신 판이라 늘 남음.
지움 — 그 밖의 옛 판. 화면은 최신 한 줄 표(analysis.item_latest, 이주 0097)를 읽어 상관없음.
물건 500개씩 나눠 지움(긴 잠금 없이). 지운 자리는 DB 가 다음 판을 쓸 때 다시 씀(파일 크기를 줄이려면 따로 VACUUM FULL).

    uv run python -m aucs_workers.jobs.prune_analysis
"""

from aucs_workers.db import connect
from aucs_workers.jobs.runlog import run

KEEP_TOP = 2
KEEP_DAYS = 10
BATCH = 500

PRUNE_SQL = f"""
delete from analysis.item_analysis a using (
  select item_id, version from (
    select item_id, version, computed_at,
           row_number() over (partition by item_id order by version desc) as rn,
           row_number() over (partition by item_id, (computed_at at time zone 'Asia/Seoul')::date
                              order by version desc) as dn
    from analysis.item_analysis where item_id = any(%s)) t
  where rn > {KEEP_TOP} and not (dn = 1 and computed_at >= now() - interval '{KEEP_DAYS} days')) old
where a.item_id = old.item_id and a.version = old.version
"""


def main() -> None:
    with connect() as conn, run(conn, "prune_analysis", "분석 옛 판 정리") as job:
        ids = [
            r[0]
            for r in conn.execute(
                "select item_id from analysis.item_latest order by item_id"
            ).fetchall()
        ]
        gone = 0
        for i in range(0, len(ids), BATCH):
            gone += conn.execute(PRUNE_SQL, (ids[i : i + BATCH],)).rowcount or 0
            conn.commit()
        job.count = gone
    print(
        f"분석 옛 판 {gone:,}줄 지움 (물건 {len(ids):,}개 · 최신 {KEEP_TOP}판 + {KEEP_DAYS}일 안 날마다 마지막 판은 남김)",
        flush=True,
    )


if __name__ == "__main__":
    main()
