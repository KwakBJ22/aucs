"""그림 · 글자가 깨진 감정평가서 원본을 글자 인식으로 다시 읽음(12/20 대표님 「작업해」).

12/20 진행 1,797사건 중 690건(그림 423 · 깨진 글 267)이 회사 이름 · 요항 없이 분석됐음.
우리 Storage(appraisal-pdfs)의 원본을 받아 앞쪽을 글자 인식 → 회사 이름 · 요항을 raw 'appraisal_pdf' 새 줄로 남김
(옛 줄은 그대로 — raw 는 고치지 않음). 새 줄이 들어오면 서버 분석(5분마다)이 그 물건을 다시 분석함.
1번 PC 는 매시 차례 시작 때도 와이파이면 20분씩 이어서(hourly, 12/25).
한 번 읽은 사건(ocr 표시)은 다시 읽지 않음. 법원 · KAPA 에는 묻지 않음. 글자 인식(tesseract)이 없는 PC 는 아무것도 안 함.
두 PC 가 함께 돌지 않게 DB 잠금(7421002).

    python -m aucs_workers.jobs.appraisal_reread --minutes 40
"""

import argparse
import re
import subprocess
import sys
import time
from datetime import date
from typing import Any

from psycopg.types.json import Jsonb

from aucs_workers.collectors import kapa_queue
from aucs_workers.collectors.parse import checksum
from aucs_workers.collectors.polite import pc_no
from aucs_workers.db import connect
from aucs_workers.jobs.runlog import run

# 글자 인식으로 읽은 회사 이름은 틀릴 수 있어(12/20 첫 30건: 「지감정평가법인」 · 「65감정평가사사무소」) 꼴이 바르고
# 앞 쪽에 두 번 넘게 나온 것만 씀 — 손님 화면에 회사 이름으로 나감(틀린 정보는 안 주는 것만 못함)
_OK_FIRM = re.compile(
    r"(\(주\))?[가-힣]{2,10}(감정평가법인|감정평가사사무소|감정평가사무소)(\(주\))?"
)


def sure_firm(name: str | None, head: str) -> str | None:
    """글자 인식 회사 이름 → 꼴이 바르고 앞 글에 2번 넘게 나오면 그대로, 아니면 None."""
    if not name or not _OK_FIRM.fullmatch(name):
        return None
    core = re.sub(r"\(주\)", "", name)
    return name if re.sub(r"\s+", "", head).count(core) >= 2 else None


OCR_PAGES = 20  # 요항표가 뒤쪽에 있는 감정서도 있어 앞 20쪽까지
LOCK = 7421002
HOURLY_MIN = 20  # 1번 매시 한 차례에 읽는 시간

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
        "firm": sure_firm(firm_name(head), head),
        "points": points_from_pages(pages),
        "scanned": bool(old.get("scanned")),
        "head": head[:HEAD_CHARS],
        "ocr": True,
    }


def hourly() -> None:
    """1번 매시 차례 시작 때(pc_settings.gate, 큐 올리기 다음) — 와이파이면 HOURLY_MIN 분만. 법원 요청 0번, 원본을 받으므로 핫스팟이면 안 함."""
    if pc_no() != 1 or kapa_queue.is_hotspot():
        return
    cmd = [sys.executable, "-m", "aucs_workers.jobs.appraisal_reread", "--minutes", str(HOURLY_MIN)]
    try:
        subprocess.call(cmd, timeout=(HOURLY_MIN + 5) * 60)
    except Exception as e:  # noqa: BLE001 — 못 읽어도 차례는 계속
        print(f"   [글자 인식] 못 함({type(e).__name__})", flush=True)


def recheck() -> None:
    """12/20 첫 판(회사 이름 거르기 전)에 넣은 줄 중 거르기에 안 맞는 회사 이름을 빈 값으로 새 줄에(raw 는 고치지 않음)."""
    with connect() as conn:
        rows = conn.execute(
            """select distinct on (case_id) case_id, payload from raw.court_doc_raw
               where doc_kind = 'appraisal_pdf' order by case_id, fetched_at desc"""
        ).fetchall()
        n = 0
        for case_id, p in rows:
            if not p.get("ocr") or p.get("recheck") or not p.get("firm"):
                continue
            if sure_firm(p["firm"], p.get("head") or "") == p["firm"]:
                continue
            data = {**p, "firm": None, "recheck": True}
            conn.execute(
                "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'appraisal_pdf',%s,%s) on conflict do nothing",
                (case_id, Jsonb(data), checksum(data)),
            )
            n += 1
            print(f"   {case_id} 「{p['firm']}」 → 회사 이름 뺌")
        conn.commit()
        print(f"회사 이름 뺀 줄 {n}건")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument(
        "--recheck", action="store_true", help="이미 글자 인식한 줄의 회사 이름을 다시 거름(12/20)"
    )
    a = ap.parse_args()
    if a.recheck:
        recheck()
        return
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
                try:
                    r = c.get(f"/object/appraisal-pdfs/{path}")
                    if r.status_code >= 300:
                        print(f"   {case_id} 원본 못 받음 {r.status_code}")
                        continue
                    data = reread(r.content, old or {})
                except Exception as e:  # noqa: BLE001 — 이 건만 건너뜀(매시 같은 건에서 멈추지 않게)
                    print(f"   {case_id} 못 읽음({type(e).__name__})", flush=True)
                    continue
                conn.execute(
                    "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'appraisal_pdf',%s,%s) on conflict do nothing",
                    (case_id, Jsonb(data), checksum(data)),
                )
                conn.commit()
                job.count += 1
                firms += bool(data["firm"])
                print(
                    f"   {case_id} {data['firm'] or '회사 이름 못 찾음'} · 요항 {len(data['points'])}칸"
                )
            conn.execute(
                "update ops.job_runs set message = %s where run_id = %s",
                (
                    f"읽음 {job.count:,} · 회사 찾음 {firms:,} · 남음 {len(rows) - job.count:,}",
                    job.run_id,
                ),
            )
            conn.commit()


if __name__ == "__main__":
    main()
