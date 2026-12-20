"""그림 · 글자가 깨진 감정평가서 원본을 글자 인식으로 다시 읽음(12/20 대표님 「작업해」).

12/20 진행 1,797사건 중 690건(그림 423 · 깨진 글 267)이 회사 이름 · 요항 없이 분석됐음.
우리 Storage(appraisal-pdfs)의 원본을 받아 앞쪽을 글자 인식 → 회사 이름 · 요항을 raw 'appraisal_pdf' 새 줄로 남김
(옛 줄은 그대로 — raw 는 고치지 않음). 새 줄이 들어오면 서버 분석(5분마다)이 그 물건을 다시 분석함.
한 번 읽은 사건(ocr 표시)은 다시 읽지 않음. 법원 · KAPA 에는 묻지 않음. 글자 인식(tesseract)이 없는 PC 는 아무것도 안 함.
두 PC 가 함께 돌지 않게 DB 잠금(7421002).

    python -m aucs_workers.jobs.appraisal_reread --minutes 40
"""

import argparse
import time
from datetime import date
from typing import Any

from psycopg.types.json import Jsonb

from aucs_workers.collectors.parse import checksum
from aucs_workers.db import connect
from aucs_workers.jobs.runlog import run

OCR_PAGES = 20  # 요항표가 뒤쪽에 있는 감정서도 있어 앞 20쪽까지
LOCK = 7421002

TARGETS_SQL = """
select case_id, path, payload from (
  select distinct on (r.case_id) r.case_id, f.path, r.payload, i.sale_date
  from raw.court_doc_raw r
  join core.appraisal_files f on f.case_id = r.case_id
  join (select case_id, min(sale_date) sale_date from core.items where sale_date >= %s group by case_id) i
    on i.case_id = r.case_id
  where r.doc_kind = 'appraisal_pdf'
  order by r.case_id, r.fetched_at desc
) t
where payload ->> 'firm' is null and not (payload ? 'ocr')
order by sale_date
"""


def reread(raw: bytes, old: dict[str, Any]) -> dict[str, Any]:
    """원본 PDF → 글자 인식으로 회사 · 앞 글 · 요항(옛 줄의 감정서 번호 · 쪽수는 그대로)."""
    from aucs_workers.extract.appraisal_pdf import (
        HEAD_CHARS,
        HEAD_PAGES,
        firm_name,
        points_from_pages,
    )
    from aucs_workers.extract.pdf_ocr import ocr_pages

    pages = [p.replace("\x00", "") for p in ocr_pages(raw, OCR_PAGES)]
    head = "\n".join(pages[:HEAD_PAGES]).strip()
    return {
        **{k: old[k] for k in ("no", "pages", "bytes") if k in old},
        "firm": firm_name(head),
        "points": points_from_pages(pages),
        "scanned": bool(old.get("scanned")),
        "head": head[:HEAD_CHARS],
        "ocr": True,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=40)
    a = ap.parse_args()
    try:
        from aucs_workers.extract.registry_ocr import tesseract_cmd

        tesseract_cmd()
    except Exception as e:  # noqa: BLE001 — 이 PC 엔 글자 인식이 없음
        print(f"글자 인식이 없는 PC — 건너뜀({str(e)[:80]})")
        return
    from aucs_workers.photos import client

    c = client()
    if c is None:
        print("SUPABASE_URL · SUPABASE_SECRET_KEY 가 비어 원본을 못 받음 — 건너뜀")
        return
    until = time.time() + a.minutes * 60
    with connect() as conn:
        if not conn.execute("select pg_try_advisory_lock(%s)", (LOCK,)).fetchone()[0]:  # type: ignore[index]
            print("다른 PC 가 읽는 중 — 건너뜀")
            return
        rows = conn.execute(TARGETS_SQL, (date.today(),)).fetchall()
        conn.commit()
        print(f"다시 읽을 감정평가서 {len(rows):,}건")
        if not rows:
            return
        with run(conn, "appraisal_reread", "감정평가서 다시 읽기(글자 인식)") as job:
            firms = 0
            for case_id, path, old in rows:
                if time.time() > until:
                    break
                r = c.get(f"/object/appraisal-pdfs/{path}")
                if r.status_code >= 300:
                    print(f"   {case_id} 원본 못 받음 {r.status_code}")
                    continue
                data = reread(r.content, old or {})
                conn.execute(
                    "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'appraisal_pdf',%s,%s) on conflict do nothing",
                    (case_id, Jsonb(data), checksum(data)),
                )
                conn.commit()
                job.count += 1
                firms += bool(data["firm"])
                print(f"   {case_id} {data['firm'] or '회사 이름 못 찾음'} · 요항 {len(data['points'])}칸")
            conn.execute(
                "update ops.job_runs set message = %s where run_id = %s",
                (f"읽음 {job.count:,} · 회사 찾음 {firms:,} · 남음 {len(rows) - job.count:,}", job.run_id),
            )
            conn.commit()


if __name__ == "__main__":
    main()
