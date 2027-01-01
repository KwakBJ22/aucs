"""12/13 대표님 「꺼졌다 켜져도 법원으로 몰리지 않게 — 순차적으로」: 1번 PC 법원 접속 차례 지키기.

PC 가 꺼져 있다 켜지면 밀린 작업(아침 묶음 · 매시 차례 · 감정평가서)이 한꺼번에 시작해 같은 IP 로 법원에 요청이 몰렸음
(12/13 10:29 깨어남 → 10:37 법원이 막음). → 아침 묶음이 법원 단계(매각결과 · 물건 수집)를 도는 동안은
매시 차례와 감정평가서 창이 기다렸다가, 끝나면 이어서 돎. 2번 PC(서류 PC)는 아침 묶음이 없어 기다리지 않음.
"""

import os
import time
from datetime import datetime
from pathlib import Path

LOGS = Path(__file__).resolve().parents[3] / "logs"
LOCK = LOGS / "court_daily.lock"  # 아침 묶음이 법원 단계를 도는 중(「pid 날짜」)
DONE = LOGS / "court_daily.done"  # 오늘 아침 묶음 법원 단계를 마친 날짜
DAILY_FROM = 6  # 아침 묶음은 06:00
WAIT_MAX_MIN = 55  # 아침 묶음이 멈춰도 매시 차례가 하루 종일 서 있지 않게
GRACE_SEC = 90.0  # 같은 순간에 함께 깨어났으면 아침 묶음이 먼저 잡을 틈


def _alive(pid: int) -> bool:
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
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
    finally:
        k32.CloseHandle(h)


def _today() -> str:
    return datetime.now().date().isoformat()


def daily_done() -> bool:
    try:
        return DONE.read_text(encoding="utf-8").strip() == _today()
    except OSError:
        return False


def daily_running() -> bool:
    try:
        pid, day = LOCK.read_text(encoding="utf-8").split()[:2]
    except (OSError, ValueError):
        return False
    return day == _today() and _alive(int(pid))


def begin() -> None:
    """아침 묶음: 법원 단계 시작."""
    LOGS.mkdir(exist_ok=True)
    LOCK.write_text(f"{os.getpid()} {_today()}", encoding="utf-8")


def end() -> None:
    """아침 묶음: 법원 단계 끝 — 매시 차례 · 감정평가서가 이어서."""
    LOGS.mkdir(exist_ok=True)
    DONE.write_text(_today(), encoding="utf-8")
    try:
        LOCK.unlink()
    except OSError:
        LOCK.write_text("0 -", encoding="utf-8")


def wait_daily(who: str) -> None:
    """1번 PC: 오늘 아침 묶음이 법원 단계를 마칠 때까지 기다림(늦어도 55분). 2번 · 3번 PC 는 바로."""
    # 12/15: 3번 PC(kapa)도 아침 묶음이 없음
    if (os.environ.get("AUCS_ROLE") or "").strip().lower() in ("docs", "kapa"):
        return
    if datetime.now().hour < DAILY_FROM or daily_done():
        return
    t0 = time.time()
    told = False
    grace = GRACE_SEC  # 같은 순간에 함께 깨어났으면 아침 묶음이 먼저 잡을 틈
    while time.time() - t0 < WAIT_MAX_MIN * 60:
        if daily_done():
            break
        if not daily_running() and time.time() - t0 >= grace:
            break  # 아침 묶음이 안 돌고 있음(이미 끝났는데 표시가 없거나 · 스케줄러가 안 띄움) — 그냥 감
        if not told and daily_running():
            print(
                f"── {who}: 아침 묶음이 법원 목록을 받는 중 — 끝나면 이어서(법원에 한꺼번에 몰리지 않게)",
                flush=True,
            )
            told = True
        time.sleep(30)
    if told:
        print(f"── {who}: 기다림 끝({(time.time() - t0) / 60:.0f}분) — 시작", flush=True)
