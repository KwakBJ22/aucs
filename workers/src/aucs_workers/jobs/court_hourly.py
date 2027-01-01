"""법원 수집 매시(11/4 저녁 대표님 — 하루 종일 나눠 계속 받기, PC 는 웬만하면 켜 둠).

작업 스케줄러가 매시 10분에 부르고, PC 가 꺼져 있다 켜지면 바로 한 번 돕니다(StartWhenAvailable).
법원 서비스 시간(06~24시)에만 돌고, 시간마다 몫(하루 한도 ÷ 18, polite.py)을 다 쓰면 그 단계는 멈추고 다음 시간에 이어 받습니다.
받는 순서(손님 눈에 먼저 띄는 것부터): 관심 물건 → 입찰 7일 안 빈 서류(11/24) → 새 사건 물건상세(11/18) → 홈에 뜰 물건 사진(물건상세만, 11/7)
→ 다음 회차 미리 → 물건상세 첫 바퀴 → 서류 보관 → 분석.
앞 차례가 아직 돌고 있으면(70분 안) 겹쳐 띄우지 않습니다.

    uv run python -m aucs_workers.jobs.court_hourly
"""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aucs_workers.collectors.polite import EXTRA_DAY_MAX, SITE_DAY_MAX, Polite, hour_share, pace

LOCK = Path(__file__).resolve().parents[4] / "logs" / "court_hourly.lock"
SERVICE = range(6, 24)  # 법원 06:00~24:00 (00~01시도 열리지만 하루 몫을 나누는 18시간에 맞춤)
# (이름, 명령, 시간 몫 가운데 이 단계 몫 %) — 11/5: 앞 단계가 몫을 다 써서 서류 보관·다음 회차가 한 번도 못 돌았음
STEPS = [
    ("관심 물건 서류", ["aucs_workers.collectors.court_docs", "--watched"], None),
    # 11/24 대표님(2024타경57221): 입찰 7일 안인데 물건상세 · 문건송달 · 현황조사가 빈 사건 742건 → 관심 물건 바로 다음에 25%.
    #   새 사건 40 → 30, 사진 20 → 15, 첫 바퀴 15 → 10, 서류 보관 15 → 10. 받을 것이 없으면 그 몫은 서류 보관으로
    ("입찰 임박 서류", ["aucs_workers.collectors.court_docs", "--soon"], 25),
    # 11/18: 새 사건이 첫 바퀴(입찰 가까운 순)에서 밀려 며칠씩 사진·명세서가 비었음 → 맨 앞에 40%.
    #   사진 30 → 20, 다음 회차 15 → 10, 첫 바퀴 35 → 15, 서류 보관 20 → 15. 새 사건이 없으면 그 몫은 첫 바퀴로
    # 11/24 밤 대표님: 서류 보관(현황조사서)이 하루 489번뿐 → 입찰 7일 안 84% · 8~14일 19% 로 떨어짐. 새 사건 30 → 25, 보관 10 → 15
    (
        "서류 보관",
        ["aucs_workers.collectors.court_docs", "--archive"],
        15,
    ),  # main 은 --gaps 로 바꿔 돎(12/30 입찰 임박 바로 다음)
    ("새 사건 물건상세", ["aucs_workers.collectors.court_docs", "--new"], 25),
    # 11/7: 홈은 사진 있는 물건만 띄움 → 홈에 뜰 물건 사진을 가장 크게(물건상세 한 번이라 같은 몫으로 5배쯤)
    # 11/7 오전: 물건상세 첫 바퀴(모든 진행 물건, 약 9,700번 · 일주일 남짓) — 서류 보관 35 → 20, 사진 35 → 30, 다음 회차 20 → 15
    ("홈에 뜰 물건 사진", ["aucs_workers.collectors.court_docs", "--picks"], 15),
    ("다음 회차 미리 받기", ["aucs_workers.collectors.court_docs", "--next"], 10),
    ("물건상세 첫 바퀴", ["aucs_workers.collectors.court_docs", "--details"], 10),
    # 11/7 대표님: 당분간 이 노트북에서 감정평가서 원본(KAPA)을 받지 않음 — KAPA 가 자동 조회로 막음. 몫 10% 는 첫 바퀴로
    #   (11/29 다시 받음 — 이 차례표가 아니라 main 이 뒤에서 kapa_pdf --hourly 를 띄움)
    ("분석(새 서류)", ["aucs_workers.jobs.analyze", "--stale"], None),
]


def _cap() -> int:
    """오늘 법원 하루 한도(저절로 바뀐 값)."""
    try:
        return int(Polite(site="court", jitter=False)._load()[1]["cap"])
    except Exception:  # noqa: BLE001 — 막힘 표시 중이면 시작 한도로
        return SITE_DAY_MAX["court"]


def _new_left() -> bool:
    """새 사건 물건상세로 받을 사건이 남았나(11/18)."""
    try:
        from datetime import date

        from aucs_workers.collectors.court_docs import new_targets
        from aucs_workers.db import connect

        with connect() as conn:
            return bool(new_targets(conn, date.today()))
    except Exception:  # noqa: BLE001 — 모르면 몫을 옮기지 않음
        return True


def _soon_left() -> bool:
    """입찰 임박 서류로 받을 사건이 남았나(11/24)."""
    try:
        from datetime import date

        from aucs_workers.collectors.court_docs import soon_targets
        from aucs_workers.db import connect

        with connect() as conn:
            return bool(soon_targets(conn, date.today()))
    except Exception:  # noqa: BLE001 — 모르면 몫을 옮기지 않음
        return True


def _details_left() -> bool:
    """물건상세 첫 바퀴로 받을 사건이 아직 남았나."""
    try:
        from datetime import date

        from aucs_workers.collectors.court_docs import details_targets
        from aucs_workers.db import connect

        with connect() as conn:
            return bool(details_targets(conn, date.today()))
    except Exception:  # noqa: BLE001 — 모르면 지금처럼(몫을 옮기지 않음)
        return True


# 11/18~11/24 저녁 목록 시험(20 · 21 · 22 · 23시): 네 번 모두 그 시각 새 사건 0건, 다음 날 06시에 145~288건
#   → 법원은 닫혀 있는 00~06시 사이에 올림. 저녁 「새 물건 채우기」는 만들지 않고 시험 코드는 걷어 냄(11/25 대표님)


def alive(pid: int) -> bool:
    """그 프로세스가 아직 살아 있나. 윈도우에서 os.kill(pid, 0)은 프로세스를 끝내 버리므로 쓰지 않음."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        ok = bool(k32.GetExitCodeProcess(h, ctypes.byref(code)))
        return ok and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def busy() -> bool:
    """앞 차례가 70분 안에 시작해 아직 안 끝났으면 True.

    11/22: 09:10 차례가 09:28 에 끊겼는데 잠금 파일이 남아 10:10 차례가 건너뜀 →
    잠금에 적힌 프로세스가 이미 없으면 기다리지 않고 바로 돎."""
    if not LOCK.exists() or time.time() - LOCK.stat().st_mtime >= 70 * 60:
        return False
    try:
        pid = int(LOCK.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True  # 읽는 찰나 · 이상한 내용이면 예전처럼 기다림
    if alive(pid):
        return True
    print(f"앞 차례(프로세스 {pid})가 이미 끝나 있음 — 잠금을 지우고 돎", flush=True)
    return False


# 11/23 대표님: 전국 보관을 아침 묶음에서 빼 오후로 — 14시 뒤 첫 매시 차례가 하루 한 번, 그 시간은 다른 단계를 쉼(천천히 약 70분)
NATIONWIDE_FROM = 14
NATIONWIDE_DONE = LOCK.parent / "court_nationwide.done"


# 11/26 밤 대표님: 전국 보관을 멈춤 — 법원에 막힌 세 번(11/23 · 11/26 2번 PC 14:10 · 1번 PC 19:34)이 모두 전국 보관 중이었음.
#   다시 할 때는 하루 몇십 쪽씩 아주 천천히 따로 시험한 뒤 켬.
NATIONWIDE_ON = False
# 11/29 대표님: 2번 PC 만 매시 조금씩(court_nationwide --slice). 사흘 무사하면 1번 PC 에도 붙일지 봄
NATIONWIDE_SLICE_ON = True
NATIONWIDE_SLICE_MIN = 5  # 12/5 대표님: 15분 · 90쪽으로 늘린 다음 날 2번 PC 가 법원에 막힘 → 다시 5분 · 30쪽(순서는 지난 명세서 앞 그대로)
# 11/27 대표님: 2번 PC 명세서 원본 몫 25분 → 50분(지난 60일 밀린 것까지 빨리) — 남는 시간은 서류 보관
SPEC_MINUTES = 30  # 12/30: 급한 명세서는 차례마다 이만큼까지(55분을 써 다음 차례가 건너뜀) — 남은 것은 다음 차례 맨 먼저


REPORT_DONE = LOCK.parent / "collect_report.done"  # 「날짜 kind」 줄 — 하루에 아침 · 밤 한 번씩


def report_due(started: datetime | None = None) -> None:
    """06시 이후 첫 차례에 아침 보고, 23시 차례에 밤 보고(jobs/collect_report.py) — 못 써도 수집은 그대로."""
    if os.environ.get("PYTEST_CURRENT_TEST"):  # 시험 중에는 보고 표시를 남기지 않음
        return
    # 11/29: 23시 차례가 자정을 넘겨 끝나 「다음 날 아침 보고」를 일찍 써 버림 → 차례가 시작한 때로 정함
    now = datetime.now()
    at = started or now
    kind = "night" if at.hour >= 23 else "morning"
    stamp = f"{at.date().isoformat()} {kind}"
    try:
        done = REPORT_DONE.read_text(encoding="utf-8").split("\n")
    except OSError:
        done = []
    if stamp in done:
        return
    print(f"── 수집 보고({'밤' if kind == 'night' else '아침'})", flush=True)
    cmd = [
        sys.executable,
        "-m",
        "aucs_workers.jobs.collect_report",
        f"--{kind}",
        "--day",
        at.date().isoformat(),
    ]
    if _call(cmd, dict(os.environ), now + timedelta(minutes=5)) == 0:
        REPORT_DONE.write_text("\n".join([*done[-6:], stamp]), encoding="utf-8")


def nationwide_due(now: datetime) -> bool:
    if not NATIONWIDE_ON or now.hour < NATIONWIDE_FROM:
        return False
    try:
        return NATIONWIDE_DONE.read_text(encoding="utf-8").strip() != now.date().isoformat()
    except OSError:
        return True


# 11/25 대표님: 공시가격(브이월드)이 아침마다 응답이 늦어 사흘 연속 실패 → 아침 묶음에서 빼 15시 뒤 첫 매시 차례 끝에 하루 한 번.
#   법원에 묻지 않으므로 법원 몫과 상관없음.
OFFICIAL_FROM = 15
OFFICIAL_DONE = LOCK.parent / "official_prices.done"


def official_due(now: datetime) -> bool:
    if now.hour < OFFICIAL_FROM:
        return False
    try:
        return OFFICIAL_DONE.read_text(encoding="utf-8").strip() != now.date().isoformat()
    except OSError:
        return True


# 11/27 대표님: 예정물건(배당요구종기공고) — 법원 16곳 약 170번, 1번 PC 가 11시 뒤 첫 매시 차례 끝에 하루 한 번.
NOTICES_FROM = 11
NOTICES_DONE = LOCK.parent / "court_notices.done"


def notices_due(now: datetime) -> bool:
    if now.hour < NOTICES_FROM:
        return False
    try:
        return NOTICES_DONE.read_text(encoding="utf-8").strip() != now.date().isoformat()
    except OSError:
        return True


# 11/26 대표님: PC 두 대(다른 인터넷)로 나눠 받기 — .env 의 AUCS_ROLE 로 맡을 일을 나눔. 하루 법원 한도는 PC 마다 따로(logs/court_budget.json).
#   main(1번 PC): 아침 묶음 · 매시(관심 · 입찰 임박 · 새 사건 · 사진 · 다음 회차 · 첫 바퀴 · 분석) · 공시가격 · 관리자 요청
#   docs(2번 PC): 매시 서류 보관(현황조사서 · 문건송달)만 몫 전부로 + 14시 뒤 전국 보관. 분석은 1번 PC 가 다음 차례에
#   kapa(3번 PC, 12/15): 감정평가서 원본만 — 2번 PC 와 사건을 반씩. 1번 PC 는 감정평가서를 받지 않음(12/15 대표님)
#   11/26 저녁 대표님: 2번 PC 가 꺼져도 1번 PC 는 대신하지 않음(각자 따로) — 19:34 1번 PC 가 대신 돌다 막혔음.
#   서류 보관 · 전국 보관은 2번 PC 몫: 꺼져 있는 동안은 쉬고, 켜지면 멈춘 곳부터. docs_pc 기록은 살아 있는지 보는 용도로만.
DOCS_ALIVE_MIN = 90


def role() -> str:
    import aucs_workers.db  # noqa: F401 — .env 를 읽음

    return (os.environ.get("AUCS_ROLE") or "main").strip().lower()


def docs_pc_alive() -> bool:
    try:
        from aucs_workers.db import connect

        with connect() as conn:
            return bool(conn.execute(
                "select 1 from ops.job_runs where job_id = 'docs_pc' and started_at > now() - %s * interval '1 minute' limit 1",
                (DOCS_ALIVE_MIN,),
            ).fetchone())  # fmt: skip
    except Exception:  # noqa: BLE001 — 모르면 1번 PC 가 대신 함(빠지는 것보다 겹치는 편이 나음)
        return False


def heartbeat(job_id: str = "docs_pc", name: str = "2번 PC(서류 보관) 살아 있음") -> None:
    try:
        from aucs_workers.db import connect

        # 11/29 대표님: 2번 PC 장부는 그 PC 안에만 있어 안 보였음 → 살아 있음 기록에 오늘 법원 요청 수(이 시간 시작까지)를 적음
        # 장부 파일을 바로 읽음 — Polite() 는 막혀 쉬는 중이면 예외라 막힌 날 값이 비었음
        from aucs_workers.jobs.collect_report import ledger, peak_note
        from aucs_workers.jobs.runlog import run

        b = ledger(datetime.now().date())
        with connect() as conn, run(conn, job_id, name) as job:
            job.count = int((b or {}).get("count") or 0)
            job.message = peak_note(b or {"hours": {}})
    except Exception as e:  # noqa: BLE001
        print(f"   살아 있음 기록 못 함({type(e).__name__})", flush=True)


def run_nationwide() -> None:
    print("── 전국 매각결과 · 물건 목록 보관(하루 한 번, 다른 단계 쉼)", flush=True)
    NATIONWIDE_DONE.write_text(datetime.now().date().isoformat(), encoding="utf-8")
    code = subprocess.call([sys.executable, "-m", "aucs_workers.collectors.court_nationwide"])
    if code != 0:
        print(f"   전국 보관 멈춤({code}) — 내일 다시", flush=True)


# 11/29 대표님: 감정평가서 원본(KAPA)을 두 PC 가 나눠 받음 — 사람 속도라 다른 단계와 나란히 뒤에서, 다음 차례(매시 10분) 5분 전까지
PC1_HOUR_SHARE = 450


def start_kapa() -> tuple[subprocess.Popen[bytes] | None, datetime]:
    end = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1, minutes=5)
    # 12/6 대표님 「1번도 계속 KAPA 접속 시험하는 것 같은데 그만」: 오늘 막혀 멈춘 날 · 한도(3일 합계 포함, 12/13)를 다 쓴 날 ·
    #   쉬는 중에는 매시 감정평가서 창을 아예 띄우지 않음(창이 떴다 「쉼」만 찍고 닫혀 시험하는 것처럼 보였음). 아침 첫 차례 한 번만 시험
    # 12/16 대표님: 2번 PC 는 대표님이 곁에 없어 캡차를 못 풂 — 감정평가서 받지 않음(1번 · 3번이 나눔).
    #   12/16 20:30 대표님 「지금만 받아 — 내일은 안 돼」 → AUCS_KAPA_ON=날짜(예 2026-12-16)면 그날만 받음
    if (
        role() == "docs"
        and (os.environ.get("AUCS_KAPA_ON") or "").strip() != datetime.now().date().isoformat()
    ):
        print("── 감정평가서: 2번 PC 는 받지 않음(1번 · 3번 몫)", flush=True)
        return None, end
    if kapa_resting():
        print("── 감정평가서: 오늘 쉼(막힘 · 한도 · 쉬는 시간) — 창 띄우지 않음", flush=True)
        return None, end
    from aucs_workers.collectors.kapa_pdf import KAPA_START, court_block_why

    if (
        why := court_block_why()
    ):  # 12/20: 법원이 그날 막은 PC 는 인터넷을 바꿔도 그날 감정평가서를 받지 않음
        print(f"── 감정평가서: {why} — 창 띄우지 않음", flush=True)
        return None, end
    if (datetime.now().hour, datetime.now().minute) < (
        KAPA_START[0],
        0,
    ):  # 12/11 대표님: 감정평가서는 7:10부터 — 6시 차례는 창을 띄우지 않음(7시 차례와 같이 시작)
        print(
            f"── 감정평가서: {KAPA_START[0]:02d}:{KAPA_START[1]:02d}부터 — 이번 차례는 띄우지 않음(AUCS_KAPA_START)",
            flush=True,
        )
        return None, end
    from aucs_workers.collectors.kapa_pdf import KAPA_END

    if (
        KAPA_END is not None
    ):  # 12/16 대표님 「밤에는 3번 감평서 받지 마」 — 끝 시각 뒤엔 창을 띄우지 않고, 떠 있는 창도 그때 닫힘
        stop = datetime.now().replace(hour=KAPA_END[0], minute=KAPA_END[1], second=0, microsecond=0)
        if datetime.now() >= stop:
            print(
                f"── 감정평가서: {KAPA_END[0]:02d}:{KAPA_END[1]:02d} 뒤라 쉼(AUCS_KAPA_END)",
                flush=True,
            )
            return None, end
    # 12/19 대표님 「캡차 풀었더니 창이 닫히고 새로 떴다」 · 1번에 창 두 개가 같은 사건을 겹쳐 받음 →
    #   한 PC 에 창 하나, 매시 닫지 않고 끝 시각(없으면 23:59)까지 한 창으로 계속. 떠 있으면 새로 띄우지 않음
    from aucs_workers.collectors.kapa_pdf import window_alive

    if window_alive():
        print("── 감정평가서: 창이 이미 받는 중 — 새로 띄우지 않음", flush=True)
        return None, end
    hh, mm = KAPA_END if KAPA_END is not None else (23, 59)
    end = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
    print("── 감정평가서 원본(뒤에서, KAPA)", flush=True)
    # 12/1 대표님 「파워쉘도 띄워줘 — 받는 것 좀 보게」: 윈도에서는 감정평가서를 따로 보이는 명령 창에서 돌림(끝나면 창도 닫힘)
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "aucs_workers.collectors.kapa_pdf",
            "--assist",
        ],  # 11/29 22:20 대표님: 5건쯤 캡차 — 처음부터 창을 화면 안에 띄우고 풀 때까지 기다림(10분)
        env=dict(os.environ, AUCS_DEADLINE=str(end.timestamp()), PYTHONIOENCODING="utf-8"),
        creationflags=flags,
    )
    return proc, end


RECHECK_SEC = 600  # 12/21: 돌고 있는 차례가 PC 설정을 다시 읽는 간격(최소 10분에 한 번)
_WATCH: dict[str, Any] = {
    "at": 0.0,
    "on": None,
}  # on: 차례를 시작할 때(또는 지난번 읽을 때)의 감정평가서 켬 여부


def kapa_watch(
    state: dict[str, Any] | None = None,
    now: float | None = None,
    load: Callable[[], dict[str, Any] | None] | None = None,
    start: Callable[[], Any] | None = None,
) -> bool:
    """12/21 대표님(07:18 켰는데 돌던 차례가 몰랐음): 단계 사이에 자기 줄을 다시 읽어 감정평가서가 꺼짐 → 켜짐이 되면
    창을 띄움. 띄우는 길은 start_kapa 하나뿐이라 PC 마다 창 하나(window_alive) · 시각 창 · 막힌 날 검사를 그대로 거침.
    켜짐 → 꺼짐은 새로 띄우지 않기만 함. 이번에 띄웠으면 True."""
    st = _WATCH if state is None else state
    t = time.time() if now is None else now
    if t - st["at"] < RECHECK_SEC:
        return False
    st["at"] = t
    from aucs_workers import pc_settings

    s = (load or pc_settings.load)()
    if not s:
        return False
    was, st["on"] = st["on"], bool(s.get("kapa_on"))
    if was is not False or not st["on"]:
        return False
    pc_settings.to_env(s)
    from aucs_workers.collectors import kapa_pdf

    kapa_pdf.KAPA_START, kapa_pdf.KAPA_END = (
        kapa_pdf._kapa_start(),
        kapa_pdf._kapa_end(),
    )  # 시각도 새 설정으로
    print("── 감정평가서가 켜짐으로 바뀜(PC 설정) — 이번 차례 중에 창을 띄움", flush=True)
    (start or start_kapa)()
    return True


KAPA_DAY_WINDOW = True  # 12/19: 감정평가서 창 하나가 끝 시각까지(매시 닫았다 다시 띄우지 않음)


def finish_kapa(proc: subprocess.Popen[bytes] | None, end: datetime) -> None:
    """12/19: 감정평가서 창은 끝 시각까지 따로 돌므로 매시 차례는 기다리지 않음(겹침은 창 잠금 kapa_assist.lock 이 막음).
    예전: 끝날 때까지(늦어도 다음 차례 5분 전 + 3분) 기다리고 넘으면 닫았음."""
    if proc is None or KAPA_DAY_WINDOW:
        return
    try:
        proc.wait(timeout=max(60.0, end.timestamp() - time.time() + 180))
    except subprocess.TimeoutExpired:
        proc.kill()
        print("   감정평가서 원본 시간이 넘어 멈춤", flush=True)
        # 12/14: 닫힌 창의 「받는 중」 표시가 남아 다음 차례가 30분 동안 쉬었음 → 이 창의 표시면 지움
        lock = LOCK.parent / "kapa_assist.lock"
        try:
            if lock.exists() and lock.read_text(encoding="utf-8").strip() == str(proc.pid):
                lock.unlink()
        except OSError:
            pass


# 11/29 대표님: 지난 60일 명세서는 미룸(그 시간에 감정평가서) — 다시 받으려면 True
# 11/29 19:14 대표님 「pc2도 꽉차게」: 감정평가서는 뒤에서 따로 도므로 다시 켬 — 급한 것을 다 받고 남는 시간에,
#   지난 것은 1번 PC 와 사건을 나눠(court_spec 파티션 0 · 1)
SPEC_OLD_ON = True
# 11/29 저녁: 1번 PC 가 시간 몫을 다 못 쓰던 것(하루 1,800 / 6,400) → 남는 몫으로 지난 60일 명세서(오래된 것부터)
PC1_SPEC_OLD_ON = True
# 12/1 대표님 「2번 PC 휴대폰 데이터 며칠 못 써」: 2번 PC(휴대폰 핫스팟)는 감정평가서만 — 명세서 원본 · 전국 보관 조금씩 ·
#   서류 보관은 하지 않고, 명세서 원본(급한 것 → 지난 것, 두 몫 다)은 1번 PC(집 인터넷)가 남는 몫으로. 되돌리려면 False
DOCS_PC_KAPA_ONLY = (
    False  # 12/4 대표님 「데이터 늘어도 상관없으니 2번도 동시에」 — 감정평가서와 다른 서류를 함께
)
# 12/4: 지난 60일 명세서 — 1번 PC 는 자기 몫(파티션 0)만, 2번 PC 몫(1)은 2번 PC 가 감정평가서 쉬는 동안(겹쳐 받지 않게)
PC1_SPEC_ALL = False


def _call(cmd: list[str], env: dict[str, str], until: datetime) -> int:
    """11/29: 하위 작업이 멈춰도(17:44 명세서 받기가 답 없는 요청에 걸림) 정한 때 + 3분에 끊음 — 다음 차례가 막히지 않게."""
    left = max(60.0, (until - datetime.now()).total_seconds() + 180)
    try:
        return subprocess.call(cmd, env=env, timeout=left)
    except subprocess.TimeoutExpired:
        print(f"   {cmd[2].rsplit('.', 1)[-1]} 시간 넘김 — 끊고 다음 차례에 이어서", flush=True)
        return 124


def kapa_resting() -> bool:
    """이 PC 감정평가서가 지금 쉬는 중인지(3시간 받고 쉼 · 막힘 뒤 쉼 · 오늘 멈춤 · 하루 한도 다 씀)."""
    logs = LOCK.parent
    try:
        b = json.loads((logs / "kapa_budget.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        b = {}
    now = time.time()
    if max(float(b.get("rest_until") or 0), float(b.get("break_until") or 0)) > now:
        return True
    # 12/13: 3시간 받고 쉬기는 없앰(하루 고르게 받음 — kapa_pdf.SPREAD_END_HOUR)
    blocked = logs / "kapa_blocked.txt"
    if (
        blocked.exists()
        and datetime.fromtimestamp(blocked.stat().st_mtime).date() == datetime.now().date()
    ):
        return True
    if b.get("date") != datetime.now().date().isoformat():
        return False
    return bool(b.get("rest_reason")) or int(b.get("count") or 0) >= int(b.get("cap") or 10**9)


EXTRA_LEDGER = (
    LOCK.parent / "court_extra_day.json"
)  # 12/22: 남는 시간 일의 오늘 장부 {date, used, opened}


def court_count() -> int | None:
    """오늘 법원 요청 수(하루 장부 — 모든 수집기 합). 못 읽으면 None."""
    try:
        b = Polite(site="court", jitter=False)._load()[1]
        return (
            int(b.get("count") or 0)
            if str(b.get("date")) == datetime.now().date().isoformat()
            else 0
        )
    except Exception:  # noqa: BLE001
        return None


def _extra_day() -> dict[str, Any]:
    today = datetime.now().date().isoformat()
    try:
        d = json.loads(EXTRA_LEDGER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return d if d.get("date") == today else {"date": today, "used": 0, "opened": False}


def extra_blocked() -> bool:
    """오늘 법원이 이 PC 를 막은 적이 있나(막힘 파일 · 하루 장부). 못 읽으면 막힌 것으로 봄."""
    from aucs_workers.collectors.kapa_pdf import court_blocked_today

    if court_blocked_today():
        return True
    try:
        return bool(Polite(site="court", jitter=False)._load()[1].get("blocked"))
    except Exception:  # noqa: BLE001 — Blocked 포함
        return True


def extra_left() -> int:
    """남는 시간 일(서류 보관 · 지난 명세서 · 전국 목록)이 오늘 더 쓸 수 있는 법원 요청 수. 막힌 날 0."""
    return 0 if extra_blocked() else max(0, EXTRA_DAY_MAX - int(_extra_day()["used"]))


def extras_open() -> bool:
    """12/22 대표님: 남는 시간 일은 하루 한 번 — 오늘 아직 안 열었고 · 막힌 날이 아니고 · 몫이 남았을 때만 열고 열었다고 적음."""
    d = _extra_day()
    if d["opened"] or extra_left() <= 0:
        return False
    d["opened"] = True
    EXTRA_LEDGER.parent.mkdir(exist_ok=True)
    EXTRA_LEDGER.write_text(json.dumps(d), encoding="utf-8")
    return True


def run_extra(
    cmd: list[str],
    until: datetime,
    label: str,
    cap: int | None = None,
    extra_env: dict[str, str] | None = None,
) -> None:
    """남는 시간 일 하나를 오늘 남은 몫(와 cap)까지만 돌리고, 실제 쓴 법원 요청 수(하루 장부 차이)를 오늘 장부에 더함."""
    left = extra_left() if cap is None else min(extra_left(), cap)
    if left <= 0 or datetime.now() >= until - timedelta(minutes=1):
        return
    kapa_watch()
    print(f"── {label} · 오늘 남은 몫 {left}번", flush=True)
    before = court_count()
    env = dict(
        os.environ,
        **(extra_env or {}),
        AUCS_STEP_REQ=str(left),
        AUCS_DEADLINE=str(until.timestamp()),
    )
    rc = _call(cmd, env, until)
    after = court_count()
    d = _extra_day()
    d["used"] = int(d["used"]) + (
        left if before is None or after is None else max(0, after - before)
    )
    EXTRA_LEDGER.write_text(json.dumps(d), encoding="utf-8")
    if rc != 0:
        print(f"   {label} 멈춤({rc}) — 내일 다시", flush=True)


def nationwide_slice(end: datetime) -> None:
    """11/29 대표님(「추천하는 대로」): 전국 보관을 조금씩 — 없어지는 것(매각결과)부터. 5분 · 30쪽(12/22부터 하루 한 번 · 몫 안)."""
    if not NATIONWIDE_SLICE_ON or datetime.now() >= end - timedelta(minutes=2):
        return
    slice_end = min(end, datetime.now() + timedelta(minutes=NATIONWIDE_SLICE_MIN))
    cmd = [
        sys.executable,
        "-m",
        "aucs_workers.collectors.court_nationwide",
        "--slice",
        str(NATIONWIDE_SLICE_MIN),
    ]
    run_extra(cmd, slice_end, "전국 보관 · 조금씩(2번 PC)")


DOCS_URGENT = (
    "--soon",
    "--gaps",
    "--new",
    "--details",
)  # 급한 명세서 → 이 순서. 다 받으면(할 일 0건) 차례 끝 — 12/22 남는 시간 채우기 없앰
DOCS_EXTRA = (
    "--archive",
)  # 12/22: 서류 보관은 하루 한 번 · 몫(EXTRA_DAY_MAX)까지만 — 전국 목록 · 지난 명세서와 함께 extras_open 뒤에만


ITEMS_LAST_HOUR = 21  # 목록 한 바퀴가 1시간 40분쯤 — 22시 뒤에 시작하면 자정(법원 서비스 끝)을 넘김


def morning_items() -> None:
    """12/23 대표님: 아침 물건 목록은 2번 PC 몫(매각결과는 3번) — 06시 뒤 첫 차례에 이것만. 오늘 다 받았거나 다른 PC 가
    받는 중이면 건너뛰고, 받다 멈춘 날은 멈춘 법원부터. 이 PC 가 오늘 막혔으면 하지 않음(3번이 이어 받음)."""
    from aucs_workers.db import connect
    from aucs_workers.jobs.daily import items_state

    if datetime.now().hour > ITEMS_LAST_HOUR or extra_blocked():
        return
    try:
        with connect() as conn:
            if items_state(conn) in ("ok", "running"):
                return
    except Exception as e:  # noqa: BLE001
        print(f"   물건 목록 상태를 못 읽음({type(e).__name__}) — 다음 차례에", flush=True)
        return
    print("── 아침 물건 목록(2번 PC — 20초에 한 쪽)", flush=True)
    proc = subprocess.Popen(
        [sys.executable, "-m", "aucs_workers.collectors.court_items", "--resume"]
    )
    while True:
        try:
            code = proc.wait(timeout=600)
            break
        except subprocess.TimeoutExpired:
            LOCK.touch()  # 70분을 넘겨도 다음 매시 차례가 겹쳐 돌지 않게
    if code != 0:
        print(f"   물건 목록 멈춤({code}) — 막힘이면 3번 PC 가 이어서", flush=True)


def turn_end(now: datetime) -> datetime:
    """이번 차례 마감 — 다음 정각 5분 전(12/30 · 다음 :10 차례가 건너뛰지 않게). 늦게 시작해 지났으면 다음 :05."""
    end = now.replace(minute=55, second=0, microsecond=0)
    return end if now < end else end + timedelta(minutes=10)


def docs_main() -> None:
    """2번 PC: 아침 물건 목록(하루 한 번) → 감정평가서 원본(뒤에서) · 명세서 원본(입찰 7일 안) → 서류 보관."""
    heartbeat()
    morning_items()
    if nationwide_due(datetime.now()):
        run_nationwide()
        return
    kapa, kapa_end = start_kapa()
    if DOCS_PC_KAPA_ONLY and not kapa_resting():
        print(
            "── 2번 PC 는 감정평가서만 — 감정평가서가 쉬기 시작하면 그때부터 다른 서류", flush=True
        )
        # 12/3 대표님 「1시간 쉴 동안 다른 것을 항상 받도록」: 차례 중간에 쉬기 시작해도(3시간 차서 · 막혀서 · 한도)
        #   다음 차례까지 기다리지 않고 바로 다른 서류로 — 1분마다 봄
        stop_at = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(
            hours=1, minutes=3
        )
        while datetime.now() < stop_at and not kapa_resting():
            time.sleep(60)
        if not kapa_resting():
            finish_kapa(kapa, kapa_end)
            return
    if DOCS_PC_KAPA_ONLY:
        # 12/2 대표님 「쉬는 동안 법원 다른 정보 수집을 돌려 — 아깝잖아, 꽉 채우도록」
        print("── 감정평가서가 쉬는 중 — 그동안 법원 다른 서류(2번 PC)", flush=True)
    # 다음 정각 5분 전까지만(12/30) — 속도는 주소 단계(12/27)
    end = turn_end(datetime.now())
    # 11/26 밤 지시 1126a: 매각물건명세서 원본 먼저 — 한 차례 최대 SPEC_MINUTES분, 남는 시간은 서류 보관
    print("── 명세서 원본(2번 PC)", flush=True)
    # 11/27 대표님: 급한 것(오늘 ~ 7일 안) → 없어지기 직전 것(지난 60일, 오래된 것부터)
    # 11/29 대표님 「처음 것부터」: 급한 것이 반(25분)에 다 못 받아 입찰 4~6일 남은 물건 1,574건이 밀림(시간당 약 90건)
    # → 급한 것이 SPEC_MINUTES 를 다 쓰고, 다 받으면 남는 시간만 지난 것
    start = datetime.now()
    # 12/4 대표님: 2번 PC 가 감정평가서를 쉬는 동안은 지난 60일 명세서(오래된 것부터)를 남은 시간 내내 —
    #   다 받고 시간이 남으면 전국 보관 · 서류 보관
    spec_end = min(end, start + timedelta(minutes=SPEC_MINUTES))

    # 12/19 대표님 「급하고 필요한 서류 계속」: 지난 명세서가 받는 것 없이 매시 약 50분을 써서 서류는 5분만 돌았음(12/18 밤) →
    #   급한 명세서 → 급한 서류(입찰 7일 안 · 14일 안) → 전국 목록 5분 → 서류 보관 → 새 사건 → 물건상세 → 남는 시간에 지난 명세서
    def docs(flag: str) -> int:
        if datetime.now() >= end - timedelta(minutes=2):
            return 0
        kapa_watch()
        print(f"── 서류 {flag}(2번 PC)", flush=True)
        env = dict(os.environ, AUCS_DEADLINE=str(end.timestamp()))
        rc = _call([sys.executable, "-m", "aucs_workers.collectors.court_docs", flag], env, end)
        if rc != 0:
            print(f"   서류 {flag} 멈춤({rc}) — 한도·막힘이면 다음 시간에 이어서", flush=True)
        return rc

    def spec(extra: list[str], until: datetime, label: str) -> None:
        if datetime.now() >= until - timedelta(minutes=1):
            return
        kapa_watch()
        print(f"── 명세서 원본 · {label}(2번 PC)", flush=True)
        env = dict(os.environ, AUCS_DEADLINE=str(until.timestamp()))
        rc = _call([sys.executable, "-m", "aucs_workers.collectors.court_spec", *extra], env, until)
        if rc != 0:
            print(f"   명세서 원본({label}) 멈춤({rc}) — 다음 차례에 이어서", flush=True)

    spec([], spec_end, "급한 것")
    code = 0
    for flag in DOCS_URGENT:
        code = code or docs(flag)
    # 12/22 대표님 「남는 시간 채우기 없애기」: 급한 것을 다 받았으면 차례 끝. 보관 · 전국 목록 · 지난 명세서는 하루 한 번 몫까지만
    if code == 0 and extras_open():
        nationwide_slice(end)
        for flag in DOCS_EXTRA:
            run_extra(
                [sys.executable, "-m", "aucs_workers.collectors.court_docs", flag],
                end,
                f"서류 {flag}(2번 PC)",
            )
        if SPEC_OLD_ON:
            run_extra(
                [sys.executable, "-m", "aucs_workers.collectors.court_spec", "--old"],
                end,
                "지난 명세서(2번 PC)",
            )
    heartbeat()  # 이번 차례 요청 · 막힘까지 수집 보고에 잡히게
    finish_kapa(kapa, kapa_end)


def kapa_main() -> None:
    """12/15 대표님: 3번 PC(회사, AUCS_ROLE=kapa) — 감정평가서 원본만, 2번 PC 와 사건을 반씩 나눠(kapa_pdf part 1)."""
    heartbeat("kapa_pc3", "3번 PC(감정평가서) 살아 있음")
    kapa, kapa_end = start_kapa()
    finish_kapa(kapa, kapa_end)


def close_stale_runs() -> None:
    """죽거나 끊겨 「진행 중」으로 남은 작업 기록을 닫음(12/30). 아직 살아 있던 작업이면 끝날 때 ok 로 덮임."""
    try:
        from aucs_workers.db import connect
        from aucs_workers.jobs.runlog import close_stale

        with connect() as conn:
            close_stale(conn)
    except Exception as e:  # noqa: BLE001 — 정리 때문에 수집이 멈추면 안 됨
        print(f"   안 닫힌 기록 정리 못 함({type(e).__name__})", flush=True)


def main() -> None:
    # 12/17 대표님: PC 설정은 DB(ops.pc_settings)에서 — 역할 · 감정평가서 켬/끔 · 시각. 하위 작업은 이 환경을 물려받음
    from aucs_workers import pc_settings

    s0 = pc_settings.apply()
    _WATCH["at"], _WATCH["on"] = time.time(), (bool(s0.get("kapa_on")) if s0 else None)
    if os.environ.get("AUCS_OFF") == "1":
        print(f"이 PC({pc_settings.hostname()})는 수집 쉼(설정 off)")
        return
    if datetime.now().hour not in SERVICE:
        print("법원 서비스 시간이 아니에요 — 쉼")
        return
    if busy():
        print("앞 차례가 아직 도는 중 — 겹쳐 띄우지 않음")
        # 12/14: 앞 차례가 길어져도 감정평가서는 매시간(창은 매시 차례가 띄우던 것 — 10 · 11시 통째로 빠졌음).
        #   감정평가서 창이 이미 떠 있으면 kapa_pdf 가 스스로 쉼(kapa_assist.lock)
        if (
            role() != "docs"
        ):  # 12/16 대표님 「1 · 2 · 3번 모두」: 1번 · 3번도 감정평가서 창은 매시간(2번 PC 는 docs_main 이 띄움)
            kapa, kapa_end = start_kapa()
            finish_kapa(kapa, kapa_end)
        return
    LOCK.parent.mkdir(exist_ok=True)
    LOCK.write_text(str(os.getpid()), encoding="utf-8")
    close_stale_runs()
    # 12/13 대표님 「꺼졌다 켜져도 법원으로 몰리지 않게」: 1번 PC 는 아침 묶음 법원 단계가 끝난 뒤에 시작
    from aucs_workers.daily_gate import wait_daily

    # 12/19 대표님 「1번은 왜 감평서 안 띄워」: 1번은 아침 묶음을 기다리는 동안(최대 55분) 감정평가서 창도 안 떴음 →
    #   감정평가서는 사람 속도(30초~1분에 1건 · 시간 40건)라 몰림과 상관없으니 기다리기 전에 먼저 띄움
    early = start_kapa() if role() not in ("docs", "kapa") else None
    wait_daily("매시 차례")
    started = datetime.now()
    try:
        if role() == "docs":
            docs_main()
            return
        if role() == "kapa":
            kapa_main()
            return
        print("서류 보관 · 전국 보관은 2번 PC 몫 — 건너뜀", flush=True)
        # 12/16 대표님 「1 · 2 · 3번 모두 정상 수집 · 감평서 3번 120 · 1번 80」 — 12/15 「1번은 감평서 받지 않음」을 되돌림
        kapa, kapa_end = early if early is not None else start_kapa()
        # 12/14: 한 시간에 실제로 묻는 수는 300~450번 — 시간 몫(하루 한도 ÷ 18 = 885)을 다 쓰려다 2시간 넘게 돌아
        #   다음 차례가 건너뛰었음(12/12 · 12/14). 한 시간 안에 끝나게 PC1_HOUR_SHARE 까지만
        share = min(
            hour_share(_cap()), PC1_HOUR_SHARE, pace()[0] * 55
        )  # 12/27: 주소 단계로 한 시간에 끝낼 만큼
        # 11/18: 새 사건이 없으면 그 몫(40)을 첫 바퀴로 → 첫 바퀴도 끝났으면 둘 다 서류 보관(현황조사서)으로(11/12)
        new_spare = 0 if _new_left() else 25
        soon_spare = 0 if _soon_left() else 25
        details_left = _details_left()
        # 12/29: 급한 명세서(입찰 7일 안)가 DOCS_PC_KAPA_ONLY 일 때만 불려, 서류 PC 가 없는 동안 아무도 안 받았음 →
        #   서류 PC 가 없거나 감정평가서만 하면 main 이 매시 맨 먼저. 쓴 만큼 뒤 단계 몫을 줄여 시간당 요청은 그대로
        room = share
        end = turn_end(datetime.now())
        if DOCS_PC_KAPA_ONLY or not docs_pc_alive():
            print("── 급한 명세서(입찰 7일 안) 맨 먼저", flush=True)
            until = min(end, datetime.now() + timedelta(minutes=SPEC_MINUTES))
            env = dict(os.environ, AUCS_STEP_REQ=str(share), AUCS_DEADLINE=str(until.timestamp()))
            before = court_count() or 0
            if _call([sys.executable, "-m", "aucs_workers.collectors.court_spec"], env, until) != 0:
                print("   급한 명세서 멈춤 — 다음 차례에 이어서", flush=True)
            room = max(0, share - max(0, (court_count() or 0) - before))
        for name, mod, pct in STEPS:
            if name == "서류 보관":
                # 11/29 대표님 「더 늘려요」: 1번 PC 는 서류 보관 몫(+ 빈 단계가 넘긴 몫)을 버리던 것 →
                #   입찰 14일 안 현황조사서 없는 사건으로(2번 PC 서류 보관과 겹치지 않게 하루 안에 물은 사건은 건너뜀)
                mod = ["aucs_workers.collectors.court_docs", "--gaps"]
                name = "현황조사서 빠진 사건(14일 안)"
            if name == "새 사건 물건상세" and new_spare:
                continue
            if name == "입찰 임박 서류" and soon_spare:
                continue
            if pct and name == "현황조사서 빠진 사건(14일 안)":
                pct += soon_spare + (0 if details_left else 10 + new_spare)
            if pct and name == "물건상세 첫 바퀴":
                if not details_left:
                    continue
                pct += new_spare
            if pct and room < 7:  # 급한 명세서가 이번 시간 몫을 다 씀
                continue
            kapa_watch()
            print(f"── {name}", flush=True)
            env = dict(os.environ, AUCS_DEADLINE=str(end.timestamp()))
            if pct:
                env["AUCS_STEP_REQ"] = str(
                    max(7, room * pct // 100)
                )  # 사건 하나는 끝낼 만큼(6~7번)
            code = subprocess.call([sys.executable, "-m", *mod], env=env)
            if code != 0:
                print(f"   {name} 멈춤({code}) — 한도·막힘이면 다음 시간에 이어서", flush=True)
        # 11/29 대표님 「하루 6,000번 넘게 한도가 있는데 꽉 채워서」: 앞 단계가 쓰고 남은 이 시간 몫으로 지난 60일 명세서
        #   (2번 PC 는 감정평가서 때문에 미뤄 둠 — SPEC_OLD_ON). 법원경매정보는 물건마다 1번 · 원문은 다른 서버. 시간 몫 안에서만.
        if PC1_SPEC_OLD_ON:
            try:
                used = int(
                    Polite(site="court", jitter=False)
                    ._load()[1]
                    .get("hours", {})
                    .get(f"{datetime.now():%H}", 0)
                )
            except Exception:  # noqa: BLE001
                used = share
            left = share - used
            until = end
            # 12/22: 남는 몫을 채우지 않음 — 지난 명세서는 하루 한 번 EXTRA_DAY_MAX 까지만(막힌 날 안 함)
            if left >= 20 and datetime.now() < until - timedelta(minutes=2) and extras_open():
                cmd = [sys.executable, "-m", "aucs_workers.collectors.court_spec", "--old"]
                run_extra(
                    cmd,
                    until,
                    "지난 명세서(1번 PC)",
                    cap=left,
                    extra_env={"AUCS_SPEC_ALL": "1"} if PC1_SPEC_ALL else None,
                )
        # 11/29 대표님: 관리자 「작업 · 수집」에 아침(어제 받은 것 · 오늘 받을 것) · 밤(오늘 받은 것) 보고
        report_due(started)
        if notices_due(datetime.now()):
            print("── 예정물건(배당요구종기공고, 하루 한 번)", flush=True)
            NOTICES_DONE.write_text(datetime.now().date().isoformat(), encoding="utf-8")
            code = subprocess.call([sys.executable, "-m", "aucs_workers.collectors.court_notices"])
            if code != 0:
                print(f"   예정물건 멈춤({code}) — 내일 다시", flush=True)
        if official_due(datetime.now()):
            print("── 공시가격(하루 한 번, 브이월드)", flush=True)
            OFFICIAL_DONE.write_text(datetime.now().date().isoformat(), encoding="utf-8")
            cmd = [sys.executable, "-m", "aucs_workers.collectors.official_prices", "--cap", "1500"]
            if subprocess.call(cmd) != 0:
                print("   공시가격 멈춤 — 내일 다시", flush=True)
            # 11/30 대표님: 지난 5년 공시가격 — 하루 20분씩 이어 받음(같은 필지 · 해는 한 번만)
            cmd = [
                sys.executable,
                "-m",
                "aucs_workers.collectors.official_prices",
                "--years",
                "--minutes",
                "20",
            ]
            if subprocess.call(cmd) != 0:
                print("   공시가격 해마다 멈춤 — 내일 다시", flush=True)
            # 11/30: 학교 위치(전국 표준데이터) — 90일 넘었을 때만 다시 받음
            cmd = [sys.executable, "-m", "aucs_workers.collectors.schools", "--if-old", "90"]
            if subprocess.call(cmd) != 0:
                print("   학교 위치 멈춤 — 내일 다시", flush=True)
            # 11/30: K-apt 단지 정보(주차 · 난방 · 복도/계단) — 진행 아파트 · 연립 동네만, 하루 기능마다 5천 번 안
            cmd = [sys.executable, "-m", "aucs_workers.collectors.kapt"]
            if subprocess.call(cmd) != 0:
                print("   K-apt 단지 정보 멈춤 — 내일 다시", flush=True)
        finish_kapa(kapa, kapa_end)
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
