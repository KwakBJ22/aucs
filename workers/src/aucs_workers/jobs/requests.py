"""관리자 「다시 돌리기 요청」 처리(11/2): 작업 스케줄러가 5분마다 부름.

기다리는 요청을 오래된 것부터 하나씩 실행(run-job.ps1 과 같은 작업). 할 일이 없으면 바로 끝남.
도는 요청이 있으면(6시간 안) 새로 시작하지 않음.

    uv run python -m aucs_workers.jobs.requests
"""

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from aucs_workers.db import connect

ROOT = Path(__file__).resolve().parents[4]
RUN_JOB = ROOT / "scripts" / "run-job.ps1"
NIGHT_END = 6  # 이 시각 전에는 손님 서류 요청도 법원에 묻지 않음
KEYS = {"daily", "results", "items", "docs", "analyze", "notify", "buildings", "onbid", "trades",
        "redev", "watched", "regions"}  # fmt: skip


def command(key: str) -> list[str] | None:
    """요청 이름 → 실행할 명령. 모르는 이름은 None."""
    if key.startswith("analyze_item:"):
        return [sys.executable, "-m", "aucs_workers.jobs.analyze", "--item", key.split(":", 1)[1]]
    if key.startswith(
        "migrate:"
    ):  # 저장소의 이주 파일 하나 적용(11/25) — 「migrate:0080」, 대표님이 밖일 때
        found = sorted((ROOT / "db" / "migrations").glob(f"{key.split(':', 1)[1]}_*.sql"))
        if len(found) != 1 or not key.split(":", 1)[1].isdigit():
            return None
        return [sys.executable, str(ROOT / "tools" / "apply_sql.py"), str(found[0])]
    if key == "appraisal_recheck":  # 글자 인식 회사 이름 다시 거르기(12/20 한 번)
        return [sys.executable, "-m", "aucs_workers.jobs.appraisal_reread", "--recheck"]
    if key == "appraisal_reread" or key.startswith(
        "appraisal_reread:"
    ):  # 감정평가서 글자 인식 다시 읽기(12/20) — 「:분」
        mins = key.split(":", 1)[1] if ":" in key else "40"
        return (
            [sys.executable, "-m", "aucs_workers.jobs.appraisal_reread", "--minutes", mins]
            if mins.isdigit()
            else None
        )
    if key == "prune_analysis":  # 분석 옛 판 정리(11/30) — 그 뒤는 아침 묶음이 날마다
        return [sys.executable, "-m", "aucs_workers.jobs.prune_analysis"]
    if key == "units_resave":  # 받아 둔 대장 줄로 호 면적 다시 셈(11/25 한 번)
        return [sys.executable, "-m", "aucs_workers.collectors.units", "--resave"]
    if key == "case_events":  # 빈 문건송달에 지워진 문건 흐름 다시 쓰기(11/25 한 번)
        return [sys.executable, "-m", "aucs_workers.extract.case_docs", "events"]
    if key == "tenant_units":  # 이미 받은 현황조사서로 임차인 줄에 호를 채움(11/24 한 번)
        return [sys.executable, "-m", "aucs_workers.extract.case_docs"]
    if key == "station_fix":  # 역 좌표를 주소와 견줘 바로잡기(11/15) — 5분쯤
        return [sys.executable, "-m", "aucs_workers.collectors.station_fix"]
    if key == "station_official":  # 역 좌표를 공식 자료(레일포털)로 맞추기(11/15)
        return [sys.executable, "-m", "aucs_workers.collectors.station_official"]
    if (
        key == "probe_public"
    ):  # 새로 신청한 공공 자료 표본 한 번(11/15) — DB 에 안 넣음, logs/probe_public.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_public"]
    if key == "rone":  # 지역 평균 통계(R-ONE) 받기(11/15) — 달마다 trades 가 같이 돌림
        return [sys.executable, "-m", "aucs_workers.collectors.rone"]
    if key == "rone_dry":  # 받아만 보기(DB 에 안 넣음) — logs/rone_dry.log
        return [sys.executable, "-m", "aucs_workers.collectors.rone", "--dry"]
    if key == "redev_gg":  # 경기 정비사업(경기데이터드림) 받기(11/16) — 분기마다 redev 가 같이 돌림
        return [sys.executable, "-m", "aucs_workers.collectors.redev_gg"]
    if (
        key == "redev_seoul"
    ):  # 서울 도시정비사업 통계(단계 날짜 · 세대수) 받기(11/15) — 분기마다 redev 가 같이 돌림
        return [sys.executable, "-m", "aucs_workers.collectors.redev_seoul"]
    if key == "probe_more":  # R-ONE 자료 꼴 · 건축물대장 전유부 표본(11/15) — logs/probe_more.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_public", "--more"]
    if key == "complexes":  # 공동주택 단지 식별정보 받기(11/16) — 분기마다 redev 가 같이 돌림
        return [sys.executable, "-m", "aucs_workers.collectors.complexes"]
    if key == "trades_land":  # 토지 매매 실거래 처음 2년치(11/16) — 그 뒤는 매월 trades 가 같이
        return [
            sys.executable,
            "-m",
            "aucs_workers.collectors.trades",
            "--types",
            "land_sale",
            "--months",
            "24",
            "--skip-done",
        ]
    if (
        key == "tenants_resave"
    ):  # 여러 물건 사건 임차인 줄을 받아 둔 현황조사서로 다시 씀(11/27 목록 → 물건 번호)
        return [sys.executable, "-m", "aucs_workers.extract.case_docs", "resave"]
    if key == "kapt_probe":  # K-apt 기본 · 상세 20건만(빈 답 원문 logs/kapt_raw.txt)
        return [sys.executable, "-m", "aucs_workers.collectors.kapt", "--cap", "20"]
    if key == "kapt":  # K-apt 단지 정보(11/30) — 그 뒤는 매시 묶음이 하루 한 번
        return [sys.executable, "-m", "aucs_workers.collectors.kapt"]
    if key == "schools":  # 학교 위치 받기(11/30) — 그 뒤는 매시 묶음이 90일마다
        return [sys.executable, "-m", "aucs_workers.collectors.schools"]
    if key == "schools_probe":  # 학교 위치 첫 쪽만 보기(DB 안 바꿈) — logs/schools.log
        return [sys.executable, "-m", "aucs_workers.collectors.schools", "--probe"]
    if (
        key == "official_years"
    ):  # 지난 5년 공시가격 한 번에 채우기(11/30) — 그 뒤는 매시 묶음이 하루 20분씩
        return [
            sys.executable,
            "-m",
            "aucs_workers.collectors.official_prices",
            "--years",
            "--minutes",
            "120",
        ]
    if key == "data_check":  # 자료 점검 한 번(11/27 — 아침 묶음 말고 규칙을 고친 뒤 바로)
        return [sys.executable, "-m", "aucs_workers.jobs.data_check"]
    if key == "spec_reparse":  # 받아 둔 명세서 원본을 다시 읽기(11/27 — 법원에 안 물음)
        return [sys.executable, "-m", "aucs_workers.collectors.court_spec", "--reparse"]
    if key.startswith(
        "spec_reparse_case:"
    ):  # 받아 둔 명세서 사건 하나만 다시 읽기(12/20 — 법원에 안 물음)
        return [
            sys.executable,
            "-m",
            "aucs_workers.collectors.court_spec",
            "--reparse",
            "--only",
            key.split(":", 1)[1],
        ]
    if (
        key == "spec_reparse_empty"
    ):  # 명세서 임차인 0명인 물건만 다시 읽기(12/20 — 못 읽던 양식 고침 뒤)
        return [sys.executable, "-m", "aucs_workers.collectors.court_spec", "--reparse", "--empty"]
    if key.startswith(
        "spec_case:"
    ):  # 명세서 원본 한 물건(11/26) — 「spec_case:B000211:2025타경51836:1」
        return [
            sys.executable,
            "-m",
            "aucs_workers.collectors.court_spec",
            "--case",
            *key.split(":")[1:4],
        ]
    if key.startswith(
        "collect_report:"
    ):  # 수집 보고 다시 쓰기(11/29) — 「collect_report:night:2026-11-29」
        _, kind, day = key.split(":")
        return [sys.executable, "-m", "aucs_workers.jobs.collect_report", f"--{kind}", "--day", day]
    if key == "ntfy_test":  # 휴대폰 알림 시험 한 통(11/29) — 결과 logs/ntfy.log
        return [sys.executable, "-m", "aucs_workers.collectors.kapa_pdf", "--ntfy-test"]
    if key.startswith(
        "probe_kapa:"
    ):  # 감정평가서 한 사건 시험(11/29 「없음」 알림 꼴) — logs/kapa_probe.txt
        return [
            sys.executable,
            "-m",
            "aucs_workers.collectors.kapa_pdf",
            "--probe",
            "--case",
            *key.split(":")[1:3],
        ]
    if (
        key == "probe_spec"
    ):  # 매각물건명세서 원본 한 건 보기(11/26 지시 1126a) — DB 에 안 넣음, logs/probe_spec.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_spec",
                "B000211", "2025타경51836", "1", "B000210", "2026타경100740", "1", "B000212", "2026타경10", "1"]  # fmt: skip
    if (
        key == "probe_detail"
    ):  # 물건상세가 왜 비어 오나(12/14 — 12/8 부터 새 사건 물건상세 96% → 14%) — DB 에 안 넣음, logs/probe_detail.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_detail",
                "B000250", "2025타경1813", "B000250", "2025타경1885", "B250826", "2024타경70803"]  # fmt: skip
    if (
        key == "probe_schedule"
    ):  # 끝난 사건 기일내역에 낙찰가가 나오나(11/27) — 3번만 부름, DB 에 안 넣음, logs/probe_schedule.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_schedule",
                "B000240", "2020타경11553", "B000240", "2020타경12181", "B000212", "2023타경6427"]  # fmt: skip
    if (
        key == "probe_land"
    ):  # 군포시 토지 매매가 늘 0줄인 까닭 표본(11/18) — 4번만 부름, DB 에 안 넣음
        return [sys.executable, "-m", "aucs_workers.collectors.probe_land"]
    if key == "court_nationwide":  # 전국 매각결과 · 물건 목록 보관(11/18) — 아침 묶음 끝에도 돎
        return [sys.executable, "-m", "aucs_workers.collectors.court_nationwide"]
    if (
        key == "court_notices"
    ):  # 예정물건(배당요구종기공고) 한 번(11/27) — 낮에 court_hourly 가 하루 한 번
        return [sys.executable, "-m", "aucs_workers.collectors.court_notices"]
    if key == "stores":  # 상가 물건 주변 가게(상권정보) 받기(11/16) — 아침 묶음이 같이 돌림
        return [sys.executable, "-m", "aucs_workers.collectors.stores"]
    if key == "units":  # 건축물대장 전유공용면적(호) 받기(11/16) — 아침 묶음이 같이 돌림
        return [sys.executable, "-m", "aucs_workers.collectors.units"]
    if (
        key == "probe_units"
    ):  # 건축물대장 전유공용면적을 호로 좁혀 받기 표본(11/15) — logs/probe_units.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_public", "--units"]
    if (
        key == "probe_redev"
    ):  # 정비사업 공식 자료(서울 · 경기) 표본 한 번(11/15) — logs/probe_redev.log
        return [sys.executable, "-m", "aucs_workers.collectors.probe_public", "--redev"]
    if key in KEYS:
        return [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(RUN_JOB),
            key,
        ]
    return None


def queue_docs() -> None:
    """손님이 연 물건의 서류 요청(case_docs:, 11/4)을 한 번에 받고, 바뀐 물건만 다시 분석. 실패해도 관리자 요청은 계속.

    11/11 대표님: 밤(00~06시)에는 법원에 묻지 않음 — 요청은 줄에 남아 있다가 06시 뒤 첫 차례에 받음."""
    if datetime.now().hour < NIGHT_END:
        return
    with connect() as c:
        if c.execute(  # 앞 차례가 아직 받는 중이면 겹쳐 띄우지 않음(법원에 한 번에 한 창만)
            "select 1 from ops.job_requests where status = 'running' and job_key like 'case_docs:%%'"
            " and started_at > now() - interval '30 minutes'"
        ).fetchone():
            return
        n = c.execute(
            "select count(*) from ops.job_requests where status = 'waiting' and job_key like 'case_docs:%%'"
        ).fetchone()
    if not n or not n[0]:
        return
    print(f"── 손님이 연 물건 서류 {n[0]}건", flush=True)
    if (
        subprocess.call(
            [sys.executable, "-m", "aucs_workers.collectors.court_docs", "--queue"], cwd=ROOT
        )
        == 0
    ):
        subprocess.call([sys.executable, "-m", "aucs_workers.jobs.analyze", "--stale"], cwd=ROOT)


NO_COURT_KEYS = (
    r"^(appraisal_reread|appraisal_recheck|spec_reparse)"  # 법원에 안 묻는 요청(「끔」 PC 도 받음)
)


def main() -> None:
    try:  # Vercel 이 남긴 그림 등기부부터(11/3) — 실패해도 요청 처리는 계속
        from aucs_workers.jobs import registry_ocr

        registry_ocr.main()
    except Exception as e:  # noqa: BLE001
        print(f"등기부 글자 인식 실패: {e}", flush=True)
    try:  # 손님이 올린 그림 감정평가서(11/14) — 사건번호가 맞으면 바로 넣음
        from aucs_workers.jobs import appraisal_ocr

        appraisal_ocr.main()
    except Exception as e:  # noqa: BLE001
        print(f"감정평가서 글자 인식 실패: {e}", flush=True)
    try:  # 대표님이 받아 둔 감정평가서 폴더(11/14) — 새 PDF 가 있으면 넣고 「넣음」·「못 넣음」으로 옮김
        from aucs_workers.collectors import appraisal_folder

        if got := appraisal_folder.inbox():
            print(f"── 감정평가서 받은 폴더: {got}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"감정평가서 받은 폴더 실패: {e}", flush=True)
    try:  # 등기부등본 받은 폴더(11/24 대표님) — 다운로드 폴더의 등기부도 옮겨 와 주소로 물건을 찾아 넣음
        from aucs_workers.collectors import registry_folder

        if got := registry_folder.inbox():
            print(f"── 등기부등본 받은 폴더: {got}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"등기부등본 받은 폴더 실패: {e}", flush=True)
    queue_docs()
    try:  # 빨간 불 휴대폰 알림 · 관리자가 쓴 알림 보내기(11/12) — 실패해도 요청 처리는 계속
        from aucs_workers import ops_watch

        print(ops_watch.run_once(), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"운영 알림 실패: {e}", flush=True)
    # 12/20: 관리자 요청(아침 묶음 · 매각결과 등)은 main PC 만 받음 — 2 · 3번(docs)의 5분 차례가 먼저 가져가
    #   그 PC 의 설정(docs)으로 건너뛰고 「끝」으로 적어, 오늘 아침 묶음 다시 돌리기(요청 215)가 실제로는 안 돌았음
    from aucs_workers import pc_settings

    pc_settings.apply()
    # 12/20 20:05: 「끔」 PC(1번 — 집에서는 2번과 같은 주소라 법원 수집 끔, 16:01 대표님)도 법원에 안 묻는 요청은 받음
    #   (오늘 밤 감정평가서 글자 인식 「켜 놓을게」 — 끔이라 요청이 안 집혔음). 법원에 묻는 요청은 그대로 main 만
    off = os.environ.get("AUCS_OFF") == "1"
    if not off and (os.environ.get("AUCS_ROLE") or "main").strip().lower() != "main":
        return
    with connect() as c:
        busy = c.execute(
            "select 1 from ops.job_requests where status = 'running' and started_at > now() - interval '6 hours'"
        ).fetchone()
        if busy:
            return
        c.execute(
            """update ops.job_requests set status = 'failed', finished_at = now(), message = '6시간 넘게 안 끝남'
               where status = 'running'"""
        )
        row = c.execute(
            """update ops.job_requests set status = 'running', started_at = now()
               where req_id = (select req_id from ops.job_requests where status = 'waiting'
                               and job_key not like 'case_docs:%%'
                               and (not %(off)s or job_key ~ %(local)s)
                               order by requested_at limit 1 for update skip locked)
               returning req_id, job_key""",
            {"off": off, "local": NO_COURT_KEYS},
        ).fetchone()
        c.commit()
    if not row:
        return
    req_id, key = row
    cmd = command(key)
    if cmd is None:
        code, msg = 1, "모르는 작업"
    else:
        print(f"── 요청 {req_id}: {key}", flush=True)
        code = subprocess.call(cmd, cwd=ROOT)
        msg = "끝" if code == 0 else f"끝 코드 {code} · logs 확인"
    with connect() as c:
        c.execute(
            "update ops.job_requests set status = %s, finished_at = now(), message = %s where req_id = %s",
            ("done" if code == 0 else "failed", msg, req_id),
        )
        c.commit()


if __name__ == "__main__":
    main()
