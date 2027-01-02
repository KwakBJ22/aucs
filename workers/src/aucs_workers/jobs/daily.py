"""아침 묶음 (12/23: 물건 목록은 2번 PC 가 받고 이 PC 는 끝나기를 기다림 · 10/18 대표님, 11/4 저녁: 사건 서류·사진·다음 회차는 매시 작업 court_hourly 로 옮김 — 하루 종일 나눠 받기): 매각결과 → 물건 수집 → 건축물대장(10/27) → 공시가격(11/11) → 공매(10/28) → 분석 → 첫 화면 숫자 새로(11/4) → 알림 → 지우기.

작업 스케줄러가 매일 07:00에 부르고, PC가 꺼져 있었으면 켜지는 순간 시작합니다(StartWhenAvailable).
순서가 섞이지 않도록 한 작업 안에서 차례로 돌립니다. 한 단계가 실패해도 다음 단계는 계속하고,
마지막에 실패가 있었으면 0이 아닌 값으로 끝나 알림창이 뜹니다.

    uv run python -m aucs_workers.jobs.daily
"""

import subprocess
import sys
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import psycopg

STEPS = [
    ("매각결과", ["aucs_workers.collectors.court_results"]),
    ("지난 낙찰 지분", ["aucs_workers.jobs.sale_share"]),  # 1/2 — 표본에서 지분 빼기(법원에 안 물음)
    (
        "낙찰 순간 기록",
        ["aucs_workers.jobs.sale_snapshot"],
    ),  # 11/21 — 입찰 전 분석을 얼려 둠(요인표)
    (
        "물건 수집",
        ["aucs_workers.collectors.court_items", "--resume"],
    ),  # 12/23: 2번 PC 가 받고, 없거나 막혔으면 이 PC 가 이어서(items_step)
    ("건축물대장", ["aucs_workers.collectors.buildings"]),
    ("건축물대장 호", ["aucs_workers.collectors.units"]),  # 11/16 — 전유 용도 · 면적
    # 공시가격(11/11, 재산세·종부세 바탕) → 11/25 대표님: 아침마다 브이월드 응답이 늦어 실패 → 15시 뒤 매시 차례(court_hourly)로
    (
        "토지이용계획",
        ["aucs_workers.collectors.land_use", "--cap", "3000"],
    ),  # 11/14 — 정비구역 안인지
    ("상가 주변 가게", ["aucs_workers.collectors.stores"]),  # 11/16 — 반경 300m 업종
    ("공매", ["aucs_workers.collectors.onbid"]),
    # 11/24 대표님 「빠뜨리지 않게」: 아침 분석은 날마다 전체(약 20분) — 물건이 그대로여도 새 실거래 · 새 낙찰 사례가
    #   예상 낙찰가 · 주변 시세에 그날 들어가게(전엔 월요일만 전체라 최대 일주일 늦었음). 낮에는 매시 --stale 그대로
    ("분석(전체)", ["aucs_workers.jobs.analyze"]),
    # 11/24 대표님 「빠뜨리지 않게」 ③: 원문과 다름 · 비고에 있는데 신호 없음 · 입찰 임박 서류 빔 · 옛 규칙 — 넘으면 빨간 불
    ("자료 점검", ["aucs_workers.jobs.data_check"]),
    # 11/30 대표님 「분석 옛판은 정리」: 최신 두 판 + 10일 안 날마다 마지막 판만 남김(6주 만에 94만 줄이 됐음)
    ("분석 옛 판 정리", ["aucs_workers.jobs.prune_analysis"]),
    ("첫 화면 숫자 새로", ["aucs_workers.jobs.warm"]),
    ("알림", ["aucs_workers.jobs.notify"]),
    ("올린 등기부 원본 지우기", ["aucs_workers.jobs.purge"]),
    # 12/20 대표님 「작업해」: 그림 · 글자 깨진 감정평가서(진행 690건)를 글자 인식으로 — 법원에 안 물음, 하루 40분씩
    ("감정평가서 다시 읽기", ["aucs_workers.jobs.appraisal_reread", "--minutes", "40"]),
    # 11/18 전국 매각결과 · 물건 목록 보관 → 11/23 대표님: 아침에 몰려 법원이 막음 → 오후 매시 작업(court_hourly)으로 옮김
    # 11/20 대표님: 건축물대장 호가 입찰 3~4일 전에야 붙음(7,250건 중 1,518건) → 아침 1,200건 뒤에 밀린 것을 3,000건 더.
    # 맨 뒤라 분석이 늦어지지 않고, 받은 물건은 매시 분석(--stale)이 다시 봄. 공공데이터 하루 한도에 닿으면 받은 데까지 저장하고 멈춤.
    ("건축물대장 호(밀린 것)", ["aucs_workers.collectors.units", "--cap", "3000"]),
]


def steps_for(today: date) -> list[tuple[str, list[str]]]:
    """아침 묶음 단계(11/24 — 날마다 같음. 전엔 월요일만 분석이 전체였음)."""
    return STEPS


COURT_STEPS = (
    "매각결과",
    "낙찰 순간 기록",
    "물건 수집",
)  # 법원에 접속하는 단계 — 이 동안 매시 차례 · 감정평가서는 기다림(12/13)


# 12/23 대표님: 아침 목록을 두 주소로 — 3번(main)은 매각결과, 2번(docs)은 물건 목록(court_hourly.morning_items)
PEER_ALIVE_MIN = 30  # 2번 PC 신호(ops.pc_settings last_seen_at)가 이보다 오래면 꺼진 것으로 봄
LIST_FRESH_MIN = (
    10  # 목록은 20초에 한 쪽(법원 사이 2분)씩 저장됨 — 이만큼 새 줄이 없으면 받다 죽은 것으로 봄
)
WAIT_HOURS = 2.5  # 06:00 시작이면 08:30 까지 — 넘으면 있는 것으로 진행하고 관리자 알림
ITEMS_STEP = "물건 수집"


def items_state(conn: psycopg.Connection) -> str:
    """오늘 물건 목록: ok(다 받음) · running(어느 PC 가 받는 중) · stopped(막힘 · 실패 · 받다 죽음) · none(아직)."""
    row = conn.execute(
        """select (array_agg(status order by run_id desc))[1], bool_or(status = 'ok'),
                  greatest(max(started_at), (select max(fetched_at) from core.items)) > now() - make_interval(mins => %s)
           from ops.job_runs where job_id = 'court_items' and started_at >= current_date""",
        (LIST_FRESH_MIN,),
    ).fetchone()
    if not row or row[0] is None:
        return "none"
    if row[1]:
        return "ok"
    return "running" if row[0] == "running" and row[2] else "stopped"


def docs_peer(conn: psycopg.Connection) -> bool:
    """물건 목록을 맡을 2번 PC(docs)가 켜져 있고 이 PC 와 다른 주소인가. 같은 주소면 나누지 않음(한 주소에 PC 하나)."""
    from aucs_workers.collectors.polite import pace, resting
    from aucs_workers.pc_settings import hostname

    rows = conn.execute(
        """select p.last_ip from ops.pc_settings p where p.role = 'docs' and p.hostname <> %(me)s
             and p.last_seen_at > now() - make_interval(mins => %(m)s)
             and p.last_ip is distinct from (select last_ip from ops.pc_settings where hostname = %(me)s)""",
        {"me": hostname(), "m": PEER_ALIVE_MIN},
    ).fetchall()  # fmt: skip
    # 12/27: 막혀 쉬는 주소의 2번은 목록을 못 받으므로 없는 것으로 봄(3번이 이어 받음)
    return any(not r[0] or not resting(pace(r[0])[1]) for r in rows)


def decide(state: str, peer: bool) -> str:
    """done(다음 단계로) · wait(2번이 받음 — 기다림) · take(이 PC 가 이어 받음). 순수 함수."""
    if state == "ok":
        return "done"
    if state == "running" or (state == "none" and peer):
        return "wait"
    return "take"


def _look() -> str:
    from aucs_workers.db import connect

    with connect() as conn:
        return decide(items_state(conn), docs_peer(conn))


def _late(until: datetime) -> None:
    """시한까지 물건 목록이 안 끝남 — 관리자 알림(실패해도 아침 묶음은 계속)."""
    text = f"아침 물건 목록이 {until:%H:%M}까지 안 끝남 — 받은 데까지로 다음 단계 진행"
    print(f"   {text}", flush=True)
    try:
        from aucs_workers.db import connect
        from aucs_workers.jobs.notify import send_pushes
        from aucs_workers.ops_watch import tell_admins

        with connect() as conn:
            if tell_admins(conn, "items_late", text):
                conn.commit()
                send_pushes(conn)
            conn.commit()
    except Exception as e:  # noqa: BLE001
        print(f"   관리자 알림 못 넣음({type(e).__name__})", flush=True)


def items_step(
    cmd: list[str],
    until: datetime,
    release: Callable[[], None],
    look: Callable[[], str] = _look,
    now: Callable[[], datetime] = datetime.now,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, Any]:
    """물건 목록 단계 → (끝 코드, 시한을 넘겨 아직 도는 프로세스). release: 기다리는 동안 이 PC 매시 차례를 풀어 줌."""
    told = False
    while now() < until:
        try:
            act = look()
        except Exception as e:  # noqa: BLE001 — DB 를 잠깐 못 읽어도 겹쳐 받지 않게 기다림
            print(f"   물건 목록 상태를 못 읽음({type(e).__name__}) — 1분 뒤 다시", flush=True)
            act = "wait"
        if act == "done":
            return 0, None
        if act == "take":
            print("   2번 PC 가 없거나 막힘 — 이 PC 가 이어 받음", flush=True)
            proc = subprocess.Popen(cmd)
            try:
                return proc.wait(timeout=max(1.0, (until - now()).total_seconds())), None
            except subprocess.TimeoutExpired:
                _late(until)
                return 0, proc  # 뒤에서 계속 받음 — 아침 묶음 끝에 결과를 봄
        if not told:
            print("   물건 목록은 2번 PC 가 받음 — 끝나기를 기다림", flush=True)
            release()
            told = True
        sleep(60)
    _late(until)
    return 0, None


def main() -> None:
    from aucs_workers import daily_gate
    from aucs_workers.jobs import addr_pace

    try:  # 12/27: 아침 묶음 시작 때 사흘 무사한 주소를 한 단계 올림(실패해도 아침 묶음은 계속)
        addr_pace.raise_levels()
    except Exception as e:  # noqa: BLE001
        print(f"   주소 단계 올리기 못 함({type(e).__name__})", flush=True)

    def release() -> None:
        if not daily_gate.daily_done():
            daily_gate.end()

    failed = []
    until = datetime.now() + timedelta(hours=WAIT_HOURS)
    late: Any = None
    daily_gate.begin()
    try:
        for name, mod in steps_for(date.today()):
            if name not in COURT_STEPS and not daily_gate.daily_done():
                daily_gate.end()  # 법원 단계 끝 — 매시 차례 · 감정평가서가 이어서
            print(f"── {name}", flush=True)
            cmd = [sys.executable, "-m", *mod]
            if name == ITEMS_STEP:
                code, late = items_step(cmd, until, release)
            else:
                code = subprocess.call(cmd)
            if code != 0:
                failed.append(name)
                print(f"   {name} 실패({code}) — 다음 단계는 계속", flush=True)
        if late is not None and late.wait() != 0:
            failed.append(ITEMS_STEP)
    finally:
        release()
    print("끝" + (f" · 실패: {', '.join(failed)}" if failed else ""), flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
