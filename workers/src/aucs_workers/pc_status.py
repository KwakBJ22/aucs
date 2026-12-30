"""PC 가 자기 상태를 DB(ops.pc_status)에 올림(12/28 대표님 — 「집 · 회사 · 나간다」 때 뷰 ops.collect_status 한 번으로 보이게).

올리기가 실패해도 수집은 계속. 법원 요청 0번(이 PC 의 파일과 와이파이 이름만 읽음).
"""

import os
from datetime import date
from typing import Any

from psycopg.errors import UndefinedColumn
from psycopg.types.json import Jsonb

_failed = False  # 못 올림 안내는 프로세스마다 한 번


def state_of(
    off: bool,
    blocked: bool,
    three: int,
    sum_max: int,
    count: int,
    cap: int,
    window: bool,
    rest: str | None = None,
) -> str:
    """감정평가서 상태 한 마디(순수 함수) — 「창 없음」은 켜져 있고 쉴 까닭도 없는데 창이 안 도는 것."""
    if off:
        return "꺼짐"
    if blocked:
        return "쉼: 막힘"
    if rest:  # 장부의 rest_reason(3일 400 · 한도 · 막힘)
        return f"쉼: {rest}"
    if three >= sum_max:
        return "쉼: 3일 400"
    if count >= cap:
        return "쉼: 한도"
    return "받는 중" if window else "창 없음"


def snapshot(state: str | None = None, budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """이 PC 의 지금 값 — state 를 주면(받는 중 · 캡차 기다림) 그대로, 없으면 파일에서 셈."""
    from aucs_workers.collectors import kapa_pdf as k
    from aucs_workers.collectors import kapa_queue

    today = date.today()
    b = budget or k.load_budget(today)
    # 받은 수는 받음 기록에서 셈(12/29 전 장부는 쉬는 날 한도까지 채워져 있었음)
    got = k.read_hist().get(today.isoformat(), 0)
    day = str(b.get("date") or today.isoformat())
    hist = dict(b.get("hist") or {})
    if day != today.isoformat():
        hist[day] = int(b.get("count") or 0)
    past = sum(
        int(v) for d, v in hist.items() if 0 < (today - date.fromisoformat(d)).days < k.SUM_DAYS
    )
    ssid = kapa_queue.current_ssid()
    if state is None:
        kapa_blocked = k.BLOCKED.exists() and date.fromtimestamp(k.BLOCKED.stat().st_mtime) == today
        state = state_of(
            os.environ.get("AUCS_KAPA_END") == "00:00",  # pc_settings.to_env: 끔
            kapa_blocked or k.court_blocked_today(),
            past + got, k.SUM_MAX, int(b.get("count") or 0), int(b.get("cap") or k.START_CAP), k.window_alive(), b.get("rest_reason"),
        )  # fmt: skip
    return {
        "kapa_today": got,
        "kapa_3day": past + got,
        "kapa_cap": int(b.get("cap") or k.START_CAP),
        "kapa_state": state,
        "budget_date": day,
        "hist": {**hist, today.isoformat(): got},  # 뷰가 보는 날 기준으로 다시 셈(0108)
        "queue_n": len(list(kapa_queue.QUEUE.glob("*.pdf"))) if kapa_queue.QUEUE.exists() else 0,
        "queue_mb": round(kapa_queue.size_mb(), 1),
        "ssid": ssid,
        "is_hotspot": kapa_queue.is_hotspot(ssid or ""),
    }


def ocr_left(conn: Any) -> int:
    """글자 인식이 남은 사건 수(1번만 — appraisal_reread 와 같은 고르기)."""
    from aucs_workers.jobs.appraisal_reread import TARGETS_SQL

    return int(
        conn.execute(f"select count(*) from ({TARGETS_SQL}) x", (date.today(),)).fetchone()[0]
    )


def _upsert(conn: Any, row: dict[str, Any]) -> None:
    cols = list(row)
    sets = ", ".join(f"{c} = excluded.{c}" for c in cols[1:] if c != "ocr_left")
    conn.execute(
        f"""insert into ops.pc_status as s ({", ".join(cols)}) values ({", ".join(["%s"] * len(cols))})
            on conflict (hostname) do update set {sets}, ocr_left = coalesce(excluded.ocr_left, s.ocr_left), state_at = now()""",
        list(row.values()),
    )


def report(
    state: str | None = None, budget: dict[str, Any] | None = None, count_ocr: bool = False
) -> None:
    """지금 상태 한 줄을 올림(실패해도 조용히 계속). count_ocr 는 매시 차례 시작 때만(1번)."""
    global _failed
    try:
        from aucs_workers.collectors.polite import pc_no
        from aucs_workers.db import connect
        from aucs_workers.pc_settings import hostname

        row = {"hostname": hostname(), **snapshot(state, budget), "ocr_left": None}
        with connect() as conn:
            if count_ocr and pc_no() == 1:
                row["ocr_left"] = ocr_left(conn)
            if "hist" in row:
                row["hist"] = Jsonb(row["hist"])
            try:
                _upsert(conn, row)
            except UndefinedColumn:  # 이주 0108 적용 전에도 상태는 올라가게
                conn.rollback()
                _upsert(conn, {k: v for k, v in row.items() if k not in ("budget_date", "hist")})
            conn.commit()
    except Exception as e:  # noqa: BLE001 — 상태 올리기 때문에 수집이 멈추면 안 됨
        if not _failed:
            _failed = True
            print(f"   [PC 상태] 못 올림({type(e).__name__}) — 수집은 계속", flush=True)
